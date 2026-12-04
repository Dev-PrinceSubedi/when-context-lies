"""E10–E12 unified overnight pipeline (POST-HOC, exploratory). Protocol: docs/E10_PROTOCOL.md, frozen before any
decode. Everything frozen before (Step 4, extension ad56da62, overnight 621e22ed) is only read. New files:
data/step4/e10/.

  python3 run_e10.py --config config.yaml protocol-freeze
  python3 run_e10.py --config config.yaml run        # gate P -> E10a -> E10b -> E11 -> E10c -> analyze (resumable)
  python3 run_e10.py --config config.yaml analyze
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import yaml

import run_ext as rx
import run_overnight as ov
import run_step4 as r4
from gate1 import step3, step5, step4score as sc

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import ts_rules  # noqa: E402

E10 = r4.S4 / "e10"
CODE = ["run_e10.py", "docs/E10_PROTOCOL.md", "tools/ts_rules.py"]
OVN_FREEZE_SHA256 = "621e22ed45020da25550930a65c71bda7170145eecae4adae17bf1932e69eb21"
DECODE_BUDGET_H = 7.5                   # of the 8 h: no new decode after 7.5 h; analysis takes minutes
P, A = rx.PROMPTED, rx.ACCUM
SRC = ("none", P, A)
STAGES = ("E10a", "E10b", "E11", "E10c", "E10d")
E10D_TEMPS = ov.E8_TEMPS[:3]            # 0.2, 0.4, 0.6: enough for E8's L2 and L4 pools; same seeds as E8
STAGE_RUNS = {"E10a": [f"ab_{s}" for s in SRC], "E10b": ["ab_none_fb", f"ab_{P}_fb"],
              "E11": ["ab_none_fbn", f"ab_{P}_fbn"], "E10c": [f"b_{s}" for s in SRC],
              "E10d": [f"ab_u_s{i}" for i in range(1, len(E10D_TEMPS) + 1)]}
DEPENDS = {"E10b": ["E10a"], "E11": ["E10a", "E10b"], "E10d": ["E10a", "E10b"]}   # by COMPLETED status
ALL_RUNS = [n for v in STAGE_RUNS.values() for n in v]
REPRO_N = 10


class StageSkipped(SystemExit):
    """A stage's pre-specified proceed condition is not met: 'not run: <reason>'."""


@contextlib.contextmanager
def outdir():
    """run_overnight's run writer/loader, pointed at data/step4/e10 for the duration."""
    old = ov.OVN
    ov.OVN = E10
    try:
        yield
    finally:
        ov.OVN = old


@contextlib.contextmanager
def rules(fix_a: bool, fix_b: bool, nonfinite_retry: bool = False):
    import mlx_whisper.decoding as D
    old, old_nf = D.ApplyTimestampRules, rx.needs_fallback
    D.ApplyTimestampRules = ts_rules.make(fix_a, fix_b)
    if nonfinite_retry:
        rx.needs_fallback = lambda text, lp, ns: (not math.isfinite(lp)) or old_nf(text, lp, ns)
    try:
        yield
    finally:
        D.ApplyTimestampRules, rx.needs_fallback = old, old_nf


def rules_prov(fix_a, fix_b, nonfinite_retry=False) -> dict:
    return {"timestamp_rules": f"A{int(fix_a)}B{int(fix_b)}", "nonfinite_retry": nonfinite_retry,
            "ts_rules_sha256": step3.sha256(Path(__file__).resolve().parent / "tools" / "ts_rules.py")}


class FixedSP(ov.SP):
    def __init__(self, lock, fix_a, fix_b, shared, temperature=0.0):
        super().__init__(lock, "float16", temperature, shared)
        self.fix = (fix_a, fix_b)

    def provenance(self):
        return {**super().provenance(), **rules_prov(*self.fix)}

    def transcribe_full(self, wav, prompt):
        with rules(*self.fix):
            return super().transcribe_full(wav, prompt)


class FixedFB(ov.FB):
    def __init__(self, lock, fix_a, fix_b, shared, nonfinite_retry=False):
        super().__init__(lock, shared)
        self.fix, self.nfr = (fix_a, fix_b), nonfinite_retry

    def provenance(self):
        return {**super().provenance(), **rules_prov(*self.fix, self.nfr)}

    def transcribe_full(self, wav, prompt):
        with rules(*self.fix, self.nfr):
            return super().transcribe_full(wav, prompt)


