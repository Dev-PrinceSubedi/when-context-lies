#!/usr/bin/env python3
"""Step 4 — Whisper experiment (Mac).

  python3 run_step4.py --config config.yaml probe     # synthetic speech only: versions, tokenizer, determinism, speed
  python3 run_step4.py --config config.yaml lists     # policy lists and prompt sizes for every window (no audio)
  python3 run_step4.py --config config.yaml audio-check  # cut all windows; check format and match to annotated clips
  python3 run_step4.py --config config.yaml freeze    # record hashes of plan, reference, code, engine (once)
  python3 run_step4.py --config config.yaml run       # Whisper under every policy (refuses if anything changed)
  python3 run_step4.py --config config.yaml score     # per-window, per-entity counts against reference v1
  python3 run_step4.py --config config.yaml analyze   # Step 5: pre-specified estimates and bootstrap CIs

Broadcast audio, window wavs, caches and outputs stay in data/step4 (never zipped or uploaded).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

import csv
import hashlib
from datetime import timedelta

from gate1 import policies as pol, step3, step4score as sc, whisper_mlx as wm

PROBE_TEXT = ("This is a synthetic test. A tornado warning continues for Lamar County and Forrest County until "
              "seven fifteen. The storm is near Purvis, moving toward Hattiesburg, Petal and Sumrall. "
              "Residents of Columbia, Tylertown and Tangipahoa Parish should take shelter now.")
PROBE_NAMES = ["Lamar", "Forrest", "Purvis", "Hattiesburg", "Petal", "Sumrall", "Columbia", "Tylertown",
               "Tangipahoa Parish"] + [f"Testville {i}" for i in range(200)]


def cmd_probe(s3, planned_decodes: int):
    ldir = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe"
    ldir.mkdir(parents=True, exist_ok=True)
    if not shutil.which("say"):
        raise SystemExit("needs macOS `say` (synthetic speech; no broadcast audio is used)")
    aiff, wav = ldir / "probe.aiff", ldir / "probe.wav"
    subprocess.run(["say", "-o", str(aiff), PROBE_TEXT], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(aiff), "-ac", "1", "-ar", "16000",
                    "-af", "apad", "-t", "30", str(wav)], check=True)
    lock_path = Path(s3.get("engine_lock", "data/step4/engine_lock.json"))
    if lock_path.exists():
        lock = json.loads(lock_path.read_text())
        print(f"using pinned model {lock['repo']}@{lock['revision']}")
    else:
        lock = wm.create_lock(lock_path)
        print(f"pinned model {lock['repo']}@{lock['revision']} -> {lock_path}")
    if (S4 / "freeze.json").exists():
        raise SystemExit("frozen: the probe result is part of the freeze and cannot be replaced")
    t0 = time.time()
    eng = wm.Engine(lock)
    load_s = time.time() - t0
    prov = eng.provenance()
    p_full = wm.build_prompt(PROBE_NAMES, eng.tokenizer)
    p_short = wm.build_prompt(PROBE_NAMES[:9], eng.tokenizer)
    runs, times = {}, []
    for label, prompt in (("none", ""), ("short", p_short["prompt"]), ("full", p_full["prompt"])):
        outs = []
        for _ in range(2):
            t = time.time()
            outs.append(eng.transcribe_full(wav, prompt))
            times.append(time.time() - t)
        w = outs[0]["words"]
        runs[label] = {"identical_twice": outs[0] == outs[1], "text": outs[0]["text"], "n_words": len(w),
                       "words_check": sc.words_check(outs[0]["text"], w), "words": w,
                       "word_times_ok": bool(w) and all(0 <= x["start"] <= x["end"] <= 30.5 for x in w)
                       and all(a["start"] <= b["start"] for a, b in zip(w, w[1:])),
                       "first_words": [(x["word"], x["start"]) for x in w[:6]]}
    per = sorted(times)[len(times) // 2]
    checks = {
        "deterministic": all(r["identical_twice"] for r in runs.values()),
        "word_times_ok": all(r["word_times_ok"] for r in runs.values()),
        "words_match_text": all(all(r["words_check"].values()) for r in runs.values()),
        "single_pass_decoder": prov.get("decoder") == "single_pass_v1",
        "full_prompt_within_budget": p_full["tokens"] <= wm.PROMPT_TOKEN_BUDGET and p_full["truncated"],
        "active_names_kept_first": p_full["prompt"].startswith("Lamar, Forrest"),
        "model_pinned_and_verified": bool(prov["revision"]) and bool(prov["files"]),
    }
    out = {"provenance": prov, "model_load_s": round(load_s, 1), "median_decode_s": round(per, 2),
           "estimated_hours_for_planned_decodes": round(per * planned_decodes / 3600, 1),
           "planned_decodes": planned_decodes,
           "prompt_full": {k: p_full[k] for k in ("tokens", "names_offered", "names_used", "truncated")},
           "prompt_short_tokens": p_short["tokens"], "checks": checks, "runs": runs}
    (ldir / "probe.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("provenance", "model_load_s", "median_decode_s",
                                           "estimated_hours_for_planned_decodes", "prompt_full",
                                           "prompt_short_tokens", "checks")}, indent=1))
    for k, r in runs.items():
        print(f"[{k}] {r['text']}\n      words {r['n_words']}, first {r['first_words']}")
    print("STEP4 PROBE OK" if all(checks.values()) else "STEP4 PROBE FAILED — send this output to Claude")
    return 0 if all(checks.values()) else 1


# ---------------------------------------------------------------- shared inputs
WINDOW_S = 30.0
S4 = Path("data/step4")


def _plan(s3):
    pdir = Path(s3.get("plan_dir", "data/step3/private"))
    with open(pdir / "sample_plan.csv", newline="") as f:
        plan = list(csv.DictReader(f))
    meta = json.loads((pdir / "sample_meta.json").read_text())
    if step3.sha256(pdir / "sample_plan.csv") != meta["sample_plan_sha256"]:
        raise SystemExit("sample_plan.csv changed after it was drawn")
    return plan, meta


def default_events(cfg, b):
    """Scoped causal-replay events and the clock alignment of one recording (exactly as in Step 2)."""
    import run_gate1 as g
    obs = {ob["id"]: ob for ob in cfg["outbreaks"]}
    events, _ = g.load_events(cfg, obs[b["outbreak"]])
    events, _ = g.scope_events(obs[b["outbreak"]], events)
    return events, g.alignment_for(cfg, b), g.replay_cfg(cfg)


def recording_windows(cfg, meta, get_events=default_events):
    """[(broadcast, alignment, events, replay cfg, [(k, media_start, utc_start)])] for every full window."""
    alloc = {a["id"]: a for a in meta["allocation"]}
    out = []
    for b in cfg["broadcasts"]:
        if b["id"] not in alloc:
            continue
        events, al, rc = get_events(cfg, b)
        t0 = al.media_to_utc(0.0)
        want = datetime_fromiso(meta["inputs"][b["id"]]["utc_at_media0"])
        if abs((t0 - want).total_seconds()) > 1.0:
            raise SystemExit(f"{b['id']}: alignment now gives {t0.isoformat()} but the Step 3 sample used "
                             f"{want.isoformat()} — the clock alignment changed; stop and tell Claude")
        wins = [(k, k * WINDOW_S, al.media_to_utc(k * WINDOW_S)) for k in range(int(alloc[b["id"]]["N_full"]))]
        out.append((b, al, events, rc, wins))
    return out


def events_digest(events) -> str:
    blob = json.dumps({k: [u.__dict__ for u in v] for k, v in sorted(events.items())}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def datetime_fromiso(s):
    from datetime import datetime
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def prompt_for(names, tokenizer):
    return wm.build_prompt(names, tokenizer) if names else {"prompt": "", "tokens": 0, "names_offered": 0,
                                                            "names_used": 0, "kept": [], "truncated": False}


def used_names(names, p):
    return list(p["kept"])


# ---------------------------------------------------------------- lists (no audio)
def cmd_lists(cfg, s3, tokenizer=None, get_events=default_events):
    """Every policy's list and prompt size at every tier-1 window, without any audio. For the audit before freeze."""
    plan, meta = _plan(s3)
    if tokenizer is None:
        lock = json.loads(Path(s3.get("engine_lock", S4 / "engine_lock.json")).read_text())
        tokenizer = wm.Engine(lock).tokenizer
    t1 = {(r["broadcast"], int(r["window_index"])): r for r in plan if r["tier"] == "1"}
    rows = []
    for b, al, events, rc, wins in recording_windows(cfg, meta, get_events):
        unc = float(getattr(al, "uncertainty_s", 60.0) or 60.0)
        for k, ms, t in wins:
            if (b["id"], k) not in t1:
                continue
            L = pol.lists_at(events, t, rc)
            flags = pol.window_flags(events, t, rc, unc)
            row = {"broadcast": b["id"], "window_index": k, "clip_id": t1[(b["id"], k)]["clip_id"],
                   "stratum": t1[(b["id"], k)]["stratum"], "utc_start": t.isoformat(),
                   "candidates": len(L["_candidates"]), **flags}
            for p in pol.STATIC_POLICIES:
                pr = prompt_for(L[p], tokenizer)
                row[p] = {"names": len(L[p]), "used": pr["names_used"], "tokens": pr["tokens"],
                          "truncated": pr["truncated"]}
            rows.append(row)
    S4.mkdir(parents=True, exist_ok=True)
    (S4 / "lists_preview.json").write_text(json.dumps(rows, indent=1))
    print(f"{len(rows)} tier-1 windows")
    for p in pol.STATIC_POLICIES[1:]:
        n = [r[p]["names"] for r in rows]
        print(f"  {p:15s} windows with names {sum(1 for x in n if x):3d}/{len(rows)}; median names "
              f"{sorted(n)[len(n) // 2]}; max {max(n) if n else 0}; truncated {sum(r[p]['truncated'] for r in rows)}")
    same = sum(1 for r in rows if r["accumulate_60m"]["names"] == r["active_only"]["names"])
    print(f"  accumulate_60m list = active_only list (by size) in {same}/{len(rows)} windows; "
          f"history candidates present in {sum(1 for r in rows if r['candidates'])}/{len(rows)}")
    print(f"  active list changes with delivery delay 0 or 2 min: {sum(r['delay_sensitive'] for r in rows)}/{len(rows)}"
          f"; with the clock shifted by the alignment uncertainty: {sum(r['alignment_sensitive'] for r in rows)}"
          f"/{len(rows)}")
    return 0


