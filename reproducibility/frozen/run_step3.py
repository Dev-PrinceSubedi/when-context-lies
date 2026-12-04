#!/usr/bin/env python3
"""Step 3 — blind answer key.

  python3 run_step3.py --config config.yaml sample      # draw the seeded sample (no audio needed)
  python3 run_step3.py --config config.yaml clips       # cut anonymized clips (Mac only; audio stays local)
  python3 run_step3.py --config config.yaml blind       # mark the 5 practice + 20 audit clips as blind-first
  python3 run_step3.py --config config.yaml gazetteer --counties F --places F [--gnis F]
  python3 run_step3.py --config config.yaml assist      # Parakeet + YouTube read-alongs and draft rows
  python3 run_step3.py --config config.yaml probe       # real Parakeet test on synthetic (non-broadcast) speech
  python3 run_step3.py --config config.yaml studio      # one-page labelling app in your browser (127.0.0.1)
  python3 run_step3.py --config config.yaml check       # validate annotation/windows.csv + mentions.csv
  python3 run_step3.py --config config.yaml finish-ready [--below-threshold] [--apply]   # finish saved reviews
  python3 run_step3.py --config config.yaml qa-clean [--apply]       # logged clean-up rules R1-R3
  python3 run_step3.py --config config.yaml canonicalize [--apply]   # pass 2: gazetteer IDs and spellings
  python3 run_step3.py --config config.yaml export --max-tier 1   # write the frozen v1 answer key

The sample plan in <plan_dir> says which recording/time each clip comes from: do NOT open it while
labelling. Audio clips are written to <annotation_dir>/clips and must never be shared or zipped.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import subprocess
import time
import sys
from pathlib import Path

import yaml

from gate1 import assist, canon, step3

HERE = Path(__file__).resolve().parent


def load(cfg_path):
    cfg = yaml.safe_load(open(cfg_path))
    s3 = cfg.get("step3") or {}
    if not s3:
        raise SystemExit("config has no step3: section (see config.example.yaml)")
    return cfg, s3


def cmd_sample(cfg, s3):
    out = Path(cfg.get("out_dir", "outputs"))
    ws, pad = float(s3.get("window_s", 30)), float(s3.get("pad_s", 3))
    recs, inputs = [], {}
    for b in cfg["broadcasts"]:
        d = out / "broadcasts" / b["id"]
        need = [d / "timeline.jsonl", d / "episodes.json", d / "broadcast_meta.json"]
        if not all(p.exists() for p in need) or not b.get("media_duration_s"):
            raise SystemExit(f"{b['id']}: run `run_gate1.py replay` first and set media_duration_s")
        dur = float(b["media_duration_s"])
        rows = [json.loads(l) for l in open(d / "timeline.jsonl", encoding="utf-8")]
        eps = json.loads((d / "episodes.json").read_text())
        meta = json.loads((d / "broadcast_meta.json").read_text())
        n = len(step3.full_windows(dur, ws))
        z = step3.stale_zone(rows, eps, meta["alignment"]["utc_at_media0"], n, dur, ws,
                             float(s3.get("stale_after_s", 300)), float(s3.get("stale_match_s", 60)))
        recs.append({"id": b["id"], "duration_s": dur, "zone": z["zone"]})
        inputs[b["id"]] = {"media_duration_s": dur, "utc_at_media0": meta["alignment"]["utc_at_media0"],
                           "ends_in_audio": z["ends_in_audio"], "qualifying_ends": z["qualifying_ends"],
                           "timeline_sha256": step3.sha256(d / "timeline.jsonl"),
                           "episodes_sha256": step3.sha256(d / "episodes.json")}
    plan = step3.draw_plan(recs, int(s3["n_random"]), int(s3["n_enrich"]), int(s3["n_random_fallback"]),
                           int(s3["n_enrich_fallback"]), int(s3.get("n_practice", 5)), int(s3["seed"]), ws, pad)
    pdir, adir = Path(s3.get("plan_dir", "data/step3/private")), Path(s3.get("annotation_dir", "annotation"))
    if (adir / "mentions.csv").exists() and step3._rows(adir / "mentions.csv"):
        old = pdir / "sample_meta.json"
        if old.exists():
            raise SystemExit("labels already exist; refusing to redraw the sample")
    meta = step3.write_plan(plan, pdir, adir, {"inputs": inputs})
    rules = HERE / "docs" / "ANNOTATION_RULES.md"
    if rules.exists():
        shutil.copy(rules, adir / "ANNOTATION_RULES.md")
    print(f"seed {meta['seed']}; sample_plan.csv sha256 {meta['sample_plan_sha256']}")
    print(f"{'recording':22s} {'full':>5s} {'tail_s':>6s} {'zone':>5s} {'R':>4s} {'R80':>4s} {'R∩zone':>6s} {'E':>4s} {'E40':>4s} {'prac':>4s}")
    for a in meta["allocation"]:
        print(f"{a['id']:22s} {a['N_full']:5d} {a['partial_tail_s']:6.1f} {a['zone_size']:5d} {a['R']:4d} "
              f"{a['R_fallback']:4d} {a['R_in_zone']:6d} {a['E']:4d} {a['E_fallback']:4d} {a['practice']:4d}")
    for n in meta["notes"]:
        print("NOTE:", n)
    t = {k: sum(1 for r in plan["rows"] if r["tier"] == k) for k in (0, 1, 2)}
    print(f"listening order: {t[0]} practice, then {t[1]} tier-1 clips (fallback set), then {t[2]} tier-2 clips")


def ffprobe_duration(p: Path) -> float:
    o = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       check=True, capture_output=True, text=True)
    return float(o.stdout.strip())


def cut_clip(src: Path, start: float, length: float, pre: float, window_s: float, dst: Path, quiet_gain=0.3):
    # padding is played quieter so the scored 30 s is audible as "the loud part"
    expr = f"volume=enable='lt(t\\,{pre:.3f})+gte(t\\,{pre + window_s:.3f})':volume={quiet_gain}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(src),
                    "-t", f"{length:.3f}", "-ac", "1", "-af", expr, "-c:a", "pcm_s16le", str(dst)], check=True)


def cmd_clips(cfg, s3, media_overrides, max_tier, force):
    pdir, adir = Path(s3.get("plan_dir", "data/step3/private")), Path(s3.get("annotation_dir", "annotation"))
    with open(pdir / "sample_plan.csv", newline="") as f:
        plan = list(csv.DictReader(f))
    meta = json.loads((pdir / "sample_meta.json").read_text())
    if step3.sha256(pdir / "sample_plan.csv") != meta["sample_plan_sha256"]:
        raise SystemExit("sample_plan.csv changed after it was drawn; refusing to cut clips")
    src = {b["id"]: Path(b.get("audio_path", "")) for b in cfg["broadcasts"]}
    src.update({k: Path(v) for k, v in media_overrides.items()})
    durs = {b["id"]: float(b["media_duration_s"]) for b in cfg["broadcasts"]}
    for bid, p in src.items():
        if not p.exists():
            raise SystemExit(f"{bid}: audio not found at {p} (set audio_path or pass --media {bid}=/path)")
        d = ffprobe_duration(p)
        if abs(d - durs[bid]) > 0.5:
            raise SystemExit(f"{bid}: file is {d:.2f} s but config says {durs[bid]:.2f} s — wrong file?")
    ws = float(meta["window_s"])
    hashes_p = pdir / "clip_audio_sha256.json"
    hashes = json.loads(hashes_p.read_text()) if hashes_p.exists() else {}
    made = 0
    for r in plan:
        if int(r["tier"]) > max_tier:
            continue
        if float(r["media_start"]) + ws > durs[r["broadcast"]] + 1e-6:
            raise SystemExit(f"{r['clip_id']}: window ends after the audio — plan does not match the file")
        dst = adir / "clips" / f"{r['clip_id']}.wav"
        if dst.exists() and not force:
            continue
        cut_clip(src[r["broadcast"]], float(r["clip_start"]), float(r["clip_len_s"]), float(r["pad_pre_s"]), ws, dst)
        got = ffprobe_duration(dst)
        if abs(got - float(r["clip_len_s"])) > 0.05:
            raise SystemExit(f"{r['clip_id']}: cut {got:.3f} s, expected {r['clip_len_s']} s")
        hashes[r["clip_id"]] = step3.sha256(dst)
        made += 1
    hashes_p.write_text(json.dumps(hashes, indent=1, sort_keys=True))
    print(f"cut {made} clip(s) into {adir / 'clips'}; {len(hashes)} clip hashes recorded. "
          "Keep this folder on your Mac only.")


def _dirs(s3):
    return (Path(s3.get("plan_dir", "data/step3/private")), Path(s3.get("annotation_dir", "annotation")),
            Path(s3.get("local_dir", "data/step3/local")))


def _plan_rows(pdir):
    with open(pdir / "sample_plan.csv", newline="") as f:
        return list(csv.DictReader(f))


def cmd_blind(s3):
    pdir, adir, _ = _dirs(s3)
    meta = json.loads((pdir / "sample_meta.json").read_text())
    rows = _plan_rows(pdir)
    if step3.sha256(pdir / "sample_plan.csv") != meta["sample_plan_sha256"]:
        raise SystemExit("sample_plan.csv changed after it was drawn")
    seed = int(meta["seed"]) + 2
    audit = step3.draw_blind_audit(rows, int(s3.get("n_blind_audit", 20)), seed)
    practice = sorted(r["clip_id"] for r in rows if int(r["tier"]) == 0)
    bp = pdir / "blind_audit.csv"
    if bp.exists():
        old = [l.split(",")[0] for l in bp.read_text().splitlines()[1:]]
        if old != audit:
            raise SystemExit("blind_audit.csv exists with a different draw; refusing to change it")
    with open(bp, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["clip_id", "broadcast"])
        bc = {r["clip_id"]: r["broadcast"] for r in rows}
        for c in audit:
            w.writerow([c, bc[c]])
    (pdir / "blind_meta.json").write_text(json.dumps(
        {"seed": seed, "n_audit": len(audit), "blind_audit_sha256": step3.sha256(bp),
         "from": "tier-1 R, allocated by tier-1 R counts"}, indent=2))
    step3.apply_blind_first(adir, rows, set(audit) | set(practice), float(meta["window_s"]))
    alloc = {}
    for r in rows:
        if r["clip_id"] in audit:
            alloc[r["broadcast"]] = alloc.get(r["broadcast"], 0) + 1
    print(f"blind-first: {len(practice)} practice + {len(audit)} audit clips (seed {seed}; "
          f"blind_audit.csv sha256 {step3.sha256(bp)[:12]}…). Sheets upgraded, labels kept.")
    return alloc


def cmd_gazetteer(s3, counties, places, gnis):
    dst = Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))
    if dst.exists():
        raise SystemExit(f"{dst} exists (frozen). Delete it only if it was never used for drafts.")
    info = assist.build_gazetteer(Path(counties), Path(places), Path(gnis) if gnis else None, dst)
    info["inputs"] = {str(p): step3.sha256(p) for p in (counties, places, gnis) if p}
    info["gazetteer_sha256"] = step3.sha256(dst)
    dst.with_name("gazetteer_meta.json").write_text(json.dumps(info, indent=2))
    print(f"gazetteer: {info['rows']} names {info['by_source_kind']}; sha256 {info['gazetteer_sha256'][:12]}…")


_PK = {}


def parakeet_transcribe(model_id: str, wav: Path) -> list[dict]:
    if model_id not in _PK:
        from parakeet_mlx import from_pretrained
        _PK[model_id] = from_pretrained(model_id)
    return assist.parakeet_words(_PK[model_id].transcribe(str(wav)))


def _version(pkg):
    try:
        from importlib.metadata import version
        return version(pkg)
    except Exception:
        return None


def _cached_parakeet(ldir, cid, wav, model, transcribe):
    """Cached words are reused only for the same audio bytes, model id and package version."""
    meta = {"wav_sha256": step3.sha256(wav), "model": model, "package": _version("parakeet-mlx")}
    cache = ldir / "parakeet" / f"{cid}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists():
        c = json.loads(cache.read_text())
        if isinstance(c, dict) and c.get("meta") == meta:
            return c["words"], meta
    words = transcribe(model, wav)
    cache.write_text(json.dumps({"meta": meta, "words": words}))
    return words, meta


def build_draft_rows(cid, blind, pk, yt, gidx, lo, hi):
    """Draft rows for one clip: blind rows (if any), Parakeet and YouTube candidates merged per occurrence."""
    blind_c = [{"text": m["heard_as"] or "(inaudible)", "start": float(m["onset_s"]), "type": m["type"],
                "in_gazetteer": True, "confidence": m.get("confidence", ""),
                "boundary_cut": m.get("boundary_cut", ""), "speaker": m.get("speaker", ""),
                "alternatives_human": m.get("alternatives", "")} for m in blind]
    cands = assist.merge_candidates({"blind": blind_c,
                                     "parakeet": assist.find_candidates(pk or [], gidx),
                                     "youtube": assist.find_candidates(yt or [], gidx)})
    out = []
    for c in cands:
        if not (lo - 0.3 <= c["start"] < hi) and "blind" not in c["sources"]:
            continue
        notes = [x for x in ("" if c["in_gazetteer"] else "not in gazetteer",
                             "caption time approximate" if c["approx_time"] else "",
                             f"different name near same time: {c['conflicts']}" if c["conflicts"] else "") if x]
        alts = "; ".join(x for x in (c["keep"].get("alternatives_human", ""), c["alternatives"]) if x)
        on = math.floor(max(lo, c["start"]) * 100) / 100     # 2 decimals, rounded DOWN: never pushed past the edge
        out.append({"clip_id": cid, "onset_s": f"{on:.2f}", "heard_as": c["text"],
                    "suggested": json.dumps([c["text"], f"{on:.2f}", c["type"]]),
                    "type": c["type"], "alternatives": alts, "source": c["sources"],
                    "confidence": c["keep"].get("confidence", ""),
                    "boundary_cut": c["keep"].get("boundary_cut", ""),
                    "speaker": c["keep"].get("speaker", ""), "notes": "; ".join(notes)})
    return out


def cmd_redraft_practice(cfg, s3):
    """Rebuild the UNREVIEWED drafts of released practice clips (tier 0) with every configured source, e.g. after
    captions were connected. Blind records and the release log are not touched; old and new drafts are logged."""
    pdir, adir, ldir = _dirs(s3)
    plan = {r["clip_id"]: r for r in _plan_rows(pdir)}
    idx = {r["clip_id"]: r for r in step3._rows(adir / "clips_index.csv")}
    wins = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
    ments = step3._rows(adir / "mentions.csv")
    rel = step3._release_events(ldir / "release_log.jsonl")
    caps = {b["id"]: Path(b["captions_json3"]) for b in cfg["broadcasts"] if b.get("captions_json3")}
    gp = Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))
    gidx = assist.load_index(gp) if gp.exists() else {}
    targets = [c for c in rel if int(plan[c]["tier"]) == 0]
    for cid in targets:
        rows = [m for m in ments if m["clip_id"] == cid]
        if any(m.get("status") for m in rows) or wins[cid].get("assisted_done") == "Y":
            raise SystemExit(f"{cid}: already (partly) reviewed — practice drafts can only be rebuilt before review")
        cap = caps.get(plan[cid]["broadcast"])
        if not (cap and cap.exists()):
            raise SystemExit(f"{cid}: captions not configured — run tools/merge_captions.py first")
    log = ldir / "redraft_log.jsonl"
    total = 0
    for cid in targets:
        r = plan[cid]
        old = [m for m in ments if m["clip_id"] == cid]
        blind = step3._rows(ldir / "blind_records" / f"{cid}.csv") if idx[cid]["blind_first"] == "Y" else []
        cache = ldir / "parakeet" / f"{cid}.json"
        pk = json.loads(cache.read_text())["words"] if cache.exists() else []
        start = float(r["clip_start"])
        yt = assist.json3_words(caps[r["broadcast"]], start, start + float(r["clip_len_s"]))
        lo, hi = float(idx[cid]["scored_from_s"]), float(idx[cid]["scored_to_s"])
        new = build_draft_rows(cid, blind, pk, yt, gidx, lo, hi)
        (adir / "readalong" / f"{cid}.txt").write_text(assist.readalong(cid, pk, yt, lo, hi), encoding="utf-8")
        ments = [m for m in ments if m["clip_id"] != cid] + new
        with open(log, "a") as f:
            f.write(json.dumps({"clip_id": cid, "utc": __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc).isoformat(), "reason": "captions connected after release",
                "old_rows": old, "new_rows": len(new),
                "captions_sha256": step3.sha256(caps[r["broadcast"]])}) + "\n")
        total += len(new)
        print(f"{cid}: {len(old)} old draft rows -> {len(new)} new (sources: "
              f"{sorted({m['source'] for m in new})})")
    step3._rewrite(adir / "mentions.csv", step3.MENTION_FIELDS, ments)
    print(f"rebuilt {len(targets)} practice clip(s), {total} draft rows; old drafts kept in {log}")


def cmd_assist(cfg, s3, max_tier, use_parakeet=True, transcribe=parakeet_transcribe, only=None, quiet=False):
    pdir, adir, ldir = _dirs(s3)
    rows = sorted(_plan_rows(pdir), key=lambda r: int(r["order"]))
    idx = {r["clip_id"]: r for r in step3._rows(adir / "clips_index.csv")}
    if "blind_first" not in next(iter(idx.values()), {}):
        raise SystemExit("run `run_step3.py blind` first")
    wins = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
    nb = step3.backfill_suggested(adir)
    if nb:
        print(f"recorded the original suggestion for {nb} existing unreviewed draft row(s)")
    ments = step3._rows(adir / "mentions.csv")
    gp = Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))
    gidx = assist.load_index(gp) if gp.exists() else {}
    if not gidx:
        print("WARNING: no gazetteer yet; drafts will only catch '<word> County/Parish' patterns", file=sys.stderr)
    caps = {b["id"]: Path(b["captions_json3"]) for b in cfg["broadcasts"] if b.get("captions_json3")}
    for b in cfg["broadcasts"]:
        if b["id"] not in caps or not caps[b["id"]].exists():
            print(f"WARNING: {b['id']}: YouTube captions not configured or file missing "
                  f"({caps.get(b['id'])}); drafts would come from Parakeet only", file=sys.stderr)
            if not (only or quiet):
                raise SystemExit("fix captions_json3 in config.yaml before releasing clips (see config.example.yaml)")
    model = s3.get("parakeet_model", "mlx-community/parakeet-tdt-0.6b-v2")
    log = ldir / "release_log.jsonl"
    released = set(step3._release_events(log))
    (ldir / "parakeet").mkdir(parents=True, exist_ok=True)
    (adir / "readalong").mkdir(parents=True, exist_ok=True)
    new_rows, n_rel, withheld, offsets = [], 0, 0, []
    for r in rows:
        cid = r["clip_id"]
        if cid in released or (only is not None and cid not in only) or (only is None and int(r["tier"]) > max_tier):
            continue
        blind_first = idx[cid]["blind_first"] == "Y"
        if blind_first and wins.get(cid, {}).get("done") != "Y":
            withheld += 1
            continue
        cap = caps.get(r["broadcast"])
        if int(r["tier"]) > 0 and not (cap and cap.exists()):
            # scored clips are never released without both candidate sources (checked before anything is written)
            raise SystemExit(f"{cid}: YouTube captions not configured or missing for its recording — fix "
                             f"captions_json3 in config.yaml; nothing was released")
        wav = adir / "clips" / f"{cid}.wav"
        if not wav.exists():
            raise SystemExit(f"{wav} missing — run `clips` first")
        blind = [m for m in ments if m["clip_id"] == cid and step3.is_blind_row(m)] if blind_first else []
        if blind_first:
            # immutable copy of the blind pass, written BEFORE anything machine-made is created or shown
            rec = ldir / "blind_records" / f"{cid}.csv"
            rec.parent.mkdir(parents=True, exist_ok=True)
            if rec.exists():
                raise SystemExit(f"{rec} already exists but the clip is not in the release log; stop and tell Claude")
            step3._rewrite(rec, step3.MENTION_FIELDS, blind)
            (ldir / "blind_records" / f"{cid}.window.json").write_text(json.dumps(wins[cid]))
            rec.chmod(0o444)
            (ldir / "blind_records" / f"{cid}.window.json").chmod(0o444)
        pk, pk_meta = (None, None)
        if use_parakeet:
            pk, pk_meta = _cached_parakeet(ldir, cid, wav, model, transcribe)
        start = float(r["clip_start"])
        yt = None
        if r["broadcast"] in caps and caps[r["broadcast"]].exists():
            yt = assist.json3_words(caps[r["broadcast"]], start, start + float(r["clip_len_s"]))
        lo, hi = float(idx[cid]["scored_from_s"]), float(idx[cid]["scored_to_s"])
        (adir / "readalong" / f"{cid}.txt").write_text(assist.readalong(cid, pk, yt or [], lo, hi), encoding="utf-8")
        drafts = build_draft_rows(cid, blind, pk, yt, gidx, lo, hi)
        new_rows += drafts
        n_c = len(drafts)
        if blind_first:  # the blind rows now live only in the read-only record; drafts carry them as source 'blind'
            ments = [m for m in ments if not (m["clip_id"] == cid and step3.is_blind_row(m))]
        off = assist.estimate_offset(pk or [], yt or []) if (pk and yt) else {"n": 0, "median_s": None, "measurable": False}
        offsets.append(off)
        ev = {"clip_id": cid, "released_utc": __import__("datetime").datetime.now(
                  __import__("datetime").timezone.utc).isoformat(),
              "blind_first": idx[cid]["blind_first"], "blind_rows": len(blind),
              "blind_rows_sha256": step3.blind_rows_digest(blind),
              "parakeet": pk_meta,
              "captions": {"file": str(caps.get(r["broadcast"])), "sha256": step3.sha256(caps[r["broadcast"]])}
              if yt is not None else None,
              "gazetteer_sha256": step3.sha256(gp) if gp.exists() else None, "draft_rows": n_c,
              "caption_offset_vs_m4a": off}
        with open(log, "a") as f:
            f.write(json.dumps(ev) + "\n")
        n_rel += 1
    step3._rewrite(adir / "mentions.csv", step3.MENTION_FIELDS, ments + new_rows)
    if quiet:
        return {"released": n_rel, "draft_rows": len(new_rows), "withheld": withheld, "offsets": offsets}
    print(f"released {n_rel} clip(s): read-alongs in {adir / 'readalong'}, {len(new_rows)} draft row(s) "
          f"in mentions.csv; {withheld} blind-first clip(s) withheld until their blind pass is done.")
    meas = [o for o in offsets if o["measurable"]]
    if offsets:
        print(f"timestamp check (YouTube word-timed captions vs Parakeet on the .m4a clip): "
              f"{len(meas)}/{len(offsets)} clips measurable"
              + (f"; offsets {', '.join(str(o['median_s']) for o in meas)} s" if meas else ""))
        if meas and max(abs(o["median_s"]) for o in meas) > 1.0:
            print("  WARNING: an offset is over 1 s — tell Claude before labelling")


PROBE_TEXT = ("Severe storms are moving toward Hattiesburg and Lamar County, then on to Purvis, "
              "Columbia and Tangipahoa Parish by seven fifteen.")


def cmd_probe(s3, wav=None):
    """Real Parakeet inference on NON-broadcast audio (macOS `say`), dumping raw tokens so the
    word parser can be checked against the model's actual output format."""
    _, _, ldir = _dirs(s3)
    ldir.mkdir(parents=True, exist_ok=True)
    if wav is None:
        if not shutil.which("say"):
            raise SystemExit("no `say` command; pass --wav with any short non-broadcast speech file")
        aiff, wav = ldir / "probe.aiff", ldir / "probe.wav"
        subprocess.run(["say", "-o", str(aiff), PROBE_TEXT], check=True)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(aiff), "-ac", "1", "-ar", "16000", str(wav)],
                       check=True)
    wav = Path(wav)
    from parakeet_mlx import from_pretrained
    model_id = s3.get("parakeet_model", "mlx-community/parakeet-tdt-0.6b-v2")
    res = from_pretrained(model_id).transcribe(str(wav))
    raw = [{"text": x.text, "start": float(x.start), "end": float(x.end),
            "tokens": [[t.text, round(float(t.start), 3), round(float(t.end), 3)] for t in (x.tokens or [])]}
           for x in res.sentences]
    words = assist.parakeet_words(res)
    dur = ffprobe_duration(wav)
    starts = [w["start"] for w in words]
    checks = {
        "char_alignment_ok": all(w["t_res"] == "token" for w in words),
        "times_nondecreasing": starts == sorted(starts),
        "times_inside_audio": all(0 <= t <= dur for t in starts),
        "words_equal_sentence_text": [w["text"] for w in words] == [t for x in raw for t in x["text"].split()],
    }
    out = {"model": model_id, "package": _version("parakeet-mlx"), "audio_s": round(dur, 2),
           "reference_text": PROBE_TEXT if wav.name == "probe.wav" else None, "checks": checks,
           "words": words, "raw_sentences": raw}
    (ldir / "parakeet_probe.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("model", "package", "audio_s", "checks")}, indent=1))
    print("first tokens (raw):", [t[0] for x in raw for t in x["tokens"]][:25])
    print("words:", " ".join(f"{w['text']}@{w['start']}" for w in words))
    print("PROBE OK" if all(checks.values()) else "PROBE FAILED — send this output to Claude")
    return 0 if all(checks.values()) else 1


def cmd_export(s3, max_tier):
    """Write the v1 reference (answer key) for tiers 1..max_tier. Refuses if anything is unfinished or invalid,
    and never overwrites an existing export."""
    pdir, adir, ldir = _dirs(s3)
    dst = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    if dst.exists():
        raise SystemExit(f"{dst} exists — v1 is frozen; it is never overwritten")
    res = step3.check_labels(adir, ldir / "release_log.jsonl")
    if res["problems"]:
        raise SystemExit(f"checker reports {len(res['problems'])} problem(s); fix them first")
    plan = {r["clip_id"]: r for r in _plan_rows(pdir)}
    idx = {r["clip_id"]: r for r in step3._rows(adir / "clips_index.csv")}
    wins = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
    rel = step3._release_events(ldir / "release_log.jsonl")
    scope = [c for c, r in plan.items() if 1 <= int(r["tier"]) <= max_tier]

    def finished(c):
        w = wins.get(c, {})
        return (w.get("assisted_done") == "Y" and c in rel) if idx[c]["blind_first"] == "Y" else w.get("done") == "Y"
    todo = [c for c in scope if not finished(c)]
    if todo:
        raise SystemExit(f"{len(todo)} clip(s) in tiers 1-{max_tier} not finished (e.g. {todo[:3]})")
    gp = Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))
    if not gp.exists():
        raise SystemExit("no frozen gazetteer — build it before exporting v1")
    with open(gp, newline="", encoding="utf-8") as f:
        gaz_ids = {r["id"] for r in csv.DictReader(f)}
    unresolved = []
    for n, m in enumerate(step3._rows(adir / "mentions.csv"), 2):
        if m["clip_id"] in scope and m.get("status") in step3.KEEP_STATUS and m.get("type") in step3.PRIMARY_TYPES:
            cid_ = (m.get("canonical_id") or "").strip()
            if not cid_ or (cid_.lower() != "none" and cid_ not in gaz_ids):
                unresolved.append(f"line {n} ({m['clip_id']}, {m['heard_as']!r}: canonical_id={cid_!r})")
    if unresolved:
        raise SystemExit(f"{len(unresolved)} primary mention(s) need a gazetteer id or an explicit 'none' "
                         f"(pass 2), e.g. {unresolved[:3]}")
    dst.mkdir(parents=True)
    M = ["clip_id", "broadcast", "window_index", "stratum", "tier", "in_zone", "onset_clip_s", "onset_media_s",
         "heard_as", "type", "primary", "confidence", "dont_care", "boundary_cut", "canonical_id", "canonical_name", "entity_key",
         "status", "source"]
    out = []
    for m in step3._rows(adir / "mentions.csv"):
        c = m["clip_id"]
        if c not in scope or m.get("status") not in step3.KEEP_STATUS:
            continue
        p = plan[c]
        conf = m.get("confidence") or "clear"
        out.append({"clip_id": c, "broadcast": p["broadcast"], "window_index": p["window_index"],
                    "stratum": p["stratum"], "tier": p["tier"], "in_zone": p["in_zone"],
                    "onset_clip_s": m["onset_s"],
                    "onset_media_s": round(float(p["clip_start"]) + float(m["onset_s"]), 2),
                    "heard_as": m["heard_as"], "type": m["type"], "primary": m["type"] in step3.PRIMARY_TYPES,
                    "confidence": conf, "dont_care": conf != "clear" or m["status"] == "uncertain",
                    "boundary_cut": m.get("boundary_cut", ""), "canonical_id": m.get("canonical_id", ""),
                    "canonical_name": m.get("canonical_name", ""),
                    "entity_key": assist.entity_key(m.get("canonical_id", ""), m["heard_as"],
                                                    m.get("canonical_name", "")),
                    "status": m["status"], "source": m.get("source", "") or "human"})
    step3._rewrite(dst / "mentions.csv", M, out)
    W = ["clip_id", "broadcast", "window_index", "media_start", "media_end", "stratum", "tier", "in_zone",
         "pi_R_full", "pi_R_fallback", "N_full", "zone_size", "blind_first", "content", "audio_quality",
         "any_place_names", "recorded_playback"]
    cov = {c: _coverage(idx[c], wins[c]) for c in scope}
    step3._rewrite(dst / "windows.csv", W, [{**plan[c], "blind_first": idx[c]["blind_first"],
                                              "recorded_playback": f"{cov[c]:.3f}",
                                              **{k: wins[c].get(k, "") for k in ("content", "audio_quality",
                                                                                 "any_place_names")}}
                                             for c in sorted(scope, key=lambda c: (plan[c]["broadcast"],
                                                                                   int(plan[c]["window_index"])))])
    audit = [l.split(",")[0] for l in (pdir / "blind_audit.csv").read_text().splitlines()[1:]]
    B = []
    for c in audit:
        if c in scope:
            for m in step3._rows(ldir / "blind_records" / f"{c}.csv"):
                B.append({**m, "broadcast": plan[c]["broadcast"], "window_index": plan[c]["window_index"]})
    step3._rewrite(dst / "blind_audit_mentions.csv", step3.MENTION_FIELDS + ["broadcast", "window_index"], B)
    no_canon = sum(1 for r in out if not r["canonical_id"])
    gmeta = gp.with_name("gazetteer_meta.json")
    meta = {"max_tier": max_tier, "clips": len(scope), "mentions": len(out),
            "mentions_without_canonical_id": no_canon,
            "primary_unresolved_none": sum(1 for r in out if r["primary"] and r["canonical_id"].lower() == "none"),
            "recorded_playback": {"threshold": step3.BATCH_MIN_PLAYED,
                                  "clips_at_or_above": sum(1 for v in cov.values() if v >= step3.BATCH_MIN_PLAYED),
                                  "clips_below": sum(1 for v in cov.values() if v < step3.BATCH_MIN_PLAYED),
                                  "mean": round(sum(cov.values()) / len(cov), 4) if cov else None},
            "automated_changes": {f: step3.sha256(ldir / f) for f in
                                  ("qa_clean_log.jsonl", "canonicalize_log.jsonl", "recovery_log.jsonl")
                                  if (ldir / f).exists()},
            "annotation_originals": json.loads((ldir / "annotation_originals" / "originals.json").read_text())
            if (ldir / "annotation_originals" / "originals.json").exists() else None,
            "gazetteer": {"file": str(gp), "sha256": step3.sha256(gp),
                          "meta": json.loads(gmeta.read_text()) if gmeta.exists() else None},
            "files": {f.name: step3.sha256(f) for f in sorted(dst.glob("*.csv"))},
            "inputs": {"sample_plan": step3.sha256(pdir / "sample_plan.csv"),
                       "blind_audit": step3.sha256(pdir / "blind_audit.csv"),
                       "annotation_mentions": step3.sha256(adir / "mentions.csv"),
                       "annotation_windows": step3.sha256(adir / "windows.csv"),
                       "release_log": step3.sha256(ldir / "release_log.jsonl")}}
    (dst / "reference_meta.json").write_text(json.dumps(meta, indent=2))
    for f in dst.iterdir():
        f.chmod(0o444)
    print(f"reference v1: {len(scope)} clips, {len(out)} mentions ({no_canon} without canonical_id); "
          f"mentions.csv sha256 {meta['files']['mentions.csv'][:12]}…  Record this in EXPERIMENT_LOG.")


