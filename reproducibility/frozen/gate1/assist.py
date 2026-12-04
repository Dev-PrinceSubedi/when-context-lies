"""Step 3 assistance: gazetteer, candidate transcripts (Parakeet, YouTube json3), place-name drafts.

Protocol (Claude + ChatGPT, 2026-11-28): human-verified, ASR-assisted answer key.
  * candidates come from context-free, non-Whisper sources only;
  * blind-first clips (practice + 20 audit clips) get NO transcript or draft until their blind
    labels are done; at release the blind rows are hashed so later edits are detectable;
  * the draft is a convenience: the annotator still listens to every whole clip.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

STATES = {"MS": "Mississippi", "LA": "Louisiana", "AL": "Alabama", "TN": "Tennessee",
          "KY": "Kentucky", "AR": "Arkansas"}
PLACE_SUFFIX = re.compile(
    r"\s+(city and borough|metropolitan government \(balance\)|consolidated government \(balance\)|"
    r"unified government \(balance\)|\(balance\)|city|town|village|cdp|municipality|borough|urban county)$",
    re.I)
COUNTY_WORDS = {"county", "parish", "counties", "parishes"}
NOT_A_NAME = {"the", "a", "an", "this", "that", "these", "those", "each", "every", "our", "your", "their",
              "its", "whole", "entire", "same", "next", "neighboring", "neighbouring", "adjacent", "which",
              "what", "one", "per", "other", "another", "home", "local", "of", "in", "and", "or"}
ABBR = {"st": "saint", "ste": "sainte", "mt": "mount", "ft": "fort"}
ROAD_SUFFIX = {"drive", "road", "way", "street", "lane", "avenue", "boulevard", "highway", "pike", "trail",
               "circle", "court", "parkway", "cove", "loop", "place", "terrace", "rd", "dr", "ave", "blvd", "ln"}
ROAD_NUMBERED = {"highway", "interstate", "route", "hwy"}
# lowercase text (YouTube captions): a smaller suffix set and a stoplist for the words before it
ROAD_SUFFIX_LC = {"drive", "road", "way", "street", "lane", "avenue", "boulevard", "highway", "parkway", "circle", "court"}
ROAD_STOP_LC = {"the", "a", "an", "this", "that", "these", "those", "which", "what", "same", "any", "some", "no", "all",
                "every", "either", "other", "another", "each", "only", "whole", "half", "long", "right", "wrong", "way",
                "you", "we", "they", "i", "he", "she", "it", "me", "us", "them", "your", "our", "their", "my", "his",
                "her", "its", "to", "on", "in", "at", "by", "of", "off", "down", "up", "across", "along", "over", "under",
                "into", "onto", "from", "for", "with", "near", "toward", "towards", "and", "or", "but", "so", "not",
                "dont", "cant", "wont", "please", "just", "test", "dirt", "gravel", "back", "side", "main", "country",
                "private", "paved", "rural", "open", "slick", "wet", "busy", "major", "local", "next", "first", "last",
                "be", "is", "are", "was", "were", "go", "get", "got", "take", "make", "find", "give", "drive", "road",
                "street", "lane", "home", "out", "there", "here", "now", "then", "know", "see", "say", "said", "around"}


def norm_tokens(text: str) -> list[str]:
    t = text.casefold().replace("’", "'").replace("-", " ").replace(".", " ")
    toks = [re.sub(r"[^a-z0-9]", "", w.replace("'", "")) for w in t.split()]
    return [ABBR.get(w, w) for w in toks if w]


def norm(text: str) -> str:
    return " ".join(norm_tokens(text))


# ---------------------------------------------------------------- gazetteer
def _read_text_any(path: Path) -> list[tuple[str, str]]:
    """Return [(member_name, text)] for a .txt/.csv or every text member of a .zip."""
    def dec(b: bytes) -> str:
        try:
            return b.decode("utf-8-sig")
        except UnicodeDecodeError:
            return b.decode("latin-1")
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            return [(n, dec(z.read(n))) for n in z.namelist() if n.lower().endswith((".txt", ".csv"))]
    return [(path.name, dec(path.read_bytes()))]


def _table(text: str) -> list[dict]:
    first = text.splitlines()[0] if text else ""
    delim = "|" if first.count("|") > first.count("\t") and first.count("|") > first.count(",") else \
        ("\t" if first.count("\t") >= first.count(",") else ",")
    rd = csv.DictReader(io.StringIO(text), delimiter=delim)
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rd]


def load_census(path: Path, kind: str, states=STATES) -> list[dict]:
    out = []
    for _, text in _read_text_any(path):
        for r in _table(text):
            if r.get("USPS") not in states or not r.get("NAME"):
                continue
            name = r["NAME"]
            if kind == "place":
                name = PLACE_SUFFIX.sub("", name).strip()
            out.append({"id": f"census:{r['GEOID']}", "name": name, "kind": kind, "state": r["USPS"],
                        "source": "census2020", "historical": False})
    return out


def load_gnis(path: Path, states=STATES) -> list[dict]:
    full = {v: k for k, v in STATES.items() if k in states}
    out = []
    for _, text in _read_text_any(path):
        for r in _table(text):
            if r.get("feature_class", "").lower() != "populated place" or r.get("state_name") not in full:
                continue
            name = r.get("feature_name", "")
            hist = "(historical)" in name.lower()
            name = re.sub(r"\s*\(historical\)\s*", "", name, flags=re.I).strip()
            if name:
                out.append({"id": f"gnis:{r.get('feature_id')}", "name": name, "kind": "place",
                            "state": full[r["state_name"]], "source": "gnis", "historical": hist,
                            "county": r.get("county_name", "")})
    return out


GAZ_FIELDS = ["id", "name", "norm", "kind", "state", "source", "historical", "county"]


def build_gazetteer(counties: Path, places: Path, gnis: Path | None, dst: Path) -> dict:
    rows = load_census(counties, "county") + load_census(places, "place") + (load_gnis(gnis) if gnis else [])
    if not any(r["kind"] == "county" for r in rows) or not any(r["source"] == "census2020" and r["kind"] == "place" for r in rows):
        raise ValueError("gazetteer files did not parse: expected Census 2020 counties and places (USPS/GEOID/NAME columns)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=GAZ_FIELDS)
        w.writeheader()
        for r in sorted(rows, key=lambda r: (r["state"], r["kind"], r["name"], r["id"])):
            w.writerow({**{k: r.get(k, "") for k in GAZ_FIELDS}, "norm": norm(r["name"])})
    by = {}
    for r in rows:
        by[f"{r['source']}:{r['kind']}"] = by.get(f"{r['source']}:{r['kind']}", 0) + 1
    return {"rows": len(rows), "by_source_kind": by, "states": sorted(STATES)}


def load_index(gaz_csv: Path) -> dict:
    """norm name -> set of kinds; county names are indexed with and without 'county'/'parish'."""
    idx: dict[str, set] = {}
    with open(gaz_csv, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["historical"] == "True":
                continue
            n = r["norm"]
            idx.setdefault(n, set()).add(r["kind"])
            if r["kind"] == "county":
                bare = re.sub(r"\s+(county|parish)$", "", n)
                idx.setdefault(bare, set()).add("county")
    return idx


# ---------------------------------------------------------------- candidate words
def json3_words(path: Path, start: float, end: float) -> list[dict]:
    """Caption words with media time in [start, end), shifted to clip time.

    Only a single-word segment with its own tOffsetMs has word-level timing (t_res="word").
    Words of a multi-word or untimed segment get the segment start as `start` and the next
    segment's start as `start_hi` (t_res="segment"): no precision is invented."""
    d = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for e in d.get("events", []):
        t0 = e.get("tStartMs", 0)
        ev_end = t0 + e.get("dDurationMs", 0)
        segs = [x for x in (e.get("segs") or []) if x.get("utf8", "").strip()]
        for k, sg in enumerate(segs):
            s_ms = t0 + sg.get("tOffsetMs", 0)
            nxt = t0 + segs[k + 1].get("tOffsetMs", 0) if k + 1 < len(segs) else max(ev_end, s_ms)
            ws = sg["utf8"].split()
            exact = len(ws) == 1 and ("tOffsetMs" in sg or k == 0)
            for w in ws:
                t = s_ms / 1000
                if start <= t < end:
                    out.append({"text": w, "start": round(t - start, 2),
                                "start_hi": round((s_ms if exact else max(nxt, s_ms)) / 1000 - start, 2),
                                "t_res": "word" if exact else "segment"})
    return out