# ---------------------------------------------------------------- freeze
FROZEN_CODE = ["run_step4.py", "run_gate1.py", "gate1/policies.py", "gate1/step4score.py", "gate1/whisper_mlx.py",
               "gate1/step3.py", "gate1/step5.py",
               "gate1/replay.py", "gate1/nwsparse.py", "gate1/scope.py", "gate1/align.py", "gate1/assist.py",
               "gate1/iem.py"]


REFERENCE_FILES = ("mentions.csv", "windows.csv", "blind_audit_mentions.csv", "reference_meta.json")


def requirement_mismatches(lock_file: Path) -> list[str]:
    """Every 'name==version' pinned in requirements-step4-lock.txt must be installed at exactly that version."""
    from importlib.metadata import PackageNotFoundError, version

    def installed(n):
        try:
            return version(n.strip())            # the copy Python actually imports first
        except PackageNotFoundError:
            return None
    bad = []
    for line in lock_file.read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line or line.startswith("-"):
            continue
        if "==" in line:
            n, v = line.split("==", 1)
            if installed(n) != v.strip():
                bad.append(f"{n.strip()}: locked {v.strip()}, installed {installed(n) or 'none'}")
        elif " @ " in line and installed(line.split(" @ ")[0]) is None:
            bad.append(f"{line.split(' @ ')[0]}: not installed")
    return bad