def cmd_diag_offsets(cfg, s3):
    """Numbers only: per released clip, how YouTube caption words line up with Parakeet words (+-30 s search)."""
    pdir, adir, ldir = _dirs(s3)
    plan = {r["clip_id"]: r for r in _plan_rows(pdir)}
    caps = {b["id"]: Path(b["captions_json3"]) for b in cfg["broadcasts"] if b.get("captions_json3")}
    rel = step3._release_events(ldir / "release_log.jsonl")
    print("clip      pk_words  yt_words  yt_word_timed  best_shift_s  votes  2nd_best(votes)")
    for cid in sorted(rel, key=lambda c: int(plan[c]["order"])):
        r = plan[cid]
        cache = ldir / "parakeet" / f"{cid}.json"
        pk = json.loads(cache.read_text())["words"] if cache.exists() else []
        cp = caps.get(r["broadcast"])
        start = float(r["clip_start"])
        # widen the caption window by 30 s each side so a shifted caption track is still found
        yt = [dict(w, start=w["start"] - 30.0, start_hi=w["start_hi"] - 30.0)
              for w in assist.json3_words(cp, start - 30.0, start + float(r["clip_len_s"]) + 30.0)] \
            if cp and cp.exists() else []
        sc = assist.offset_scan(pk, yt)
        inclip = [w for w in yt if 0 <= w["start"] < float(r["clip_len_s"])]
        print(f"{cid:8s} {len(pk):9d} {len(inclip):9d} {sum(w['t_res'] == 'word' for w in inclip):14d} "
              f"{str(sc['best_shift_s']):>13s} {sc['votes']:6d}  {sc['second_shift_s']}({sc['second_votes']})"
              + ("" if cp and cp.exists() else "   <- caption file not found: " + str(cp)))


