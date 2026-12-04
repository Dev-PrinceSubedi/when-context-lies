"""READ-ONLY integrity verification + evidence registry (aggregates only; no transcript text; decodes nothing).

1. Integrity: every freeze still matches what it froze (original Step 4 -> extension ad56da62 -> overnight 621e22ed ->
   E10 43f87a0f, chained through run_e10.check_frozen), and every run file of the extension, overnight and E10 runs
   still matches its manifest. Any failure stops the tool (exit 1) before anything is written.
2. Registry: every pre-specified contrast and every policy level from each analysis, with its source file and that
   file's sha256, plus a short curated list of the report's key numbers pointing into it.
   -> data/step4/evidence/evidence_registry.json and evidence_registry.md

  python3 tools/build_evidence.py --config config.yaml
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_e10 as e10  # noqa: E402
import run_ext as rx  # noqa: E402
import run_overnight as ov  # noqa: E402
import run_step4 as r4  # noqa: E402
from gate1 import step3  # noqa: E402

S4 = r4.S4
E10_FREEZE_SHA256 = "43f87a0f7eb00641b555dd92243a4661da67c75e8bec9a56ad88fe78e88ba90f"   # recorded in the run log
SOURCES = {"step4": ("Step 4 frozen pre-specified analysis (P1 primary exploratory, R0 manipulation check, S1 stale "
                     "lists), original 0.4.3 decoder", "analysis/results.json"),
           "ext": ("extension (E1–E6, E2b, E4), mlx-whisper 0.4.3 rules", "ext/analysis/results.json"),
           "ovn": ("overnight (E7 fp32, E8 compute baselines, E9 turbo), 0.4.3 rules", "overnight/analysis/results.json"),
           "e10": ("E10 corrected timestamp rules (AB = OpenAI reference; B = fix B only)", "e10/analysis/results.json"),
           "nan": ("post-hoc non-finite sensitivity, frozen primaries", "analysis_posthoc/nan_sensitivity.json"),
           "nanx": ("post-hoc non-finite sensitivity, extension", "analysis_posthoc/nan_sensitivity_ext.json"),
           "diag": ("decoder diagnostic (structure only)", "analysis_posthoc/diag_timestamp_rules.json"),
           "final": ("final round (E15 corrected turbo, E16 stale vs overload, E18 latency), corrected rules",
                     "final/analysis/results.json"),
           "e17": ("E17 blind-first check (20 windows, descriptive)", "evidence/e17_blind.json"),
           "e17n1": ("E17 post-hoc: A blind-pass provenance coverage; B N1 reference-independent typing "
                     "(read-only, descriptive)", "evidence/e17_blind_n1.json")}
P = rx.PROMPTED

# (id, claim in words, source, contrast name) — the report's key numbers; recall unless the id says otherwise
KEY = [
    ("K1", "Active warnings vs no context, original 0.4.3 decoder (R0)", "ext",
     "REF frozen R0 active_only - none (R), recomputed"),
    ("K2", "Active warnings vs no context, fix B only", "e10", "E10c P10c (fix B only) b_active_only - b_none (R)"),
    ("K3", "Active warnings vs no context, corrected decoder (P10a, primary)", "e10",
     "E10 P10a [primary] ab_active_only - ab_none (R)"),
    ("K4", "Decoder x prompt DiD (DiD10a, primary)", "e10",
     "E10 DiD10a [primary] (ab_active_only - ab_none) - (active_only - none) (R)"),
    ("K5", "Stale list vs active list, original (S1, zone)", "ext",
     "REF frozen S1 accumulate_60m - active_only (zone), recomputed"),
    ("K6", "Stale list vs active list, corrected (P10b, zone)", "e10", "E10 P10b ab_accumulate_60m - ab_active_only (zone)"),
    ("K7", "G2 mitigation vs fallback baseline, original", "ext", "E4 gate_g2_fb - none_fb (R)"),
    ("K8", "G2 mitigation vs fallback baseline, corrected (H10c, primary)", "e10",
     "E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R)"),
    ("K9", "G2 vs 2-candidate unprompted baseline, original (E8)", "ovn",
     "E8 [primary] candidate-matched: gate_g2_fb - e8_L2 (R)"),
    ("K10", "G2 vs 4-candidate unprompted baseline, original (E8)", "ovn",
     "E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R)"),
    ("K11", "G2 vs 2-candidate unprompted baseline, corrected (E10d)", "e10",
     "E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R)"),
    ("K12", "G2 vs 4-candidate unprompted baseline, corrected (E10d)", "e10",
     "E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R)"),
    ("K13", "Decoder correction effect with active prompt (unsupported/h also rises)", "e10",
     "E10 decoder effect, active prompt: ab_active_only - active_only (R)"),
    ("K14", "Decoder correction effect with stale list (unsupported/h also rises)", "e10",
     "E10 decoder effect, stale list: ab_accumulate_60m - accumulate_60m (R)"),
    ("K15", "FP32 vs FP16 precision x prompt DiD (E7, 0.4.3)", "ovn",
     "E7 DiD7a [primary] precision x prompt: (fp32_active_only - fp32_none) - (active_only - none) (R)"),
    ("K16", "Turbo: active vs no context (E9, 0.4.3)", "ovn", "E9 P9a [primary] turbo_active_only - turbo_none (R)"),
    ("K17", "Turbo: G2 mitigation (E9, 0.4.3)", "ovn",
     "E9 mitigation replication: gate_g2_fb_turbo - turbo_none_fb (R)"),
    ("K18", "Irrelevant matched names vs no context (E3, 0.4.3)", "ext", "E3 X2a irrelevant_d0 - none (R)"),
    ("K19", "Turbo G2 mitigation, corrected decoder (E15, primary)", "final",
     "E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - turbo_ab_none_fb (R)"),
    ("K20", "Turbo stale list vs active list, corrected decoder (E15, primary, zone)", "final",
     "E15 [primary] turbo stale list, corrected: turbo_ab_accumulate_60m - turbo_ab_active_only (zone)"),
    ("K21", "Stale names vs matched distractors, well-matched eligible zone windows (E16, primary)", "final",
     "E16 [primary] stale vs matched distractors, well-matched eligible zone windows: ab_accumulate_60m - "
     "ab_active_plus_distractors (zone)"),
]


P_, A_ = rx.PROMPTED, rx.ACCUM
# independent re-definition of every key contrast: (scores of source, [(policy, sign)], zone)
KEYDEF = {
    "K1": ("ext", [(P_, 1), ("none", -1)], False), "K2": ("e10", [(f"b_{P_}", 1), ("b_none", -1)], False),
    "K3": ("e10", [(f"ab_{P_}", 1), ("ab_none", -1)], False),
    "K4": ("e10", [(f"ab_{P_}", 1), ("ab_none", -1), (P_, -1), ("none", 1)], False),
    "K5": ("ext", [(A_, 1), (P_, -1)], True), "K6": ("e10", [(f"ab_{A_}", 1), (f"ab_{P_}", -1)], True),
    "K7": ("ext", [("gate_g2_fb", 1), ("none_fb", -1)], False),
    "K8": ("e10", [("gate_g2_fb_ab", 1), ("ab_none_fb", -1)], False),
    "K9": ("ovn", [("gate_g2_fb", 1), ("e8_L2", -1)], False), "K10": ("ovn", [("gate_g2_fb", 1), ("e8_L4", -1)], False),
    "K11": ("e10", [("gate_g2_fb_ab", 1), ("ab_e8_L2", -1)], False),
    "K12": ("e10", [("gate_g2_fb_ab", 1), ("ab_e8_L4", -1)], False),
    "K13": ("e10", [(f"ab_{P_}", 1), (P_, -1)], False), "K14": ("e10", [(f"ab_{A_}", 1), (A_, -1)], False),
    "K15": ("ovn", [(f"fp32_{P_}", 1), ("fp32_none", -1), (P_, -1), ("none", 1)], False),
    "K16": ("ovn", [(f"turbo_{P_}", 1), ("turbo_none", -1)], False),
    "K17": ("ovn", [("gate_g2_fb_turbo", 1), ("turbo_none_fb", -1)], False),
    "K18": ("ext", [("irrelevant_d0", 1), ("none", -1)], False),
    "K19": ("final", [("gate_g2_fb_turbo_ab", 1), ("turbo_ab_none_fb", -1)], False),
    "K20": ("final", [(f"turbo_ab_{A_}", 1), (f"turbo_ab_{P_}", -1)], True),
    "K21": ("final", [(f"ab_{A_}", 1), (f"ab_{P_}_plus_distractors", -1)], True, "e16_well_zone")}
SCORES = {"ext": lambda: rx.EXT / "scores" / "window_policy.csv", "ovn": lambda: ov.OVN / "scores" / "window_policy.csv",
          "e10": lambda: e10.E10 / "scores" / "window_policy.csv",
          "final": lambda: S4 / "final" / "scores" / "window_policy.csv"}


def crosscheck_key(reg: dict, n_boot=None, tol=1.5e-4) -> dict:
    """Recompute every key contrast from the saved scores of its own analysis (frozen estimator, same replicates),
    independently of the analysis code that saved it, and compare with the saved numbers (tolerance: rounding)."""
    import numpy as np
    from gate1 import step5
    cache, worst, bad = {}, 0.0, []
    for r in reg["key"]:
        src, terms, zone, *dom = KEYDEF[r["id"]]
        if src not in cache:
            keys, info, by_p = step5.load_windows(SCORES[src]())
            cache[src] = (keys, info, by_p, step5.multiplicities(keys, info, n_boot or step5.N_BOOT),
                          np.ones(len(keys)))
        keys, info, by_p, M, one = cache[src]
        E = step5.Estimator(keys, info, by_p)
        if dom == ["e16_well_zone"]:            # the E16 primary domain, rebuilt from the saved prompt report
            rep16 = json.loads((S4 / "final" / "e16_prompts.json").read_text())
            E.dom = np.array([rep16.get(f"{k[0]}/{k[1]}", {}).get("eligible", False)
                              and rep16[f"{k[0]}/{k[1]}"].get("well_matched", False)
                              and (info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"]))
                              for k in keys], float)
        for m, f in (("recall", E.recall), ("unsupported_per_hour", E.rate)):
            got = step5.summarize(sum(s * f(p, one, zone) for p, s in terms), sum(s * f(p, M, zone) for p, s in terms))
            want = r[m]
            dev = max(abs(got["estimate"] - want["estimate"]), *(abs(a - b) for a, b in zip(got["ci95"], want["ci95"])))
            worst = max(worst, dev)
            if dev > tol:
                bad.append(f"{r['id']}/{m}: saved {want} recomputed {got}")
    if bad:
        raise SystemExit("key contrasts do not recompute from the saved scores: " + "; ".join(bad))
    return {"key_contrasts": len(reg["key"]), "max_abs_deviation": worst}


def metric(c: dict) -> dict:
    """ext contrasts are {metric: {...}}; overnight/E10 are {"original": {metric}, "nonfinite_excluded": {...}}."""
    return c["original"] if "original" in c else c


def prespecified(res: dict) -> dict:
    """Read the frozen Step 4 results as written (no recomputation): P1, R0 and S1 of the primary variant, plus the
    pre-specified P1 sensitivity variants."""
    v = res["variants"]["primary"]
    rows = [{"id": "P1 (primary exploratory)", "contrast": "history_aware − active_only", "domain": "R",
             **v["P1_history_minus_active"]},
            {"id": "R0 (manipulation check)", "contrast": "active_only − none", "domain": "R",
             **v["R0_active_minus_none"]}]
    rows += [{"id": "S1", "contrast": f"{p} − active_only", "domain": "zone", **x}
             for p, x in v["S1_stale_minus_active_in_zone"].items()]
    return {"note": "read from the frozen Step 4 analysis file as written; not recomputed", "primary": rows,
            "p1_variants": {n: x["P1_history_minus_active"] for n, x in res["variants"].items() if n != "primary"}}


def fmt(m: dict | None, scale: float = 1.0, nd: int = 3) -> str:
    if not m or m.get("estimate") is None:
        return "—"
    if not m.get("ci95") or None in m["ci95"]:
        return f"{m['estimate'] * scale:+.{nd}f} [CI n/a]"
    lo, hi = m["ci95"]
    return f"{m['estimate'] * scale:+.{nd}f} [{lo * scale:+.{nd}f}, {hi * scale:+.{nd}f}]"


def integrity(cfg_path, s3, cfg) -> dict:
    if step3.sha256(e10.E10 / "e10_freeze.json") != E10_FREEZE_SHA256:
        raise SystemExit("e10_freeze.json is not the freeze recorded in the run log (43f87a0f…)")
    e10.check_frozen(cfg_path, s3, cfg)                 # chains: original, extension, overnight, E10 inputs
    out = {}
    for d in (S4 / "runs", rx.EXT / "runs", ov.OVN / "runs", e10.E10 / "runs"):   # Step 4 run files included
        man = json.loads((d / "manifest.json").read_text())["files"]
        bad = [f for f, m in man.items() if step3.sha256(d / f) != m["sha256"]]
        if bad:
            raise SystemExit(f"run files differ from their manifest in {d}: {bad}")
        out[str(d)] = len(man)
    for name in ("ext/ext_freeze.json", "overnight/overnight_freeze.json", "e10/e10_freeze.json"):
        out[name] = step3.sha256(S4 / name)
    if (S4 / "final" / "final_freeze.json").exists():
        import run_final as fin
        fin.check_frozen(cfg_path, s3, cfg)
        d = S4 / "final" / "runs"
        if (d / "manifest.json").exists():
            man = json.loads((d / "manifest.json").read_text())["files"]
            bad = [f for f, m in man.items() if step3.sha256(d / f) != m["sha256"]]
            if bad:
                raise SystemExit(f"run files differ from their manifest in {d}: {bad}")
            out[str(d)] = len(man)
        out["final/final_freeze.json"] = step3.sha256(S4 / "final" / "final_freeze.json")
    return out


def crosscheck_e10(n_boot=None) -> dict:
    """Re-estimate every E10 policy level from the saved E10 scores (frozen estimator, same replicates) and require
    exact equality with e10/analysis/results.json."""
    import numpy as np
    from gate1 import step5
    keys, info, by_p = step5.load_windows(e10.E10 / "scores" / "window_policy.csv")
    M = step5.multiplicities(keys, info, n_boot or step5.N_BOOT)
    one = np.ones(len(keys))
    E = step5.Estimator(keys, info, by_p)
    saved = json.loads((e10.E10 / "analysis" / "results.json").read_text())["levels_R"]
    bad = []
    for p, lv in saved.items():
        for m, f in (("recall", E.recall), ("unsupported_per_hour", E.rate)):
            if step5.summarize(f(p, one), f(p, M)) != lv[m]:
                bad.append(f"{p}/{m}")
    if bad:
        raise SystemExit(f"E10 levels do not re-estimate from the saved scores: {bad}")
    return {"policies": len(saved), "equal": True}


def weighted_passes() -> dict:
    """Model passes per window on R, design-weighted (1/pi) — the same weighting for every policy."""
    import csv
    with open(e10.E10 / "scores" / "window_policy.csv", newline="") as f:
        info = {(r["broadcast"], int(r["window_index"])): (r["stratum"], float(r["pi_R_fallback"]))
                for r in csv.DictReader(f)}
    R = [k for k, (st, _) in info.items() if st == "R"]
    w = {k: 1 / info[k][1] for k in R}
    runs = {}
    for d in (e10.E10 / "runs", rx.EXT / "runs"):
        for f in d.glob("*.jsonl"):
            runs.setdefault(f.stem, {(r["broadcast"], int(r["window_index"])): ov.passes(r)
                                     for r in map(json.loads, f.read_text().splitlines())})
    comb = {"gate_g2_fb_ab": ["ab_none_fb", f"ab_{P}_fb"], "gate_g2_fb": ["none_fb", f"{P}_fb"],
            **{f"ab_e8_{rule}{k}": ["ab_none_fb"] + [f"ab_u_s{i}" for i in range(1, k)]
               for rule in ("L", "Lt", "P", "C") for k in (2, 4)}}
    out = {}
    for p in [*runs, *comb]:
        parts = comb.get(p, [p])
        if all(q in runs for q in parts) and all(k in runs[q] for q in parts for k in R):
            out[p] = round(sum(w[k] * sum(runs[q][k] for q in parts) for k in R) / sum(w.values()), 3)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    checks = integrity(a.config, s3, cfg)
    print("INTEGRITY OK: all freezes hold (E10 freeze = recorded 43f87a0f…); Step 4, extension, overnight and E10 run "
          "files match their manifests: " + json.dumps(checks))
    checks["e10_levels_reestimated_from_saved_scores"] = crosscheck_e10()
    print("CROSS-CHECK OK: every E10 policy level re-estimates exactly from the saved E10 scores")
    src, data = {}, {}
    for k, (desc, rel) in SOURCES.items():
        p = S4 / rel
        if p.exists():
            data[k] = json.loads(p.read_text())
            src[k] = {"description": desc, "path": str(p), "sha256": step3.sha256(p)}
    reg = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "integrity": checks,
           "sources": src, "key": [], "contrasts": {}, "levels_R": {}, "descriptives": {}, "missing": []}
    for k in ("ext", "ovn", "e10", "final"):
        if k in data:
            reg["contrasts"][k] = data[k].get("contrasts", {})
            reg["levels_R"][k] = data[k].get("levels_R", {})
            reg["descriptives"][k] = data[k].get("descriptives", {})
    reg["passes_R_weighted"] = weighted_passes()
    e13 = S4 / "evidence" / "e13a" / "e13a.json"
    if e13.exists():
        reg["e13a"] = json.loads(e13.read_text())
        src["e13a"] = {"description": "E13a oracle ceiling for per-entity candidate selection (not deployable)",
                       "path": str(e13), "sha256": step3.sha256(e13)}
    if "final" in data:
        reg["e16_matching"] = data["final"].get("e16_matching")
        reg["e18_latency"] = data["final"].get("e18_latency")
    for k in ("nan", "nanx", "diag", "e17", "e17n1"):
        if k in data:
            reg[k] = data[k]
    if "step4" in data:
        reg["prespecified"] = prespecified(data["step4"])
    if "e17" in reg and not reg["e17"]["reference_agreement"]["scored_reference_occurrences"].get("blind"):
        reg["e17_status"] = ("NOT ESTIMABLE as run: the frozen blind pass assigned no types (all 'other'), so 0 blind "
                             "occurrences were scorable; original output preserved unchanged; see e17n1")
    reg["pending"], reg["not_available"] = [], []
    for kid, claim, s, name in KEY:
        c = reg["contrasts"].get(s, {}).get(name)
        if s not in data:
            reg["pending"].append(kid)                  # that analysis has not been run yet
            continue
        if not isinstance(c, dict) and name in data[s].get("contrasts_not_available", []):
            reg["not_available"].append(kid)            # reported by its analysis as not estimable
            continue
        if not isinstance(c, dict):
            reg["missing"].append(kid)
            continue
        m = metric(c)
        reg["key"].append({"id": kid, "claim": claim, "source": s, "contrast": name, "recall": m["recall"],
                           "unsupported_per_hour": m["unsupported_per_hour"],
                           "nonfinite_excluded": c.get("nonfinite_excluded")})
    reg["integrity"]["key_contrasts_recomputed"] = crosscheck_key(reg)
    print("CROSS-CHECK OK: every key contrast recomputes from its saved scores: "
          + json.dumps(reg["integrity"]["key_contrasts_recomputed"]))
    br = S4 / "evidence" / "g2_by_outbreak.json"
    if br.exists():
        reg["g2_by_outbreak"] = json.loads(br.read_text())
        src["g2_by_outbreak"] = {"description": "corrected G2 vs corrected fallback, per outbreak (descriptive)",
                                 "path": str(br), "sha256": step3.sha256(br)}
    out = S4 / "evidence"
    out.mkdir(parents=True, exist_ok=True)
    (out / "evidence_registry.json").write_text(json.dumps(reg, indent=1))
    md = ["# Evidence registry (aggregates only)", "",
          f"Generated {reg['generated_utc']}. Integrity: all freezes verified; run files match manifests.", "",
          "Recall differences are in percentage points (pp). 'Unsupported' = reference-relative unsupported "
          "mentions per hour of audio (a hypothesis mention with no matching reference occurrence; not necessarily a "
          "hallucination). 95% "
          "recording-stratified 5-min block-bootstrap CIs (10,000 replicates). Every analysis uses the same 120 tier-1 "
          "evaluation windows: recall and rates on the 80 representative (R) windows, stale-list contrasts on the 55 "
          "zone windows. Only the Step 4 outcomes below were pre-specified; all extensions are post-hoc and "
          "exploratory.", "", "## Sources", ""]
    md += [f"- `{k}`: {v['description']} — `{v['path']}` sha256 `{v['sha256'][:16]}…`" for k, v in src.items()]
    if "prespecified" in reg:
        md += ["", "## Pre-specified outcomes (Step 4, frozen before any extension; original 0.4.3 decoder, FP16)", "",
               "| Outcome | Contrast | Domain | Recall (pp) | Unsupported/h |", "|---|---|---|---|---|"]
        md += [f"| {r['id']} | {r['contrast']} | {r['domain']} | {fmt(r['recall'], 100, 1)} | "
               f"{fmt(r['unsupported_per_hour'], 1, 1)} |" for r in reg["prespecified"]["primary"]]
        md += ["", "P1 sensitivity variants (pre-specified): " + "; ".join(
            f"{v}: unsupported/h {fmt(x['unsupported_per_hour'], 1, 1)}, recall {fmt(x['recall'], 100, 1)}"
            for v, x in reg["prespecified"]["p1_variants"].items())]
    md += ["", "## Key numbers", "", "| ID | Claim | Recall (pp) | Unsupported/h | Source |", "|---|---|---|---|---|"]
    md += [f"| {r['id']} | {r['claim']} | {fmt(r['recall'], 100, 1)} | {fmt(r['unsupported_per_hour'], 1, 1)} | "
           f"`{r['source']}`: {r['contrast']} |" for r in reg["key"]]
    if reg["missing"]:
        md += ["", f"MISSING key entries: {reg['missing']}"]
    md += ["", "## Model passes per window (R windows, design-weighted 1/π, same weighting for every policy)", "",
           "| Policy | Passes |", "|---|---|"] + [f"| {p} | {v} |" for p, v in sorted(reg["passes_R_weighted"].items())]
    if "g2_by_outbreak" in reg:
        md += ["", "## Corrected G2 vs corrected fallback baseline, per outbreak (descriptive domain estimates)", "",
               "| Outbreak | R windows | Fallback recall (%) | G2 recall (%) | G2 − fallback (pp) | Unsupported/h diff |",
               "|---|---|---|---|---|---|"]
        for o, x in reg["g2_by_outbreak"]["outbreaks"].items():
            md.append(f"| {o} | {x['R_windows']} | {fmt(x['fallback_recall'], 100, 1).replace('+', '')} | "
                      f"{fmt(x['g2_recall'], 100, 1).replace('+', '')} | {fmt(x['g2_minus_fallback_recall'], 100, 1)} | "
                      f"{fmt(x['g2_minus_fallback_unsupported_per_hour'], 1, 1)} |")
    if "e13a" in reg:
        x = reg["e13a"]
        md += ["", "## E13a oracle ceiling for per-entity candidate selection (uses the reference; NOT a deployable "
               "method; not an upper bound for occurrence-level fusion)", "",
               f"- G2 corrected recall: {fmt(x['recall_R']['gate_g2_fb_ab'], 100, 1).replace('+', '')} %",
               f"- Oracle (per-entity best of the two G2 candidates): "
               f"{fmt(x['recall_R']['oracle_g2_ab'], 100, 1).replace('+', '')} %",
               f"- Oracle − G2: {fmt(x['oracle_minus_g2_recall_R'], 100, 1)} pp",
               f"- R windows, unweighted counts: {json.dumps(x['R_windows_unweighted'])}"]
    if reg["pending"] or reg["not_available"]:
        md += ["", f"Pending (analysis not run yet): {reg['pending'] or 'none'}; reported as not estimable by "
                   f"their analysis: {reg['not_available'] or 'none'}"]
    if reg.get("e16_matching"):
        md += ["", "## E16 matching (prompt construction; no outcomes)", "", "```", json.dumps(reg["e16_matching"],
                                                                                          indent=1), "```"]
    if isinstance(reg.get("e18_latency"), dict):
        md += ["", "## E18 latency (warm per-window processing of prerecorded 30-s windows; not live streaming)", "",
               "| Model / method | Trials | Median s | p90 s | Max s | Median RTF | Passes | Text reproduces | "
               "Words+timestamps reproduce |", "|---|---|---|---|---|---|---|---|---|"]
        for mm, x in reg["e18_latency"]["summary"].items():
            md.append(f"| {mm} | {x['trials']} | {x['median_s']} | {x['p90_s']} | {x['max_s']} | {x['median_rtf']} | "
                      f"{x['mean_passes']} | {x['text_reproduces_stored']} | "
                      f"{x['words_and_timestamps_reproduce_stored']} |")
        md += ["", f"Model load (separate): {json.dumps(reg['e18_latency']['model_load_s'])}"]
    def same(f_, b_, s_):                       # an undefined comparison is never shown as False
        return "not estimable" if f_ is None or b_ is None else s_
    if "e17" in reg:
        md += ["", f"## E17 blind-first check ({reg['e17']['windows']} windows; descriptive; weighted recall describes "
                   "the audit subset only)", ""]
        if "e17_status" in reg:
            md += [f"**{reg['e17_status']}**", ""]
        md += ["| Contrast | Final reference (pp) | Blind reference (pp) | Same sign |", "|---|---|---|---|"]
        for d in reg["e17"]["directions"]:
            f_, b_ = d["final_diff_weighted"], d["blind_diff_weighted"]
            md.append(f"| {d['contrast']} | {'—' if f_ is None else f'{100 * f_:+.1f}'} | "
                      f"{'—' if b_ is None else f'{100 * b_:+.1f}'} | {same(f_, b_, d['same_sign'])} |")
        md += ["", f"Reference agreement: {json.dumps(reg['e17']['reference_agreement'])}"]
    if "e17n1" in reg:
        x = reg["e17n1"]
        a_ = x["provenance_A"]
        sh = "—" if a_["share_with_blind_provenance"] is None else f"{100 * a_['share_with_blind_provenance']:.1f}%"
        md += ["", f"## E17 post-hoc annotation quality ({x['windows']} windows; read-only; descriptive)", "",
               f"**A — {a_['label']}:** {a_['with_blind_provenance']}/{a_['eligible_occurrences']} eligible "
               f"final-reference occurrences ({sh}) "
               f"list the blind pass among their sources; assisted only {a_['assisted_only']}; unrecorded "
               f"{a_['provenance_unrecorded']}. By source: {json.dumps(a_['by_source'])}.", "",
               f"**B — N1 reference-independent typing:** {x['status']}.", "",
               "| Step (blind rows) | n |", "|---|---|"]
        md += [f"| {k} | {v} |" for k, v in x["n1_steps"].items()]
        md += ["", "| Contrast | Final reference (pp) | N1 blind reference (pp) | Same sign |", "|---|---|---|---|"]
        for d in x["directions"]:
            f_, b_ = d["final_diff_weighted"], d["blind_n1_diff_weighted"]
            md.append(f"| {d['contrast']} | {'—' if f_ is None else f'{100 * f_:+.1f}'} | "
                      f"{'—' if b_ is None else f'{100 * b_:+.1f}'} | {same(f_, b_, d['same_sign'])} |")
        md += ["", f"Reference disagreements (not N1 error rates; the final reference is not an independent gold "
                   f"standard): {json.dumps(x['reference_agreement'])}"]
    for s in ("ext", "ovn", "e10", "final"):
        if s not in data:
            continue
        md += ["", f"## All contrasts — {SOURCES[s][0]}", "",
               "| Contrast | Recall (pp) | Unsupported/h | Non-finite excluded: recall (pp) |", "|---|---|---|---|"]
        for name, c in reg["contrasts"][s].items():
            if not isinstance(c, dict):                 # e.g. a contrast recorded as not run
                md.append(f"| {name} | {c} | | |")
                continue
            m, x = metric(c), c.get("nonfinite_excluded")
            md.append(f"| {name} | {fmt(m.get('recall'), 100, 1)} | {fmt(m.get('unsupported_per_hour'), 1, 1)} | "
                      f"{fmt(x.get('recall'), 100, 1) + ' (' + x.get('excluded_windows', '') + ')' if x else '—'} |")
        md += ["", f"### Levels (R windows) — {s}", "", "| Policy | Recall (%) | Unsupported/h |", "|---|---|---|"]
        for p, d in sorted(reg["levels_R"][s].items()):
            md.append(f"| {p} | {fmt(d['recall'], 100, 1).replace('+', '')} | "
                      f"{fmt(d['unsupported_per_hour'], 1, 1).replace('+', '')} |")
    (out / "evidence_registry.md").write_text("\n".join(md) + "\n")
    print(f"key numbers: {len(reg['key'])}/{len(KEY)}; pending: {reg['pending'] or 'none'}; not estimable: "
          f"{reg['not_available'] or 'none'}; missing: {reg['missing'] or 'none'}")
    print(f"-> {out / 'evidence_registry.json'}\n-> {out / 'evidence_registry.md'}")
    if reg["missing"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