def env_check(s3) -> dict:
    """The runtime must be the one the probe passed in: same engine provenance (model snapshot, decode settings,
    decoder, package versions) and every package pinned in requirements-step4-lock.txt at its locked version."""
    lock = json.loads(Path(s3.get("engine_lock", S4 / "engine_lock.json")).read_text())
    probe_p = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe" / "probe.json"
    if not probe_p.exists():
        raise SystemExit(f"{probe_p} missing: run the probe first")
    probe = json.loads(probe_p.read_text())
    if not all(probe.get("checks", {}).values()) or "words_match_text" not in probe.get("checks", {}):
        raise SystemExit(f"the probe did not pass all current checks (rerun it): {probe.get('checks')}")
    now = json.loads(json.dumps(wm.engine_provenance(lock)))
    if probe["provenance"] != now:
        diff = sorted(k for k in set(now) | set(probe["provenance"]) if now.get(k) != probe["provenance"].get(k))
        raise SystemExit(f"engine differs from the probe run in {diff}: rerun the probe, do not run broadcasts")
    req = Path(s3.get("requirements_lock", "requirements-step4-lock.txt"))
    if not req.exists():
        raise SystemExit(f"{req} missing (python3 -m pip freeze > {req})")
    bad = requirement_mismatches(req)
    if bad:
        raise SystemExit("installed packages differ from the lock file: " + "; ".join(bad[:10]))
    return {"probe": step3.sha256(probe_p), "requirements_lock": step3.sha256(req),
            "engine_provenance": hashlib.sha256(json.dumps(now, sort_keys=True).encode()).hexdigest()}


def validate_reference(ref: Path, plan: list[dict], meta: dict, gazetteer: Path | None = None) -> None:
    """Reference v1 must be complete, unchanged since its export, built from this sample plan, and cover exactly
    the tier-1 windows of the plan."""
    missing = [f for f in REFERENCE_FILES if not (ref / f).exists()]
    if missing:
        raise SystemExit(f"reference v1 incomplete, missing {missing}")
    rm = json.loads((ref / "reference_meta.json").read_text())
    for f, h in rm["files"].items():
        if step3.sha256(ref / f) != h:
            raise SystemExit(f"reference v1 {f} differs from the hash recorded at export")
    if rm["inputs"]["sample_plan"] != meta["sample_plan_sha256"]:
        raise SystemExit("reference v1 was exported from a different sample plan")
    if gazetteer is not None and rm.get("gazetteer", {}).get("sha256") != step3.sha256(gazetteer):
        raise SystemExit("the gazetteer differs from the one recorded in the reference v1 export")
    t1 = {(r["broadcast"], int(r["window_index"])) for r in plan if r["tier"] == "1"}
    rw = {(r["broadcast"], int(r["window_index"])) for r in step3._rows(ref / "windows.csv")}
    if rw != t1 or int(rm.get("clips", -1)) != len(t1):
        raise SystemExit(f"reference windows ({len(rw)}) are not exactly the plan's tier-1 windows ({len(t1)})")
    stray = {(r["broadcast"], int(r["window_index"])) for r in step3._rows(ref / "mentions.csv")} - rw
    if stray:
        raise SystemExit(f"reference mentions outside the reference windows: {sorted(stray)[:5]}")