def cmd_studio(cfg, s3, port=8765, open_browser=True, max_tier=0):
    from gate1 import studio
    def release(cid):
        try:
            return cmd_assist(cfg, s3, 2, True, only={cid}, quiet=True)
        except SystemExit as e:
            raise studio.StudioError(str(e), 409)
    studio.serve(studio.Studio(cfg, s3, release, max_tier), port, open_browser)


def cmd_pilot_summary(s3, max_tier=0):
    """Read-only, counts only (no names): how the assisted review went, per clip and in total."""
    import collections
    pdir, adir, ldir = _dirs(s3)
    plan = {r["clip_id"]: r for r in _plan_rows(pdir)}
    idx = {r["clip_id"]: r for r in step3._rows(adir / "clips_index.csv")}
    wins = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
    ments = step3._rows(adir / "mentions.csv")
    rel = step3._release_events(ldir / "release_log.jsonl")
    clips = sorted((c for c in rel if int(plan[c]["tier"]) <= max_tier), key=lambda c: int(plan[c]["order"]))
    tot = collections.Counter()
    print("clip    drafts both_models one_model blind_only flagged | accept correct reject dup uncertain added "
          "| batch item | blind_n final_n blind_missing_in_final final_not_in_blind | min_blind min_assist played")
    for cid in clips:
        rows = [m for m in ments if m["clip_id"] == cid]
        drafts = [m for m in rows if m.get("source")]
        srcs = [set(m["source"].split("+")) for m in drafts]
        both = sum({"parakeet", "youtube"} <= x for x in srcs)
        one = sum(bool(x & {"parakeet", "youtube"}) and not {"parakeet", "youtube"} <= x for x in srcs)
        bonly = sum(x == {"blind"} for x in srcs)
        lo, hi = float(idx[cid]["scored_from_s"]), float(idx[cid]["scored_to_s"])
        flagged = sum(not step3.batch_eligible(m, lo, hi) for m in drafts)
        st = collections.Counter(m.get("status", "") for m in rows)
        ra = collections.Counter(m.get("review_action", "") for m in rows)
        final = [m for m in rows if m.get("status") in step3.KEEP_STATUS]
        blind = step3._rows(ldir / "blind_records" / f"{cid}.csv") if idx[cid]["blind_first"] == "Y" else []
        def match(a, bs):
            for b in bs:
                if assist.compatible(a["heard_as"], b["heard_as"]) and abs(float(a["onset_s"]) - float(b["onset_s"])) <= 2.0:
                    return b
        left, miss = list(final), 0
        for b in blind:
            m = match(b, left)
            if m:
                left.remove(m)
            else:
                miss += 1
        w = wins.get(cid, {})
        row = dict(drafts=len(drafts), both=both, one=one, bonly=bonly, flagged=flagged,
                   accept=st["accept"], correct=st["correct"], reject=st["reject"], dup=st["duplicate"],
                   unc=st["uncertain"], added=st["added"], batch=ra["confirm_all"], item=ra["item"],
                   blind_n=len(blind), final_n=len(final), bmiss=miss, fextra=len(left) if blind else 0)
        tot.update(row)
        print(f"{cid} {row['drafts']:6d} {both:11d} {one:9d} {bonly:10d} {flagged:7d} | {row['accept']:6d} "
              f"{row['correct']:7d} {row['reject']:6d} {row['dup']:3d} {row['unc']:9d} {row['added']:5d} | "
              f"{row['batch']:5d} {row['item']:4d} | {row['blind_n']:7d} {row['final_n']:7d} {miss:22d} "
              f"{row['fextra']:18d} | {w.get('minutes_spent', ''):>9s} {w.get('assisted_minutes', ''):>10s} "
              f"{w.get('played_fraction', ''):>6s}")
    if clips:
        d = max(tot["drafts"], 1)
        print(f"TOTAL   drafts {tot['drafts']}: both models agree {tot['both']} ({tot['both'] / d:.0%}), one model "
              f"{tot['one']} ({tot['one'] / d:.0%}), blind-only {tot['bonly']}; flagged for individual review "
              f"{tot['flagged']} ({tot['flagged'] / d:.0%})")
        print(f"        decisions: accept {tot['accept']}, correct {tot['correct']}, reject {tot['reject']}, duplicate "
              f"{tot['dup']}, uncertain {tot['unc']}, added {tot['added']}; batch-confirmed {tot['batch']}, "
              f"individual {tot['item']}")
        if tot["blind_n"]:
            print(f"        blind vs final (blind-first clips): blind {tot['blind_n']}, final {tot['final_n']}, blind "
                  f"names not in final {tot['bmiss']}, final names not heard blind {tot['fextra']}")
        print(f"        third-model rule: rows where the two models do NOT both have the name = "
              f"{tot['one'] + tot['bonly']} / {tot['drafts']} ({(tot['one'] + tot['bonly']) / d:.0%}); threshold 25%")


