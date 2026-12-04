"""POST-HOC sensitivity analysis, read-only, no decoding (defined 2026-12-01 after the NaN audit, before computing it).

Question: do the frozen primary contrasts change if windows whose decode had a NON-FINITE average log-prob are
excluded? For each contrast A − B the domain is the windows where BOTH A and B decoded with a finite average
log-prob (paired exclusion, same windows for both policies). The frozen estimators are reused unchanged: the
excluded windows are treated as out-of-domain (zero weight in numerator and denominator), exactly like the frozen
timing-subset domain estimator; same 10,000-replicate recording-stratified block bootstrap and seed. A second,
stricter variant excludes windows where ANY of the seven policies was non-finite (one common domain).
Original estimates are recomputed alongside (they must equal the frozen results). Aggregates only.

  python3 tools/nan_sensitivity.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_step4 as r4  # noqa: E402
from gate1 import step5  # noqa: E402

CONTRASTS = [("P1 history_aware − active_only (R)", "history_aware", "active_only", False, ("P1_history_minus_active",)),
             ("S1 accumulate_60m − active_only (zone)", "accumulate_60m", "active_only", True,
              ("S1_stale_minus_active_in_zone", "accumulate_60m")),
             ("S1 delayed_5m − active_only (zone)", "delayed_5m", "active_only", True,
              ("S1_stale_minus_active_in_zone", "delayed_5m")),
             ("S1 delayed_15m − active_only (zone)", "delayed_15m", "active_only", True,
              ("S1_stale_minus_active_in_zone", "delayed_15m")),
             ("R0 active_only − none (R)", "active_only", "none", False, ("R0_active_minus_none",))]


def nonfinite_windows(runs_dir: Path) -> dict:
    out = {}
    for f in sorted(runs_dir.glob("*.jsonl")):
        bad = set()
        for x in f.read_text().splitlines():
            r = json.loads(x)
            v = r.get("avg_logprob")
            if r.get("tier1", True) and v is not None and not math.isfinite(float(v)):
                bad.add((r["broadcast"], int(r["window_index"])))
        out[f.stem] = bad
    return out


def main():
    keys, info, by_p = step5.load_windows(r4.S4 / "scores" / "window_policy.csv")
    M = step5.multiplicities(keys, info)
    one = np.ones(len(keys))
    bad = nonfinite_windows(r4.S4 / "runs")
    any_bad = set().union(*bad.values())
    R = [k for k in keys if info[k]["stratum"] == "R"]
    Z = [k for k in keys if info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"])]
    print("POST-HOC NaN sensitivity of the frozen primary contrasts (paired domain exclusion; aggregates only)\n")
    print("non-finite avg log-prob, tier-1 windows per policy: "
          + ", ".join(f"{p} {len(b)}" for p, b in bad.items()) + f"; any policy: {len(any_bad)}\n")
    frozen = json.loads((r4.S4 / "analysis" / "results.json").read_text())["variants"]["primary"]
    ref = {k: int(by_p["none"][k]["ref"]) for k in keys}
    res, all_equal = {}, True
    for name, a, b, zone, fpath in CONTRASTS:
        res[name] = {}
        for label, excl in (("original", set()), ("paired_exclusion", bad[a] | bad[b]), ("any_policy_exclusion", any_bad)):
            E = step5.Estimator(keys, info, by_p)
            E.dom = np.array([k not in excl for k in keys], float)
            pool = Z if zone else R
            row = {"excluded_windows_in_" + ("zone_sample" if zone else "R"): sum(k in excl for k in pool),
                   "retained_windows": sum(k not in excl for k in pool), "pool_windows": len(pool),
                   "retained_ref_occurrences": sum(ref[k] for k in pool if k not in excl),
                   "pool_ref_occurrences": sum(ref[k] for k in pool),
                   "unweighted_unsupported_in_excluded_windows": {
                       p: sum(int(by_p[p][k]["unsupported"]) for k in pool if k in excl) for p in (a, b)}}
            for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall)):
                row[m] = step5.summarize(f(a, one, zone) - f(b, one, zone), f(a, M, zone) - f(b, M, zone))
            if label == "original":            # must reproduce the frozen results exactly (estimate and CI)
                fz = frozen
                for part in fpath:
                    fz = fz[part]
                eq = all(row[m]["estimate"] == fz[m]["estimate"] and row[m]["ci95"] == fz[m]["ci95"]
                         for m in ("unsupported_per_hour", "recall"))
                row["equals_frozen_results"] = eq
                all_equal &= eq
            res[name][label] = row
            print(f"{name:42s} {label:21s} excl {list(row.values())[0]:3d}/{row['pool_windows']}  ref kept "
                  f"{row['retained_ref_occurrences']}/{row['pool_ref_occurrences']}  recall {row['recall']['estimate']} "
                  f"{row['recall']['ci95']}  unsupported/h {row['unsupported_per_hour']['estimate']} "
                  f"{row['unsupported_per_hour']['ci95']}  unsup in excluded (unweighted) "
                  f"{row['unweighted_unsupported_in_excluded_windows']}"
                  + (f"  equals frozen: {row['equals_frozen_results']}" if label == "original" else ""))
        print()
    out = r4.S4 / "analysis_posthoc"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nan_sensitivity.json").write_text(json.dumps({"nonfinite_windows": {p: len(b) for p, b in bad.items()},
                                                          "any_policy": len(any_bad), "originals_equal_frozen": all_equal,
                                                          "contrasts": res}, indent=1))
    print(f"-> {out / 'nan_sensitivity.json'} (the frozen data/step4/analysis is not touched)")
    print("ALL ORIGINAL ESTIMATES AND CIs EQUAL THE FROZEN RESULTS" if all_equal else
          "MISMATCH WITH FROZEN RESULTS — do not use this output; send it to Claude")
    if not all_equal:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
