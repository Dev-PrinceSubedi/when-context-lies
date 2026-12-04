"""Gate 1 feasibility report, judged against thresholds fixed BEFORE counting.

`preregister` copies the thresholds file into <out>/prereg/ with a timestamp
and SHA-256. The report always uses the earliest pre-registered copy and warns
if the working thresholds file has changed since.
"""

from __future__ import annotations

import hashlib
import shutil
from datetime import datetime, timezone
from pathlib import Path

import yaml


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def preregister(thresholds_path, out_dir) -> Path:
    d = Path(out_dir) / "prereg"
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dst = d / f"thresholds_{stamp}.yaml"
    shutil.copyfile(thresholds_path, dst)
    with open(d / "log.txt", "a", encoding="utf-8") as f:
        f.write(f"{stamp}\t{dst.name}\tsha256={sha256(dst)}\n")
    return dst


def load_prereg(thresholds_path, out_dir) -> tuple[dict, str]:
    d = Path(out_dir) / "prereg"
    files = sorted(d.glob("thresholds_*.yaml")) if d.exists() else []
    if not files:
        raise SystemExit("No pre-registered thresholds. Run `python run_gate1.py preregister` before counting.")
    first = files[0]
    note = f"Thresholds pre-registered in `{first.name}` (sha256 {sha256(first)[:16]}...)."
    if sha256(first) != sha256(thresholds_path):
        note += " WARNING: the working thresholds file differs from the pre-registered copy; the pre-registered one is used."
    return yaml.safe_load(first.read_text()), note


def _status(ok: bool | None, borderline: bool = False) -> str:
    if ok is None:
        return "PENDING"
    if borderline:
        return "BORDERLINE"
    return "PASS" if ok else "FAIL"


def check1_status(th: dict, diags: dict, expected: list[str] | None, crosschecks: dict | None) -> tuple[str, list[str]]:
    """Never PASS by default.

    FAIL         no data, zero events, missing NEW products, or any independent source shows a loss.
    PROVISIONAL  data loaded and the final-state index agrees, but intermediate updates have NOT been
                 checked against an independent per-product inventory. A final-state index alone can
                 never certify a complete history (ChatGPT round-2 finding 1).
    REVIEW       inventory clean but heuristic flags (ETN gaps, long update silences) remain unexplained.
    PASS         every outbreak: final-state index clean AND per-product inventory clean, no open flags.
    """
    reasons: list[str] = []
    expected = list(expected or [])
    if not diags:
        return "FAIL", ["no warning data loaded"]
    absent = [o for o in expected if o not in diags]
    if absent:
        reasons.append(f"no warning data for {absent}")
    empty = [o for o, d in diags.items() if d.get("n_events", 0) == 0]
    if empty:
        reasons.append(f"zero events parsed for {empty}")
    if reasons:
        return "FAIL", reasons
    cc = crosschecks or {}
    fail = False
    for o, d in diags.items():
        if len(d["events_missing_new"]) > th.get("check1_max_events_missing_new", 0):
            reasons.append(f"{o}: {len(d['events_missing_new'])} events missing their NEW product")
            fail = True
        c = cc.get(o) or {}
        if c and not c.get("clean", False):
            reasons.append(f"{o}: final-state index shows {len(c.get('missing_in_replay', []))} missing events and "
                           f"{len(c.get('updates_maybe_missing', []))} events with later updates than our last product")
            fail = True
        inv = c.get("inventory")
        if inv and not inv.get("inventory_clean", False):
            reasons.append(f"{o}: independent inventory lists {len(inv['missing_updates'])} updates we do not have")
            fail = True
    if fail:
        return "FAIL", reasons
    no_index = [o for o in diags if not (cc.get(o) or {}).get("clean")]
    no_inv = [o for o in diags if not ((cc.get(o) or {}).get("inventory") or {}).get("inventory_clean")]
    if no_index or no_inv:
        if no_index:
            reasons.append(f"no final-state index cross-check for {no_index}")
        if no_inv:
            reasons.append(f"intermediate updates not checked against an independent per-product inventory for {no_inv}")
        return "PROVISIONAL", reasons
    flags = []
    for o, d in diags.items():
        if d["etn_gaps"]:
            flags.append(f"{o}: ETN gaps {d['etn_gaps']}")
        if d.get("update_gaps"):
            flags.append(f"{o}: {len(d['update_gaps'])} long silences between updates")
    if flags:
        return "REVIEW", flags + ["explain each in the experiment log, then re-run"]
    return "PASS", ["every outbreak matches both the final-state index and an independent per-product inventory"]