def cmd_recover_blind(s3, apply=False, ask=input):
    """Repair blind passes that were saved but not finished because the studio left confidence empty
    (bug in studio versions before 2026-11-30 22:30). Changes ONLY: empty confidence -> 'clear' on blind rows
    (rows marked uncertain/inaudible are untouched), then done=Y for clips that pass every check.
    Dry run by default; --apply asks for an explicit YES, backs up, and logs every change."""
    pdir, adir, ldir = _dirs(s3)
    idx = {r["clip_id"]: r for r in step3._rows(adir / "clips_index.csv")}
    wins = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
    ments = step3._rows(adir / "mentions.csv")
    rel = step3._release_events(ldir / "release_log.jsonl")
    targets = []
    for cid, r in idx.items():
        if r["blind_first"] != "Y" or cid in rel or wins.get(cid, {}).get("done") == "Y":
            continue
        rows = [m for m in ments if m["clip_id"] == cid and step3.is_blind_row(m)]
        w = wins.get(cid, {})
        if not rows and not w.get("minutes_spent"):
            continue  # never worked on
        targets.append((cid, rows, w))
    print("clip     order  rows  empty_conf  unsure  minutes  content  quality")
    for cid, rows, w in sorted(targets, key=lambda x: int(idx[x[0]]["order"])):
        print(f"{cid}  {idx[cid]['order']:>5s} {len(rows):5d} {sum(not m.get('confidence') for m in rows):11d} "
              f"{sum(m.get('confidence') in ('uncertain', 'inaudible') for m in rows):7d} "
              f"{w.get('minutes_spent', ''):>8s}  {w.get('content', ''):7s}  {w.get('audio_quality', '')}")
    if not targets:
        print("nothing to recover")
        return 0
    if not apply:
        print(f"dry run: {len(targets)} clip(s) would be repaired and marked finished if they then pass the checks. "
              f"Re-run with --apply to do it.")
        return 0
    if ask(f"Mark these {len(targets)} blind passes as finished? Only empty confidence -> 'clear' changes. "
           f"Type YES: ").strip() != "YES":
        print("not applied")
        return 1
    bdir = adir / ".backups"
    bdir.mkdir(exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    for name in ("windows.csv", "mentions.csv"):
        shutil.copy(adir / name, bdir / f"{ts}_before-recover_{name}")
    tset = {t[0] for t in targets}
    changed = 0
    for m in ments:
        if m["clip_id"] in tset and step3.is_blind_row(m) and not m.get("confidence"):
            m["confidence"] = "clear"
            changed += 1
    for cid, rows, w in targets:
        kept = [m for m in ments if m["clip_id"] == cid and step3.is_blind_row(m)]
        w["any_place_names"] = "Y" if kept else "N"
        w["done"] = "Y"   # content/audio_quality are never filled in here: a clip missing them stays open
    order = [r["clip_id"] for r in step3._rows(adir / "windows.csv")]
    step3._rewrite(adir / "mentions.csv", step3.MENTION_FIELDS, ments)
    step3._rewrite(adir / "windows.csv", step3.WINDOW_FIELDS, [wins[c] for c in order])
    res = step3.check_labels(adir, ldir / "release_log.jsonl")
    bad = sorted({c for c in tset for p in res["problems"] if c in p})
    if bad:   # roll those back to not-finished; their rows keep the confidence fix
        wins2 = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
        for c in bad:
            wins2[c]["done"] = ""
        step3._rewrite(adir / "windows.csv", step3.WINDOW_FIELDS, [wins2[c] for c in order])
    ldir.mkdir(parents=True, exist_ok=True)
    with open(ldir / "recovery_log.jsonl", "a") as f:
        f.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reason":
                            "studio left confidence empty on blind rows; finish was refused",
                            "clips": sorted(tset), "confidence_set_clear": changed,
                            "finished": sorted(tset - set(bad)), "still_open": bad}) + "\n")
    print(f"set confidence=clear on {changed} row(s); finished {len(tset) - len(bad)}/{len(tset)} clip(s). "
          f"Backup: {bdir}/{ts}_before-recover_*")
    if bad:
        print(f"still open (fix these in the studio): {bad}")
    for p in res["problems"]:
        if any(c in p for c in bad):
            print("  PROBLEM:", p)
    return 0


