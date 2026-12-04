"""E17 — READ-ONLY blind-first robustness check (no decoding; no annotation; aggregates only).

The 20 blind-audit clips (drawn before any assisted annotation; tier-1 R) are scored twice with the SAME frozen
scorer, the same vocabulary and the same eligibility rules:
  (a) against the final reference v1 rows of those windows;
  (b) against the frozen blind-pass rows (reference_v1/blind_audit_mentions.csv), converted with the same rules the
      final export uses: primary = type in {county, place}; don't-care = confidence != clear or status uncertain;
      entity key = normalized canonical_name else heard_as; onset in the window = clip_start + onset_s − media_start;
      the scorer's edge rule.
Check first: route (a) must reproduce the saved E10 window scores of those windows exactly (same path as the analysis).
Reported: pooled matched / reference counts and recall (unweighted and 1/π-weighted), and whether each key contrast
has the same sign under both references. Descriptive: n = 20, no CIs; blind references can be incomplete, so
unsupported mentions against them are not interpreted; one annotator, so no independent-annotator claim.

  python3 tools/e17_blind.py --config config.yaml   -> data/step4/evidence/e17_blind.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_evidence as be  # noqa: E402
import run_e10 as e10  # noqa: E402
import run_ext as rx  # noqa: E402
import run_overnight as ov  # noqa: E402
import run_step4 as r4  # noqa: E402
from gate1 import assist, step3, step4score as sc  # noqa: E402

P, A = rx.PROMPTED, rx.ACCUM
PAIRS = [("current − none, original decoder", P, "none"), ("current − none, corrected decoder", f"ab_{P}", "ab_none"),
         ("stale − current, original decoder", A, P), ("stale − current, corrected decoder", f"ab_{A}", f"ab_{P}"),
         ("G2 − fallback, original decoder", "gate_g2_fb", "none_fb"),
         ("G2 − fallback, corrected decoder", "gate_g2_fb_ab", "ab_none_fb")]


def blind_rows(s3, plan_by_clip):
    ref_dir = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    out = defaultdict(list)
    for m in step3._rows(ref_dir / "blind_audit_mentions.csv"):
        p = plan_by_clip[m["clip_id"]]
        conf = m.get("confidence") or "clear"
        out[(p["broadcast"], int(p["window_index"]))].append(
            {"primary": m["type"] in step3.PRIMARY_TYPES, "dont_care": conf != "clear" or m.get("status") == "uncertain",
             "entity_key": assist.entity_key(m.get("canonical_id", ""), m["heard_as"], m.get("canonical_name", "")),
             "onset_win_s": float(p["clip_start"]) + float(m["onset_s"]) - float(p["media_start"]),
             "boundary_cut": m.get("boundary_cut", "")})
    return out


def final_rows(s3):
    ref_dir = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    rw = {(r["broadcast"], int(r["window_index"])): r for r in step3._rows(ref_dir / "windows.csv")}
    out = defaultdict(list)
    for r in step3._rows(ref_dir / "mentions.csv"):
        k = (r["broadcast"], int(r["window_index"]))
        out[k].append({**r, "onset_win_s": float(r["onset_media_s"]) - float(rw[k]["media_start"])})
    return out


def prepare(config, get_events=r4.default_events) -> dict:
    """Everything both E17 routes share: integrity, the hashed blind sample, the policies, vocabulary, final rows,
    saved E10 scores and inclusion probabilities. Read-only."""
    cfg = yaml.safe_load(open(config))
    s3 = cfg.get("step3") or {}
    be.integrity(config, s3, cfg)
    pdir = Path(s3.get("plan_dir", "data/step3/private"))
    bm = pdir / "blind_meta.json"
    if not bm.exists() or not json.loads(bm.read_text()).get("blind_audit_sha256"):
        raise SystemExit("blind_meta.json with the recorded blind_audit_sha256 is required")
    if json.loads(bm.read_text())["blind_audit_sha256"] != step3.sha256(pdir / "blind_audit.csv"):
        raise SystemExit("blind_audit.csv differs from the hash recorded when it was drawn")
    audit = [l.split(",")[0] for l in (pdir / "blind_audit.csv").read_text().splitlines()[1:] if l.strip()]
    n_expected = int(s3.get("n_blind_audit", 20))
    plan, _ = r4._plan(s3)
    by_clip = {r["clip_id"]: r for r in plan}
    runs = rx.frozen_runs(s3)
    t1 = rx.tier1_keys(runs)
    wins = []
    for c in audit:                                     # sample membership
        p = by_clip[c]
        k = (p["broadcast"], int(p["window_index"]))
        if int(p["tier"]) != 1 or p["stratum"] != "R" or k not in set(t1):
            raise SystemExit(f"blind clip {c} is not a tier-1 R evaluation window")
        wins.append(k)
    if len(wins) != n_expected or len(set(wins)) != n_expected:
        raise SystemExit(f"expected exactly {n_expected} distinct blind-audit windows, found {len(set(wins))}")
    ext, _, _ = rx.load_ext_runs(t1)
    with e10.outdir():
        e10r, _, miss = ov.load_ovn_runs(t1, [*(f"ab_{s}" for s in ("none", P, A)), "ab_none_fb", f"ab_{P}_fb"])
    if miss:
        raise SystemExit(f"E10 runs missing: {miss}")
    pols = {p: runs[p] for p in ("none", P, A)}
    pols.update({p: ext[p] for p in ("none_fb", f"{P}_fb")})
    pols.update(e10r)
    pols["gate_g2_fb"] = {k: rx.gate_g2(pols[f"{P}_fb"][k], pols["none_fb"][k])[0] for k in t1}
    pols["gate_g2_fb_ab"] = {k: rx.gate_g2(pols[f"ab_{P}_fb"][k], pols["ab_none_fb"][k])[0] for k in t1}
    saved_rows = step3._rows(e10.E10 / "scores" / "window_policy.csv")
    return {"cfg": cfg, "s3": s3, "pdir": pdir, "audit": audit, "by_clip": by_clip, "wins": wins, "pols": pols,
            "vocab": rx.ext_vocab(cfg, s3, get_events), "final": final_rows(s3),
            "saved": {(r["policy"], r["broadcast"], int(r["window_index"])): r for r in saved_rows},
            "pi": {(r["broadcast"], int(r["window_index"])): float(r["pi_R_fallback"]) for r in saved_rows}}


def sign(x):
    return 0 if x is None or abs(x) < 1e-12 else (1 if x > 0 else -1)


def compare(ctx, refs: dict) -> tuple[dict, list]:
    """Score every policy on the audit windows against each reference in refs ("final" plus one alternative).
    The final route must reproduce the saved E10 window scores exactly. Undefined sign comparisons are None."""
    pols, wins, vocab, saved, pi = ctx["pols"], ctx["wins"], ctx["vocab"], ctx["saved"], ctx["pi"]
    alt = next(v for v in refs if v != "final")
    tot = {v: {p: {"ref": 0, "matched": 0, "wref": 0.0, "wmatched": 0.0} for p in pols} for v in refs}
    for p, rows in pols.items():
        for k in wins:
            hyp = sc.extract(rows[k]["words"], vocab)
            for v, R in refs.items():
                scored = [e for e in sc.score_window(R.get(k, []), hyp) if not e["dont_care"]]
                ref, mat = sum(e["ref"] for e in scored), sum(e["matched"] for e in scored)
                if v == "final":                                       # same path as the frozen analysis
                    if (p, k[0], k[1]) not in saved:
                        raise SystemExit(f"no saved E10 score for {p} at {k} to compare with — stop")
                    s = saved[(p, k[0], k[1])]
                    if (int(s["ref"]), int(s["matched"])) != (ref, mat):
                        raise SystemExit(f"final-reference re-scoring of {p} at {k} differs from E10 — stop")
                t = tot[v][p]
                t["ref"] += ref
                t["matched"] += mat
                t["wref"] += ref / pi[k]
                t["wmatched"] += mat / pi[k]
    rec = {v: {p: {"matched": t["matched"], "reference": t["ref"],
                   "recall": round(t["matched"] / t["ref"], 4) if t["ref"] else None,
                   "recall_weighted_descriptive_of_audit_subset":
                       round(t["wmatched"] / t["wref"], 4) if t["wref"] else None}
               for p, t in d.items()} for v, d in tot.items()}
    dirs = []
    for lab, a_, b_ in PAIRS:
        row = {"contrast": lab}
        for v in refs:
            x = rec[v][a_]["recall_weighted_descriptive_of_audit_subset"]
            y = rec[v][b_]["recall_weighted_descriptive_of_audit_subset"]
            row[f"{v}_diff_weighted"] = None if x is None or y is None else round(x - y, 4)
        undefined = row["final_diff_weighted"] is None or row[f"{alt}_diff_weighted"] is None
        row["same_sign"] = None if undefined else sign(row["final_diff_weighted"]) == sign(row[f"{alt}_diff_weighted"])
        dirs.append(row)
    return rec, dirs


def agreement(ctx, refs: dict) -> dict:
    """How the two references differ on the audit windows (counts only; entity = scoring key)."""
    alt = next(v for v in refs if v != "final")
    agree = {"scored_reference_occurrences": {}, f"entity_window_pairs_only_in_{alt}": 0,
             "entity_window_pairs_only_in_final": 0, f"{alt}_keys_not_in_vocabulary": 0}
    vk = {sc.score_key("text:" + " ".join(t)) for t in ctx["vocab"].entries}   # every key the extractor can emit
    for v, R in refs.items():
        agree["scored_reference_occurrences"][v] = sum(
            e["ref"] for k in ctx["wins"] for e in sc.score_window(R.get(k, []), []) if not e["dont_care"])
    for k in ctx["wins"]:
        ent = {v: {e["entity"] for e in sc.score_window(R.get(k, []), []) if not e["dont_care"] and e["ref"]}
               for v, R in refs.items()}
        agree[f"entity_window_pairs_only_in_{alt}"] += len(ent[alt] - ent["final"])
        agree["entity_window_pairs_only_in_final"] += len(ent["final"] - ent[alt])
        agree[f"{alt}_keys_not_in_vocabulary"] += len({x for x in ent[alt] if x not in vk})
    if alt != "blind":
        agree["entity_window_pairs_in_both"] = sum(
            len({e["entity"] for e in sc.score_window(refs[alt].get(k, []), []) if not e["dont_care"] and e["ref"]}
                & {e["entity"] for e in sc.score_window(refs["final"].get(k, []), []) if not e["dont_care"] and e["ref"]})
            for k in ctx["wins"])
    return agree


def main(argv=None, get_events=r4.default_events):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", default="e17_blind.json", help="never overwrites an existing output")
    a = ap.parse_args(argv)
    ctx = prepare(a.config, get_events)
    refs = {"final": ctx["final"], "blind": blind_rows(ctx["s3"], ctx["by_clip"])}
    rec, dirs = compare(ctx, refs)
    agree = agreement(ctx, refs)
    wins = ctx["wins"]
    res = {"note": "E17 descriptive blind-first check: 20 tier-1 R windows, same scorer and rules for both references; "
                   "no CIs; blind references may be incomplete; one annotator", "windows": len(wins),
           "recall": rec, "directions": dirs, "reference_agreement": agree}
    out = be.S4 / "evidence" / a.out
    if out.exists():
        raise SystemExit(f"{out} exists — earlier outputs are preserved; pass a new --out name")
    if agree["scored_reference_occurrences"]["blind"] == 0:
        res["status"] = "NOT ESTIMABLE: the blind reference has 0 scorable occurrences under this conversion"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print(f"E17 BLIND-FIRST CHECK ({len(wins)} windows; final-reference route reproduces E10 scores)"
          + (f"  {res['status']}" if "status" in res else ""))
    for d in dirs:
        print(f"  {d['contrast']}: final {d['final_diff_weighted']}  blind {d['blind_diff_weighted']}  same sign "
              f"{d['same_sign']}")
    print(f"  reference agreement: {json.dumps(agree)}\n-> {out}")


if __name__ == "__main__":
    main()