def build_report(th: dict, prereg_note: str, diags: dict, windows: dict, episodes: dict,
                 sampling: dict, scores: dict | None, expected_outbreaks: list[str] | None = None,
                 crosschecks: dict | None = None, notes: list[str] | None = None) -> str:
    L = ["# Gate 1 feasibility report", "",
         f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. {prereg_note}", "",
         "All counts below come from the files in this output folder. Nothing here is a scientific finding; "
         "it only says whether the main experiment can be run.", ""]
    for n in notes or []:
        L += [f"> {n}", ""]

    # Check 1
    L += ["## Check 1: causal replay of warning updates", "",
          "| Outbreak | Events | Missing NEW product | End inferred from VTEC | ETN gaps | NEW/CON segments without names | Index cross-check |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    cc = crosschecks or {}
    for ob, d in diags.items():
        gaps = sum(len(v) for v in d["etn_gaps"].values())
        frac = d["segments_without_names_frac"]
        c = cc.get(ob)
        cs = "not run" if c is None else ("clean" if c["clean"] else
                                          f"{len(c['missing_in_replay'])} missing, {len(c['updates_maybe_missing'])} stale")
        L.append(f"| {ob} | {d['n_events']} | {len(d['events_missing_new'])} | "
                 f"{len(d['events_end_inferred_from_vtec'])} | {gaps} | "
                 f"{'' if frac is None else f'{frac:.0%}'} | {cs} |")
    st, why = check1_status(th, diags, expected_outbreaks, crosschecks)
    L += ["", f"**Status: {st}.** " + "; ".join(why) + ". Never fill a gap with the event database's final state.",
          ""]

    # Check 2
    L += ["## Check 2: context disagreement (from the feed alone)", "",
          "| Broadcast | Windows | Disagreement minutes | Episodes (nested in outbreak) |", "| --- | --- | --- | --- |"]
    tot_min = 0.0
    for b, ws in windows.items():
        m = sum(w["minutes"] for w in ws)
        tot_min += m
        L.append(f"| {b} | {len(ws)} | {m:.0f} | {len(episodes.get(b, []))} |")
    c2_ok = tot_min >= th.get("check2_min_disagreement_minutes", 30)
    L += ["", f"**Status: {_status(c2_ok)}** ({tot_min:.0f} min total; target "
          f"{th.get('check2_min_disagreement_minutes', 30)} min).", ""]

    # Check 3
    L += ["## Check 3: two-sided audio check (blind annotation)", ""]
    if not scores or scores["check3"]["clips_annotated"] == 0:
        L += ["No annotated clips scored yet. **Status: PENDING.**", ""]
        c3 = None
    else:
        c3 = scores["check3"]
        vn = c3["verified_names"]
        L += [f"- Clips annotated: {c3['clips_annotated']} ({scores['annotated_hours']:.2f} h), sampled from "
              f"{sampling.get('n_clips', '?')} feed-selected clips.",
              f"- Place names verified by ear: {vn} (by outbreak: {c3['by_outbreak']}).",
              f"- Missed by no-context Whisper: {c3['missed_by_no_context']}; false detections: "
              f"{c3['false_detections_no_context']}; clips with spoken names but none detected: "
              f"{c3['clips_with_names_but_none_detected']}.",
              "- These are sample counts; scale to all disagreement minutes only as a rough planning estimate.", ""]
        lo, hi = th.get("check3_stop_below", 15), th.get("check3_min_verified_names", 40)
        st = "PASS" if vn >= hi else ("FAIL" if vn < lo else "BORDERLINE")
        L += [f"**Status: {st}** (targets: stop below {lo}, pass at {hi}).", ""]

    # Check 4
    L += ["## Check 4: useful context-induced entity changes", ""]
    if not scores or not scores.get("check4"):
        L += ["No ASR outputs scored yet. **Status: PENDING.**", ""]
    else:
        L += ["**4a. Responsiveness** (each policy vs no context; occurrence counts):", "",
              "| Condition | Clips | Text changed | Corrected | Lost | Inserted | Removed false | Verified changes | Unsupported/h | Outbreaks with changes |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        best, best_obs = 0, set()
        for cond, d in sorted(scores["check4"].items()):
            uph = d["unsupported_per_hour"]
            L.append(f"| {cond} | {int(d['clips'])} | {d['text_changed_frac']:.0%} | {int(d['corrected'])} | "
                     f"{int(d['lost'])} | {int(d['inserted'])} | {int(d['removed_false'])} | "
                     f"{int(d['verified_entity_changes'])} | {'' if uph is None else f'{uph:.1f}'} | "
                     f"{len(d['outbreaks_with_changes'])} |")
            if d["verified_entity_changes"] > best:
                best, best_obs = int(d["verified_entity_changes"]), set(d["outbreaks_with_changes"])
        need, need_ob = th.get("check4_min_verified_changes", 10), th.get("check4_min_outbreaks_with_changes", 2)
        ok_a = best >= need and len(best_obs) >= need_ob
        L += ["", f"4a result: {'met' if ok_a else 'not met'} (best condition {best} verified changes across "
              f"{len(best_obs)} outbreaks; targets {need} and {need_ob}).", ""]

        p1 = scores.get("p1") or {}
        need_p1 = th.get("check4b_min_p1_verified_changes", 5)
        need_p1_ob = th.get("check4b_min_p1_outbreaks", 2)
        n_ob = len([o for o, v in (p1.get("by_outbreak") or {}).items() if v > 0])
        L += ["**4b. Primary pair P1** (history_aware vs active_only on the same clips):", "",
              f"- Clips with both conditions: {p1.get('clips', 0)}; prompts differ: {p1.get('prompts_differ', 0)}; "
              f"transcripts differ: {p1.get('text_differs', 0)}.",
              f"- Verified entity changes: {p1.get('verified_changes', 0)} (corrected {p1.get('corrected', 0)}, "
              f"lost {p1.get('lost', 0)}, inserted {p1.get('inserted', 0)}, removed false "
              f"{p1.get('removed_false', 0)}) across {n_ob} outbreaks.", ""]
        ok_b = p1.get("verified_changes", 0) >= need_p1 and n_ob >= need_p1_ob
        L += [f"4b result: {'met' if ok_b else 'not met'} (targets {need_p1} changes across {need_p1_ob} outbreaks).",
              ""]
        st = "PASS" if (ok_a and ok_b) else "FAIL"
        L += [f"**Status: {st}.** Both 4a and 4b are required: a change produced only by a secondary policy "
              "does not show that the primary comparison can be measured. If 4b is not met, the main "
              "experiment has nothing to compare and the topic should be dropped or redesigned.", ""]

    # Check 5
    L += ["## Check 5: independent outbreaks", ""]
    if c3:
        n_ob = sum(1 for v in c3["by_outbreak"].values() if v > 0)
        need = th.get("check5_min_outbreaks_confirmatory", 6)
        mode = "confirmatory test possible" if n_ob >= need else "P1 must be reported as exploratory"
        L += [f"Outbreak days with verified names in disagreement windows: {n_ob} (need {need} for a confirmatory "
              f"P1). **{mode}.** Episodes are nested within outbreaks and are not independent.", ""]
    else:
        L += ["**PENDING.**", ""]

    # Check 6
    L += ["## Check 6: fair history-aware baseline", ""]
    has = bool(scores and "history_aware" in scores.get("check4", {}))
    L += [("History-aware condition was run from past audio only, but as a PROXY: it filters names using an "
           "independent no-context transcript of the preceding window, not the system's own earlier output. "
           "**Status: PASS (proxy).** The main study must run a sequential causal rollout.")
          if has else "History-aware condition not run yet. **Status: PENDING.**", ""]
    return "\n".join(L)
