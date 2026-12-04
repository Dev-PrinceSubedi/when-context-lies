"""Gate 1 feasibility pipeline. Run the stages in this order:

  python run_gate1.py fetch        --config config.yaml   # download raw NWS products (needs network)
  python run_gate1.py replay       --config config.yaml   # causal replay, windows, episodes, diagnostics
  python run_gate1.py sample       --config config.yaml   # feed-selected random clips + blank annotation sheet
  (label outputs/annotations.csv BY EAR, before looking at any ASR output)
  python run_gate1.py preregister  --config config.yaml   # freeze thresholds before counting
  python run_gate1.py asr          --config config.yaml   # Whisper under each policy (GPU recommended)
  python run_gate1.py score        --config config.yaml
  python run_gate1.py report       --config config.yaml   # writes outputs/gate1_report.md
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from gate1 import align, asr, crosscheck, iem, nwsparse, replay, report, scope, score


def load_cfg(path):
    cfg = yaml.safe_load(Path(path).read_text())
    cfg["_out"] = Path(cfg.get("out_dir", "outputs"))
    cfg["_out"].mkdir(parents=True, exist_ok=True)
    return cfg


def parse_utc(s) -> datetime:
    if isinstance(s, datetime):
        return s if s.tzinfo else s.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(timezone.utc)


def replay_cfg(cfg) -> replay.ReplayConfig:
    r = cfg.get("replay", {})
    return replay.ReplayConfig(
        delivery_delay_min=r.get("delivery_delay_min", 1.0),
        accumulate_window_min=r.get("accumulate_window_min", 60.0),
        recency_decay_min=r.get("recency_decay_min", 15.0),
        delayed_feeds_min=tuple(r.get("delayed_feeds_min", [5, 15, 30])),
        history_lookback_min=r.get("history_lookback_min", 60.0),
        include_counties=r.get("include_counties", True),
        step_seconds=r.get("step_seconds", 60),
    )


def load_events(cfg, ob) -> tuple[dict, list]:
    ref = parse_utc(ob["ref_utc"])
    segs = []
    for pil in iem.pils_for(ob["wfos"], ob.get("product_types", ["TOR", "SVR", "SVS"])):
        p = iem.cache_path(Path(cfg.get("cache_dir", "data/raw_products")), pil, ob["fetch_sdate"], ob["fetch_edate"])
        if not p.exists():
            print(f"  missing cached products {p.name}; run `fetch` first", file=sys.stderr)
            continue
        segs += nwsparse.parse_dump(p.read_text(encoding="utf-8", errors="replace"), ref,
                                    tuple(ob.get("phenomena", ["TO", "SV"])))
    ups = replay.segments_to_updates(segs)
    events = replay.group_by_event(ups)
    events = replay.with_storm_positions(events, cfg.get("replay", {}).get("include_storm_positions", True))
    return events, segs


def cmd_fetch(cfg):
    cache = Path(cfg.get("cache_dir", "data/raw_products"))
    for ob in cfg["outbreaks"]:
        print(f"fetching {ob['id']} ...")
        iem.fetch_outbreak(ob["wfos"], ob["fetch_sdate"], ob["fetch_edate"], cache,
                           tuple(ob.get("product_types", ["TOR", "SVR", "SVS"])))
        # independent cross-check source (IEM VTEC database); a failure here never stops the replay
        for wfo in ob["wfos"]:
            try:
                iem.fetch_sbw(wfo, f"{ob['fetch_sdate']}T00:00Z", f"{ob['fetch_edate']}T00:00Z", cache,
                              tuple(ob.get("phenomena", ["TO", "SV"])))
                print(f"  SBW cross-check record for {wfo}: ok")
            except Exception as e:  # noqa: BLE001
                print(f"  WARNING: SBW cross-check record for {wfo} not downloaded ({e}); "
                      "replay still runs, but check 1 stays PROVISIONAL", file=sys.stderr)


def sbw_paths(cfg, ob) -> list[Path]:
    cache = Path(cfg.get("cache_dir", "data/raw_products"))
    ps = [iem.sbw_cache_path(cache, w, f"{ob['fetch_sdate']}T00:00Z", f"{ob['fetch_edate']}T00:00Z")
          for w in ob["wfos"]]
    return ps if ps and all(p.exists() for p in ps) else []


def scope_events(ob, events):
    """Apply the agreed station-scope rule (main radius). Returns (events, scope_info)."""
    sc = ob.get("scope")
    if not sc:
        return events, None
    kept, nopoly = scope.filter_events(events, tuple(sc["center"]), float(sc["radius_km"]))
    return kept, {"radius_km": sc["radius_km"], "kept": len(kept), "of": len(events), "no_polygon": nopoly}


def validated_anchors(b) -> list[dict]:
    """Refuse placeholder or unsourced anchors: broadcast time must come from a human-checked source."""
    anchors = b.get("anchors") or []
    bad = [a for a in anchors if not str(a.get("source", "")).strip()
           or str(a.get("source", "")).strip().upper().startswith("REPLACE")]
    if bad:
        raise SystemExit(f"{b['id']}: {len(bad)} time anchor(s) are placeholders or have no 'source'. "
                         "Read real on-screen clock times and say where each came from.")
    return anchors


def alignment_for(cfg, b):
    if b.get("anchors"):
        anchors = validated_anchors(b)
        if all("resolution_s" in a for a in anchors):
            return align.fit_alignment(anchors, cfg.get("alignment_operational_uncertainty_s", 30))
        return align.fit_alignment(anchors, cfg.get("default_alignment_uncertainty_s", 60))
    return None


def broadcast_span(cfg, b) -> tuple[datetime, datetime] | None:
    if "utc_start" in b and "utc_end" in b:
        return parse_utc(b["utc_start"]), parse_utc(b["utc_end"])
    ap = Path(b.get("audio_path", ""))
    al = alignment_for(cfg, b)
    if al is not None and b.get("media_duration_s"):
        # decoded media length (ffmpeg on PS's files); keeps the replay inside the real audio
        return al.media_to_utc(0.0), al.media_to_utc(float(b["media_duration_s"]))
    if al is not None and ap.exists():
        return al.media_to_utc(0.0), al.media_to_utc(align.media_duration(ap))
    return None


def cmd_replay(cfg):
    out, rc = cfg["_out"], replay_cfg(cfg)
    obs = {ob["id"]: ob for ob in cfg["outbreaks"]}
    for ob_id, ob in obs.items():
        events, segs = load_events(cfg, ob)
        d = out / "outbreaks" / ob_id
        d.mkdir(parents=True, exist_ok=True)
        replay.dump_json(replay.diagnostics(events, segs), d / "diagnostics.json")
        replay.dump_json({k: [u.__dict__ for u in v] for k, v in events.items()}, d / "updates.json")
        msg = f"{ob_id}: {len(events)} events, {len(segs)} segments"
        if ob.get("vtec_index_csv"):
            idx = crosscheck.load_vtec_index(ob["vtec_index_csv"], tuple(ob.get("phenomena", ["TO", "SV"])))
            cc = crosscheck.compare(events, idx)
            if ob.get("product_inventory_csv"):
                cc["inventory"] = crosscheck.compare_inventory(
                    events, crosscheck.load_inventory(ob["product_inventory_csv"]))
            replay.dump_json(cc, d / "crosscheck.json")
            msg += f"; final-state index: {'clean' if cc['clean'] else 'PROBLEMS, see crosscheck.json'}"
            if "inventory" in cc:
                msg += f"; product inventory: {'clean' if cc['inventory']['inventory_clean'] else 'MISSING UPDATES'}"
            else:
                msg += "; no product_inventory_csv, so check 1 stays PROVISIONAL"
        else:
            msg += "; no vtec_index_csv"
        sp = sbw_paths(cfg, ob)
        if sp:
            cc_sbw = crosscheck.compare_sbw(events, crosscheck.load_sbw(sp, tuple(ob.get("phenomena", ["TO", "SV"]))))
            replay.dump_json(cc_sbw, d / "crosscheck_sbw.json")
            msg += (f"; SBW cross-check: {'CLEAN' if cc_sbw['clean'] else 'PROBLEMS, see crosscheck_sbw.json'}"
                    f" ({cc_sbw['sbw_events']} events / {cc_sbw['sbw_polygons']} polygons in IEM record)")
        else:
            msg += "; no SBW record yet, so check 1 stays PROVISIONAL"
        sc = ob.get("scope")
        if sc:
            radii = [float(sc["radius_km"])] + [float(r) for r in sc.get("sensitivity_km", [])]
            tab = scope.scope_table(events, tuple(sc["center"]), radii)
            replay.dump_json({"center": sc["center"], "radii_km": radii, "events": tab}, d / "scope.json")
            msg += "; in scope: " + ", ".join(f"{int(r)} km={sum(r_[f'in_{int(r)}km'] for r_ in tab)}" for r in radii)
            nop = [r_["event_key"] for r_ in tab if not r_["has_polygon"]]
            if nop:
                msg += f"; {len(nop)} events without polygon (excluded)"
        print(msg)
    for b in cfg["broadcasts"]:
        span = broadcast_span(cfg, b)
        if span is None:
            print(f"  {b['id']}: no audio/anchors or utc_start/utc_end yet; skipping", file=sys.stderr)
            continue
        events, _ = load_events(cfg, obs[b["outbreak"]])
        events, scope_info = scope_events(obs[b["outbreak"]], events)
        al = alignment_for(cfg, b)
        rows = replay.timeline(events, span[0], span[1], rc)
        trans = scope.transition_times(events, rc.delivery_delay_min * 60)
        bw = float(cfg.get("boundary_flag_s", 60))
        unc = timedelta(seconds=al.uncertainty_s if al else 60)
        dly = timedelta(minutes=rc.delivery_delay_min)
        for r in rows:
            r["media_s"] = round(al.utc_to_media(r["utc"]), 1) if al else None
            r["near_transition"] = any(abs((r["utc"] - t).total_seconds()) <= bw for t in trans)
            # would the active-warning list be different if the clock alignment were off by its uncertainty?
            base = set(replay._active(events, r["utc"], dly, rc.include_counties)[0])
            r["timing_ambiguous"] = any(set(replay._active(events, r["utc"] + o, dly, rc.include_counties)[0]) != base
                                        for o in (-unc, unc))
            # would it differ under another assumed product-delivery delay (0, 1, 2 min by default)?
            r["delay_sensitive"] = any(
                set(replay._active(events, r["utc"], timedelta(minutes=dm), rc.include_counties)[0]) != base
                for dm in cfg.get("delivery_delay_sensitivity_min", [0, 1, 2]))
        wins = replay.windows_from_timeline(rows, rc.step_seconds)
        eps = replay.episodes(events, span[0], span[1], rc)
        d = out / "broadcasts" / b["id"]
        d.mkdir(parents=True, exist_ok=True)
        replay.dump_json(wins, d / "windows.json")
        replay.dump_json(eps, d / "episodes.json")
        replay.dump_json({"scope": scope_info, "boundary_flag_s": bw,
                          "alignment": {"utc_at_media0": al.media_to_utc(0).isoformat() if al else None,
                                        "feasible_start_utc": [datetime.fromtimestamp(x, tz=timezone.utc).isoformat()
                                                               for x in (al.start_lo, al.start_hi)] if al and al.start_lo else None,
                                        "uncertainty_s": al.uncertainty_s if al else None,
                                        "n_anchors": al.n_anchors if al else 0, "note": al.note if al else None},
                          "transitions_utc": [t.isoformat() for t in trans]}, d / "broadcast_meta.json")
        with open(d / "timeline.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, default=str) + "\n")
        flagged = sum(1 for r in rows if r["near_transition"])
        amb = sum(1 for r in rows if r["timing_ambiguous"])
        dsens = sum(1 for r in rows if r["delay_sensitive"])
        print(f"  {b['id']}: {len(events)} in-scope events, {len(wins)} disagreement windows, "
              f"{sum(w['minutes'] for w in wins):.0f} min, {len(eps)} episodes, "
              f"{flagged}/{len(rows)} minutes within ±{bw:.0f} s of a warning change, "
              f"{amb}/{len(rows)} minutes whose active list depends on the ±{unc.total_seconds():.0f} s clock uncertainty, "
              f"{dsens}/{len(rows)} on the assumed delivery delay (0-2 min)")


def _windows(cfg, bid):
    p = cfg["_out"] / "broadcasts" / bid / "windows.json"
    if not p.exists():
        return None
    ws = json.loads(p.read_text())
    for w in ws:
        w["start"], w["end"] = parse_utc(w["start"]), parse_utc(w["end"])
    return ws


def archive_outputs(out: Path) -> Path:
    arch = out / "archive" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    arch.mkdir(parents=True, exist_ok=True)
    for name in ("clips.jsonl", "annotations.csv", "asr.jsonl", "asr_manifest.jsonl", "score.json",
                 "sampling.json", "gate1_report.md"):
        if (out / name).exists():
            (out / name).rename(arch / name)
    return arch


def cmd_sample(cfg, force_resample=False):
    out, rc, sc = cfg["_out"], replay_cfg(cfg), cfg.get("sampling", {})
    labelled = (out / "annotations.csv").exists() and any(
        a["complete"] for a in score.load_annotations(out / "annotations.csv").values())
    if (out / "clips.jsonl").exists() and (labelled or (out / "asr.jsonl").exists()):
        if not force_resample:
            raise SystemExit("Clips already exist with labels or ASR. Re-sampling would reuse clip ids for new "
                             "audio. Use --force-resample to archive the old outputs first.")
        print(f"  archived previous outputs to {archive_outputs(out)}")
    obs = {ob["id"]: ob for ob in cfg["outbreaks"]}
    clip_s, hist_s = sc.get("clip_seconds", 30), sc.get("history_seconds", 300)
    clips, ids = [], []
    for bi, b in enumerate(cfg["broadcasts"]):
        ws, ap = _windows(cfg, b["id"]), Path(b.get("audio_path", ""))
        if ws is None or not ap.exists() or not b.get("anchors"):
            print(f"  {b['id']}: needs replay output, audio and anchors; skipping", file=sys.stderr)
            continue
        al = align.fit_alignment(validated_anchors(b), cfg.get("default_alignment_uncertainty_s", 60))
        dur = align.media_duration(ap)
        ivs = align.windows_to_media(ws, al, dur)
        picks = align.sample_clips(ivs, sc.get("clips_per_broadcast", 20), clip_s, sc.get("seed", 20261123) + bi)
        events, _ = load_events(cfg, obs[b["outbreak"]])
        for k, (s, e) in enumerate(picks):
            cid = f"{b['id']}_{k:03d}"
            t0 = al.media_to_utc(s)
            pl = replay.policy_lists(events, t0, rc)
            wav = out / "clips" / b["id"] / f"{cid}.wav"
            align.extract_wav(ap, s, clip_s, wav)
            hs = max(0.0, s - hist_s)
            hwav = out / "clips" / b["id"] / f"{cid}_history.wav"
            if s - hs > 1.0:
                align.extract_wav(ap, hs, s - hs, hwav)
            clips.append({
                "clip_id": cid, "broadcast": b["id"], "outbreak": b["outbreak"],
                "media_start": s, "media_end": e, "utc_start": align.to_iso(t0),
                "alignment_uncertainty_s": al.uncertainty_s, "alignment_note": al.note,
                "wav": str(wav), "history_wav": str(hwav) if s - hs > 1.0 else None,
                "lists": {k2: v for k2, v in pl.items() if not k2.startswith("_")},
                "history_candidates": pl["_history_candidates"],
            })
            ids.append(cid)
        print(f"  {b['id']}: {len(picks)} clips from {sum(e - s for s, e in ivs) / 60:.0f} min of windows; "
              f"alignment +-{al.uncertainty_s:.0f}s ({al.note})")
    with open(out / "clips.jsonl", "w", encoding="utf-8") as f:
        for c in clips:
            f.write(json.dumps(c) + "\n")
    ann = out / "annotations.csv"
    if ann.exists():
        print(f"  {ann} exists; not overwritten (new clip ids: {len(ids)})")
    else:
        align.write_annotation_template(ids, ann)
    replay.dump_json({"n_clips": len(clips), "clip_seconds": clip_s, "sampling_config": sc,
                      "replay_config": cfg.get("replay", {}),
                      "clip_audio_sha256": {c["clip_id"]: report.sha256(c["wav"]) for c in clips}},
                     out / "sampling.json")


def cmd_asr(cfg, limit=None, no_history=False, allow_unannotated=False, discard_stale=False):
    out, ac = cfg["_out"], cfg.get("asr", {})
    report.load_prereg(cfg.get("thresholds_file", "thresholds.yaml"), out)  # exits if not pre-registered
    clips = asr.read_jsonl(out / "clips.jsonl")
    ann_path = out / "annotations.csv"
    ann = score.load_annotations(ann_path) if ann_path.exists() else {}
    todo = clips[:limit] if limit else clips
    unlabelled = [c["clip_id"] for c in todo if not ann.get(c["clip_id"], {}).get("complete")]
    if unlabelled and not allow_unannotated:
        raise SystemExit(f"{len(unlabelled)} clip(s) not labelled by ear yet (e.g. {unlabelled[:3]}). "
                         "Label them before running ASR, or pass --allow-unannotated for a pipeline test "
                         "(that run is recorded and cannot count toward the gate).")
    manifest = out / "asr_manifest.jsonl"
    asr.append_jsonl([{"utc": datetime.now(timezone.utc).isoformat(),
                       "annotations_sha256": report.sha256(ann_path) if ann_path.exists() else None,
                       "unlabelled_clips": unlabelled, "limit": limit,
                       "history_mode": None if no_history else asr.HISTORY_MODE}], manifest)
    budget = min(ac.get("prompt_token_budget", asr.WHISPER_PROMPT_MAX_TOKENS), asr.WHISPER_PROMPT_MAX_TOKENS)
    fps = {c["clip_id"]: asr.clip_fingerprint(c, ac, budget) for c in todo}
    dst = out / "asr.jsonl"
    old = asr.read_jsonl(dst) if dst.exists() else []
    stale = sorted({r["clip_id"] for r in old if r["clip_id"] in fps and r.get("clip_fp") != fps[r["clip_id"]]})
    if stale:
        if not discard_stale:
            raise SystemExit(f"{len(stale)} clip id(s) have saved ASR made from different audio, lists or settings "
                             f"(e.g. {stale[:3]}). Re-run with --discard-stale to archive those rows and recompute.")
        keep = [r for r in old if r["clip_id"] not in stale]
        arch = out / f"asr_stale_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl"
        asr.append_jsonl([r for r in old if r["clip_id"] in stale], arch)
        dst.unlink()
        if keep:
            asr.append_jsonl(keep, dst)
        old = keep
        print(f"  archived {len(stale)} stale clip(s) to {arch.name}")
    done = {r["clip_id"] for r in old if r.get("clip_fp") == fps.get(r["clip_id"])}
    if all(c["clip_id"] in done for c in todo):
        print("  nothing to do: all clips already transcribed from identical inputs")
        return
    tr = asr.Transcriber(ac.get("backend", "faster-whisper"), ac.get("model", "large-v3"),
                         ac.get("device", "auto"), ac.get("compute_type", "auto"),
                         ac.get("language", "en"), ac.get("beam_size", 5))
    for c in todo:
        if c["clip_id"] in done:
            continue
        past = None
        if not no_history and c.get("history_wav"):
            past = tr.transcribe(c["history_wav"], None)
        rows = asr.run_clip(tr, c, budget, past)
        for r in rows:
            r["clip_fp"] = fps[c["clip_id"]]
        asr.append_jsonl(rows, dst)
        print(f"  {c['clip_id']} done")


def cmd_score(cfg):
    out = cfg["_out"]
    clips = asr.read_jsonl(out / "clips.jsonl")
    rows = asr.read_jsonl(out / "asr.jsonl")
    ann = score.load_annotations(out / "annotations.csv")
    gaz = None
    if cfg.get("gazetteer_file") and Path(cfg["gazetteer_file"]).exists():
        gaz = [l.strip() for l in Path(cfg["gazetteer_file"]).read_text().splitlines() if l.strip()]
    flags = []
    ac = cfg.get("asr", {})
    budget = min(ac.get("prompt_token_budget", asr.WHISPER_PROMPT_MAX_TOKENS), asr.WHISPER_PROMPT_MAX_TOKENS)
    fps = {c["clip_id"]: asr.clip_fingerprint(c, ac, budget) for c in clips}
    bad_fp = {r["clip_id"] for r in rows if r.get("clip_fp") != fps.get(r["clip_id"])}
    if bad_fp:
        flags.append(f"{len(bad_fp)} clip(s) excluded: saved ASR does not match current audio/lists/settings.")
    man = out / "asr_manifest.jsonl"
    runs = asr.read_jsonl(man) if man.exists() else []
    unblind = {cid for r in runs for cid in r.get("unlabelled_clips") or []}
    if unblind:
        flags.append(f"{len(unblind)} clip(s) excluded: ASR ran before they were labelled (--allow-unannotated).")
    rows = [r for r in rows if r["clip_id"] not in bad_fp and r["clip_id"] not in unblind]
    result = score.score(clips, rows, ann, gaz)
    if runs and runs[-1]["annotations_sha256"] != report.sha256(out / "annotations.csv"):
        flags.append("annotations.csv changed after the last ASR run; labels may not be blind.")
    result["integrity_flags"] = flags
    replay.dump_json(result, out / "score.json")
    for fl in flags:
        print("WARNING:", fl, file=sys.stderr)
    print(f"wrote {out / 'score.json'}")


def cmd_preregister(cfg):
    dst = report.preregister(cfg.get("thresholds_file", "thresholds.yaml"), cfg["_out"])
    print(f"pre-registered thresholds -> {dst}")


def cmd_report(cfg):
    out = cfg["_out"]
    th, note = report.load_prereg(cfg.get("thresholds_file", "thresholds.yaml"), out)
    diags = {}
    for ob in cfg["outbreaks"]:
        p = out / "outbreaks" / ob["id"] / "diagnostics.json"
        if p.exists():
            diags[ob["id"]] = json.loads(p.read_text())
    wins, eps = {}, {}
    for b in cfg["broadcasts"]:
        d = out / "broadcasts" / b["id"]
        if (d / "windows.json").exists():
            wins[b["id"]] = json.loads((d / "windows.json").read_text())
            eps[b["id"]] = json.loads((d / "episodes.json").read_text())
    sampling = json.loads((out / "sampling.json").read_text()) if (out / "sampling.json").exists() else {}
    scores = json.loads((out / "score.json").read_text()) if (out / "score.json").exists() else None
    ccs = {}
    for ob in cfg["outbreaks"]:
        p = out / "outbreaks" / ob["id"] / "crosscheck.json"
        if p.exists():
            ccs[ob["id"]] = json.loads(p.read_text())
    notes = (scores or {}).get("integrity_flags", [])
    md = report.build_report(th, note, diags, wins, eps, sampling, scores,
                             expected_outbreaks=[ob["id"] for ob in cfg["outbreaks"]],
                             crosschecks=ccs, notes=notes)
    (out / "gate1_report.md").write_text(md, encoding="utf-8")
    print(f"wrote {out / 'gate1_report.md'}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["fetch", "replay", "sample", "preregister", "asr", "score", "report"])
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--limit", type=int, default=None, help="asr: only the first N clips")
    ap.add_argument("--no-history", action="store_true", help="asr: skip the history-aware condition")
    ap.add_argument("--discard-stale", action="store_true",
                    help="asr: archive saved results whose inputs changed, then recompute them")
    ap.add_argument("--force-resample", action="store_true",
                    help="sample: archive existing clips/labels/ASR, then draw new clips")
    ap.add_argument("--allow-unannotated", action="store_true",
                    help="asr: pipeline test only; recorded, and those clips never count toward the gate")
    a = ap.parse_args(argv)
    cfg = load_cfg(a.config)
    {"fetch": lambda: cmd_fetch(cfg), "replay": lambda: cmd_replay(cfg), "sample": lambda: cmd_sample(cfg, a.force_resample),
     "preregister": lambda: cmd_preregister(cfg), "asr": lambda: cmd_asr(cfg, a.limit, a.no_history, a.allow_unannotated, a.discard_stale),
     "score": lambda: cmd_score(cfg), "report": lambda: cmd_report(cfg)}[a.command]()


if __name__ == "__main__":
    main()