def _finished_flag(idx, cid):
    return "assisted_done" if idx[cid]["blind_first"] == "Y" else "done"


def _snapshot_originals(adir, ldir):
    """Before the first post-review change: a read-only copy of the three sheets and their SHA-256, written once."""
    dst = ldir / "annotation_originals"
    if (dst / "originals.json").exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    info = {"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": {}}
    for f in ("windows.csv", "mentions.csv", "clips_index.csv"):
        shutil.copy(adir / f, dst / f)
        (dst / f).chmod(0o444)
        info["files"][f] = step3.sha256(adir / f)
    (dst / "originals.json").write_text(json.dumps(info, indent=2))
    (dst / "originals.json").chmod(0o444)
    print(f"saved the original sheets (read-only) and their hashes in {dst}")


def _backup(adir, tag, files=("windows.csv", "mentions.csv")):
    bdir = adir / ".backups"
    bdir.mkdir(exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    for f in files:
        shutil.copy(adir / f, bdir / f"{ts}_before-{tag}_{f}")
    return f"{bdir}/{ts}_before-{tag}_*"


def _coverage(r, w):
    n = math.ceil(float(r["clip_len_s"]) / step3.BIN_S) + 1
    bins = w.get("played_bins", "")
    return step3.played_fraction_from_bins(bins, float(r["scored_from_s"]), float(r["scored_to_s"])) \
        if len(bins) == n else 0.0


def cmd_finish_ready(s3, max_tier=1, apply=False, ask=input, below_threshold=False):
    """Set the finish flag for clips whose review is complete but was only saved. Default: every suggestion decided,
    >= 95% of the scored part heard (server-recorded) and no checker problem. --below-threshold also finishes decided
    clips with less recorded playback; their recorded coverage is kept unchanged and logged (it is reported with the
    reference). Dry run by default; --apply asks YES, saves the originals, backs up and logs."""
    pdir, adir, ldir = _dirs(s3)
    idx = {r["clip_id"]: r for r in step3._rows(adir / "clips_index.csv")}
    wins = {r["clip_id"]: r for r in step3._rows(adir / "windows.csv")}
    ments = step3._rows(adir / "mentions.csv")
    rel = step3._release_events(ldir / "release_log.jsonl")
    ready, gaps, undecided = [], [], []
    for cid, r in sorted(idx.items(), key=lambda x: int(x[1]["order"])):
        if int(r["tier"]) > max_tier or cid not in rel or wins[cid].get(_finished_flag(idx, cid)) == "Y":
            continue
        heard = _coverage(r, wins[cid])
        todo = [m for m in ments if m["clip_id"] == cid and m.get("source") and not m.get("status")]
        if todo:
            undecided.append((cid, len(todo)))
        elif heard < step3.BATCH_MIN_PLAYED:
            gaps.append((cid, heard))
        else:
            ready.append((cid, heard))
    print(f"ready to finish (all decided, >= 95% heard): {len(ready)}")
    print(f"all decided, < 95% recorded playback: {len(gaps)}"
          + (": " + ", ".join(f"{c} {h:.0%}" for c, h in gaps) if gaps else ""))
    print(f"suggestions still undecided: {len(undecided)}"
          + (": " + ", ".join(f"{c} ({k} rows)" for c, k in undecided) if undecided else ""))
    todo = ready + (gaps if below_threshold else [])
    if not apply or not todo:
        return 0
    what = f"{len(ready)} fully heard" + (f" + {len(gaps)} below 95% recorded playback" if below_threshold else "")
    if ask(f"Mark these clips as finished ({what})? Nothing else changes. Type YES: ").strip() != "YES":
        print("not applied")
        return 1
    _snapshot_originals(adir, ldir)
    _backup(adir, "finish-ready", ("windows.csv",))
    order = [r["clip_id"] for r in step3._rows(adir / "windows.csv")]
    for cid, _ in todo:
        wins[cid][_finished_flag(idx, cid)] = "Y"
    step3._rewrite(adir / "windows.csv", step3.WINDOW_FIELDS, [wins[c] for c in order])
    res = step3.check_labels(adir, ldir / "release_log.jsonl")
    bad = sorted({c for c, _ in todo for p in res["problems"] if c in p})
    for c in bad:
        wins[c][_finished_flag(idx, c)] = ""
    if bad:
        step3._rewrite(adir / "windows.csv", step3.WINDOW_FIELDS, [wins[c] for c in order])
    ldir.mkdir(parents=True, exist_ok=True)
    with open(ldir / "recovery_log.jsonl", "a") as f:
        f.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "action": "finish-ready",
                            "reason": "reviewed clips saved but not finished (UI)",
                            "finished": {c: {"recorded_playback": round(h, 3),
                                             "basis": "full" if h >= step3.BATCH_MIN_PLAYED else "below_threshold"}
                                         for c, h in todo if c not in bad},
                            "still_open": bad}) + "\n")
    print(f"finished {len(todo) - len(bad)}/{len(todo)}" + (f"; still open: {bad}" if bad else ""))
    return 0


