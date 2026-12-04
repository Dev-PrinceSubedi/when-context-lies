"""POST-HOC sensitivity for the EXTENSION results, read-only, no decoding (same rule as tools/nan_sensitivity.py,
agreed before computing): windows where ANY policy entering a contrast decoded with a non-finite average log-prob are
treated as out-of-domain for that contrast (paired; for a DiD the union over its four policies). Gates (E4) count as
non-finite in a window if either of their two source decodes is non-finite (conservative). Frozen estimators,
10,000-replicate block bootstrap, same seed. The recomputed originals must equal data/step4/ext/analysis/results.json
(estimate and CI) or the tool stops. Also prints the actual decoding cost. Aggregates only.

  python3 tools/nan_sensitivity_ext.py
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

EXT = r4.S4 / "ext"
DOSES = (5, 10, 20)
CON = [("REF frozen R0 active_only - none (R), recomputed", "active_only", "none", False),
       ("REF frozen S1 accumulate_60m - active_only (zone), recomputed", "accumulate_60m", "active_only", True),
       ("E2b X1f active_only_fb - none_fb (R)", "active_only_fb", "none_fb", False),
       ("E2b fallback effect: active_only_fb - active_only (R)", "active_only_fb", "active_only", False),
       ("E2b X1fs accumulate_60m_fb - active_only_fb (zone, S1 under fallback)", "accumulate_60m_fb",
        "active_only_fb", True),
       ("E3 X2a irrelevant_d0 - none (R)", "irrelevant_d0", "none", False),
       ("E3 X2b active_only - irrelevant_d0 (R)", "active_only", "irrelevant_d0", False),
       *[(f"E5 dose{d}_d0 - none (R)", f"dose{d}_d0", "none", False) for d in DOSES],
       *[(f"E5 active_only(full) - dose{d}_d0 (R)", "active_only", f"dose{d}_d0", False) for d in DOSES],
       ("E6 nl_d0 - active_only (R)", "nl_d0", "active_only", False),
       ("E6 nl_d0 - none (R)", "nl_d0", "none", False),
       *[(f"E4 gate_{g}_d0 - none (R)", f"gate_{g}_d0", "none", False) for g in ("g1", "g2")],
       *[(f"E4 gate_{g}_fb - none_fb (R)", f"gate_{g}_fb", "none_fb", False) for g in ("g1", "g2")],
       *[(f"E4 gate_{g}_d0 - active_only (R)", f"gate_{g}_d0", "active_only", False) for g in ("g1", "g2")],
       *[(f"E4 gate_{g}_fb - active_only_fb (R)", f"gate_{g}_fb", "active_only_fb", False) for g in ("g1", "g2")]]
DID = [("DiD E2b prompting penalty change: (active_only_fb - none_fb) - (active_only - none) (R)",
        ("active_only_fb", "none_fb", "active_only", "none"), False),
       ("DiD E2b stale-list penalty change: (accumulate_60m_fb - active_only_fb) - (accumulate_60m - active_only)"
        " (zone)", ("accumulate_60m_fb", "active_only_fb", "accumulate_60m", "active_only"), True)]
GATE_SOURCES = {"d0": ("none", "active_only"), "fb": ("none_fb", "active_only_fb")}


def nonfinite(path: Path) -> set:
    bad = set()
    for x in path.read_text().splitlines():
        r = json.loads(x)
        v = r.get("avg_logprob")
        if r.get("tier1", True) and v is not None and not math.isfinite(float(v)):
            bad.add((r["broadcast"], int(r["window_index"])))
    return bad


def main():
    keys, info, by_p = step5.load_windows(EXT / "scores" / "window_policy.csv")
    M = step5.multiplicities(keys, info)
    one = np.ones(len(keys))
    bad = {}
    for p in by_p:
        f = EXT / "runs" / f"{p}.jsonl"
        f = f if f.exists() else r4.S4 / "runs" / f"{p}.jsonl"
        if f.exists():
            bad[p] = nonfinite(f)
    for p in by_p:
        if p.startswith("gate_"):
            u, pr = GATE_SOURCES[p[-2:]]
            bad[p] = bad[u] | bad[pr]
    frozen = json.loads((EXT / "analysis" / "results.json").read_text())
    ref = {k: int(by_p["none"][k]["ref"]) for k in keys}
    R = [k for k in keys if info[k]["stratum"] == "R"]
    Z = [k for k in keys if info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"])]
    print("POST-HOC non-finite sensitivity of the EXTENSION contrasts (paired domain exclusion; aggregates only)\n")
    print("non-finite tier-1 windows: " + ", ".join(f"{p} {len(bad[p])}" for p in sorted(bad)) + "\n")
    res, all_equal = {}, True
    jobs = [(n, (a, b), z, lambda f, m, z, a=a, b=b: f(a, m, z) - f(b, m, z)) for n, a, b, z in CON] + \
           [(n, ps, z, lambda f, m, z, ps=ps: f(ps[0], m, z) - f(ps[1], m, z) - f(ps[2], m, z) + f(ps[3], m, z))
            for n, ps, z in DID]
    for name, pols, zone, fn in jobs:
        if name not in frozen["contrasts"]:
            raise SystemExit(f"contrast missing from ext results: {name}")
        excl = set().union(*(bad[p] for p in pols))
        pool = Z if zone else R
        res[name] = {}
        for label, ex in (("original", set()), ("paired_exclusion", excl)):
            E = step5.Estimator(keys, info, by_p)
            E.dom = np.array([k not in ex for k in keys], float)
            row = {"excluded": sum(k in ex for k in pool), "pool": len(pool),
                   "ref_kept": sum(ref[k] for k in pool if k not in ex), "ref_pool": sum(ref[k] for k in pool)}
            for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall)):
                row[m] = step5.summarize(fn(f, one, zone), fn(f, M, zone))
            if label == "original":
                fz = frozen["contrasts"][name]
                row["equals_ext_results"] = all(row[m]["estimate"] == fz[m]["estimate"] and
                                                row[m]["ci95"] == fz[m]["ci95"] for m in ("unsupported_per_hour", "recall"))
                all_equal &= row["equals_ext_results"]
            res[name][label] = row
        o, s = res[name]["original"], res[name]["paired_exclusion"]
        print(f"{name}\n   original  recall {o['recall']['estimate']} {o['recall']['ci95']}  unsup/h "
              f"{o['unsupported_per_hour']['estimate']} {o['unsupported_per_hour']['ci95']}  equals results: "
              f"{o['equals_ext_results']}\n   excluded {s['excluded']}/{s['pool']} (ref kept {s['ref_kept']}/"
              f"{s['ref_pool']})  recall {s['recall']['estimate']} {s['recall']['ci95']}  unsup/h "
              f"{s['unsupported_per_hour']['estimate']} {s['unsupported_per_hour']['ci95']}")
    cost = frozen.get("decoding_cost", {})
    gates = frozen.get("gates", {})
    print("\nactual decoding cost (extension runs): " + json.dumps(cost))
    print("gates (decodes per window): " + json.dumps({g: v["decodes_per_window"] for g, v in gates.items()}))
    out = r4.S4 / "analysis_posthoc"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nan_sensitivity_ext.json").write_text(json.dumps(
        {"nonfinite_windows": {p: len(b) for p, b in bad.items()}, "originals_equal_ext_results": all_equal,
         "contrasts": res, "decoding_cost": cost, "gates": gates}, indent=1))
    print(f"-> {out / 'nan_sensitivity_ext.json'}")
    print("ALL ORIGINAL ESTIMATES AND CIs EQUAL THE EXTENSION RESULTS" if all_equal else
          "MISMATCH WITH EXTENSION RESULTS — do not use this output; send it to Claude")
    if not all_equal:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