def freeze_inputs(cfg_path, s3, cfg, get_events=default_events, env=env_check):
    ref = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    lock = Path(s3.get("engine_lock", S4 / "engine_lock.json"))
    pdir = Path(s3.get("plan_dir", "data/step3/private"))
    files = {"docs/STEP4_ANALYSIS_PLAN.md": Path("docs/STEP4_ANALYSIS_PLAN.md"), "config": Path(cfg_path),
             "engine_lock": lock, "sample_plan": pdir / "sample_plan.csv", "sample_meta": pdir / "sample_meta.json",
             "gazetteer": Path(s3.get("gazetteer", "data/step3/gazetteer.csv"))}
    files.update({f"reference/{f}": ref / f for f in REFERENCE_FILES})
    files.update({f"code/{c}": Path(c) for c in FROZEN_CODE})
    missing = [k for k, p in files.items() if not p.exists()]
    if missing:
        raise SystemExit(f"cannot freeze, missing: {missing}")
    plan, meta = _plan(s3)
    validate_reference(ref, plan, meta, files["gazetteer"])
    ac = S4 / "audio_check.json"
    if not ac.exists() or not HASHES.exists():
        raise SystemExit("run `audio-check` first")
    acj = json.loads(ac.read_text())
    if not acj.get("ok") or acj.get("audio_sha256_json") != step3.sha256(HASHES):
        raise SystemExit("audio check failed or the window hashes changed after it")
    if not acj.get("source_audio_sha256") or "clip_audio_sha256_json" not in acj:
        raise SystemExit("audio_check.json is from an older version: rerun `audio-check`")
    for bid, hsrc in acj["source_audio_sha256"].items():
        b = next(x for x in cfg["broadcasts"] if x["id"] == bid)
        if not Path(b.get("audio_path", "")).is_file() or step3.sha256(Path(b["audio_path"])) != hsrc:
            raise SystemExit(f"{bid}: source audio differs from the one the audio check cut windows from")
    if acj.get("clip_audio_sha256_json") != step3.sha256(pdir / "clip_audio_sha256.json"):
        raise SystemExit("the Step 3 clip hash record changed after the audio check")
    files.update({"audio_check": ac, "audio_window_hashes": HASHES})
    h = {k: step3.sha256(p) for k, p in files.items()}
    alloc = {a["id"] for a in meta["allocation"]}
    for b in cfg["broadcasts"]:
        if b["id"] not in alloc:
            continue
        ap = Path(b.get("audio_path", ""))
        if not b.get("audio_path") or not ap.is_file():
            raise SystemExit(f"{b['id']}: source audio {ap} missing")
        h[f"audio/{b['id']}"] = step3.sha256(ap)
        h[f"events/{b['id']}"] = events_digest(get_events(cfg, b)[0])
    recording_windows(cfg, meta, get_events)                 # stops if the clock alignment changed
    h.update({f"env/{k}": v for k, v in env(s3).items()})
    return h


def cmd_freeze(cfg_path, s3, cfg, get_events=default_events, env=env_check):
    dst = S4 / "freeze.json"
    if dst.exists():
        raise SystemExit(f"{dst} exists — the plan is frozen; it is never overwritten")
    import time as _t
    h = freeze_inputs(cfg_path, s3, cfg, get_events, env)
    S4.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"utc": _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime()), "sha256": h}, indent=1))
    dst.chmod(0o444)
    print(f"frozen {len(h)} inputs -> {dst} (sha256 {step3.sha256(dst)}). Record this in EXPERIMENT_LOG.")
    return 0


def check_frozen(cfg_path, s3, cfg, get_events=default_events, env=env_check):
    p = S4 / "freeze.json"
    if not p.exists():
        raise SystemExit("not frozen yet: run `freeze` after Claude and ChatGPT agree on the plan")
    want = json.loads(p.read_text())["sha256"]
    now = freeze_inputs(cfg_path, s3, cfg, get_events, env)
    diff = sorted(k for k in set(want) | set(now) if want.get(k) != now.get(k))
    if diff:
        raise SystemExit(f"changed since the freeze: {diff} — no broadcast run allowed")


# ---------------------------------------------------------------- audio integrity
WAV_FORMAT = (1, 16000, 2, int(WINDOW_S * 16000))       # mono, 16 kHz, 16-bit, exactly 30 s
CLIP_MATCH_MIN = 0.99                                    # normalized correlation with the annotated clip
HASHES = S4 / "audio_sha256.json"


def wav_format(p: Path) -> tuple:
    import wave
    with wave.open(str(p), "rb") as w:
        return (w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes())


def wav_samples(p: Path):
    import wave
    import numpy as np
    with wave.open(str(p), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64)


def clip_segment_16k(clip: Path, pre: float):
    """The scored 30 s of a Step 3 annotation clip (full gain there), decoded to 16 kHz mono."""
    import numpy as np
    o = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{pre:.3f}", "-i", str(clip), "-t",
                        f"{WINDOW_S:.3f}", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], check=True,
                       capture_output=True)
    return np.frombuffer(o.stdout, dtype="<i2").astype(np.float64)