def _clip_words(cfg, ldir, plan_row):
    """Step 3 machine transcripts of one clip (Parakeet cache + YouTube captions), clip-relative times."""
    out = []
    pc = ldir / "parakeet" / f"{plan_row['clip_id']}.json"
    if pc.exists():
        out.append(json.loads(pc.read_text()).get("words") or [])
    caps = {b["id"]: Path(b["captions_json3"]) for b in (cfg or {}).get("broadcasts", []) if b.get("captions_json3")}
    cap = caps.get(plan_row["broadcast"])
    if cap and cap.exists():
        st = float(plan_row["clip_start"])
        out.append(assist.json3_words(cap, st, st + float(plan_row["clip_len_s"])))
    return out


def qa_proposals(ments, tiers=None, words=None, gidx=None):
    """Deterministic clean-up of reviewed rows (applied only after the user confirms). Returns
    [(row index, rule, change, detail)]:
    R1  a kept suggestion (accept/correct/uncertain) whose annotator note says it is not a place/name
        -> reject (the annotator's own written judgement; person names are not reinstated)
    R2a a row the annotator added whose text is a note ('not a specific place mentioned') -> removed (archived)
    R2b a suggestion whose text is a placeholder ('no name') -> reject
    R3  a kept primary-type row made only of generic words ('South', 'county line', 'western counties') -> type
        other, unless the transcripts show it directly followed by a gazetteer name or state (then listed, unchanged)
    """
    out = []
    for i, m in enumerate(ments):
        st = m.get("status", "")
        if tiers is not None and int(tiers.get(m["clip_id"], 1)) == 0:
            continue
        if m.get("source") and PLACEHOLDER_RE.match(m.get("heard_as", "")):
            if st != "reject":
                out.append((i, "R2b", "status -> reject", "placeholder, not a mention"))
        elif st == "added" and not m.get("source") and (canon.NOT_PLACE.search(m.get("heard_as", ""))
                                                        or PLACEHOLDER_RE.match(m.get("heard_as", ""))):
            out.append((i, "R2a", "remove row", "a note, not a mention"))
        elif st in ("accept", "correct", "uncertain") and m.get("source") and canon.says_not_a_place(m):
            out.append((i, "R1", "status -> reject", canon.user_text(m).strip(" ;")[:60]))
        elif st in step3.KEEP_STATUS and m.get("type") in step3.PRIMARY_TYPES and canon.is_generic(m.get("heard_as", "")):
            cont = None
            for ws in (words or {}).get(m["clip_id"], []):
                cont = cont or canon.phrase_followed_by_name(ws, m["heard_as"], float(m["onset_s"]), gidx or {})
            if cont:
                out.append((i, "R3?", "unchanged", f"followed by '{cont}' in a transcript: check in pass 2"))
            else:
                out.append((i, "R3", f"type {m['type']} -> other", "generic words only"))
    return out


PLACEHOLDER_RE = canon.PLACEHOLDER


def _apply_change(m, rule, detail):
    """Apply one automated change; the decision keeps a visible provenance (review_action = auto)."""
    if rule in ("R1", "R2b"):
        m["status"] = "reject"
    elif rule == "R3":
        m["type"] = "other"
        if m.get("status") == "accept" and m.get("source"):
            m["status"] = "correct"        # 'accept' means 'unchanged suggestion'; the type now differs
    m["review_action"] = "auto"
    m["notes"] = "; ".join(x for x in (m.get("notes", ""), f"qa-clean {rule}: {detail}") if x)


def cmd_qa_clean(s3, apply=False, ask=input, cfg=None):
    pdir, adir, ldir = _dirs(s3)
    ments = step3._rows(adir / "mentions.csv")
    tiers = {r["clip_id"]: r["tier"] for r in step3._rows(adir / "clips_index.csv")}
    plan = {r["clip_id"]: r for r in _plan_rows(pdir)} if (pdir / "sample_plan.csv").exists() else {}
    gp = Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))
    gidx = assist.load_index(gp) if gp.exists() else {}
    words = {c: _clip_words(cfg, ldir, plan[c]) for c in {m["clip_id"] for m in ments if m["clip_id"] in plan}}
    if not any(any(ws) for ws in words.values()):
        print("NOTE: no transcripts found — R3 cannot check what follows a generic word (run this on the Mac)")
    props = qa_proposals(ments, tiers, words, gidx)
    for rule in ("R1", "R2a", "R2b", "R3", "R3?"):
        items = [(i, ch, d) for i, r, ch, d in props if r == rule]
        print(f"{rule}: {len(items)} row(s)")
        for i, ch, d in items:
            m = ments[i]
            print(f"   {m['clip_id']} {m['onset_s']:>6s}  {m['heard_as'][:32]!r:36s} {m.get('status',''):9s} {ch:22s} [{d}]")
    act = [(i, r, ch, d) for i, r, ch, d in props if r != "R3?"]
    if not apply or not act:
        print("dry run — nothing changed" if not apply else "nothing to do")
        return 0
    if ask(f"Apply these {len(act)} clean-ups? Type YES: ").strip() != "YES":
        print("not applied")
        return 1
    _snapshot_originals(adir, ldir)
    where = _backup(adir, "qa-clean")
    log, drop = [], set()
    for i, rule, ch, d in act:
        m = ments[i]
        log.append({"rule": rule, "clip_id": m["clip_id"], "before": dict(m)})
        if rule == "R2a":
            drop.add(i)
        else:
            _apply_change(m, rule, d)
    ments = [m for i, m in enumerate(ments) if i not in drop]
    step3._rewrite(adir / "mentions.csv", step3.MENTION_FIELDS, ments)
    # a clip whose only kept rows were removed or rejected now has no place names
    wins = step3._rows(adir / "windows.csv")
    kept = {m["clip_id"] for m in ments if m.get("status") in step3.KEEP_STATUS}
    touched = {e["clip_id"] for e in log}
    for w in wins:
        if w["clip_id"] in touched and w.get("any_place_names") == "Y" and w["clip_id"] not in kept:
            w["any_place_names"] = "N"
            log.append({"rule": "any_place_names", "clip_id": w["clip_id"], "before": {"any_place_names": "Y"}})
    step3._rewrite(adir / "windows.csv", step3.WINDOW_FIELDS, wins)
    ldir.mkdir(parents=True, exist_ok=True)
    with open(ldir / "qa_clean_log.jsonl", "a") as f:
        f.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "changes": log}) + "\n")
    res = step3.check_labels(adir, ldir / "release_log.jsonl")
    print(f"applied {len(act)} clean-up(s); backups {where}; checker problems now: {len(res['problems'])}")
    for p in res["problems"][:10]:
        print("   ", p)
    return 0


def _bare(m):
    """A single bare name (no county/road word, no digits), e.g. 'Cheatham' or 'White Bluff'."""
    t = assist.norm_tokens(m.get("heard_as", ""))
    return bool(t) and not (set(t) & (assist.COUNTY_WORDS | assist.ROAD_SUFFIX | assist.ROAD_NUMBERED)) \
        and not canon.ROADISH.search(m.get("heard_as", "")) and not canon.is_generic(m.get("heard_as", ""))


def _title(name):
    return " ".join(w[:1].upper() + w[1:] for w in name.split())


