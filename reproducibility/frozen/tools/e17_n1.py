"""E17 post-hoc, READ-ONLY final annotation-quality analysis (docs/E17_N1_PROTOCOL.md). No decoding, no annotation,
no change to any frozen file; aggregates only (no heard_as text is printed or written).

A  Blind-pass provenance coverage: among the final-reference occurrences the frozen scorer counts on the 20 blind-audit
   windows (its eligibility zone, boundary-cut rule and entity-level don't-care propagation), how many list the blind
   pass among their sources, and how many come from assisted sources only. Provenance is not accuracy: it does not show
   the blind spelling or identification was right, and the final reference absorbed the blind pass at adjudication.
B  N1 reference-independent typing of the frozen blind rows (the blind pass never assigned types): a row is primary
   iff norm(heard_as) exactly equals a non-historical Census-2020 county/place name or a frozen NWS warning name (bare
   county form only for warning names, as in the scorer's vocabulary). Type = county if it matches a county name,
   else place. Confidence, status, onset and boundary cut are kept; entity key = heard_as. Same scorer, vocabulary
   and rules; the six E17 contrasts on identical windows; disagreements with the final reference reported as counts.
   Fewer than 10 scorable N1 occurrences -> "insufficient support" (directions not interpreted); 0 -> not estimable.

  python3 tools/e17_n1.py --config config.yaml   -> data/step4/evidence/e17_blind_n1.json (never overwritten)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import e17_blind as eb  # noqa: E402
import run_step4 as r4  # noqa: E402
from gate1 import assist, step3, step4score as sc  # noqa: E402

MIN_SUPPORT = 10
TRUE = ("True", "true", "1")


def n1_names(gaz_csv: Path, warning_names: list[str]) -> tuple[set, set, dict]:
    """(county keys, place keys, counts by source). Census 2020 non-historical + NWS warning names; no reference."""
    county, place, n = set(), set(), Counter()
    if gaz_csv.exists():
        with open(gaz_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("source") == "census2020" and r.get("historical") != "True" and r.get("kind") in ("county",
                                                                                                          "place"):
                    (county if r["kind"] == "county" else place).add(assist.norm(r["name"]))
                    n[f"census2020_{r['kind']}"] += 1
    for w in warning_names:
        toks = assist.norm_tokens(w)
        if toks and toks[-1] in ("county", "parish"):
            county.add(" ".join(toks))
            if len(toks) > 1:
                county.add(" ".join(toks[:-1]))          # bare form, warning names only
        elif toks:
            place.add(" ".join(toks))
        n["nws_warning_names"] += 1
    return county, place, dict(n)


def n1_type(heard_as: str, county: set, place: set) -> str | None:
    n = assist.norm(heard_as)
    return "county" if n in county else ("place" if n in place else None)


def n1_rows(ctx, county, place) -> tuple[dict, dict]:
    """Converted N1 reference rows per window + row-level step counts."""
    ref_dir = Path(ctx["s3"].get("reference_dir", "data/step3/reference_v1"))
    audit, by_clip = set(ctx["audit"]), ctx["by_clip"]
    steps = Counter()
    out = {}
    for m in step3._rows(ref_dir / "blind_audit_mentions.csv"):
        steps["1 blind rows (frozen file)"] += 1
        if m["clip_id"] not in audit:
            steps["2x not in an audit clip"] += 1
            continue
        steps["2 in the 20 audit clips"] += 1
        t = n1_type(m["heard_as"], county, place)
        if t is None:
            steps["3x no exact Census-2020 / NWS-name match (non-primary)"] += 1
        else:
            steps[f"3 typed primary by N1 ({t})"] += 1
        p = by_clip[m["clip_id"]]
        conf = m.get("confidence") or "clear"
        row = {"primary": t is not None, "type_n1": t or "other",
               "dont_care": conf != "clear" or m.get("status") == "uncertain",
               "entity_key": assist.entity_key("", m["heard_as"], ""),
               "onset_win_s": float(p["clip_start"]) + float(m["onset_s"]) - float(p["media_start"]),
               "boundary_cut": m.get("boundary_cut", "")}
        if t is not None:
            if row["dont_care"]:
                steps["4x primary but uncertain (don't-care row)"] += 1
            elif sc.near_edge(row["onset_win_s"]) or row["boundary_cut"] == "Y":
                steps["5x primary, clear, but at the window edge or boundary-cut"] += 1
            else:
                steps["5 primary, clear, inside the eligibility zone"] += 1
        out.setdefault((p["broadcast"], int(p["window_index"])), []).append(row)
    scored = sum(e["ref"] for k in ctx["wins"] for e in sc.score_window(out.get(k, []), []) if not e["dont_care"])
    steps["6x removed by entity-level don't-care propagation"] = (
        steps["5 primary, clear, inside the eligibility zone"] - scored)
    steps["6 scorable N1 occurrences"] = scored
    return out, dict(sorted(steps.items()))


def provenance(ctx) -> dict:
    """A: final-reference occurrences the frozen scorer counts on the audit windows, by provenance."""
    res = Counter()
    by_source = Counter()
    for k in ctx["wins"]:
        rows = ctx["final"].get(k, [])
        ents = {e["entity"]: e["ref"] for e in sc.score_window(rows, []) if not e["dont_care"] and e["ref"]}
        res["entity_window_pairs_scored"] += len(ents)
        res["entity_window_pairs_dont_care"] += sum(e["dont_care"] for e in sc.score_window(rows, []))
        got = Counter()
        for r in rows:
            e = sc.score_key(r["entity_key"])
            if str(r.get("primary")) not in TRUE or str(r.get("dont_care")) in TRUE or e not in ents:
                continue
            if sc.near_edge(float(r["onset_win_s"])) or r.get("boundary_cut") == "Y":
                continue
            got[e] += 1
            src = (r.get("source") or "").strip()
            by_source[src or "<unrecorded>"] += 1
            parts = set(src.split("+")) if src else set()
            res["with_blind_provenance" if "blind" in parts else
                ("assisted_only" if parts else "provenance_unrecorded")] += 1
        if got != Counter(ents):
            raise SystemExit(f"provenance tally differs from the frozen scorer's counts at {k} — stop")
    n = res["with_blind_provenance"] + res["assisted_only"] + res["provenance_unrecorded"]
    return {"label": "blind-pass provenance coverage (not independent annotation recall or accuracy)",
            "eligible_occurrences": n,
            "with_blind_provenance": res["with_blind_provenance"], "assisted_only": res["assisted_only"],
            "provenance_unrecorded": res["provenance_unrecorded"],
            "share_with_blind_provenance": round(res["with_blind_provenance"] / n, 4) if n else None,
            "by_source": dict(by_source), "entity_window_pairs_scored": res["entity_window_pairs_scored"],
            "entity_window_pairs_dont_care": res["entity_window_pairs_dont_care"]}


def main(argv=None, get_events=r4.default_events):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", default="e17_blind_n1.json", help="never overwrites an existing output")
    a = ap.parse_args(argv)
    out = r4.S4 / "evidence" / a.out
    if out.exists():
        raise SystemExit(f"{out} exists — earlier outputs are preserved; pass a new --out name")
    ctx = eb.prepare(a.config, get_events)
    prov = provenance(ctx)
    gaz = Path(ctx["s3"].get("gazetteer", "data/step3/gazetteer.csv"))
    county, place, nsrc = n1_names(gaz, r4.warning_names(ctx["cfg"], get_events))
    conv, steps = n1_rows(ctx, county, place)
    refs = {"final": ctx["final"], "blind_n1": conv}
    rec, dirs = eb.compare(ctx, refs)
    agree = eb.agreement(ctx, refs)
    if prov["eligible_occurrences"] != agree["scored_reference_occurrences"]["final"]:
        raise SystemExit("provenance total differs from the scorer's final-reference total — stop")
    n = steps["6 scorable N1 occurrences"]
    status = ("NOT ESTIMABLE: 0 scorable N1 occurrences" if n == 0 else
              f"INSUFFICIENT SUPPORT: {n} < {MIN_SUPPORT} scorable N1 occurrences (directions not interpreted)"
              if n < MIN_SUPPORT else f"estimable descriptively ({n} scorable N1 occurrences; n = 20 windows; no CIs)")
    tool = Path(__file__)
    proto = Path(__file__).resolve().parents[1] / "docs" / "E17_N1_PROTOCOL.md"
    res = {"note": "E17 post-hoc annotation-quality analysis (read-only; descriptive; no CIs). The final reference is "
                   "not an independent gold standard: disagreements are disagreements, not N1 error rates.",
           "status": status, "windows": len(ctx["wins"]),
           "provenance_A": prov,
           "n1_rule": {"primary": "norm(heard_as) exactly equals a non-historical Census-2020 county/place name or a "
                                  "frozen NWS warning name (bare county form for warning names only)",
                       "type": "county if it matches a county name, else place",
                       "kept": "confidence, status, onset, boundary_cut; entity key = heard_as",
                       "name_sources": nsrc, "county_keys": len(county), "place_keys": len(place)},
           "n1_steps": steps, "recall": rec, "directions": dirs, "reference_agreement": agree,
           "provenance": {"tool_sha256": step3.sha256(tool),
                          "protocol_sha256": step3.sha256(proto) if proto.exists() else None,
                          "gazetteer_sha256": step3.sha256(gaz) if gaz.exists() else None}}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print(f"E17 POST-HOC (A provenance, B N1 typing; {len(ctx['wins'])} windows; final route reproduces E10 scores)")
    print(f"  A {prov['label']}: {prov['with_blind_provenance']}/{prov['eligible_occurrences']} eligible occurrences "
          f"(assisted only {prov['assisted_only']}, unrecorded {prov['provenance_unrecorded']}); "
          f"by source {json.dumps(prov['by_source'])}")
    print(f"  B N1 steps: {json.dumps(steps)}")
    print(f"  B status: {status}")
    for d in dirs:
        print(f"  {d['contrast']}: final {d['final_diff_weighted']}  N1 {d['blind_n1_diff_weighted']}  same sign "
              f"{d['same_sign']}")
    print(f"  reference agreement (disagreements, not error rates): {json.dumps(agree)}\n-> {out}")


if __name__ == "__main__":
    main()