CLIP_LEN_TOL = 16                                        # resampler rounding allowance, samples (1 ms)


def match_score(a, b, max_lag: int = 16) -> float:
    """Highest normalized correlation between two signals over lags of up to +-1 ms (16 samples). Both must be a
    full 30 s window: the window exactly 480,000 samples, the clip segment within 16 samples of that (resampler
    rounding); otherwise 0, so a short or truncated signal can never match."""
    import numpy as np
    full = WAV_FORMAT[3]
    if len(a) != full or abs(len(b) - full) > CLIP_LEN_TOL:
        return 0.0
    n = min(len(a), len(b)) - 2 * max_lag
    if n <= 0:
        return 0.0
    x = a[max_lag:max_lag + n]
    best = 0.0
    for lag in range(-max_lag, max_lag + 1):
        y = b[max_lag + lag:max_lag + lag + n]
        d = float(np.sqrt((x * x).sum() * (y * y).sum()))
        c = float((x * y).sum()) / d if d > 0 else (1.0 if not x.any() and not y.any() else 0.0)
        best = max(best, c)
    return best


def ensure_window(src: Path, k: int, ms: float, bid: str, hashes: dict, cut) -> tuple[Path, str]:
    """Cut one 30 s window once; its hash is written to audio_sha256.json immediately, so an interrupted run keeps
    its integrity record. A later cut with different bytes, or a wrong format, stops everything."""
    wav = S4 / "audio" / bid / f"w{k:04d}.wav"
    if not wav.exists():
        cut(src, ms, wav)
    fmt = wav_format(wav)
    if fmt != WAV_FORMAT:
        raise SystemExit(f"{wav}: format {fmt}, expected (channels, rate, sample width, frames) {WAV_FORMAT}")
    h = step3.sha256(wav)
    tag = f"{bid}/{k}"
    if hashes.setdefault(tag, h) != h:
        raise SystemExit(f"{wav}: audio bytes changed since the first cut")
    HASHES.parent.mkdir(parents=True, exist_ok=True)
    tmp = HASHES.with_suffix(".tmp")
    tmp.write_text(json.dumps(hashes, indent=1, sort_keys=True))
    tmp.replace(HASHES)
    return wav, h


def cmd_audio_check(cfg, s3, get_events=default_events, cut=None, clip_reader=clip_segment_16k):
    """Before the freeze: cut every window the run will use (all full windows), check format, and check that each
    tier-1 window is the same audio as the scored 30 s of the Step 3 clip that was annotated."""
    cut = cut or cut_window
    plan, meta = _plan(s3)
    t1 = {(r["broadcast"], int(r["window_index"])): r for r in plan if r["tier"] == "1"}
    adir = Path(s3.get("annotation_dir", "annotation"))
    pdir = Path(s3.get("plan_dir", "data/step3/private"))
    clip_h_p = pdir / "clip_audio_sha256.json"
    if not clip_h_p.exists():
        raise SystemExit(f"{clip_h_p} missing: the annotated clips cannot be verified")
    clip_h = json.loads(clip_h_p.read_text())
    src = {b["id"]: Path(b.get("audio_path", "")) for b in cfg["broadcasts"]}
    src_sha = {}
    hashes = json.loads(HASHES.read_text()) if HASHES.exists() else {}
    n, scores, fails = 0, {}, []
    for b, al, events, rc, wins in recording_windows(cfg, meta, get_events):
        if not src[b["id"]].is_file():
            raise SystemExit(f"{b['id']}: source audio {src[b['id']]} missing")
        src_sha[b["id"]] = step3.sha256(src[b["id"]])
        for k, ms, t in wins:
            wav, _ = ensure_window(src[b["id"]], k, ms, b["id"], hashes, cut)
            n += 1
            if (b["id"], k) in t1:
                r = t1[(b["id"], k)]
                if abs(float(r["media_start"]) - ms) > 1e-6:
                    fails.append({"window": f"{b['id']}/{k}", "why": "media_start differs from the plan"})
                    continue
                clip = adir / "clips" / f"{r['clip_id']}.wav"
                if not clip.exists() or step3.sha256(clip) != clip_h.get(r["clip_id"]):
                    fails.append({"window": f"{b['id']}/{k}", "why": f"annotated clip {clip} missing or its hash "
                                                                      f"differs from clip_audio_sha256.json"})
                    continue
                c = match_score(wav_samples(wav), clip_reader(clip, float(r["pad_pre_s"])))
                scores[r["clip_id"]] = round(c, 5)
                if c < CLIP_MATCH_MIN:
                    fails.append({"window": f"{b['id']}/{k}", "clip": r["clip_id"], "corr": round(c, 5)})
    out = {"windows_cut_and_checked": n, "tier1_compared": len(scores), "tier1_expected": len(t1),
           "min_corr": min(scores.values()) if scores else None, "threshold": CLIP_MATCH_MIN, "failures": fails,
           "audio_sha256_json": step3.sha256(HASHES), "source_audio_sha256": src_sha,
           "clip_audio_sha256_json": step3.sha256(clip_h_p), "correlations": scores,
           "ok": not fails and len(scores) == len(t1)}
    (S4 / "audio_check.json").write_text(json.dumps(out, indent=1))
    print(f"{n} windows cut, all {WAV_FORMAT[1]} Hz mono {WINDOW_S:.0f} s; tier-1 windows matching the annotated "
          f"clips: {len(scores) - sum(1 for f in fails if 'corr' in f)}/{len(t1)} (min correlation "
          f"{out['min_corr']}); failures {len(fails)}")
    print("AUDIO CHECK OK" if out["ok"] else "AUDIO CHECK FAILED — send this to Claude")
    return 0 if out["ok"] else 1


