"""Step 4 scoring (docs/STEP4_ANALYSIS_PLAN.md section 5): one extractor and one normalization for every policy.

Vocabulary (the same for every policy and window):
  * Census 2020 counties and places of the six gazetteer states (GNIS is left out: its 31k community names include
    many everyday words such as Center, Union, Service);
  * every name in any warning product of the outbreak (the universe every policy's prompt is drawn from);
  * the frozen reference spellings (canonical_name, else heard_as), never raw misspellings that have a canonical name;
  * for county names from warnings and the reference only, also the bare form without "County"/"Parish".
Hypothesis mentions: longest match first over normalized word tokens; the first word must be capitalized in the
Whisper output (proper-noun rule, applied to every policy alike). Onset = start of the first word.
Entity = "text:" + normalized spelling, for reference and hypothesis alike (gazetteer IDs are metadata only), with a
final "county"/"parish" word dropped on BOTH sides (score_key): the reference stores a county said as bare "Pike" under
its gazetteer spelling "Pike County", and Whisper may write either form for the same spoken words. Consequence (stated
in the plan): a town and a county with the same name are one scoring entity.
Counting per window and entity (see score_window): a fixed eligibility zone [1 s, 29 s) for reference and hypothesis
alike, so the reference denominator is the same for every policy and ref == matched + missed; plus a strict version
over all occurrences. Don't-care: an entity with any uncertain/inaudible reference row in the window is not scored.
The metric is reference-relative and lexicon-detected: an "unsupported" name is one the vocabulary found in Whisper's
words that reference v1 does not have there, not an independently verified hallucination. Ordinary words that are
also place names (White, Union, Center ...) can be found when capitalized; the no-capitalization sensitivity shows
how much this matters.
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from . import assist

EDGE_S = 1.0
WINDOW_S = 30.0
MAX_NAME_TOKENS = 6


import re

_SUFFIX = re.compile(r"\s+(county|parish)$")


def score_key(entity_key: str) -> str:
    """Reference entity_key or hypothesis key -> scoring entity (county/parish word dropped)."""
    return _SUFFIX.sub("", entity_key)


def key(name: str) -> str:
    return score_key("text:" + assist.norm(name))


class Vocab:
    def __init__(self):
        self.entries: dict[tuple, dict] = {}

    def add(self, name: str, kind: str, source: str, bare: bool = False):
        """bare=True also adds a county's name without 'County'/'Parish' ('Pike County' -> 'Pike'); used for names
        in warnings and the reference only, not for every Census county (bare 'Lee', 'Wayne', 'Union' ...)."""
        toks = tuple(assist.norm_tokens(name))
        if bare and kind == "county" and len(toks) > 1 and toks[-1] in ("county", "parish"):
            self.add(name[: name.lower().rstrip().rfind(toks[-1])].strip(), kind, source)
        if not toks or len(toks) > MAX_NAME_TOKENS:
            return
        e = self.entries.setdefault(toks, {"name": name, "kind": kind, "sources": set()})
        e["sources"].add(source)
        if kind == "county":
            e["kind"] = "county"

    def __len__(self):
        return len(self.entries)


def build_vocab(gaz_csv: Path | None, warning_names: list[str], reference_rows: list[dict]) -> Vocab:
    v = Vocab()
    if gaz_csv and Path(gaz_csv).exists():
        with open(gaz_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("source") == "census2020" and r.get("historical") != "True":
                    v.add(r["name"], r["kind"], "gazetteer")
    for n in warning_names:
        toks = assist.norm_tokens(n)
        v.add(n, "county" if toks and toks[-1] in ("county", "parish") else "place", "warnings", bare=True)
    for r in reference_rows:
        if r.get("type") in ("county", "place"):
            v.add(r.get("canonical_name") or r["heard_as"], r["type"], "reference", bare=True)
    return v


def hyp_tokens(words: list[dict]) -> list[dict]:
    """Whisper words -> normalized tokens, each with its word's start time and capitalization."""
    out = []
    for w in words:
        raw = (w.get("word") or "").strip()
        cap = raw[:1].isupper()
        for i, t in enumerate(assist.norm_tokens(raw)):
            out.append({"tok": t, "start": float(w["start"]), "cap": cap and i == 0})
    return out


def extract(words: list[dict], vocab: Vocab, require_cap: bool = True) -> list[dict]:
    toks = hyp_tokens(words)
    seq = [t["tok"] for t in toks]
    out, i = [], 0
    while i < len(toks):
        hit = None
        for n in range(min(MAX_NAME_TOKENS, len(toks) - i), 0, -1):
            e = vocab.entries.get(tuple(seq[i:i + n]))
            if e and (toks[i]["cap"] or not require_cap):
                hit = (n, e)
                break
        if hit:
            n, e = hit
            out.append({"name": e["name"], "key": key(e["name"]), "kind": e["kind"], "onset": toks[i]["start"],
                        "surface": " ".join(seq[i:i + n])})
            i += n
        else:
            i += 1
    return out


