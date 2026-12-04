"""READ-ONLY E17 diagnostic (structure only; no heard_as text, no names, no scores, no decoding).

Why did the blind reference give 0 scorable occurrences? For the 20 blind-audit clips, compares the frozen blind
rows (reference_v1/blind_audit_mentions.csv) with the final reference rows of the same windows:
  value counts of type / confidence / status / source / boundary_cut / canonical_name present,
  onset placement relative to the 30-s window (inside, near an edge, outside),
  and how many rows each step of the E17 conversion excludes (non-primary, don't-care, edge/outside).

  python3 tools/e17_diag.py --config config.yaml
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_step4 as r4  # noqa: E402
from gate1 import step3, step4score as sc  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    pdir = Path(s3.get("plan_dir", "data/step3/private"))
    ref_dir = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    audit = [l.split(",")[0] for l in (pdir / "blind_audit.csv").read_text().splitlines()[1:] if l.strip()]
    plan, _ = r4._plan(s3)
    by_clip = {r["clip_id"]: r for r in plan}
    blind = step3._rows(ref_dir / "blind_audit_mentions.csv")
    header = list(blind[0]) if blind else []
    keys = {(by_clip[c]["broadcast"], int(by_clip[c]["window_index"])) for c in audit}
    final = [r for r in step3._rows(ref_dir / "mentions.csv") if (r["broadcast"], int(r["window_index"])) in keys]

    def counts(rows, f):
        return dict(Counter((r.get(f) if r.get(f) not in (None, "") else "<empty>") for r in rows))
    out = {"blind_file_columns": header, "blind_rows_total": len(blind),
           "blind_rows_in_audit_clips": sum(r["clip_id"] in set(audit) for r in blind),
           "audit_clips_with_blind_rows": len({r["clip_id"] for r in blind if r["clip_id"] in set(audit)}),
           "final_rows_in_audit_windows": len(final), "blind": {}, "final": {}}
    for f in ("type", "confidence", "status", "source", "boundary_cut", "review_action"):
        out["blind"][f] = counts(blind, f)
        out["final"][f] = counts(final, f)
    out["blind"]["canonical_name_present"] = sum(bool((r.get("canonical_name") or "").strip()) for r in blind)
    out["final"]["canonical_name_present"] = sum(bool((r.get("canonical_name") or "").strip()) for r in final)
    place = Counter()
    for r in blind:
        p = by_clip.get(r["clip_id"])
        if p is None:
            place["clip not in plan"] += 1
            continue
        try:
            on = float(p["clip_start"]) + float(r["onset_s"]) - float(p["media_start"])
        except (KeyError, ValueError):
            place["onset not numeric / clip_start missing"] += 1
            continue
        place["outside window" if on < 0 or on >= sc.WINDOW_S else ("near edge" if sc.near_edge(on) else "inside")] += 1
    out["blind"]["onset_placement_under_e17_rule"] = dict(place)
    fp = Counter("near edge" if sc.near_edge(float(r["onset_media_s"]) - float(
        next(x for x in plan if x["broadcast"] == r["broadcast"] and int(x["window_index"]) == int(r["window_index"]))
        ["media_start"])) else "inside" for r in final if r.get("onset_media_s"))
    out["final"]["onset_placement"] = dict(fp)
    ex = Counter()
    for r in blind:
        if r["clip_id"] not in set(audit):
            ex["not an audit clip"] += 1
        elif r.get("type") not in step3.PRIMARY_TYPES:
            ex["non-primary type"] += 1
        elif (r.get("confidence") or "clear") != "clear" or r.get("status") == "uncertain":
            ex["don't-care (confidence/status)"] += 1
        else:
            ex["would be scored if inside the window"] += 1
    out["blind"]["e17_conversion_outcome"] = dict(ex)
    print("E17 DIAGNOSTIC (structure only)\n" + json.dumps(out, indent=1))
    dst = r4.S4 / "evidence" / "e17_diag.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, indent=1))
    print(f"-> {dst}")


if __name__ == "__main__":
    main()
