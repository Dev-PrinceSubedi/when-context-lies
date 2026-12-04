"""Final validation round (POST-HOC, exploratory): E15 corrected turbo, E16 stale vs generic overload, E18 latency.
Protocol: docs/FINAL_PROTOCOL.md, frozen before any decode. Everything frozen before (Step 4, extension ad56da62,
overnight 621e22ed, E10 43f87a0f) is only read. New files: data/step4/final/. (E17 is read-only: tools/e17_blind.py.)

  python3 run_final.py --config config.yaml protocol-freeze
  python3 run_final.py --config config.yaml run        # gate -> E15 -> E16 -> E18 -> analyze (resumable)
  python3 run_final.py --config config.yaml analyze
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import statistics
import sys
import time
from collections import Counter
from itertools import permutations
from pathlib import Path

import numpy as np
import yaml

import run_e10 as e10
import run_ext as rx
import run_overnight as ov
import run_step4 as r4
from gate1 import step3, step4score as sc, step5, whisper_mlx as wm

FINAL = r4.S4 / "final"
CODE = ["run_final.py", "docs/FINAL_PROTOCOL.md", "tools/ts_rules.py"]
E10_FREEZE_SHA256 = "43f87a0f7eb00641b555dd92243a4661da67c75e8bec9a56ad88fe78e88ba90f"
DECODE_BUDGET_H = 6.0
P, A = rx.PROMPTED, rx.ACCUM
SRC = ("none", P, A)
E16P = f"ab_{P}_plus_distractors"
STAGES = ("E15", "E16", "E18")
STAGE_RUNS = {"E15": [*(f"turbo_ab_{s}" for s in SRC), "turbo_ab_none_fb", f"turbo_ab_{P}_fb",
                      *(f"turbo_ab_u_s{i}" for i in (1, 2, 3))], "E16": [E16P], "E18": []}
DEPENDS = {"E18": ["E15"]}
TIMING_N, TIMING_REPS, WARMUP = 20, 2, 3
MATCH_TOL = (3, 0.05)                    # well matched: equal retained count and |Δ tokens| <= max(3, 5% of target)
E16_MIN_SUPPORT = 10                     # primary E16 domain needs >= 10 well-matched eligible zone windows
TIMING_SEED = 20261203


class E16ConstructionError(ov.StageCheckFailure):
    """An E16 prompt fails a construction check: the E16 stage fails (nothing decoded); other stages continue."""


def turbo_lock() -> dict:
    return json.loads(ov.turbo_lock_path().read_text())


@contextlib.contextmanager
def outdir(d: Path = FINAL):
    old = ov.OVN
    ov.OVN = d
    try:
        yield
    finally:
        ov.OVN = old


# ---------------------------------------------------------------- freeze
def inputs(cfg_path, s3, cfg) -> dict:
    if step3.sha256(e10.E10 / "e10_freeze.json") != E10_FREEZE_SHA256:
        raise SystemExit("e10_freeze.json is not the recorded E10 freeze 43f87a0f…")
    e10.check_frozen(cfg_path, s3, cfg)                 # chains Step 4 -> extension -> overnight -> E10 inputs
    h = {"e10/e10_freeze.json": E10_FREEZE_SHA256}
    for d in (r4.S4 / "runs", rx.EXT / "runs", ov.OVN / "runs", e10.E10 / "runs"):
        man = json.loads((d / "manifest.json").read_text())["files"]
        for f, m in man.items():
            if step3.sha256(d / f) != m["sha256"]:
                raise SystemExit(f"{d / f} does not match its manifest")
        h[f"{d}/manifest.json"] = step3.sha256(d / "manifest.json")
    for f in ("analysis/results.json", "scores/window_policy.csv", "status.json", "repro_subset.json"):
        h[f"e10/{f}"] = step3.sha256(e10.E10 / f)
    h["ovn/engine_lock_turbo.json"] = step3.sha256(ov.turbo_lock_path())
    for c in CODE:
        h[f"final/{c}"] = step3.sha256(Path(c))
    return h


def cmd_protocol_freeze(cfg_path, s3, cfg) -> int:
    dst = FINAL / "final_freeze.json"
    if dst.exists():
        raise SystemExit(f"{dst} exists — the final protocol is frozen")
    FINAL.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "sha256": inputs(cfg_path, s3, cfg)}, indent=1))
    dst.chmod(0o444)
    print(f"final protocol frozen: {dst} sha256 {step3.sha256(dst)}. Record this in EXPERIMENT_LOG.")
    return 0


def check_frozen(cfg_path, s3, cfg) -> None:
    p = FINAL / "final_freeze.json"
    if not p.exists():
        raise SystemExit("run `protocol-freeze` first (after both reviewers agree)")
    want, now = json.loads(p.read_text())["sha256"], inputs(cfg_path, s3, cfg)
    diff = sorted(k for k in set(want) | set(now) if want.get(k) != now.get(k))
    if diff:
        raise SystemExit(f"changed since the final freeze: {diff}")


def e10_runs(t1, names):
    with outdir(e10.E10):
        got, _, miss = ov.load_ovn_runs(t1, names)
    if miss:
        raise SystemExit(f"E10 runs missing: {miss}")
    return got


def timing_windows(s3, runs) -> list:
    """Fixed rule, independent of outcomes: 20 tier-1 R windows, allocated across recordings in proportion to their
    tier-1 R counts (largest remainder), drawn within each recording with random.Random(TIMING_SEED), sorted."""
    import random
    ref_dir = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    st = {(r["broadcast"], int(r["window_index"])): r["stratum"] for r in step3._rows(ref_dir / "windows.csv")}
    R = [k for k in rx.tier1_keys(runs) if st.get(k) == "R"]
    recs = sorted({k[0] for k in R})
    n = min(TIMING_N, len(R))
    alloc = step3.largest_remainder(n, [sum(k[0] == b for k in R) for b in recs])
    rng = random.Random(TIMING_SEED)
    out = []
    for b, a in zip(recs, alloc):
        out += rng.sample(sorted(k for k in R if k[0] == b), a)
    out = sorted(out)
    if len(out) != n or len(set(out)) != n:
        raise SystemExit("E18 timing windows are not exactly the intended number of distinct windows")
    return out


# ---------------------------------------------------------------- gate (no outcomes)
def gate(s3, runs, v3, tb, make=None) -> dict:
    """v3 AB reproduces 2 stored E10 ab_active_only outputs; turbo A0B0 reproduces 3 frozen overnight turbo
    active_only outputs; turbo AB identical twice, words spell the text, finite with > 20 words on the probe."""
    ldir = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe"
    wav = ldir / "probe.wav"
    hashes = json.loads(r4.HASHES.read_text())
    t1 = rx.tier1_keys(runs)
    mk = make or (lambda which, a, b: e10.FixedSP(*((rx._lock(s3), a, b, v3) if which == "v3"
                                                   else (turbo_lock(), a, b, tb))))
    same = lambda x, y: x["text"] == y["text"] and x["words"] == y["words"]  # noqa: E731
    ab_store = e10_runs(t1, [f"ab_{P}"])[f"ab_{P}"]
    tstore = ov.load_ovn_runs(t1, [f"turbo_{P}"])[0][f"turbo_{P}"]
    chk = {}
    pick = [t1[0], t1[len(t1) // 2], t1[-1]]
    v = mk("v3", True, True)
    for i, k in enumerate(pick[:2]):
        w, _ = rx.window_wav(k, hashes)
        chk[f"v3_AB_window{i}_reproduces_E10"] = same(v.transcribe_full(w, runs[P][k]["prompt"]), ab_store[k])
    n0 = mk("turbo", False, False)
    for i, k in enumerate(pick):
        w, _ = rx.window_wav(k, hashes)
        chk[f"turbo_A0B0_window{i}_reproduces_overnight"] = same(n0.transcribe_full(w, runs[P][k]["prompt"]),
                                                                 tstore[k])
    tab = mk("turbo", True, True)
    x, y = tab.transcribe_full(wav, ""), tab.transcribe_full(wav, "")
    chk["turbo_AB_identical_twice"] = same(x, y)
    chk["turbo_AB_words_spell_text"] = all(sc.words_check(x["text"], x["words"]).values())
    chk["turbo_AB_finite_gt20_words"] = math.isfinite(x["avg_logprob"]) and len(x["words"]) > 20
    return chk


# ---------------------------------------------------------------- E15 corrected turbo
def stage_e15(s3, runs, tb, make_sp=None, make_fb=None):
    lock = None if (make_sp and make_fb) else turbo_lock()
    msp = make_sp or (lambda T=0.0: e10.FixedSP(lock, True, True, tb, T))
    mfb = make_fb or (lambda: e10.FixedFB(lock, True, True, tb, False))
    t1 = rx.tier1_keys(runs)
    pr = {s: {k: (runs[s][k]["prompt"], runs[s][k]["names_used"]) for k in t1} for s in SRC}
    with outdir():
        dec = r4.Decoder(msp(), FINAL / "cache_turbo_ab")
        for s in SRC:
            ov.ovn_run_policy(f"turbo_ab_{s}", pr[s], runs, dec)
        d0 = ov.load_ovn_runs(t1, ["turbo_ab_none", f"turbo_ab_{P}"])[0]
        fdec = r4.Decoder(mfb(), FINAL / "cache_turbo_ab_fb")
        for s in ("none", P):
            fr = d0[f"turbo_ab_{s}"]
            reuse = {k: {**r, "policy": f"turbo_ab_{s}"} for k, r in fr.items()
                     if not rx.needs_fallback(r["text"], float(r.get("avg_logprob", 0.0)),
                                              float(r.get("no_speech_prob", 0.0)))}
            ov.ovn_run_policy(f"turbo_ab_{s}_fb", pr[s], runs, fdec, reuse=reuse,
                              t0_ref={k: r["text"] for k, r in fr.items()})
        for i, t in enumerate(ov.E8_TEMPS[:3], 1):      # E8/E10d samples: same temperatures, same audio-hash seeds
            ov.ovn_run_policy(f"turbo_ab_u_s{i}", {k: ("", []) for k in t1}, runs,
                              r4.Decoder(msp(t), FINAL / "cache_turbo_ab_e8"))


# ---------------------------------------------------------------- E16 stale vs generic overload
def delivered(tok, prompt: str, n_text_ctx: int = 448) -> list:
    """The prompt tokens the decoder actually receives (mlx_whisper DecodingTask: last n_ctx//2 - 1 tokens)."""
    return tok.encode(" " + prompt.strip())[-(n_text_ctx // 2 - 1):] if prompt.strip() else []


def e16_prompts(cfg, runs, tok, get_events=r4.default_events) -> tuple[dict, dict]:
    """Fixed construction (no reference labels): H = names of the frozen accumulate prompt that are not active names.
    Eligible iff H is non-empty and the accumulate prompt keeps the complete active list as its prefix. Prompt =
    build_prompt(active names + matched_distractors(other-outbreak pool, n = |H|, target = tokens of H)).
    Non-eligible windows get the active_only prompt."""
    obn = rx.outbreak_names(cfg, get_events)
    ob_of = {b["id"]: b["outbreak"] for b in cfg["broadcasts"]}
    out, rep = {}, {}
    for k in rx.tier1_keys(runs):
        act, acc = runs[P][k]["names_used"], runs[A][k]["names_used"]
        akeys = {sc.key(x) for x in act}
        H = [x for x in acc if sc.key(x) not in akeys]
        prefix_ok = acc[:len(act)] == act
        if not H or not prefix_ok:
            out[k] = (runs[P][k]["prompt"], list(act))
            rep[k] = {"eligible": False, "reason": "no historical names" if not H else "active list not kept intact"}
            continue
        own = {sc.key(x) for x in obn[ob_of[k[0]]]}
        pool = [x for o, v in obn.items() if o != ob_of[k[0]] for x in v if sc.key(x) not in own]
        D = rx.matched_distractors(pool, len(H), wm.prompt_tokens(tok, ", ".join(H)), tok, k)
        pr = r4.prompt_for(list(act) + D, tok)
        kept = pr["kept"]
        dk = [sc.key(x) for x in D]
        dt, da, dp = delivered(tok, pr["prompt"]), delivered(tok, runs[A][k]["prompt"]), delivered(tok,
                                                                                                    runs[P][k]["prompt"])
        target = len(da)
        r = {"eligible": True, "n_active": len(act), "n_historical": len(H), "n_distractors": len(D),
             "retained_total_e16": len(kept), "retained_total_accumulate": len(acc),
             "delivered_tokens_e16": len(dt), "delivered_tokens_accumulate": target,
             "token_deviation": len(dt) - target, "active_prefix_kept": kept[:len(act)] == list(act),
             "active_token_prefix": dt[:len(dp)] == dp, "distractors_unique": len(dk) == len(set(dk)),
             "distractor_overlap_with_active_or_historical": bool(set(dk) & (akeys | {sc.key(x) for x in H})),
             "builder_truncated": len(kept) < len(act) + len(D),
             "not_truncated_by_decoder": wm.prompt_tokens(tok, pr["prompt"]) <= 223 and
             delivered(tok, pr["prompt"]) == tok.encode(" " + pr["prompt"].strip())}
        r["well_matched"] = (r["retained_total_e16"] == r["retained_total_accumulate"]
                             and abs(r["token_deviation"]) <= max(MATCH_TOL[0], MATCH_TOL[1] * target))
        # the active token sequence must be an exact prefix of the delivered tokens (the tokenizer pre-splits at
        # ", ", so name boundaries are token boundaries); any failure stops E16 only, before any E16 decode
        if not (r["active_prefix_kept"] and r["active_token_prefix"] and r["distractors_unique"] and not
                r["distractor_overlap_with_active_or_historical"] and r["not_truncated_by_decoder"]):
            raise E16ConstructionError(f"{k}: E16 prompt fails a construction check {json.dumps(r)} — "
                                       "E16 not decoded")
        out[k], rep[k] = (pr["prompt"], kept), r
    return out, rep


def stage_e16(cfg, s3, runs, v3, make_sp=None, get_events=r4.default_events):
    eng = (make_sp or (lambda: e10.FixedSP(rx._lock(s3), True, True, v3)))()
    prompts, rep = e16_prompts(cfg, runs, eng.tokenizer, get_events)
    FINAL.mkdir(parents=True, exist_ok=True)
    (FINAL / "e16_prompts.json").write_text(json.dumps({f"{k[0]}/{k[1]}": {**rep[k], "prompt": prompts[k][0]}
                                                        for k in prompts}, indent=1))
    el = [r for r in rep.values() if r["eligible"]]
    print(f"E16 prompts: {len(el)} eligible windows, {sum(r['well_matched'] for r in el)} well matched; token "
          f"deviation mean {np.mean([r['token_deviation'] for r in el]) if el else 0:.2f}, max |dev| "
          f"{max((abs(r['token_deviation']) for r in el), default=0)}; not eligible: "
          f"{dict(Counter(r['reason'] for r in rep.values() if not r['eligible']))}", flush=True)
    t1 = rx.tier1_keys(runs)
    store = e10_runs(t1, [f"ab_{P}"])[f"ab_{P}"]
    reuse = {k: {**store[k], "policy": f"ab_{P}"} for k in t1 if not rep[k]["eligible"]
             and prompts[k][0] == runs[P][k]["prompt"]}
    with outdir():
        ov.ovn_run_policy(E16P, prompts, runs, r4.Decoder(eng, FINAL / "cache_ab_e16"), reuse=reuse)


# ---------------------------------------------------------------- E18 latency
def sync():
    try:
        import mlx.core as mx
        (getattr(mx, "synchronize", None) or (lambda: mx.eval(mx.array(0))))()
    except ImportError:
        pass


def stage_e18(s3, runs, models=None, loaders=None):
    """Warm, uncached, end-to-end per-window processing (wav path -> final transcript with word timestamps), after
    a separately timed model load and 3 warm-up decodes per model. Method order rotates over all 6 permutations
    by window and repetition; model order alternates. Candidate reuse and decode caches are off."""
    hashes = json.loads(r4.HASHES.read_text())
    wins = timing_windows(s3, runs)
    t1 = rx.tier1_keys(runs)
    stored = {"v3": e10_runs(t1, ["ab_none", "ab_none_fb", f"ab_{P}_fb"])}
    with outdir():
        tr = ov.load_ovn_runs(t1, ["turbo_ab_none", "turbo_ab_none_fb", f"turbo_ab_{P}_fb"])[0]
    stored["turbo"] = {k.replace("turbo_", ""): v for k, v in tr.items()}
    loads, eng = {}, {}
    for m in ("v3", "turbo"):
        t = time.perf_counter()
        sh = (loaders or {}).get(m, lambda m=m: ov.load(rx._lock(s3) if m == "v3" else turbo_lock(), "float16"))()
        sync()
        loads[m] = round(time.perf_counter() - t, 2)
        eng[m] = (models or {}).get(m) or (e10.FixedSP(rx._lock(s3) if m == "v3" else turbo_lock(), True, True, sh),
                                            e10.FixedFB(rx._lock(s3) if m == "v3" else turbo_lock(), True, True, sh))
    ldir = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe"
    for m, (sp, fb) in eng.items():
        for _ in range(WARMUP):
            sp.transcribe_full(ldir / "probe.wav", "")
        fb.transcribe_full(ldir / "probe.wav", "")

    def method(m, name, wav, k):
        sp, fb = eng[m]
        if name == "single":
            o = sp.transcribe_full(wav, "")
            return o, o, 1
        if name == "fallback":
            o = fb.transcribe_full(wav, "")
            return o, o, o["attempts"]
        u, pr = fb.transcribe_full(wav, ""), fb.transcribe_full(wav, runs[P][k]["prompt"])
        ch, _ = rx.gate_g2(pr, u)
        return ch, (pr, u), u["attempts"] + pr["attempts"]
    perms = list(permutations(("single", "fallback", "g2")))
    trials = []
    for rep in range(1, TIMING_REPS + 1):
        for i, k in enumerate(wins):
            wav, _ = rx.window_wav(k, hashes)
            dur = r4_duration(wav)
            for m in (("v3", "turbo") if (i + rep) % 2 == 0 else ("turbo", "v3")):
                for name in perms[(i + rep) % 6]:
                    ov.budget_check()
                    sync()
                    t = time.perf_counter()
                    out, parts, passes = method(m, name, wav, k)
                    sync()
                    sec = time.perf_counter() - t
                    st = stored[m]
                    want = {"single": st["ab_none"][k], "fallback": st["ab_none_fb"][k]}.get(name) or \
                        rx.gate_g2(st[f"ab_{P}_fb"][k], st["ab_none_fb"][k])[0]
                    trials.append({"rep": rep, "window": f"{k[0]}/{k[1]}", "model": m, "method": name,
                                   "seconds": round(sec, 3), "audio_s": dur, "rtf": round(sec / dur, 4),
                                   "model_passes": passes, "text_reproduces_stored": out["text"] == want["text"],
                                   "words_and_timestamps_reproduce_stored": out["words"] == want["words"]})
    summ = {}
    for m in ("v3", "turbo"):
        for name in ("single", "fallback", "g2"):
            xs = [t for t in trials if t["model"] == m and t["method"] == name]
            s = sorted(t["seconds"] for t in xs)
            summ[f"{m}/{name}"] = {"trials": len(xs), "median_s": round(statistics.median(s), 3),
                                   "p90_s": round(s[min(len(s) - 1, math.ceil(0.9 * len(s)) - 1)], 3),
                                   "max_s": round(s[-1], 3),
                                   "median_rtf": round(statistics.median(t["rtf"] for t in xs), 4),
                                   "mean_passes": round(float(np.mean([t["model_passes"] for t in xs])), 3),
                                   "text_reproduces_stored": f"{sum(t['text_reproduces_stored'] for t in xs)}/{len(xs)}",
                                   "words_and_timestamps_reproduce_stored":
                                       f"{sum(t['words_and_timestamps_reproduce_stored'] for t in xs)}/{len(xs)}"}
    env = {"platform": __import__("platform").platform(), "machine": __import__("platform").machine()}
    try:
        import mlx.core as mx
        env["mlx"] = mx.__version__
        info = (getattr(mx, "device_info", None) or getattr(mx.metal, "device_info", None))()
        env["device"] = {k: info[k] for k in ("device_name", "memory_size") if k in info}
    except Exception:  # noqa: BLE001
        pass
    try:
        import subprocess
        env["power"] = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True,
                                      timeout=5).stdout.strip().splitlines()[0]
    except Exception:  # noqa: BLE001
        pass
    res = {"boundary": "warm per-window processing of a prerecorded 30-s window: wav path -> selected transcript with "
                       "word timestamps (audio decode, mel, decoding, timestamps, selection); model load timed "
                       "separately; NOT live streaming latency", "windows": [f"{a}/{b}" for a, b in wins],
           "recordings": dict(Counter(k[0] for k in wins)),
           "model_load_s": {"note": "includes sha256 verification of every checkpoint file, weight loading and "
                                    "tokenizer setup; not part of per-window latency", **loads},
           "summary": summ, "environment": env, "trials": trials}
    (FINAL / "e18_latency.json").write_text(json.dumps(res, indent=1))
    print("E18 latency (warm; per 30-s window): " + json.dumps(summ), flush=True)


def r4_duration(wav) -> float:
    try:
        from mlx_whisper.audio import load_audio
        return round(len(load_audio(str(wav))) / 16000, 3)
    except ImportError:
        return 30.0


# ---------------------------------------------------------------- run
def cmd_run(cfg, cfg_path, s3, check=True, stage_fns=None, gate_fn=None, analyze=True, now=time.time,
            get_events=r4.default_events) -> int:
    if check:
        check_frozen(cfg_path, s3, cfg)
    runs = rx.frozen_runs(s3)
    FINAL.mkdir(parents=True, exist_ok=True)
    status_p = FINAL / "status.json"
    status = json.loads(status_p.read_text()) if status_p.exists() else {}
    status.setdefault("run_started_epoch", now())
    ov.DEADLINE = status["run_started_epoch"] + DECODE_BUDGET_H * 3600
    status["decode_deadline_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ov.DEADLINE))

    def save():
        status_p.write_text(json.dumps(status, indent=1))
    v3 = tb = None
    if stage_fns is None:
        v3, tb = ov.load(rx._lock(s3), "float16"), ov.load(turbo_lock(), "float16")
    fns = stage_fns or {"E15": lambda: stage_e15(s3, runs, tb),
                        "E16": lambda: stage_e16(cfg, s3, runs, v3, get_events=get_events),
                        "E18": lambda: stage_e18(s3, runs)}
    try:
        if "gate" not in status:
            chk = (gate_fn or (lambda: gate(s3, runs, v3, tb)))()
            status["gate"] = {"passed": all(chk.values()), "checks": chk}
            save()
            print(f"gate: {json.dumps(status['gate'])}", flush=True)
        for st in STAGES:
            if status.get(st, "running") != "running":
                print(f"{st}: {status[st]} (final; not retried)", flush=True)
                continue
            unmet = [d for d in DEPENDS.get(st, []) if not str(status.get(d, "")).startswith("complete")]
            if not status["gate"]["passed"]:
                status[st] = "not run: gate failed"
            elif unmet:
                status[st] = "not run: dependency not complete: " + "; ".join(
                    f"{d} = {status.get(d, 'no status')}" for d in unmet)
            elif now() > ov.DEADLINE:
                status[st] = "not run: decoding budget exhausted"
            else:
                if check:
                    check_frozen(cfg_path, s3, cfg)
                status[st] = "running"
                save()
                t = time.time()
                print(f"\n=== {st} start {time.strftime('%H:%M:%S')} ===", flush=True)
                try:
                    if st == "E18":                     # E18 loads its own models; free the shared ones first
                        v3 = tb = None
                        ov.free_memory()
                    fns[st]()
                    status[st] = f"complete ({(time.time() - t) / 3600:.2f} h in the last session)"
                except ov.StageCheckFailure as e:
                    status[st] = f"stopped: check failure: {e}"
                except ov.BudgetExceeded as e:
                    status[st] = f"unfinished: budget: {e}"
                except SystemExit:
                    raise
                except Exception as e:  # noqa: BLE001
                    status[st] = f"failed: runtime error: {type(e).__name__}: {e}"
            save()
            print(f"{st}: {status[st]}", flush=True)
    except SystemExit as e:
        status["aborted"] = f"global integrity failure: {e}"
        save()
        raise
    ov.DEADLINE = None
    if analyze:
        return cmd_analyze(cfg, cfg_path, s3, check=check, get_events=get_events)
    return 0


# ---------------------------------------------------------------- analysis
def cmd_analyze(cfg, cfg_path, s3, get_events=r4.default_events, check=True, n_boot=None) -> int:
    if check:
        check_frozen(cfg_path, s3, cfg)
    runs = rx.frozen_runs(s3)
    t1 = rx.tier1_keys(runs)
    with outdir():
        new, man, missing = ov.load_ovn_runs(t1, [n for v in STAGE_RUNS.values() for n in v])
    status = json.loads((FINAL / "status.json").read_text()) if (FINAL / "status.json").exists() else {}
    for st, names in STAGE_RUNS.items():
        if not str(status.get(st, "")).startswith("complete"):
            for n in names:
                if new.pop(n, None) is not None:
                    missing.append(f"{n} (stage {st}: {status.get(st, 'no status')})")
    pols = {p: {k: runs[p][k] for k in t1} for p in SRC}
    pols.update(e10_runs(t1, [*(f"ab_{s}" for s in SRC), "ab_none_fb", f"ab_{P}_fb"]))
    pols.update(new)
    parts = {p: [p] for p in pols}
    pas = {p: {k: ov.passes(r) for k, r in rows.items()} for p, rows in pols.items()}
    sel = {}

    def g2(name, u, pr):
        if u in pols and pr in pols:
            pols[name] = {k: rx.gate_g2(pols[pr][k], pols[u][k])[0] for k in t1}
            parts[name], pas[name] = [u, pr], {k: pas[u][k] + pas[pr][k] for k in t1}
    g2("gate_g2_fb_ab", "ab_none_fb", f"ab_{P}_fb")
    g2("gate_g2_fb_turbo_ab", "turbo_ab_none_fb", f"turbo_ab_{P}_fb")
    for k_ in (2, 4):
        pool = ["turbo_ab_none_fb"] + [f"turbo_ab_u_s{i}" for i in range(1, k_)]
        if all(p in pols for p in pool):
            for rule in ("L", "Lt", "P", "C"):
                name = f"turbo_ab_e8_{rule}{k_}"
                idx = {k: ov.select([pols[p][k] for p in pool], rule) for k in t1}
                pols[name], parts[name] = {k: pols[pool[idx[k]]][k] for k in t1}, pool
                pas[name] = {k: sum(pas[p][k] for p in pool) for k in t1}
                sel[name] = dict(Counter(pool[i] for i in idx.values()))
    win, ent = rx.score_rows(pols, cfg, s3, get_events)
    sdir = FINAL / "scores"
    sdir.mkdir(parents=True, exist_ok=True)
    step3._rewrite(sdir / "window_policy.csv", list(win[0]), win)
    step3._rewrite(sdir / "window_entity.csv", list(ent[0]), ent)
    ref = {(r["policy"], r["broadcast"], int(r["window_index"])): r for r in step3._rows(e10.E10 / "scores" /
                                                                                       "window_policy.csv")}
    for r in win:                     # everything E10 already scored must re-score identically
        f = ref.get((r["policy"], r["broadcast"], r["window_index"]))
        if f is not None and any(int(f[x]) != int(r[x]) for x in ("ref", "matched", "unsupported")):
            raise SystemExit(f"re-scoring {r['policy']} does not reproduce E10's scores — stop")
    keys, info, by_p = step5.load_windows(sdir / "window_policy.csv")
    M = step5.multiplicities(keys, info, n_boot or step5.N_BOOT)
    one = np.ones(len(keys))
    bad = {p: set().union(*(ov.nonfinite(pols[q]) for q in parts[p])) for p in pols}
    Rk = [k for k in keys if info[k]["stratum"] == "R"]
    Zk = [k for k in keys if info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"])]
    rep16 = json.loads((FINAL / "e16_prompts.json").read_text()) if (FINAL / "e16_prompts.json").exists() else {}
    elig = {k for k in keys if rep16.get(f"{k[0]}/{k[1]}", {}).get("eligible")}
    well = {k for k in elig if rep16[f"{k[0]}/{k[1]}"].get("well_matched")}
    well_zone = well & set(Zk)

    def est(dom=None, excl=frozenset()):
        E = step5.Estimator(keys, info, by_p)
        E.dom = np.array([(dom is None or k in dom) and k not in excl for k in keys], float)
        return E

    def con(pp, sign, zone=False, dom=None):
        if not set(pp) <= set(by_p) or (dom is not None and not dom):
            return None
        excl = set().union(*(bad[p] for p in pp))
        out = {}
        for label, E in (("original", est(dom)), ("nonfinite_excluded", est(dom, excl))):
            out[label] = {m: step5.summarize(sum(s * f(p, one, zone) for p, s in zip(pp, sign)),
                                             sum(s * f(p, M, zone) for p, s in zip(pp, sign)))
                          for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall))}
        pool = [k for k in (Zk if zone else Rk) if dom is None or k in dom]
        out["windows"] = len(pool)
        out["nonfinite_excluded"]["excluded_windows"] = f"{sum(k in excl for k in pool)}/{len(pool)}"
        return out

    def c2(a, b, zone=False, dom=None):
        return con([a, b], [1, -1], zone, dom)
    T = "turbo_ab_"
    C = {"E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - turbo_ab_none_fb (R)":
             c2("gate_g2_fb_turbo_ab", f"{T}none_fb"),
         "E15 [primary] turbo stale list, corrected: turbo_ab_accumulate_60m - turbo_ab_active_only (zone)":
             c2(f"{T}{A}", f"{T}{P}", True),
         "E15 turbo active vs none, corrected: turbo_ab_active_only - turbo_ab_none (R)": c2(f"{T}{P}", f"{T}none"),
         "E15 turbo candidate-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L2 (R)": c2("gate_g2_fb_turbo_ab", f"{T}e8_L2"),
         "E15 turbo pass-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L4 (R)": c2("gate_g2_fb_turbo_ab", f"{T}e8_L4"),
         "E15 turbo tie-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_Lt2 (R)": c2("gate_g2_fb_turbo_ab", f"{T}e8_Lt2"),
         "E15 turbo tie-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_Lt4 (R)": c2("gate_g2_fb_turbo_ab", f"{T}e8_Lt4"),
         "E15 turbo compute alone: turbo_ab_e8_L4 - turbo_ab_none_fb (R)": c2(f"{T}e8_L4", f"{T}none_fb"),
         "E15 turbo vs v3 G2 (both corrected): gate_g2_fb_turbo_ab - gate_g2_fb_ab (R)":
             c2("gate_g2_fb_turbo_ab", "gate_g2_fb_ab"),
         "E16 [primary] stale vs matched distractors, well-matched eligible zone windows: ab_accumulate_60m - "
         "ab_active_plus_distractors (zone)": c2(f"ab_{A}", E16P, True, well_zone),
         "E16 overload, well-matched eligible zone windows: ab_active_plus_distractors - ab_active_only (zone)":
             c2(E16P, f"ab_{P}", True, well_zone),
         "E16 secondary, all eligible zone windows: ab_accumulate_60m - ab_active_plus_distractors (zone)":
             c2(f"ab_{A}", E16P, True, elig),
         "E16 secondary, all eligible zone windows: ab_active_plus_distractors - ab_active_only (zone)":
             c2(E16P, f"ab_{P}", True, elig),
         "E16 secondary, whole zone: ab_accumulate_60m - ab_active_plus_distractors (zone)": c2(f"ab_{A}", E16P, True),
         "E16 secondary, whole zone: ab_active_plus_distractors - ab_active_only (zone)": c2(E16P, f"ab_{P}", True)}
    wrow = {}
    for r in win:
        wrow.setdefault(r["policy"], []).append(r)
    wsum = sum(1 / info[k]["pi"] for k in Rk)
    desc = {p: {"words_per_window": round(float(np.mean([r["words"] for r in wrow[p]])), 2),
                "nonfinite_any_constituent": len(bad[p]),
                "model_passes_R_weighted": round(sum(pas[p][k] / info[k]["pi"] for k in Rk) / wsum, 3)}
            for p in pols}
    el = [v for v in rep16.values() if v.get("eligible")]
    sup_ref = sum(int(by_p[f"ab_{A}"][k]["ref"]) for k in well_zone) if f"ab_{A}" in by_p else None
    m16 = {"primary_domain_windows": len(well_zone), "primary_domain_reference_occurrences": sup_ref,
           "primary_support_sufficient": len(well_zone) >= E16_MIN_SUPPORT,
           "primary_rule_if_insufficient": f"fewer than {E16_MIN_SUPPORT} windows -> inconclusive (criteria not relaxed)",
           "eligible_windows": len(el), "eligible_zone_windows": len(elig & set(Zk)),
           "well_matched": sum(v["well_matched"] for v in el),
           "token_deviation_mean": round(float(np.mean([v["token_deviation"] for v in el])), 2) if el else None,
           "token_deviation_max_abs": max((abs(v["token_deviation"]) for v in el), default=None),
           "retained_count_mismatches": sum(v["retained_total_e16"] != v["retained_total_accumulate"] for v in el),
           "not_eligible": dict(Counter(v["reason"] for v in rep16.values() if not v.get("eligible")))}
    lat = json.loads((FINAL / "e18_latency.json").read_text()) if (
        (FINAL / "e18_latency.json").exists() and str(status.get("E18", "")).startswith("complete")) else None
    stage_of = {f"{n}.jsonl": st for st, ns in STAGE_RUNS.items() for n in ns}
    res = {"note": "POST-HOC final validation round (docs/FINAL_PROTOCOL.md); frozen estimators and bootstrap",
           "not_run_or_failed": missing, "status": status,
           "contrasts": {k: v for k, v in C.items() if v}, "contrasts_not_available": [k for k, v in C.items() if not v],
           "levels_R": {p: {"unsupported_per_hour": step5.summarize(est().rate(p, one), est().rate(p, M)),
                            "recall": step5.summarize(est().recall(p, one), est().recall(p, M))} for p in sorted(by_p)},
           "descriptives": desc, "e15_selection_frequency": sel, "e16_matching": m16,
           "e18_latency": {k: lat[k] for k in ("boundary", "windows", "recordings", "model_load_s", "summary",
                                               "environment")} if lat else "not reported: E18 not complete",
           "decoding_cost_completed_stages": {f: {k: m[k] for k in ("top_level_decode_calls", "cached", "reused",
                                                                     "model_passes", "decode_seconds_recorded")}
                                              for f, m in man["files"].items()
                                              if str(status.get(stage_of.get(f), "")).startswith("complete")},
           "decoding_cost_incomplete_stages_records_only": {
               f: {k: m[k] for k in ("top_level_decode_calls", "cached", "model_passes")} for f, m in man["files"].items()
               if not str(status.get(stage_of.get(f), "")).startswith("complete")}}
    adir = FINAL / "analysis"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "results.json").write_text(json.dumps(res, indent=1))
    print("\nFINAL ROUND RESULTS (post-hoc; frozen estimators; 95% block-bootstrap CI; aggregates only)")
    print(f"not run / failed: {missing or 'none'}\nstatus: {json.dumps(status)}\n")
    for name, c in res["contrasts"].items():
        o, x = c["original"], c["nonfinite_excluded"]
        print(f"  {name}  [{c['windows']} windows]\n      recall {o['recall']['estimate']} {o['recall']['ci95']}   "
              f"unsupported/h {o['unsupported_per_hour']['estimate']} {o['unsupported_per_hour']['ci95']}\n"
              f"      non-finite excluded ({x['excluded_windows']}): recall {x['recall']['estimate']} "
              f"{x['recall']['ci95']}")
    print("\nlevels (R):")
    for p, d in res["levels_R"].items():
        print(f"  {p:28s} recall {d['recall']['estimate']} {d['recall']['ci95']}   unsupported/h "
              f"{d['unsupported_per_hour']['estimate']} {d['unsupported_per_hour']['ci95']}   " + json.dumps(desc[p]))
    print(f"\nE16 matching: {json.dumps(m16)}\nE15 selection frequency: {json.dumps(sel)}")
    print(f"E18 latency: {json.dumps(res['e18_latency'])}")
    print(f"decoding cost (completed stages): {json.dumps(res['decoding_cost_completed_stages'])}")
    if res["decoding_cost_incomplete_stages_records_only"]:
        print(f"records of incomplete stages (not results): "
              f"{json.dumps(res['decoding_cost_incomplete_stages_records_only'])}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("cmd", choices=["protocol-freeze", "run", "analyze"])
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    sys.exit({"protocol-freeze": lambda: cmd_protocol_freeze(a.config, s3, cfg),
              "run": lambda: cmd_run(cfg, a.config, s3),
              "analyze": lambda: cmd_analyze(cfg, a.config, s3)}[a.cmd]())


if __name__ == "__main__":
    main()