def pass2_plan(ments, plan, look, homes=None):
    """Pass 2 (computational). Returns (baseline, proposals).
    baseline: row index -> field changes applied automatically: state names -> type state/region; every other kept
      county/place row gets lookup() (ID only for a home-state-only exact name; otherwise the gazetteer spelling as
      text); exact home-state names typed other/road get their primary type.
    proposals: numbered, applied only when accepted: spelling / sound-alike candidates; FRAGMENT ('South' + next name
      -> one mention 'South Hattiesburg'); MERGE ('Pine' + 'Burr' -> Pinebur); LIST ('Cheatham, Davidson, Sumner and
      Wilson counties' -> four counties); COUNTY ('Cheatham' alone, no home-state place of that name -> county)."""
    base, props = {}, []
    kept = {}
    for i, m in enumerate(ments):
        c = m["clip_id"]
        if c in plan and int(plan[c]["tier"]) >= 1 and m.get("status") in step3.KEEP_STATUS:
            kept.setdefault(c, []).append(i)

    def county_hit(name, home):
        h = canon.lookup(look, name + " County", "county", home)
        if h.get("candidate") or not h["name"]:      # a county list never pulls in a spelling guess
            h = {"id": "none", "name": _title(name) + " County", "state": "", "method": "no exact county name"}
        return h

    def home_county(name, home):
        return any(r["state"] == home for r in look.get(("county", canon._key(name + " County", "county")), []))

    def chg(i, **kw):
        return (i, kw)

    for c, idxs in kept.items():
        home = canon.home_state(plan[c]["broadcast"], homes)
        idxs = sorted(idxs, key=lambda i: float(ments[i]["onset_s"]))
        used = set()
        state_rows = set()
        for i in idxs:                                     # state names and '<generic> <state>'
            m = ments[i]
            toks = assist.norm_tokens(m.get("heard_as", ""))
            st = next((" ".join(toks[k:]) for k in range(len(toks)) if " ".join(toks[k:]) in canon.US_STATES), None)
            if st and all(t in canon.GENERIC for t in toks[:len(toks) - len(st.split())]) and m.get("type") != "state":
                ty = "state" if " ".join(toks) == st else "region"
                base[i] = {"type": ty, "canonical_id": "none", "canonical_name": _title(" ".join(toks)),
                           "_why": f"state name -> type {ty}"}
                used.add(i)
                state_rows.add(i)
        for a_, b_ in zip(idxs, idxs[1:]):                 # FRAGMENT and MERGE need two neighbouring rows
            ma, mb = ments[a_], ments[b_]
            gap = float(mb["onset_s"]) - float(ma["onset_s"])
            if a_ in used or gap > 0.8:
                continue
            if gap < 0.5 and assist.norm(ma["heard_as"]) == assist.norm(mb["heard_as"]) and b_ not in used \
                    and ma.get("source") and mb.get("source"):
                # keep the row with more sources (the better-supported one); the other is the duplicate
                na, nb = (len(x["source"].split("+")) for x in (ma, mb))
                dup, keep = (a_, b_) if na < nb else (b_, a_)
                props.append({"rule": "DUP", "clip": c, "key_name": mb["heard_as"],
                              "text": f"'{ma['heard_as']}' twice {gap:.2f} s apart ({ma['source']} / {mb['source']}) "
                              f"-> the {ments[dup]['source']} row at {ments[dup]['onset_s']} s is a duplicate",
                              "changes": [chg(dup, status="duplicate",
                                              _why=f"same name {gap:.2f} s from the {ments[keep]['source']} row")]})
                used |= {a_, b_}
                continue
            if ma.get("type") in step3.PRIMARY_TYPES and canon.is_generic(ma["heard_as"]):
                merged = _title(f"{ma['heard_as']} {ments[b_].get('heard_as', '')}")
                is_state = assist.norm(mb["heard_as"]) in canon.US_STATES
                props.append({"rule": "FRAGMENT", "clip": c, "text": f"'{ma['heard_as']}' + '{mb['heard_as']}' "
                              f"({gap:.1f} s apart) -> one mention '{merged}'" + (" (region)" if is_state else ""),
                              "changes": [chg(a_, status="reject", _why=f"fragment of '{merged}' (counted once)"),
                                          chg(b_, canonical_id="none", canonical_name=merged,
                                              **({"type": "region"} if is_state else {}), _why=f"'{merged}'")]})
                used |= {a_, b_}
            elif _bare(ma) and _bare(mb) and ma.get("type") == mb.get("type") == "place" and home:
                for joined in (f"{ma['heard_as']} {mb['heard_as']}", f"{ma['heard_as']}{mb['heard_as']}"):
                    h = canon.lookup(look, joined, "place", home)
                    if h["state"] == home and h["name"] and (h["method"] == "exact" or
                                                              h["method"].startswith("spelling candidate")):
                        props.append({"rule": "MERGE", "clip": c, "text": f"'{ma['heard_as']}' + '{mb['heard_as']}' "
                                      f"({gap:.1f} s apart) -> one mention {h['name']}, {home} ({h['method']})",
                                      "changes": [chg(a_, canonical_id=h["id"], canonical_name=h["name"],
                                                      _why=f"merged with next row -> {h['name']}"),
                                                  chg(b_, status="reject", _why=f"second half of '{h['name']}'")]})
                        used |= {a_, b_}
                        break
        for k, i in enumerate(idxs):                       # LIST: 'A, B and C counties'
            m = ments[i]
            toks = assist.norm_tokens(m.get("heard_as", ""))
            if i in used or len(toks) < 2 or toks[-1] not in ("counties", "parishes") or canon.is_generic(m["heard_as"]):
                continue
            chain, j = [i], k
            while j > 0 and idxs[j - 1] not in used and _bare(ments[idxs[j - 1]]) \
                    and float(ments[idxs[j]]["onset_s"]) - float(ments[idxs[j - 1]]["onset_s"]) <= 1.5:
                j -= 1
                chain.insert(0, idxs[j])
            ch, names = [], []
            for r in chain:
                nm = " ".join(w for w in ments[r]["heard_as"].split() if w.lower() not in ("counties", "parishes"))
                h = county_hit(nm, home)
                ch.append(chg(r, type="county", canonical_id=h["id"], canonical_name=h["name"],
                              _why=f"county list -> {h['name']} ({h['method']})"))
                names.append(f"{h['name']}" + ("" if h["id"] != "none" else f" [{h['method']}]"))
            props.append({"rule": "LIST", "clip": c, "text": " + ".join(repr(ments[r]["heard_as"]) for r in chain)
                          + " -> " + "; ".join(names), "changes": ch})
            used |= set(chain)
        for i in idxs:                                     # baseline lookup; COUNTY and spelling proposals
            if i in state_rows:
                continue
            in_prop = i in used                            # part of a FRAGMENT/MERGE/LIST proposal: baseline only
            m = ments[i]
            ty = m.get("type")
            new_ty = None
            if ty not in step3.PRIMARY_TYPES:
                new_ty = canon.type_from_gazetteer(look, m.get("heard_as", ""), home)
                if not new_ty:
                    continue
            h = canon.lookup(look, m.get("heard_as", ""), new_ty or ty, home)
            fields = {"canonical_id": h["id"], "canonical_name": h["name"], "_why": h["method"]}
            if new_ty:
                fields["type"] = new_ty
            if h.get("candidate"):
                base[i] = {**fields, "canonical_name": "", "_why": h["method"] + "; pending review"}
                if in_prop:
                    continue
                props.append({"rule": "SPELLING", "clip": c, "text": f"{m['heard_as']!r} -> {h['name']}, {home} "
                              f"({h['method']})", "changes": [chg(i, canonical_id="none", canonical_name=h["name"],
                                                                  _why=h["method"] + " (accepted)")]})
                continue
            base[i] = fields
            home_place = any(r["state"] == home for r in look.get(("place", canon._key(m["heard_as"], "place")), []))
            if not in_prop and (new_ty or ty) == "place" and _bare(m) and home and not home_place \
                    and home_county(m["heard_as"], home):
                ch = county_hit(m["heard_as"], home)
                if True:
                    props.append({"rule": "COUNTY", "clip": c, "text": f"{m['heard_as']!r}: no {home} place of this "
                                  f"name, but {ch['name']} is a {home} county -> county", "changes":
                                  [chg(i, type="county", canonical_id=ch["id"], canonical_name=ch["name"],
                                       _why=f"county by name -> {ch['name']}")]})
    for n, p in enumerate(props, 1):
        p["num"] = n
        first = ments[p["changes"][0][0]]
        p["key"] = (p["rule"], p["clip"], p.pop("key_name", None) or first["heard_as"])
    return base, props


def load_decisions(path):
    """CSV rule,clip_id,heard_as,decision,reason: one reviewed decision per proposal key (rule, clip, heard_as of
    the proposal's first row). A key covers every proposal with that key (e.g. three 'Dixon' rows in one clip)."""
    out = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            d = r["decision"].strip().lower()
            if d not in ("accept", "reject"):
                raise SystemExit(f"{path}: decision must be accept or reject, got {r['decision']!r}")
            out[(r["rule"].strip(), r["clip_id"].strip(), r["heard_as"].strip())] = (d, r.get("reason", "").strip())
    return out


def _apply_fields(m, f, tag):
    f = dict(f)
    why = f.pop("_why", "")
    if "type" in f and f["type"] != m.get("type") and m.get("status") == "accept" and m.get("source"):
        m["status"] = "correct"          # 'accept' means 'unchanged suggestion'
    m.update(f)
    m["review_action"] = "auto" if ("type" in f or "status" in f) else m.get("review_action", "")
    m["notes"] = "; ".join(x for x in (m.get("notes", ""), f"canon {tag}: {why}") if x)