# ---------------------------------------------------------------- freeze
def inputs(cfg_path, s3, cfg) -> dict:
    ov.check_ovn_frozen(cfg_path, s3, cfg)              # original + extension + overnight freezes still hold
    h = {"ovn/overnight_freeze.json": step3.sha256(ov.OVN / "overnight_freeze.json")}
    if h["ovn/overnight_freeze.json"] != OVN_FREEZE_SHA256:
        raise SystemExit("overnight_freeze.json is not the agreed overnight freeze 621e22ed…")
    for f in ("runs/manifest.json", "analysis/results.json", "scores/window_policy.csv", "status.json",
              "timing_subset.json"):
        h[f"ovn/{f}"] = step3.sha256(ov.OVN / f)
    for d in (ov.OVN / "runs", rx.EXT / "runs"):         # every earlier run file still matches its manifest
        man = json.loads((d / "manifest.json").read_text())["files"]
        for f, m in man.items():
            if step3.sha256(d / f) != m["sha256"]:
                raise SystemExit(f"{d / f} does not match its manifest")
    h["posthoc/diag_timestamp_rules.json"] = step3.sha256(S4p("analysis_posthoc/diag_timestamp_rules.json"))
    for c in CODE:
        h[f"e10/{c}"] = step3.sha256(Path(c))
    return h


def S4p(rel: str) -> Path:
    return r4.S4 / rel


def cmd_protocol_freeze(cfg_path, s3, cfg) -> int:
    dst = E10 / "e10_freeze.json"
    if dst.exists():
        raise SystemExit(f"{dst} exists — the E10 protocol is frozen")
    E10.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "sha256": inputs(cfg_path, s3, cfg)}, indent=1))
    dst.chmod(0o444)
    print(f"E10 protocol frozen: {dst} sha256 {step3.sha256(dst)}. Record this in EXPERIMENT_LOG.")
    return 0


def check_frozen(cfg_path, s3, cfg) -> None:
    p = E10 / "e10_freeze.json"
    if not p.exists():
        raise SystemExit("run `protocol-freeze` first (after both reviewers agree)")
    want, now = json.loads(p.read_text())["sha256"], inputs(cfg_path, s3, cfg)
    diff = sorted(k for k in set(want) | set(now) if want.get(k) != now.get(k))
    if diff:
        raise SystemExit(f"changed since the E10 freeze: {diff}")