# ---------------------------------------------------------------- run
def cut_window(src: Path, start: float, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(src),
                    "-t", f"{WINDOW_S:.3f}", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)], check=True)


class Decoder:
    """Cached decoding: identical (audio bytes, prompt, frozen engine provenance) is decoded once."""

    def __init__(self, engine, cache_dir: Path):
        self.engine, self.cache = engine, cache_dir
        self.prov = engine.provenance()
        self.hits = self.calls = 0
        cache_dir.mkdir(parents=True, exist_ok=True)

    def __call__(self, wav: Path, wav_sha: str, prompt: str) -> dict:
        fp = wm.call_fingerprint(wav_sha, prompt, self.prov)
        p = self.cache / f"{fp}.json"
        if p.exists():
            self.hits += 1
            return {**json.loads(p.read_text()), "fingerprint": fp}
        self.calls += 1
        out = self.engine.transcribe_full(wav, prompt)
        p.write_text(json.dumps(out))
        return {**out, "fingerprint": fp}


def cmd_run(cfg, cfg_path, s3, engine=None, get_events=default_events, cut=cut_window, check=True, env=env_check):
    if check:
        check_frozen(cfg_path, s3, cfg, get_events, env)
    plan, meta = _plan(s3)
    if engine is None:
        engine = wm.Engine(json.loads(Path(s3.get("engine_lock", S4 / "engine_lock.json")).read_text()))
    dec = Decoder(engine, S4 / "cache")
    t1 = {(r["broadcast"], int(r["window_index"])): r for r in plan if r["tier"] == "1"}
    src = {b["id"]: Path(b.get("audio_path", "")) for b in cfg["broadcasts"]}
    hashes = json.loads(HASHES.read_text()) if HASHES.exists() else {}
    out = {p: [] for p in pol.ALL_POLICIES}
    failures = []
    import time as _t
    t_start = _t.time()
    for b, al, events, rc, wins in recording_windows(cfg, meta, get_events):
        own = []                                   # history_aware's own past outputs (this recording only)
        unc = float(getattr(al, "uncertainty_s", 60.0) or 60.0)
        for k, ms, t in wins:
            wav, h = ensure_window(src[b["id"]], k, ms, b["id"], hashes, cut)
            L = pol.lists_at(events, t, rc)
            flags = pol.window_flags(events, t, rc, unc)
            todo = {}
            if (b["id"], k) in t1:
                todo.update({p: L[p] for p in pol.STATIC_POLICIES})
            hist, picked = pol.history_select(L["active_only"], L["_candidates"], own, t)
            todo[pol.SEQUENTIAL_POLICY] = hist
            for p, names in todo.items():
                pr = prompt_for(names, engine.tokenizer)
                r = dec(wav, h, pr["prompt"])
                chk = sc.words_check(r["text"], r["words"])
                if not all(chk.values()):
                    failures.append({"policy": p, "broadcast": b["id"], "window_index": k, **chk})
                row = {"policy": p, "broadcast": b["id"], "window_index": k, "media_start": ms,
                       "utc_start": t.isoformat(), "clip_id": t1.get((b["id"], k), {}).get("clip_id", ""),
                       "tier1": (b["id"], k) in t1, "names_offered": len(names),
                       "names_used": used_names(names, pr), "prompt": pr["prompt"], "prompt_tokens": pr["tokens"],
                       "truncated": pr["truncated"], "audio_sha256": h, **flags, "checks": chk, **r}
                if p == pol.SEQUENTIAL_POLICY:
                    row["history_names"] = picked
                    own.append((t, r["text"]))
                out[p].append(row)
            n = dec.calls + dec.hits
            if n and n % 50 == 0:
                print(f"  {n} decodes ({dec.calls} new, {dec.hits} cached), {(_t.time() - t_start) / 60:.1f} min")
    rdir = S4 / "runs"
    rdir.mkdir(parents=True, exist_ok=True)
    man = {"provenance_sha256": hashlib.sha256(json.dumps(dec.prov, sort_keys=True).encode()).hexdigest(),
           "decodes_new": dec.calls, "decodes_cached": dec.hits, "check_failures": failures, "files": {}}
    for p, rows in out.items():
        f = rdir / f"{p}.jsonl"
        f.write_text("".join(json.dumps(r) + "\n" for r in rows))
        man["files"][f.name] = {"rows": len(rows), "sha256": step3.sha256(f)}
    if (S4 / "freeze.json").exists():
        man["freeze_sha256"] = step3.sha256(S4 / "freeze.json")
    (rdir / "manifest.json").write_text(json.dumps(man, indent=1))
    print(f"done: {dec.calls} new decodes, {dec.hits} cached, {(_t.time() - t_start) / 60:.1f} min; "
          f"manifest {rdir / 'manifest.json'} (sha256 {step3.sha256(rdir / 'manifest.json')})")
    if failures:
        print(f"WORD/TEXT CHECK FAILED for {len(failures)} decoding result(s) (see manifest): send this to Claude; "
              f"`score` will refuse until this is resolved")
        return 1
    return 0