def cmd_canonicalize(s3, apply=False, ask=input, decisions=None):
    """Pass 2. Dry run prints the automatic changes (summary) and every numbered proposal; --apply writes the
    automatic changes plus the proposals ACCEPTED in a reviewed decisions file (--decisions docs/pass2_decisions.csv). Status and confidence
    are changed only by an accepted FRAGMENT/MERGE (the absorbed row becomes 'reject'); heard_as is never changed."""
    pdir, adir, ldir = _dirs(s3)
    gp = Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))
    if not gp.exists():
        raise SystemExit("no gazetteer — build it first")
    look = canon.build_lookup(canon.load_gazetteer(gp))
    plan = {r["clip_id"]: r for r in _plan_rows(pdir)}
    ments = step3._rows(adir / "mentions.csv")
    base, props = pass2_plan(ments, plan, look, s3.get("home_states"))
    from collections import Counter
    cnt = Counter(f["_why"].split(" (")[0].split(":")[0] for f in base.values())
    print(f"automatic: {len(base)} row(s): " + ", ".join(f"{k} {v}" for k, v in cnt.most_common()))
    for i, f in base.items():
        if f["_why"].startswith("state name") or "type" in f:
            m = ments[i]
            print(f"   {m['clip_id']} {m['onset_s']:>6s} {m['heard_as'][:28]!r:32s} type {m.get('type')}->"
                  f"{f.get('type', m.get('type'))}  {f.get('canonical_name') or ''} ({f['_why']})")
    dec = load_decisions(decisions) if decisions else {}
    print(f"proposals (applied only if accepted): {len(props)}")
    for p in props:
        print(f"   [{p['num']}] {p['rule']:8s} {p['clip']}  {p['text']}"
              + (f"   => {dec[p['key']][0].upper()}" if p["key"] in dec else ""))
    acc = {p["num"] for p in props if dec.get(p["key"], ("",))[0] == "accept"}
    undecided = [p for p in props if p["key"] not in dec]
    if decisions:
        print(f"decisions file: {len(acc)} proposal(s) accepted, "
              f"{sum(1 for p in props if dec.get(p['key'], ('',))[0] == 'reject')} rejected, {len(undecided)} undecided "
              f"(undecided = not applied)" + ("".join(f"\n   undecided [{p['num']}] {p['key']}" for p in undecided)))
        unused = set(dec) - {p["key"] for p in props}
        if unused:
            print("decisions that match no proposal (ignored): " + "; ".join(map(str, sorted(unused))))
    prim = [i for i, f in base.items() if f.get("type", ments[i].get("type")) in step3.PRIMARY_TYPES]
    print(f"primary rows after the automatic step: {len(prim)}; with a gazetteer ID: "
          f"{sum(1 for i in prim if base[i]['canonical_id'] not in ('', 'none'))}; all are scored by the text of "
          f"canonical_name (or heard_as)")
    if not apply:
        print("dry run — nothing changed")
        return 0
    if not decisions:
        raise SystemExit("--apply needs the reviewed decisions file: --decisions docs/pass2_decisions.csv")
    if ask(f"Write {len(base)} automatic entries and {len(acc)} accepted proposal(s)? Type YES: ").strip() != "YES":
        print("not applied")
        return 1
    _snapshot_originals(adir, ldir)
    where = _backup(adir, "canonicalize", ("mentions.csv",))
    log = []
    for i, f in base.items():
        log.append({"row": "auto", "clip_id": ments[i]["clip_id"], "before": dict(ments[i]), "change": f})
        _apply_fields(ments[i], f, "auto")
    for p in props:
        if p["num"] in acc:
            for i, f in p["changes"]:
                log.append({"row": f"P{p['num']} {p['rule']}", "clip_id": ments[i]["clip_id"],
                            "before": dict(ments[i]), "change": f})
                _apply_fields(ments[i], f, f"P{p['num']} {p['rule']}")
    step3._rewrite(adir / "mentions.csv", step3.MENTION_FIELDS, ments)
    with open(ldir / "canonicalize_log.jsonl", "a") as fh:
        fh.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                             "gazetteer_sha256": step3.sha256(gp), "accepted": sorted(acc),
                             "decisions_file": str(decisions), "decisions_sha256": step3.sha256(Path(decisions)),
                             "proposals": [{k: v for k, v in p.items() if k != "changes"} for p in props],
                             "changes": log}) + "\n")
    res = step3.check_labels(adir, ldir / "release_log.jsonl")
    print(f"wrote {len(base)} automatic entries + {len(acc)} proposal(s); backup {where}; "
          f"checker problems now: {len(res['problems'])}")
    for q in res["problems"][:10]:
        print("   ", q)
    return 0


def cmd_verify(s3):
    """Sample plan, blind-audit list and every clip file are unchanged since they were made."""
    pdir, adir, _ = _dirs(s3)
    meta = json.loads((pdir / "sample_meta.json").read_text())
    ok = step3.sha256(pdir / "sample_plan.csv") == meta["sample_plan_sha256"]
    print(f"sample_plan.csv {'unchanged' if ok else 'CHANGED'} ({meta['sample_plan_sha256'][:12]}…)")
    bm = pdir / "blind_meta.json"
    if bm.exists():
        b = json.loads(bm.read_text())
        okb = step3.sha256(pdir / "blind_audit.csv") == b["blind_audit_sha256"]
        ok &= okb
        print(f"blind_audit.csv {'unchanged' if okb else 'CHANGED'} ({b['blind_audit_sha256'][:12]}…)")
    hp = pdir / "clip_audio_sha256.json"
    expected = {r["clip_id"] for r in _plan_rows(pdir)}
    if not hp.exists():
        ok = False
        print("clips: clip_audio_sha256.json MISSING — run `clips` first (nothing was verified)")
    else:
        h = json.loads(hp.read_text())
        missing_ids, extra_ids = sorted(expected - set(h)), sorted(set(h) - expected)
        if missing_ids or extra_ids:
            ok = False
            print(f"clips: manifest does not match the sample — {len(missing_ids)} sampled clip(s) without a hash"
                  + (f" (e.g. {missing_ids[:3]})" if missing_ids else "")
                  + f", {len(extra_ids)} unknown id(s)" + (f" (e.g. {extra_ids[:3]})" if extra_ids else ""))
        bad = [c for c in sorted(expected & set(h)) if not (adir / "clips" / f"{c}.wav").exists()
               or step3.sha256(adir / "clips" / f"{c}.wav") != h[c]]
        ok &= not bad
        print(f"clips: {len(expected & set(h)) - len(bad)}/{len(expected)} sampled clips present with matching hashes"
              + (f"; missing or changed: {bad[:5]}" if bad else ""))
    print("VERIFY OK" if ok else "VERIFY FAILED")
    return 0 if ok else 1


def cmd_check(s3):
    pdir, adir, ldir = _dirs(s3)
    res = step3.check_labels(adir, ldir / "release_log.jsonl")
    print(f"clips done {res['clips_done']}/{res['clips_total']} (practice {res['practice_done']}); "
          f"mentions {res['mentions']}; minutes logged {res['minutes_logged']}"
          + (f"; mean {res['mean_minutes_per_clip']} min/clip" if res["mean_minutes_per_clip"] else "")
          + (f"; assisted pass mean {res['mean_assisted_minutes']} min/clip" if res["mean_assisted_minutes"] else ""))
    for p in res["problems"]:
        print("  PROBLEM:", p)
    print("OK" if not res["problems"] else f"{len(res['problems'])} problem(s) to fix")
    return 1 if res["problems"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sample")
    c = sub.add_parser("clips")
    c.add_argument("--media", action="append", default=[], help="BROADCAST_ID=/path/to/audio (overrides audio_path)")
    c.add_argument("--max-tier", type=int, default=2, help="0 = practice only, 1 = +fallback set, 2 = all")
    c.add_argument("--force", action="store_true")
    sub.add_parser("check")
    sub.add_parser("blind")
    sub.add_parser("verify")
    sub.add_parser("diag-offsets")
    sub.add_parser("redraft-practice")
    fr = sub.add_parser("finish-ready")
    fr.add_argument("--apply", action="store_true")
    fr.add_argument("--max-tier", type=int, default=1)
    fr.add_argument("--below-threshold", action="store_true")
    cz = sub.add_parser("canonicalize")
    cz.add_argument("--apply", action="store_true")
    cz.add_argument("--decisions", default=None)
    qc = sub.add_parser("qa-clean")
    qc.add_argument("--apply", action="store_true")
    rb = sub.add_parser("recover-blind")
    rb.add_argument("--apply", action="store_true")
    ps_ = sub.add_parser("pilot-summary")
    ps_.add_argument("--max-tier", type=int, default=0)
    st_ = sub.add_parser("studio")
    st_.add_argument("--port", type=int, default=8765)
    st_.add_argument("--no-browser", action="store_true")
    st_.add_argument("--max-tier", type=int, default=0, help="0 = practice only (default); 1/2 once approved")
    pr = sub.add_parser("probe")
    pr.add_argument("--wav")
    ex = sub.add_parser("export")
    ex.add_argument("--max-tier", type=int, required=True)
    g = sub.add_parser("gazetteer")
    g.add_argument("--counties", required=True)
    g.add_argument("--places", required=True)
    g.add_argument("--gnis")
    s_ = sub.add_parser("assist")
    s_.add_argument("--max-tier", type=int, default=0, help="0 = practice only (default), 1, 2")
    s_.add_argument("--no-parakeet", action="store_true", help="YouTube captions only")
    a = ap.parse_args(argv)
    cfg, s3 = load(a.config)
    if a.cmd == "sample":
        cmd_sample(cfg, s3)
    elif a.cmd == "clips":
        cmd_clips(cfg, s3, dict(m.split("=", 1) for m in a.media), a.max_tier, a.force)
    elif a.cmd == "probe":
        sys.exit(cmd_probe(s3, a.wav))
    elif a.cmd == "export":
        cmd_export(s3, a.max_tier)
    elif a.cmd == "studio":
        cmd_studio(cfg, s3, a.port, not a.no_browser, a.max_tier)
    elif a.cmd == "pilot-summary":
        cmd_pilot_summary(s3, a.max_tier)
    elif a.cmd == "recover-blind":
        sys.exit(cmd_recover_blind(s3, a.apply))
    elif a.cmd == "finish-ready":
        sys.exit(cmd_finish_ready(s3, a.max_tier, a.apply, below_threshold=a.below_threshold))
    elif a.cmd == "qa-clean":
        sys.exit(cmd_qa_clean(s3, a.apply, cfg=cfg))
    elif a.cmd == "canonicalize":
        sys.exit(cmd_canonicalize(s3, a.apply, decisions=a.decisions))
    elif a.cmd == "redraft-practice":
        cmd_redraft_practice(cfg, s3)
    elif a.cmd == "diag-offsets":
        cmd_diag_offsets(cfg, s3)
    elif a.cmd == "verify":
        sys.exit(cmd_verify(s3))
    elif a.cmd == "blind":
        print(cmd_blind(s3))
    elif a.cmd == "gazetteer":
        cmd_gazetteer(s3, a.counties, a.places, a.gnis)
    elif a.cmd == "assist":
        cmd_assist(cfg, s3, a.max_tier, not a.no_parakeet)
    else:
        sys.exit(cmd_check(s3))


if __name__ == "__main__":
    main()