def parakeet_words(result) -> list[dict]:
    """parakeet-mlx AlignedResult -> words with token-level start times.

    Words come from each sentence's text; times come from aligning the sentence's characters
    (spaces ignored) with the token characters, so it does not depend on how the tokenizer marks
    word boundaries. If the characters do not line up, falls back to space-marked token grouping
    and flags t_res="token-fallback"."""
    out = []
    for s in getattr(result, "sentences", []) or []:
        text = (getattr(s, "text", "") or "").strip()
        toks = getattr(s, "tokens", None) or []
        words = text.split()
        if not toks:
            out += [{"text": w, "start": round(float(s.start), 2), "t_res": "sentence"} for w in words]
            continue
        chars = [(ch, float(t.start)) for t in toks for ch in t.text.replace("▁", " ") if not ch.isspace()]
        flat = [ch for w in words for ch in w]
        if [c for c, _ in chars] == flat:
            k = 0
            for w in words:
                out.append({"text": w, "start": round(chars[k][1], 2), "t_res": "token"})
                k += len(w)
            continue
        grp = []
        for t in toks:
            txt = t.text.replace("▁", " ")
            if not grp or txt.startswith(" "):
                grp.append({"text": txt.strip(), "start": round(float(t.start), 2), "t_res": "token-fallback"})
            else:
                grp[-1]["text"] += txt
        out += [g for g in grp if g["text"]]
    return out