def near_edge(onset: float, window_s: float = WINDOW_S) -> bool:
    return onset < EDGE_S or onset >= window_s - EDGE_S


ROW_FIELDS = ["entity", "dont_care", "ref", "hyp", "matched", "missed", "unsupported", "ref_edge", "hyp_edge",
              "strict_ref", "strict_hyp", "strict_matched", "strict_missed", "strict_unsupported"]


UNCERTAIN_MODES = ("dontcare", "absent", "present")


def _is_true(v) -> bool:
    return str(v) in ("True", "true", "1")


def score_window(ref_rows: list[dict], hyp: list[dict], window_s: float = WINDOW_S,
                 uncertain: str = "dontcare") -> list[dict]:
    """ref_rows: reference_v1 rows of ONE window, onsets relative to the window start. hyp: extract() output.
    One row per entity seen on either side (primary class only).

    PRIMARY (fixed eligibility zone [1 s, 29 s), the same for every policy): a reference occurrence is eligible if
    its onset is in the zone and it is not marked boundary-cut; a hypothesis occurrence is counted if its onset is
    in the zone. ref = eligible reference occurrences (policy-invariant denominator); matched = min(ref, hyp);
    missed = ref - matched; unsupported = hyp - matched. So ref == matched + missed and hyp == matched + unsupported.
    ref_edge / hyp_edge = occurrences outside the zone (reported, not scored).
    STRICT sensitivity (no edge rule): the same counts over all occurrences.
    Don't-care (uncertain="dontcare", primary): an entity with any uncertain/inaudible primary reference row in the
    window is not scored there (all counts 0, dont_care True). Sensitivity bounds: uncertain="absent" drops those
    rows (the name is treated as not said: hypotheses of it become unsupported); uncertain="present" scores them as
    ordinary reference rows (credit if recognized, missed otherwise)."""
    if uncertain not in UNCERTAIN_MODES:
        raise ValueError(uncertain)
    if uncertain == "absent":
        ref_rows = [r for r in ref_rows if not _is_true(r.get("dont_care"))]
    elif uncertain == "present":
        ref_rows = [{**r, "dont_care": "False"} for r in ref_rows]
    ref, ref_e, dc, nonprimary = Counter(), Counter(), set(), set()
    for r in ref_rows:
        k = score_key(r["entity_key"])
        if str(r.get("primary")) not in ("True", "true", "1"):
            nonprimary.add(k)
            continue
        if str(r.get("dont_care")) in ("True", "true", "1"):
            dc.add(k)
            continue
        if near_edge(float(r["onset_win_s"]), window_s) or r.get("boundary_cut") == "Y":
            ref_e[k] += 1
        else:
            ref[k] += 1
    hy, hy_e = Counter(), Counter()
    for h in hyp:
        (hy_e if near_edge(h["onset"], window_s) else hy)[h["key"]] += 1
    rows = []
    for k in sorted(set(ref) | set(ref_e) | set(hy) | set(hy_e) | dc):
        if k in nonprimary and not (ref[k] or ref_e[k]) and k not in dc:
            continue                        # e.g. a state or road the reference typed as non-primary
        if k in dc:
            rows.append({f: 0 for f in ROW_FIELDS} | {"entity": k, "dont_care": True})
            continue
        m = min(ref[k], hy[k])
        sr, sh = ref[k] + ref_e[k], hy[k] + hy_e[k]
        sm = min(sr, sh)
        rows.append({"entity": k, "dont_care": False, "ref": ref[k], "hyp": hy[k], "matched": m,
                     "missed": ref[k] - m, "unsupported": hy[k] - m, "ref_edge": ref_e[k], "hyp_edge": hy_e[k],
                     "strict_ref": sr, "strict_hyp": sh, "strict_matched": sm, "strict_missed": sr - sm,
                     "strict_unsupported": sh - sm})
    return rows


def words_check(text: str, words: list[dict], window_s: float = WINDOW_S) -> dict:
    """Per decoding result: do the timestamped words spell the decoded text (after normalization), and are the
    word times inside the window, start <= end, starts non-decreasing? The scorer reads words, history reads text."""
    joined = assist.norm_tokens("".join(w.get("word", "") for w in words))
    ok_text = joined == assist.norm_tokens(text)
    ok_t = all(0.0 <= float(w["start"]) <= float(w["end"]) <= window_s + 0.02 for w in words) and \
        all(float(a["start"]) <= float(b["start"]) for a, b in zip(words, words[1:]))
    return {"words_match_text": ok_text, "word_times_ok": ok_t}
