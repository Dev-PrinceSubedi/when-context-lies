"""READ-ONLY descriptive breakdown of the corrected G2 mitigation (existing E10 scores; no decoding).

1. Per outbreak (recording date): corrected G2 (gate_g2_fb_ab) vs corrected fallback baseline (ab_none_fb). Domain
   estimates with the frozen HT estimator, same replicates; paired differences. Descriptive only (not pre-specified;
   one outbreak is one recording, so its CI reflects within-recording block resampling only).
   -> data/step4/evidence/g2_by_outbreak.json (aggregates; safe to share)
2. Representative successes and failures, chosen by a fixed rule written here before looking:
   among R windows, d = matched(G2) − matched(fallback):
     successes = the 3 largest d > 0; failures = the 3 smallest d < 0; insertions = the 3 windows with the most
     unsupported mentions in G2's output; ties -> larger reference count, then window order.
   Listed at entity level (place names and counts, which candidate G2 chose) — no transcript text.
   -> data/step4/evidence/local_only/g2_examples.md   LOCAL ONLY: for listening and the report; do not upload or
      paste it to an assistant. The terminal shows only counts.

  python3 tools/g2_breakdown.py --config config.yaml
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
from gate1 import step5  # noqa: E402

G2, BASE, PR = "gate_g2_fb_ab", "ab_none_fb", f"ab_{be.rx.PROMPTED}_fb"
N_EX = 3


def outbreak(broadcast: str) -> str:
    """Outbreak = the recording date in the broadcast id (WHLT_2020-04-19, WKRN_2020-03-03_p1/_p2)."""
    import re
    m = re.search(r"\d{4}-\d{2}-\d{2}", broadcast)
    return m.group(0) if m else broadcast


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--n-boot", type=int, default=step5.N_BOOT)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    be.integrity(a.config, cfg.get("step3") or {}, cfg)
    sdir = e10.E10 / "scores"
    keys, info, by_p = step5.load_windows(sdir / "window_policy.csv")
    M = step5.multiplicities(keys, info, a.n_boot)
    one = np.ones(len(keys))
    res = {"note": "descriptive, not pre-specified; domain estimates (frozen HT estimator, same replicates)",
           "outbreaks": {}}
    for o in sorted({outbreak(k[0]) for k in keys}):
        E = step5.Estimator(keys, info, by_p)
        E.dom = np.array([outbreak(k[0]) == o for k in keys], float)
        x = {"recordings": sorted({k[0] for k in keys if outbreak(k[0]) == o}),
             "R_windows": sum(outbreak(k[0]) == o and info[k]["stratum"] == "R" for k in keys)}
        for p, lab in ((BASE, "fallback"), (G2, "g2")):
            x[f"{lab}_recall"] = step5.summarize(E.recall(p, one), E.recall(p, M))
        x["g2_minus_fallback_recall"] = step5.summarize(E.recall(G2, one) - E.recall(BASE, one),
                                                        E.recall(G2, M) - E.recall(BASE, M))
        x["g2_minus_fallback_unsupported_per_hour"] = step5.summarize(E.rate(G2, one) - E.rate(BASE, one),
                                                                      E.rate(G2, M) - E.rate(BASE, M))
        res["outbreaks"][o] = x
    out = be.S4 / "evidence"
    (out / "g2_by_outbreak.json").write_text(json.dumps(res, indent=1))
    print("G2 BY OUTBREAK (corrected decoder; descriptive)")
    for o, x in res["outbreaks"].items():
        print(f"  {o} ({x['R_windows']} R windows): fallback {x['fallback_recall']['estimate']} G2 "
              f"{x['g2_recall']['estimate']}  G2 − fallback {x['g2_minus_fallback_recall']['estimate']} "
              f"{x['g2_minus_fallback_recall']['ci95']}  unsupported/h diff "
              f"{x['g2_minus_fallback_unsupported_per_hour']['estimate']} "
              f"{x['g2_minus_fallback_unsupported_per_hour']['ci95']}")
    # examples (entity level, local only)
    R = [k for k in keys if info[k]["stratum"] == "R"]
    d = {k: int(by_p[G2][k]["matched"]) - int(by_p[BASE][k]["matched"]) for k in R}
    ref = {k: int(by_p[G2][k]["ref"]) for k in R}
    order = lambda ks, f: sorted(ks, key=lambda k: (f(k), -ref[k], k))  # noqa: E731
    pick = {"successes (G2 recovers more than the baseline)": order([k for k in R if d[k] > 0], lambda k: -d[k])[:N_EX],
            "failures (G2 recovers fewer than the baseline)": order([k for k in R if d[k] < 0], lambda k: d[k])[:N_EX],
            "most unsupported mentions in G2's output": order(R, lambda k: -int(by_p[G2][k]["unsupported"]))[:N_EX]}
    ent = defaultdict(lambda: defaultdict(dict))
    with open(sdir / "window_entity.csv", newline="") as f:
        for r in csv.DictReader(f):
            if r["policy"] in (G2, BASE, PR):
                ent[(r["broadcast"], int(r["window_index"]))][r["entity"]][r["policy"]] = r
    md = ["# Corrected G2: representative windows (LOCAL ONLY — do not upload or paste to an assistant)", "",
          "Selection rule fixed in tools/g2_breakdown.py before looking. Entity level: reference count, matched in the "
          "unprompted (fallback) and prompted (current warnings + fallback) candidates, and unsupported mentions in "
          "G2's choice. No transcript text.", ""]
    for title, ks in pick.items():
        md += [f"## {title}", ""]
        for k in ks:
            # G2's own rule (run_ext.gate_g2): the unprompted output only if it has MORE words; ties -> prompted
            chose = "unprompted" if int(by_p[BASE][k]["words"]) > int(by_p[PR][k]["words"]) else "prompted"
            md += [f"### {k[0]} window {k[1]}; G2 − baseline matched {d[k]:+d}; G2 chose the {chose} candidate", "",
                   "| Place | Reference | Matched: unprompted | Matched: prompted | Matched: G2 | Unsupported: G2 |",
                   "|---|---|---|---|---|---|"]
            for e, rows in sorted(ent[k].items()):
                g = lambda p, f: rows.get(p, {}).get(f, "0")  # noqa: E731
                if any(r.get("dont_care") in ("True", "true", "1") for r in rows.values()):
                    md.append(f"| {e} | don't-care (uncertain in the reference; not scored) | | | | |")
                    continue
                md.append(f"| {e} | {g(G2, 'ref')} | {g(BASE, 'matched')} | {g(PR, 'matched')} | {g(G2, 'matched')} | "
                          f"{g(G2, 'unsupported')} |")
            md.append("")
    loc = out / "local_only"
    loc.mkdir(parents=True, exist_ok=True)
    (loc / "g2_examples.md").write_text("\n".join(md) + "\n")
    print(f"examples: {', '.join(f'{len(v)} {t.split(' (')[0]}' for t, v in pick.items())} -> {loc / 'g2_examples.md'}"
          " (LOCAL ONLY)")
    print(f"-> {out / 'g2_by_outbreak.json'}")


if __name__ == "__main__":
    main()