def find_candidates(words: list[dict], idx: dict, max_n: int = 4) -> list[dict]:
    """Longest-first gazetteer n-gram matches, plus '<word> County/Parish' even when not in the gazetteer."""
    toks = [norm_tokens(w["text"]) for w in words]
    flat, pos = [], []
    for i, ts in enumerate(toks):
        for t in ts:
            flat.append(t)
            pos.append(i)
    out, i = [], 0
    is_cap = lambda j: words[pos[j]]["text"][:1].isupper()
    while i < len(flat):
        hit = None
        # roads first, so 'Lake Point Drive' stays one name and 'Point'/'Way' never become separate rows
        if flat[i] in ROAD_NUMBERED and i + 1 < len(flat) and flat[i + 1].isdigit():
            hit = (2, "road")
        elif is_cap(i) and flat[i] not in NOT_A_NAME | ROAD_SUFFIX:
            j = i
            while j < len(flat) and j - i < 3 and is_cap(j) and flat[j] not in ROAD_SUFFIX and flat[j] not in NOT_A_NAME:
                j += 1
            if j < len(flat) and j > i and flat[j] in ROAD_SUFFIX and is_cap(j):
                hit = (j - i + 1, "road")
        if hit is None and not is_cap(i):
            # conservative lowercase roads: 1-2 non-stoplist words of >= 3 letters, then a lowercase road suffix
            for k in (2, 1):
                j = i + k
                if j < len(flat) and flat[j] in ROAD_SUFFIX_LC and not is_cap(j) and all(
                        flat[x].isalpha() and len(flat[x]) >= 3 and flat[x] not in ROAD_STOP_LC
                        and not is_cap(x) for x in range(i, j)):
                    hit = (k + 1, "road")
                    break
        if hit:
            n_use, kind = hit
            ws = sorted({pos[k] for k in range(i, i + n_use)})
            w0 = words[ws[0]]
            out.append({"text": " ".join(words[k]["text"] for k in ws).strip(" ,.;:!?"),
                        "start": w0["start"], "start_hi": w0.get("start_hi", w0["start"]),
                        "t_res": w0.get("t_res", "word"), "type": kind, "in_gazetteer": False})
            i += n_use
            continue
        for n in range(min(max_n, len(flat) - i), 0, -1):
            key = " ".join(flat[i:i + n])
            if key in idx and key not in COUNTY_WORDS:
                nxt = flat[i + n] if i + n < len(flat) else ""
                cap = words[pos[i]]["text"][:1].isupper()
                if n == 1 and not (cap or nxt in COUNTY_WORDS):
                    continue  # lowercase single words are too often ordinary words
                n_use = n + (1 if nxt in COUNTY_WORDS else 0)
                kind = "county" if (nxt in COUNTY_WORDS or idx[key] == {"county"}) else "place"
                hit = (n_use, kind)
                break
        gaz = hit is not None
        if hit is None and i + 1 < len(flat) and flat[i + 1] in COUNTY_WORDS and flat[i] not in COUNTY_WORDS | NOT_A_NAME:
            hit = (2, "county")            # e.g. a garbled county name the gazetteer does not know
        if hit:
            n_use, kind = hit
            ws = sorted({pos[j] for j in range(i, i + n_use)})
            w0 = words[ws[0]]
            out.append({"text": " ".join(words[j]["text"] for j in ws).strip(" ,.;:!?"),
                        "start": w0["start"], "start_hi": w0.get("start_hi", w0["start"]),
                        "t_res": w0.get("t_res", "word"), "type": kind, "in_gazetteer": gaz})
            i += n_use
        else:
            i += 1
    return out