# ---------------------------------------------------------------- gate P (in-run, no outcomes) and stages
def gate_p(s3, runs, shared=None, make_sp=None) -> dict:
    """Pre-specified: corrected decoders run, are deterministic, words spell the text, finite on the probe clip; the
    rule-patching mechanism itself is neutral (A0B0 reproduces the frozen probe and 3 frozen window outputs)."""
    ldir = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe"
    wav = ldir / "probe.wav"
    frozen_probe = json.loads((ldir / "probe.json").read_text())["runs"]
    hashes = json.loads(r4.HASHES.read_text())
    t1 = rx.tier1_keys(runs)
    lock = rx._lock(s3) if make_sp is None else None
    shared = shared or (ov.load(lock, "float16") if make_sp is None else None)
    mk = make_sp or (lambda a, b: FixedSP(lock, a, b, shared))
    same = lambda x, y: x["text"] == y["text"] and x["words"] == y["words"]  # noqa: E731
    chk = {}
    neutral = mk(False, False)
    chk["A0B0_reproduces_frozen_probe"] = same(neutral.transcribe_full(wav, ""), frozen_probe["none"])
    for i, k in enumerate([t1[0], t1[len(t1) // 2], t1[-1]]):
        w, _ = rx.window_wav(k, hashes)
        chk[f"A0B0_window{i}_{P}_reproduces_frozen"] = same(neutral.transcribe_full(w, runs[P][k]["prompt"]),
                                                            runs[P][k])
    for a, b in ((True, True), (False, True)):
        e = mk(a, b)
        x, y = e.transcribe_full(wav, ""), e.transcribe_full(wav, "")
        tag = f"A{int(a)}B{int(b)}"
        chk[f"{tag}_identical_twice"] = same(x, y)
        chk[f"{tag}_words_spell_text"] = all(sc.words_check(x["text"], x["words"]).values())
        chk[f"{tag}_finite_gt20_words"] = math.isfinite(x["avg_logprob"]) and len(x["words"]) > 20
    return chk


def stage_e10a(s3, runs, shared, make_sp=None):
    eng = (make_sp or (lambda: FixedSP(rx._lock(s3), True, True, shared)))()
    dec = r4.Decoder(eng, E10 / "cache_ab")
    t1 = rx.tier1_keys(runs)
    with outdir():
        for src in SRC:
            ov.ovn_run_policy(f"ab_{src}", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"]) for k in t1},
                              runs, dec)


def _fallback_runs(s3, runs, shared, tag, nonfinite_retry, make_fb=None, cache="cache_ab_fb"):
    t1 = rx.tier1_keys(runs)
    with outdir():
        d0 = ov.load_ovn_runs(t1, ["ab_none", f"ab_{P}"])[0]
        if len(d0) != 2:
            raise StageSkipped("not run: E10a single-pass runs unavailable")
        fdec = r4.Decoder((make_fb or (lambda: FixedFB(rx._lock(s3), True, True, shared, nonfinite_retry)))(),
                          E10 / cache)
        for src in ("none", P):
            fr = d0[f"ab_{src}"]
            reuse = {k: {**r, "policy": f"ab_{src}"} for k, r in fr.items()
                     if math.isfinite(float(r.get("avg_logprob", 0.0))) or not nonfinite_retry
                     if not rx.needs_fallback(r["text"], float(r.get("avg_logprob", 0.0)),
                                              float(r.get("no_speech_prob", 0.0)))}
            ov.ovn_run_policy(f"ab_{src}_{tag}", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"])
                                                  for k in t1}, runs, fdec, reuse=reuse,
                              t0_ref={k: r["text"] for k, r in fr.items()})


def stage_e10b(s3, runs, shared, make_fb=None, make_sp=None):
    _fallback_runs(s3, runs, shared, "fb", False, make_fb)
    t1 = rx.tier1_keys(runs)
    hashes = json.loads(r4.HASHES.read_text())
    with outdir():
        stored = ov.load_ovn_runs(t1, ["ab_none", f"ab_{P}_fb"])[0]
    sp = (make_sp or (lambda: FixedSP(rx._lock(s3), True, True, shared)))()
    fb = (make_fb or (lambda: FixedFB(rx._lock(s3), True, True, shared, False)))()
    out = []
    for k in t1[:REPRO_N]:                           # fresh decodes, not from cache: reproducibility + wall-clock
        ov.budget_check()
        wav, _ = rx.window_wav(k, hashes)
        a, c = sp.transcribe_full(wav, ""), fb.transcribe_full(wav, runs[P][k]["prompt"])
        s_a, s_c = stored["ab_none"][k], stored[f"ab_{P}_fb"][k]
        out.append({"window": f"{k[0]}/{k[1]}", "ab_none_reproduces": a["text"] == s_a["text"]
                    and a["words"] == s_a["words"],
                    "ab_active_fb_reproduces": c["text"] == s_c["text"] and c["words"] == s_c["words"],
                    "ab_active_fb_attempts_fresh": c["attempts"],
                    "sampled_retry_fresh": c["attempts"] > 1, "sampled_retry_stored": ov.passes(s_c) > 1,
                    "ab_active_fb_attempts_stored": ov.passes(s_c) if not s_c.get("reused_output") else 1,
                    "ab_none_seconds": a["seconds"], "ab_active_fb_seconds": c["seconds"]})
    (E10 / "repro_subset.json").write_text(json.dumps(out, indent=1))
    rs = [r for r in out if r["sampled_retry_fresh"] or r["sampled_retry_stored"]]
    print(f"E10b reproducibility subset: {sum(r['ab_none_reproduces'] for r in out)}/{len(out)} greedy, "
          f"{sum(r['ab_active_fb_reproduces'] for r in out)}/{len(out)} fallback reproduce stored outputs; windows "
          f"with a sampled retry {len(rs)}, of which reproduce {sum(r['ab_active_fb_reproduces'] for r in rs)}",
          flush=True)


def stage_e11(s3, runs, shared, make_fb=None):
    """Pre-specified proceed condition: at least one non-finite average log-prob remains in the corrected runs."""
    t1 = rx.tier1_keys(runs)
    with outdir():
        got = ov.load_ovn_runs(t1, STAGE_RUNS["E10a"] + STAGE_RUNS["E10b"])[0]
    if len(got) < 5:
        raise StageSkipped("not run: E10a/E10b incomplete")
    n = sum(len(ov.nonfinite(rows)) for rows in got.values())
    if n == 0:
        raise StageSkipped("not run: no non-finite output remains under the corrected decoder (pre-specified)")
    _fallback_runs(s3, runs, shared, "fbn", True, make_fb, cache="cache_ab_fbn")


def stage_e10c(s3, runs, shared, make_sp=None):
    eng = (make_sp or (lambda: FixedSP(rx._lock(s3), False, True, shared)))()
    dec = r4.Decoder(eng, E10 / "cache_b")
    t1 = rx.tier1_keys(runs)
    with outdir():
        for src in SRC:
            ov.ovn_run_policy(f"b_{src}", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"]) for k in t1},
                              runs, dec)


def stage_e10d(s3, runs, shared, make_sp=None):
    """E8's unprompted samples repeated under the corrected (AB) rules: same temperatures, same audio-hash seeds."""
    t1 = rx.tier1_keys(runs)
    with outdir():
        for i, t in enumerate(E10D_TEMPS, 1):
            eng = (make_sp or (lambda T: FixedSP(rx._lock(s3), True, True, shared, T)))(t)
            ov.ovn_run_policy(f"ab_u_s{i}", {k: ("", []) for k in t1}, runs, r4.Decoder(eng, E10 / "cache_ab_e8"))


def cmd_run(cfg, cfg_path, s3, check=True, stage_fns=None, gate_fn=None, analyze=True, now=time.time) -> int:
    """Final statuses are never retried; 'running' resumes from the cache; global integrity failures abort.
    E12 is not run (decided at the freeze; docs/E10_PROTOCOL.md)."""
    if check:
        check_frozen(cfg_path, s3, cfg)
    runs = rx.frozen_runs(s3)
    E10.mkdir(parents=True, exist_ok=True)
    status_p = E10 / "status.json"
    status = json.loads(status_p.read_text()) if status_p.exists() else {}
    status.setdefault("run_started_epoch", now())
    status["E12"] = "not run: by design (comparability with MLX large-v3 cannot be verified before the freeze)"
    ov.DEADLINE = status["run_started_epoch"] + DECODE_BUDGET_H * 3600
    status["decode_deadline_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ov.DEADLINE))

    def save():
        status_p.write_text(json.dumps(status, indent=1))
    shared = None
    if stage_fns is None:
        shared = ov.load(rx._lock(s3), "float16")
    fns = stage_fns or {"E10a": lambda: stage_e10a(s3, runs, shared), "E10b": lambda: stage_e10b(s3, runs, shared),
                        "E11": lambda: stage_e11(s3, runs, shared), "E10c": lambda: stage_e10c(s3, runs, shared),
                        "E10d": lambda: stage_e10d(s3, runs, shared)}
    try:
        if "gate_P" not in status:
            chk = (gate_fn or (lambda: gate_p(s3, runs, shared)))()
            status["gate_P"] = {"passed": all(chk.values()), "checks": chk}
            save()
            print(f"gate P: {json.dumps(status['gate_P'])}", flush=True)
        for st in STAGES:
            if status.get(st, "running") != "running":
                print(f"{st}: {status[st]} (final; not retried)", flush=True)
                continue
            unmet = [d for d in DEPENDS.get(st, []) if not str(status.get(d, "")).startswith("complete")]
            if not status["gate_P"]["passed"]:
                status[st] = "not run: gate P failed"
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
                    fns[st]()
                    status[st] = f"complete ({(time.time() - t) / 3600:.2f} h in the last session)"
                except StageSkipped as e:
                    status[st] = str(e)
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
        return cmd_analyze(cfg, cfg_path, s3, check=check)
    return 0


# ---------------------------------------------------------------- analysis
def cmd_analyze(cfg, cfg_path, s3, get_events=r4.default_events, check=True, n_boot=None) -> int:
    if check:
        check_frozen(cfg_path, s3, cfg)
    runs = rx.frozen_runs(s3)
    t1 = rx.tier1_keys(runs)
    ext, _, _ = rx.load_ext_runs(t1)
    with outdir():
        new, man, missing = ov.load_ovn_runs(t1, ALL_RUNS)
    status = json.loads((E10 / "status.json").read_text()) if (E10 / "status.json").exists() else {}
    for st, names in STAGE_RUNS.items():
        if not str(status.get(st, "")).startswith("complete"):
            for n in names:
                if new.pop(n, None) is not None:
                    missing.append(f"{n} (stage {st}: {status.get(st, 'no status')})")
    pols = {p: {k: runs[p][k] for k in t1} for p in SRC}
    pols.update({p: ext[p] for p in ("none_fb", f"{P}_fb")})
    pols.update(new)
    parts = {p: [p] for p in pols}
    pas = {p: {k: ov.passes(r) for k, r in rows.items()} for p, rows in pols.items()}
    gates = {}

    def gate(name, u, pr):
        if u in pols and pr in pols:
            ch, fell = {}, 0
            for k in t1:
                c, f = rx.gate_g2(pols[pr][k], pols[u][k])
                ch[k], fell = c, fell + f
            pols[name], parts[name] = ch, [u, pr]
            pas[name] = {k: pas[u][k] + pas[pr][k] for k in t1}
            gates[name] = {"windows_using_unprompted": fell, "windows": len(t1),
                           "equal_word_count_ties": sum(len(pols[u][k]["words"]) == len(pols[pr][k]["words"])
                                                        for k in t1)}
    gate("gate_g2_fb", "none_fb", f"{P}_fb")
    gate("gate_g2_fb_ab", "ab_none_fb", f"ab_{P}_fb")
    gate("gate_g2_d0_ab", "ab_none", f"ab_{P}")
    gate("gate_g2_fbn_ab", "ab_none_fbn", f"ab_{P}_fbn")
    sel_freq = {}
    for k_ in (2, 4):                                   # E8's L2 / L4 (and Lt, P, C) under the corrected decoder
        pool = ["ab_none_fb"] + [f"ab_u_s{i}" for i in range(1, k_)]
        if all(p in pols for p in pool):
            for rule in ("L", "Lt", "P", "C"):
                name = f"ab_e8_{rule}{k_}"
                idx = {k: ov.select([pols[p][k] for p in pool], rule) for k in t1}
                pols[name], parts[name] = {k: pols[pool[idx[k]]][k] for k in t1}, pool
                pas[name] = {k: sum(pas[p][k] for p in pool) for k in t1}
                sel_freq[name] = dict(Counter(pool[i] for i in idx.values()))
    win, ent = rx.score_rows(pols, cfg, s3, get_events)
    sdir = E10 / "scores"
    sdir.mkdir(parents=True, exist_ok=True)
    step3._rewrite(sdir / "window_policy.csv", list(win[0]), win)
    step3._rewrite(sdir / "window_entity.csv", list(ent[0]), ent)
    ref = {(r["policy"], r["broadcast"], int(r["window_index"])): r
           for f in (r4.S4 / "scores" / "window_policy.csv", rx.EXT / "scores" / "window_policy.csv")
           for r in step3._rows(f)}
    for r in win:
        f = ref.get((r["policy"], r["broadcast"], r["window_index"]))
        if r["policy"] in (*SRC, "none_fb", f"{P}_fb", "gate_g2_fb") and (
                f is None or any(int(f[x]) != int(r[x]) for x in ("ref", "matched", "unsupported"))):
            raise SystemExit(f"re-scoring {r['policy']} does not reproduce its earlier scores — stop")
    keys, info, by_p = step5.load_windows(sdir / "window_policy.csv")
    M = step5.multiplicities(keys, info, n_boot or step5.N_BOOT)
    one = np.ones(len(keys))
    bad = {p: set().union(*(ov.nonfinite(pols[q]) for q in parts[p])) for p in pols}
    Rk = [k for k in keys if info[k]["stratum"] == "R"]
    Zk = [k for k in keys if info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"])]

    def est(excl=frozenset()):
        E = step5.Estimator(keys, info, by_p)
        E.dom = np.array([k not in excl for k in keys], float)
        return E
    E0 = est()

    def con(pp, sign, zone=False):
        if not set(pp) <= set(by_p):
            return None
        excl = set().union(*(bad[p] for p in pp))
        out = {}
        for label, E in (("original", E0), ("nonfinite_excluded", est(excl))):
            out[label] = {m: step5.summarize(sum(s * f(p, one, zone) for p, s in zip(pp, sign)),
                                             sum(s * f(p, M, zone) for p, s in zip(pp, sign)))
                          for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall))}
        pool = Zk if zone else Rk
        out["nonfinite_excluded"]["excluded_windows"] = f"{sum(k in excl for k in pool)}/{len(pool)}"
        return out

    def c2(a, b, zone=False):
        return con([a, b], [1, -1], zone)

    def did(a, b, c, d, zone=False):
        return con([a, b, c, d], [1, -1, -1, 1], zone)
    C = {"E10 P10a [primary] ab_active_only - ab_none (R)": c2(f"ab_{P}", "ab_none"),
         "E10 DiD10a [primary] (ab_active_only - ab_none) - (active_only - none) (R)":
             did(f"ab_{P}", "ab_none", P, "none"),
         "E10 P10b ab_accumulate_60m - ab_active_only (zone)": c2(f"ab_{A}", f"ab_{P}", True),
         "E10 DiD10b (ab_accumulate_60m - ab_active_only) - (accumulate_60m - active_only) (zone)":
             did(f"ab_{A}", f"ab_{P}", A, P, True),
         "E10 decoder effect, no prompt: ab_none - none (R)": c2("ab_none", "none"),
         "E10 decoder effect, active prompt: ab_active_only - active_only (R)": c2(f"ab_{P}", P),
         "E10 decoder effect, stale list: ab_accumulate_60m - accumulate_60m (R)": c2(f"ab_{A}", A),
         "E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R)":
             c2("gate_g2_fb_ab", "ab_none_fb"),
         "E10b X1f corrected: ab_active_only_fb - ab_none_fb (R)": c2(f"ab_{P}_fb", "ab_none_fb"),
         "E10b fallback effect corrected: ab_active_only_fb - ab_active_only (R)": c2(f"ab_{P}_fb", f"ab_{P}"),
         "E10b fallback effect corrected, no prompt: ab_none_fb - ab_none (R)": c2("ab_none_fb", "ab_none"),
         "E10b corrected vs original mitigation: gate_g2_fb_ab - gate_g2_fb (R)": c2("gate_g2_fb_ab", "gate_g2_fb"),
         "E11 non-finite-aware vs plain corrected fallback, mitigation: gate_g2_fbn_ab - gate_g2_fb_ab (R)":
             c2("gate_g2_fbn_ab", "gate_g2_fb_ab"),
         "E11 non-finite-aware vs plain corrected fallback, active: ab_active_only_fbn - ab_active_only_fb (R)":
             c2(f"ab_{P}_fbn", f"ab_{P}_fb"),
         "E10c P10c (fix B only) b_active_only - b_none (R)": c2(f"b_{P}", "b_none"),
         "E10c fix A effect, active prompt: ab_active_only - b_active_only (R)": c2(f"ab_{P}", f"b_{P}"),
         "E10c fix A effect, no prompt: ab_none - b_none (R)": c2("ab_none", "b_none"),
         "E10c P10c-stale (fix B only) b_accumulate_60m - b_active_only (zone)": c2(f"b_{A}", f"b_{P}", True),
         "E10c fix A effect, stale list: ab_accumulate_60m - b_accumulate_60m (R)": c2(f"ab_{A}", f"b_{A}"),
         "E10c fix A x stale list: (ab_accumulate_60m - ab_active_only) - (b_accumulate_60m - b_active_only) (zone)":
             did(f"ab_{A}", f"ab_{P}", f"b_{A}", f"b_{P}", True),
         "E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R)": c2("gate_g2_fb_ab", "ab_e8_L2"),
         "E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R)": c2("gate_g2_fb_ab", "ab_e8_L4"),
         "E10d tie-matched, corrected: gate_g2_fb_ab - ab_e8_Lt2 (R)": c2("gate_g2_fb_ab", "ab_e8_Lt2"),
         "E10d tie-matched, corrected: gate_g2_fb_ab - ab_e8_Lt4 (R)": c2("gate_g2_fb_ab", "ab_e8_Lt4"),
         "E10d other rules, corrected: gate_g2_fb_ab - ab_e8_P4 (R)": c2("gate_g2_fb_ab", "ab_e8_P4"),
         "E10d other rules, corrected: gate_g2_fb_ab - ab_e8_C4 (R)": c2("gate_g2_fb_ab", "ab_e8_C4"),
         "E10d compute alone, corrected: ab_e8_L2 - ab_none_fb (R)": c2("ab_e8_L2", "ab_none_fb"),
         "E10d compute alone, corrected: ab_e8_L4 - ab_none_fb (R)": c2("ab_e8_L4", "ab_none_fb")}
    wrow = {}
    for r in win:
        wrow.setdefault(r["policy"], []).append(r)
    desc = {p: {"words_per_window": round(float(np.mean([r["words"] for r in wrow[p]])), 2),
                "low_logprob_windows": int(sum(r["low_logprob"] for r in wrow[p])),
                "nonfinite_any_constituent": len(bad[p]),
                "model_passes_per_window": round(float(np.mean(list(pas[p].values()))), 3),
                "model_passes_per_window_R": round(float(np.mean([pas[p][k] for k in Rk])), 3)} for p in pols}
    repro = json.loads((E10 / "repro_subset.json").read_text()) if (E10 / "repro_subset.json").exists() else []
    res = {"note": "POST-HOC E10 pipeline (docs/E10_PROTOCOL.md); frozen estimators and bootstrap",
           "not_run_or_failed": missing, "status": status,
           "contrasts": {k: v for k, v in C.items() if v}, "contrasts_not_available": [k for k, v in C.items() if not v],
           "levels_R": {p: {"unsupported_per_hour": step5.summarize(E0.rate(p, one), E0.rate(p, M)),
                            "recall": step5.summarize(E0.recall(p, one), E0.recall(p, M))} for p in sorted(by_p)},
           "gates": gates, "descriptives": desc,
           "e8_selection_frequency": sel_freq,
           "repro_subset": {"windows": len(repro), "greedy_reproduces": sum(r["ab_none_reproduces"] for r in repro),
                            "fallback_reproduces": sum(r["ab_active_fb_reproduces"] for r in repro),
                            "windows_with_sampled_retry": sum(r["sampled_retry_fresh"] or r["sampled_retry_stored"]
                                                              for r in repro),
                            "sampled_retry_windows_reproducing": sum(
                                r["ab_active_fb_reproduces"] for r in repro
                                if r["sampled_retry_fresh"] or r["sampled_retry_stored"]),
                            "mean_seconds_ab_none": round(float(np.mean([r["ab_none_seconds"] for r in repro])), 2)
                            if repro else None,
                            "mean_seconds_ab_active_fb": round(float(np.mean([r["ab_active_fb_seconds"]
                                                                              for r in repro])), 2) if repro else None},
           "decoding_cost": {f: {k: m[k] for k in ("top_level_decode_calls", "cached", "reused", "model_passes",
                                                    "decode_seconds_recorded")} for f, m in man["files"].items()}}
    adir = E10 / "analysis"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "results.json").write_text(json.dumps(res, indent=1))
    print("\nE10 PIPELINE RESULTS (post-hoc; frozen estimators; 95% block-bootstrap CI; aggregates only)")
    print(f"not run / failed: {missing or 'none'}\nstatus: {json.dumps(status)}\n")
    for name, c in res["contrasts"].items():
        o, x = c["original"], c["nonfinite_excluded"]
        print(f"  {name}\n      recall {o['recall']['estimate']} {o['recall']['ci95']}   unsupported/h "
              f"{o['unsupported_per_hour']['estimate']} {o['unsupported_per_hour']['ci95']}\n      non-finite excluded "
              f"({x['excluded_windows']}): recall {x['recall']['estimate']} {x['recall']['ci95']}   unsupported/h "
              f"{x['unsupported_per_hour']['estimate']} {x['unsupported_per_hour']['ci95']}")
    print("\nlevels (R):")
    for p, d in res["levels_R"].items():
        print(f"  {p:20s} recall {d['recall']['estimate']} {d['recall']['ci95']}   unsupported/h "
              f"{d['unsupported_per_hour']['estimate']} {d['unsupported_per_hour']['ci95']}   " + json.dumps(desc[p]))
    print("\nH10a non-finite windows (any constituent): " + ", ".join(
        f"{p} {desc[p]['nonfinite_any_constituent']}" for p in (*SRC, *(f'ab_{s}' for s in SRC), *(f'b_{s}' for s in SRC))
        if p in desc))
    print(f"\ngates: {json.dumps(gates)}\nE10d selection frequency: {json.dumps(sel_freq)}")
    print(f"reproducibility subset: {json.dumps(res['repro_subset'])}")
    print(f"decoding cost: {json.dumps(res['decoding_cost'])}")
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
