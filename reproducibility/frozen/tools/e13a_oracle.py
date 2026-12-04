"""E13a — READ-ONLY oracle ceiling for per-entity candidate selection (no decoding; aggregates only; existing E10 scores).

For each window and entity, take the larger matched count of the two corrected G2 candidates (ab_none_fb,
ab_active_only_fb). Same reference denominator, same design weights (HT on R windows), same 10,000-replicate
block bootstrap and seed, so the oracle − G2 difference is paired. This is the ORACLE CEILING FOR PER-ENTITY CANDIDATE
SELECTION between these two candidates under this scoring, NOT the accuracy of a deployable method (the oracle looks at
the reference). It is not an upper bound for occurrence-level fusion: when an entity is said more than once, different
candidates may recognize different occurrences. Unsupported mentions are not defined for the oracle and are not reported.

  python3 tools/e13a_oracle.py --config config.yaml   -> data/step4/evidence/e13a/
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_evidence as be  # noqa: E402
import run_e10 as e10  # noqa: E402
import run_ext as rx  # noqa: E402
from gate1 import step3, step5  # noqa: E402

CANDS = ("ab_none_fb", f"ab_{rx.PROMPTED}_fb")
G2 = "gate_g2_fb_ab"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--n-boot", type=int, default=step5.N_BOOT)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    be.integrity(a.config, cfg.get("step3") or {}, cfg)
    sdir = e10.E10 / "scores"
    with open(sdir / "window_policy.csv", newline="") as f:
        win = [r for r in csv.DictReader(f)]
    with open(sdir / "window_entity.csv", newline="") as f:
        ent = [r for r in csv.DictReader(f) if r["policy"] in CANDS]
    key = lambda r: (r["broadcast"], int(r["window_index"]))  # noqa: E731
    m = defaultdict(lambda: defaultdict(dict))           # window -> entity -> candidate -> matched
    for r in ent:
        m[key(r)][r["entity"]][r["policy"]] = int(r["matched"])
    wrow = {(r["policy"], key(r)): r for r in win}
    keys = sorted({key(r) for r in win})
    oracle, rows = {}, []
    for k in keys:
        for c in CANDS:                                  # reading check: entity rows add up to the window row
            s = sum(e.get(c, 0) for e in m[k].values())
            if s != int(wrow[(c, k)]["matched"]):
                raise SystemExit(f"entity rows of {c} at {k} do not add up to its window row — stop")
        oracle[k] = sum(max(e.get(c, 0) for c in CANDS) for e in m[k].values())
        g = wrow[(G2, k)]
        if oracle[k] < int(g["matched"]) or oracle[k] > int(g["ref"]):
            raise SystemExit(f"oracle out of bounds at {k} — stop")
        rows.append(dict(g))
        rows.append({**g, "policy": "oracle_g2_ab", "matched": oracle[k], "missed": int(g["ref"]) - oracle[k]})
    out = be.S4 / "evidence" / "e13a"
    out.mkdir(parents=True, exist_ok=True)
    step3._rewrite(out / "window_policy.csv", list(rows[0]), rows)
    ks, info, by_p = step5.load_windows(out / "window_policy.csv")
    M = step5.multiplicities(ks, info, a.n_boot)
    one = np.ones(len(ks))
    E = step5.Estimator(ks, info, by_p)
    lv = {p: step5.summarize(E.recall(p, one), E.recall(p, M)) for p in (G2, "oracle_g2_ab")}
    diff = step5.summarize(E.recall("oracle_g2_ab", one) - E.recall(G2, one),
                           E.recall("oracle_g2_ab", M) - E.recall(G2, M))
    R = [k for k in ks if info[k]["stratum"] == "R"]
    ref = sum(int(by_p[G2][k]["ref"]) for k in R)
    g2m = sum(int(by_p[G2][k]["matched"]) for k in R)
    om = sum(oracle[k] for k in R)
    res = {"note": "E13a oracle ceiling for per-entity candidate selection (uses the reference); not deployable performance; not an upper bound for occurrence-level fusion",
           "candidates": list(CANDS), "recall_R": lv, "oracle_minus_g2_recall_R": diff,
           "R_windows_unweighted": {"reference_mentions": ref, "g2_matched": g2m, "oracle_matched": om,
                                    "additional_recoverable": om - g2m, "unrecoverable_by_either": ref - om},
           "windows_where_oracle_exceeds_g2": sum(oracle[k] > int(by_p[G2][k]["matched"]) for k in R),
           "source_sha256": {f: step3.sha256(sdir / f) for f in ("window_policy.csv", "window_entity.csv")}}
    (out / "e13a.json").write_text(json.dumps(res, indent=1))
    print("E13a ORACLE CEILING FOR PER-ENTITY CANDIDATE SELECTION (uses the reference; NOT a deployable method; aggregates only)")
    print(f"  G2 (corrected) recall {lv[G2]['estimate']} {lv[G2]['ci95']}")
    print(f"  oracle (per-entity best of the 2 candidates) {lv['oracle_g2_ab']['estimate']} {lv['oracle_g2_ab']['ci95']}")
    print(f"  oracle − G2 {diff['estimate']} {diff['ci95']}")
    print(f"  R windows, unweighted: {json.dumps(res['R_windows_unweighted'])}; windows with headroom "
          f"{res['windows_where_oracle_exceeds_g2']}/{len(R)}")
    print(f"-> {out / 'e13a.json'}")


if __name__ == "__main__":
    main()