def _base(text: str) -> str:
    return "".join(t for t in norm_tokens(text) if t not in COUNTY_WORDS)


def compatible(a: str, b: str, min_ratio: float = 0.6) -> bool:
    """Could a and b be two recognitions of the same spoken name? ('Amite' ~ 'a mitt', not ~ 'Pike')."""
    from difflib import SequenceMatcher
    x, y = _base(a), _base(b)
    if not x or not y:
        return False
    if x == y or (min(len(x), len(y)) >= 4 and (x in y or y in x)):
        return True
    return SequenceMatcher(None, x, y).ratio() >= min_ratio


def _close(a: dict, b: dict, tol: float) -> bool:
    return a["start"] - tol <= b.get("start_hi", b["start"]) and b["start"] - tol <= a.get("start_hi", a["start"])


SOURCE_PRIORITY = ["blind", "parakeet", "youtube"]


def merge_candidates(by_source: dict[str, list[dict]], tol: float = 1.5) -> list[dict]:
    """One draft row per spoken occurrence. Candidates from different sources merge only when they are
    close in time AND their names are compatible; at most one candidate per source per row.
    Close-but-incompatible candidates stay separate rows, each with a note naming the other."""
    items = [(src, c) for src in SOURCE_PRIORITY for c in by_source.get(src, [])]
    rows: list[dict] = []
    for src, c in items:
        best = None
        for r in rows:
            if src in r["_members"] or not _close(r, c, tol):
                continue
            if all(compatible(m["text"], c["text"]) for m in r["_members"].values()):
                d = abs(r["start"] - c["start"])
                if best is None or d < best[0]:
                    best = (d, r)
        if best:
            best[1]["_members"][src] = c
        else:
            rows.append({**c, "start_hi": c.get("start_hi", c["start"]), "_members": {src: c}})
    out = []
    for r in rows:
        mem = r["_members"]
        lead = next(s for s in SOURCE_PRIORITY if s in mem)
        rep = mem[lead]
        # spelling-only differences ('Lakeshore Drive' / 'lake shore drive') are not alternative readings
        alts = sorted({f"{m['text']} ({s})" for s, m in mem.items()
                       if norm(m["text"]).replace(" ", "") != norm(rep["text"]).replace(" ", "")})
        timed = [m for s, m in mem.items() if m.get("t_res", "word") != "segment"]
        start = min(m["start"] for m in timed) if timed else rep["start"]
        out.append({"text": rep["text"], "start": start, "type": rep.get("type", "place"),
                    "in_gazetteer": any(m.get("in_gazetteer", True) for m in mem.values()),
                    "sources": "+".join(s for s in SOURCE_PRIORITY if s in mem),
                    "alternatives": "; ".join(alts), "approx_time": not timed,
                    "keep": {k: rep[k] for k in ("confidence", "boundary_cut", "speaker", "alternatives_human")
                             if k in rep},
                    "_m": mem})
    for r in out:
        # a nearby different name is a CONFLICT only if some source heard it instead of r (it has a source r lacks);
        # names that the same sources all heard (e.g. a list of streets read out quickly) are not in conflict
        mine = set(r["sources"].split("+"))
        near = [f"{o['text']} ({o['sources']})" for o in out if o is not r
                and set(o["sources"].split("+")) - mine
                and any(_close(a, b, tol) for a in r["_m"].values() for b in o["_m"].values())]
        r["conflicts"] = "; ".join(near)
    for r in out:
        del r["_m"]
    return sorted(out, key=lambda r: r["start"])


