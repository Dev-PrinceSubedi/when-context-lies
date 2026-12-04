"""Occurrence-level scoring of ASR outputs against blind, by-ear annotations.

Annotators list EVERY spoken occurrence (a town said three times is listed three
times). Outputs are scanned for vocabulary names, longest first, masking each
match so 'Jones County' is not also counted as 'Jones'. Per name n we compare
counts: r_n (reference), a_n (no-context output), c_n (with-context output).

Gate check 3 (two-sided audio check, occurrence level):
  verified      sum r_n
  missed        sum max(r_n - a_n, 0)
  false         sum max(a_n - r_n, 0)
Gate check 4 (context-induced changes, occurrence level, relative to no context):
  corrected     sum max(min(r,c) - min(r,a), 0)    more spoken occurrences recovered
  lost          sum max(min(r,a) - min(r,c), 0)    spoken occurrences lost
  inserted      sum max(over(c) - over(a), 0)      more unspoken occurrences, over(x)=max(x-r,0)
  removed_false sum max(over(a) - over(c), 0)
  substitutions_est  per clip min(lost + residual misses, inserted): an ESTIMATE; exact
                     substitution needs timestamped labels (planned for the main study)
Mere text differences are reported separately and never count as changes.

Limitation: names are found by matching a per-clip vocabulary (every name any
policy offered, every annotated name, an optional gazetteer). An unspoken name
outside that vocabulary is not detected as an insertion.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict

from .nwsparse import normalize_name

P1_PAIR = ("active_only", "history_aware")  # changes are counted for history_aware relative to active_only


def load_annotations(path) -> dict[str, dict]:
    out = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            done = bool((row.get("annotator") or "").strip())
            names = [n.strip() for n in (row.get("heard_place_names") or "").split(";") if n.strip()]
            roles = [r.strip() for r in (row.get("roles") or "").split(";") if r.strip()]
            out[row["clip_id"]] = {
                "complete": done, "names": names, "roles": roles,
                "unsure": (row.get("unsure") or "").strip().lower() in {"1", "y", "yes", "true"},
            }
    return out


def count_mentions(text: str, vocab: set[str]) -> Counter:
    """Occurrence counts of vocabulary names in text; longest names matched first and masked."""
    t = f" {normalize_name(text)} "
    counts: Counter = Counter()
    for v in sorted((v for v in vocab if v), key=len, reverse=True):
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])")
        hits = list(pat.finditer(t))
        if hits:
            counts[v] += len(hits)
            t = pat.sub(lambda m: " " * len(m.group(0)), t)
    return counts


def detect(text: str, vocab: set[str]) -> set[str]:
    return set(count_mentions(text, vocab))


def _over(x: int, r: int) -> int:
    return max(x - r, 0)


def compare_counts(ref: Counter, base: Counter, cond: Counter) -> dict[str, int]:
    names = set(ref) | set(base) | set(cond)
    ch = dict.fromkeys(("corrected", "lost", "inserted", "removed_false", "unsupported"), 0)
    for n in names:
        r, a, c = ref[n], base[n], cond[n]
        ch["corrected"] += max(min(r, c) - min(r, a), 0)
        ch["lost"] += max(min(r, a) - min(r, c), 0)
        ch["inserted"] += max(_over(c, r) - _over(a, r), 0)
        ch["removed_false"] += max(_over(a, r) - _over(c, r), 0)
        ch["unsupported"] += _over(c, r)
    missed_c = sum(max(ref[n] - cond[n], 0) for n in names)
    ch["substitutions_est"] = min(missed_c, ch["inserted"])
    return ch


def score(clips: list[dict], asr_rows: list[dict], ann: dict[str, dict],
          gazetteer: list[str] | None = None) -> dict:
    by_clip: dict[str, dict[str, str]] = defaultdict(dict)
    prompts: dict[str, dict[str, str]] = defaultdict(dict)
    for r in asr_rows:
        by_clip[r["clip_id"]][r["condition"]] = r["text"]
        prompts[r["clip_id"]][r["condition"]] = r.get("prompt")
    # P1 = the primary pair. Measured directly, paired on the same clip, never inferred
    # from other policies (ChatGPT round-2 finding 2).
    p1 = {"pair": list(P1_PAIR), "clips": 0, "prompts_differ": 0, "text_differs": 0,
          "corrected": 0, "lost": 0, "inserted": 0, "removed_false": 0, "verified_changes": 0,
          "by_outbreak": defaultdict(int)}
    gaz = {normalize_name(g) for g in (gazetteer or [])}

    c3 = {"clips_annotated": 0, "verified_names": 0, "missed_by_no_context": 0,
          "false_detections_no_context": 0, "clips_with_names_but_none_detected": 0,
          "clip_seconds": 0.0, "by_outbreak": defaultdict(int), "unit": "occurrences"}
    cond_tot: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    cond_outbreaks: dict[str, set] = defaultdict(set)

    for clip in clips:
        cid = clip["clip_id"]
        a = ann.get(cid)
        outs = by_clip.get(cid)
        if not a or not a["complete"] or not outs or "none" not in outs:
            continue
        vocab = set(gaz)
        for names in clip["lists"].values():
            vocab |= {normalize_name(n) for n in names}
        vocab |= {normalize_name(n) for n in clip.get("history_candidates", [])}
        ref = Counter(normalize_name(n) for n in a["names"])
        vocab |= set(ref)
        base = count_mentions(outs["none"], vocab)

        n_ref = sum(ref.values())
        c3["clips_annotated"] += 1
        c3["clip_seconds"] += clip["media_end"] - clip["media_start"]
        c3["verified_names"] += n_ref
        c3["by_outbreak"][clip["outbreak"]] += n_ref
        c3["missed_by_no_context"] += sum(max(ref[n] - base[n], 0) for n in ref)
        c3["false_detections_no_context"] += sum(_over(base[n], ref[n]) for n in base)
        if n_ref and not any(base[n] for n in ref):
            c3["clips_with_names_but_none_detected"] += 1

        for cond, text in outs.items():
            if cond == "none":
                continue
            ch = compare_counts(ref, base, count_mentions(text, vocab))
            tot = cond_tot[cond]
            for k, v in ch.items():
                tot[k] += v
            changes = ch["corrected"] + ch["lost"] + ch["inserted"] + ch["removed_false"]
            tot["verified_entity_changes"] += changes
            tot["text_changed"] += int(normalize_name(text) != normalize_name(outs["none"]))
            tot["clips"] += 1
            tot["unsupported_names"] += ch["unsupported"]
            if changes > 0:
                cond_outbreaks[cond].add(clip["outbreak"])

        a_name, b_name = P1_PAIR
        if a_name in outs and b_name in outs:
            ch = compare_counts(ref, count_mentions(outs[a_name], vocab), count_mentions(outs[b_name], vocab))
            v = ch["corrected"] + ch["lost"] + ch["inserted"] + ch["removed_false"]
            p1["clips"] += 1
            pa, pb = prompts[cid].get(a_name), prompts[cid].get(b_name)
            p1["prompts_differ"] += int(pa is not None and pb is not None and pa != pb)
            p1["text_differs"] += int(normalize_name(outs[a_name]) != normalize_name(outs[b_name]))
            for k in ("corrected", "lost", "inserted", "removed_false"):
                p1[k] += ch[k]
            p1["verified_changes"] += v
            if v:
                p1["by_outbreak"][clip["outbreak"]] += v

    hours = c3["clip_seconds"] / 3600.0
    conds = {}
    for cond, tot in cond_tot.items():
        d = dict(tot)
        d["text_changed_frac"] = d["text_changed"] / d["clips"] if d["clips"] else None
        d["unsupported_per_hour"] = d["unsupported_names"] / hours if hours else None
        d["outbreaks_with_changes"] = sorted(cond_outbreaks[cond])
        conds[cond] = d
    c3["by_outbreak"] = dict(c3["by_outbreak"])
    p1["by_outbreak"] = dict(p1["by_outbreak"])
    return {"check3": c3, "check4": conds, "p1": p1, "annotated_hours": hours}