# ---------------------------------------------------------------- score
def warning_names(cfg, get_events=default_events):
    names = set()
    for b in cfg["broadcasts"]:
        events, _, _ = get_events(cfg, b)
        for ups in events.values():
            for u in ups:
                names.update(u.names + u.counties)
    return sorted(names)


def load_runs(s3, check_freeze: bool) -> dict:
    """runs/*.jsonl, verified against the manifest (and the freeze), with exactly one result per policy and window:
    the static policies on exactly the tier-1 windows, history_aware on exactly every full window."""
    man = json.loads((S4 / "runs" / "manifest.json").read_text())
    if check_freeze and man.get("freeze_sha256") != step3.sha256(S4 / "freeze.json"):
        raise SystemExit("the runs were not made under the current freeze.json")
    if man.get("check_failures"):
        raise SystemExit(f"{len(man['check_failures'])} decoding result(s) failed the word/text check")
    plan, meta = _plan(s3)
    t1 = {(r["broadcast"], int(r["window_index"])) for r in plan if r["tier"] == "1"}
    full = {(a["id"], k) for a in meta["allocation"] for k in range(int(a["N_full"]))}
    runs = {}
    for p in pol.ALL_POLICIES:
        f = S4 / "runs" / f"{p}.jsonl"
        if step3.sha256(f) != man["files"][f.name]["sha256"]:
            raise SystemExit(f"{f} changed after the run")
        rows = [json.loads(x) for x in f.read_text().splitlines()]
        keys = [(r["broadcast"], r["window_index"]) for r in rows]
        want = full if p == pol.SEQUENTIAL_POLICY else t1
        if len(keys) != len(set(keys)) or set(keys) != want:
            raise SystemExit(f"{p}: {len(keys)} results for {len(set(keys))} windows, expected exactly {len(want)}")
        runs[p] = {k: r for k, r in zip(keys, rows)}
    return runs


WIN_SUM = ["ref", "hyp", "matched", "missed", "unsupported", "ref_edge", "hyp_edge", "strict_ref", "strict_hyp",
           "strict_matched", "strict_missed", "strict_unsupported"]


UNC_SUM = ["ref", "matched", "missed", "unsupported"]