def readalong(clip_id: str, pk: list[dict] | None, yt: list[dict], lo: float, hi: float) -> str:
    def block(name, ws):
        if ws is None:
            return f"--- {name}: not available ---\n"
        cur, mark_lo, mark_hi = [], False, False
        for k, w in enumerate(ws):
            if not mark_lo and w["start"] >= lo:
                cur.append(f"\n>>> SCORED PART STARTS ({lo:.1f} s) >>>\n"); mark_lo = True
            if not mark_hi and w["start"] >= hi:
                cur.append(f"\n<<< SCORED PART ENDS ({hi:.1f} s) <<<\n"); mark_hi = True
            tag = "~" if w.get("t_res") == "segment" else ""
            cur.append(f"[{tag}{w['start']:.1f}] {w['text']}" if k % 6 == 0 else w["text"])
        return f"--- {name} ---\n" + " ".join(cur).replace(" \n", "\n") + "\n"
    return (f"Clip {clip_id} — read along while you listen to the WHOLE clip. Machine text: expect errors.\n"
            f"Scored part: {lo:.1f}-{hi:.1f} s. Times in [ ] are seconds into the clip; [~ ] = caption time is approximate.\n\n"
            + block("Parakeet (NVIDIA, no context)", pk) + "\n" + block("YouTube automatic captions", yt))


def estimate_offset(pk: list[dict], yt: list[dict], window: float = 5.0, min_len: int = 4) -> dict:
    """Median (youtube - parakeet) start difference over words with WORD-level caption timing that occur
    once in each source within +-window s. n < 3 -> not measurable (reported, not assumed OK)."""
    def uniq(ws):
        c = {}
        for w in ws:
            n = norm(w["text"])
            if len(n) >= min_len:
                c.setdefault(n, []).append(w["start"])
        return {k: v[0] for k, v in c.items() if len(v) == 1}
    a = uniq(pk)
    b = uniq([w for w in yt if w.get("t_res", "word") == "word"])
    d = sorted(b[k] - a[k] for k in a.keys() & b.keys() if abs(b[k] - a[k]) <= window)
    if len(d) < 3:
        return {"n": len(d), "median_s": None, "measurable": False}
    m = d[len(d) // 2] if len(d) % 2 else (d[len(d) // 2 - 1] + d[len(d) // 2]) / 2
    return {"n": len(d), "median_s": round(m, 2), "measurable": True}


def entity_key(canonical_id: str, heard_as: str, canonical_name: str = "") -> str:
    """Scoring identity: the normalized canonical spelling (canonical_name, else what was heard). Gazetteer IDs are
    kept as metadata only, so a reference name and the same name in a hypothesis always get the same key; two
    different names never collapse into one entity. (canonical_id is accepted for backward compatibility.)"""
    return "text:" + norm(canonical_name or heard_as)


def offset_scan(pk: list[dict], yt: list[dict], max_shift: float = 30.0, bin_s: float = 0.5, min_len: int = 4) -> dict:
    """Vote over all pairs of identical words (>= min_len letters) within +-max_shift s:
    the most common (youtube - parakeet) difference, in bin_s bins. Diagnostic only."""
    from collections import Counter
    a = [(norm(w["text"]), w["start"]) for w in pk if len(norm(w["text"])) >= min_len]
    b = [(norm(w["text"]), w["start"]) for w in yt if len(norm(w["text"])) >= min_len]
    votes = Counter()
    for na, ta in a:
        for nb, tb in b:
            if na == nb and abs(tb - ta) <= max_shift:
                votes[round((tb - ta) / bin_s) * bin_s] += 1
    top = votes.most_common(2)
    return {"best_shift_s": top[0][0] if top else None, "votes": top[0][1] if top else 0,
            "second_shift_s": top[1][0] if len(top) > 1 else None, "second_votes": top[1][1] if len(top) > 1 else 0}