def cmd_score(cfg, cfg_path, s3, get_events=default_events, check=True, env=env_check):
    if check:
        check_frozen(cfg_path, s3, cfg, get_events, env)
    runs = load_runs(s3, check_freeze=check)
    ref_dir = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    rw = {(r["broadcast"], int(r["window_index"])): r for r in step3._rows(ref_dir / "windows.csv")}
    ref_rows = step3._rows(ref_dir / "mentions.csv")
    by_win = {}
    for r in ref_rows:
        w = rw[(r["broadcast"], int(r["window_index"]))]
        r["onset_win_s"] = float(r["onset_media_s"]) - float(w["media_start"])
        by_win.setdefault((r["broadcast"], int(r["window_index"])), []).append(r)
    vocab = sc.build_vocab(Path(s3.get("gazetteer", "data/step3/gazetteer.csv")), warning_names(cfg, get_events),
                           ref_rows)
    ent = {True: [], False: []}
    win = {True: [], False: []}
    for p in pol.ALL_POLICIES:
        for key in sorted(rw):                         # every reference window, including zero-mention windows
            run, w = runs[p][key], rw[key]
            prompted = {sc.key(n) for n in run["names_used"]}
            base = {"policy": p, "broadcast": key[0], "window_index": key[1], "clip_id": w["clip_id"],
                    "stratum": w["stratum"], "in_zone": w["in_zone"], "pi_R_fallback": w.get("pi_R_fallback", ""),
                    "N_full": w.get("N_full", ""), "zone_size": w.get("zone_size", ""),
                    "delay_sensitive": run["delay_sensitive"], "alignment_sensitive": run["alignment_sensitive"]}
            for cap in (True, False):
                rows = sc.score_window(by_win.get(key, []), sc.extract(run["words"], vocab, require_cap=cap))
                for e in rows:
                    ent[cap].append({**base, **e, "prompted": e["entity"] in prompted})
                scored = [e for e in rows if not e["dont_care"]]
                extra = {}
                for mode in ("absent", "present"):          # uncertain-reference bounds (plan section 5)
                    hyp = sc.extract(run["words"], vocab, require_cap=cap)
                    rr = [e for e in sc.score_window(by_win.get(key, []), hyp, uncertain=mode) if not e["dont_care"]]
                    extra.update({f"unc_{mode}_{f}": sum(e[f] for e in rr) for f in UNC_SUM})
                extra.update({"uniq_ref": sum(e["ref"] > 0 for e in scored),
                              "uniq_matched": sum(e["matched"] > 0 for e in scored),
                              "uniq_unsupported": sum(e["unsupported"] > 0 for e in scored)})
                win[cap].append({**base, "eligible_s": sc.WINDOW_S - 2 * sc.EDGE_S, "audio_s": sc.WINDOW_S,
                                 "n_entities": len(scored), "n_dont_care": len(rows) - len(scored),
                                 **{f: sum(e[f] for e in scored) for f in WIN_SUM},
                                 "unsupported_prompted": sum(e["unsupported"] for e in scored
                                                             if e["entity"] in prompted), **extra})
    sdir = S4 / "scores"
    sdir.mkdir(parents=True, exist_ok=True)
    B = ["policy", "broadcast", "window_index", "clip_id", "stratum", "in_zone", "pi_R_fallback", "N_full",
         "zone_size", "delay_sensitive", "alignment_sensitive"]
    files = {}
    for cap, suffix in ((True, ""), (False, "_anycase")):        # _anycase = sensitivity without capitalization
        fe, fw = sdir / f"window_entity{suffix}.csv", sdir / f"window_policy{suffix}.csv"
        step3._rewrite(fe, B + sc.ROW_FIELDS + ["prompted"], ent[cap])
        step3._rewrite(fw, B + ["eligible_s", "audio_s", "n_entities", "n_dont_care"] + WIN_SUM +
                       ["unsupported_prompted"] + [f"unc_{m}_{f}" for m in ("absent", "present") for f in UNC_SUM] +
                       ["uniq_ref", "uniq_matched", "uniq_unsupported"],
                       win[cap])
        files.update({fe.name: step3.sha256(fe), fw.name: step3.sha256(fw)})
    meta = {"vocab_size": len(vocab), "runs_manifest_sha256": step3.sha256(S4 / "runs" / "manifest.json"),
            "reference_mentions_sha256": step3.sha256(ref_dir / "mentions.csv"), "files": files}
    (sdir / "score_meta.json").write_text(json.dumps(meta, indent=1))
    print(f"vocabulary {len(vocab)} names; {len(win[True])} policy-window rows (all {len(rw)} reference windows "
          f"x {len(pol.ALL_POLICIES)} policies) -> {sdir}")
    print("policy           stratum  ref  matched  missed  unsupported (prompted)  | strict: ref matched unsupported")
    for p in pol.ALL_POLICIES:
        for st in ("R", "E"):
            rows = [r for r in win[True] if r["policy"] == p and r["stratum"] == st]
            g = {f: sum(r[f] for r in rows) for f in WIN_SUM + ["unsupported_prompted"]}
            print(f"  {p:15s} {st:7s} {g['ref']:4d} {g['matched']:8d} {g['missed']:7d} {g['unsupported']:12d} "
                  f"({g['unsupported_prompted']})  | {g['strict_ref']:4d} {g['strict_matched']:6d} "
                  f"{g['strict_unsupported']:6d}")
    print("(unweighted counts for checking only; estimates and CIs come from the Step 5 analysis)")
    return 0


def cmd_analyze(cfg, cfg_path, s3, get_events=default_events, check=True, env=env_check, n_boot=None):
    """Step 5: the pre-specified estimates and bootstrap CIs, only from score files made under the freeze."""
    from gate1 import step5
    if check:
        check_frozen(cfg_path, s3, cfg, get_events, env)
    sdir = S4 / "scores"
    meta = json.loads((sdir / "score_meta.json").read_text())
    if meta["runs_manifest_sha256"] != step3.sha256(S4 / "runs" / "manifest.json"):
        raise SystemExit("scores were not made from the current runs")
    for f, h in meta["files"].items():
        if step3.sha256(sdir / f) != h:
            raise SystemExit(f"{f} changed after scoring")
    res = step5.analyze(sdir, n_boot or step5.N_BOOT)
    res["inputs"] = {"score_meta_sha256": step3.sha256(sdir / "score_meta.json")}
    step5.write_report(res, S4 / "analysis")
    print((S4 / "analysis" / "results.md").read_text())
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("probe")
    pr.add_argument("--planned-decodes", type=int, default=1400)
    for c in ("lists", "audio-check", "freeze", "run", "score", "analyze"):
        sub.add_parser(c)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    if a.cmd == "probe":
        sys.exit(cmd_probe(s3, a.planned_decodes))
    elif a.cmd == "lists":
        sys.exit(cmd_lists(cfg, s3))
    elif a.cmd == "audio-check":
        sys.exit(cmd_audio_check(cfg, s3))
    elif a.cmd == "analyze":
        sys.exit(cmd_analyze(cfg, a.config, s3))
    elif a.cmd == "freeze":
        sys.exit(cmd_freeze(a.config, s3, cfg))
    elif a.cmd == "run":
        sys.exit(cmd_run(cfg, a.config, s3))
    elif a.cmd == "score":
        sys.exit(cmd_score(cfg, a.config, s3))


if __name__ == "__main__":
    main()
