"""Post-review clean-up and canonicalization of the human-reviewed mentions (Step 3, before the v1 freeze).

Everything here is deterministic, uses only the reviewed sheets, the frozen gazetteer and the Step 3 machine
transcripts (Parakeet cache, YouTube captions). It never uses NWS warning text (that would favour warning-based
prompting policies) and never uses Whisper output.
"""
import csv
import re
from difflib import SequenceMatcher
from pathlib import Path

from gate1 import assist, step3

# ---------------------------------------------------------------- what the annotator wrote
# "not a place", "not a specific place", "Not a secific place", "not a speciic place", "this is a person title not a
# place", "not a proper place", "Not a specfic place its persons name": up to two words between "not a" and the noun
NOT_PLACE = re.compile(r"\bnot\s+(?:a\s+|an\s+)?(?:[a-z']+\s+){0,2}(?:place|location|name)s?\b", re.I)
PLACEHOLDER = re.compile(r"^\s*(no|none|nothing|no place|no places|no name|no names|n/?a)\s*[.!]?\s*$", re.I)
SYSTEM_NOTE = ("not in gazetteer", "different name near same time", "caption time approximate",
               "onset approximate", "qa-clean", "canon:")

GENERIC = {"north", "south", "east", "west", "northern", "southern", "eastern", "western", "central", "northeast",
           "northwest", "southeast", "southwest", "northeastern", "northwestern", "southeastern", "southwestern",
           "side", "part", "parts", "portion", "portions", "area", "areas", "line", "lines", "county", "counties",
           "parish", "parishes", "the", "of", "our", "your", "populated", "rural", "upper", "lower", "far", "and",
           "state", "highway", "region", "city", "town", "this", "that", "these", "those", "other", "neighboring"}


MACHINE_ALT = re.compile(r"\((?:blind|parakeet|youtube)(?:\+(?:blind|parakeet|youtube))*\)\s*$", re.I)
SPELLING = re.compile(r"spell|speel|spel+ing", re.I)


def user_text(m: dict) -> str:
    """What the annotator typed: alternatives plus the notes with the machine-written parts removed
    ('not in gazetteer', 'different name near same time: X (parakeet+youtube); Y (youtube)', ...)."""
    parts = [p.strip() for p in (m.get("notes") or "").split(";")]
    own = [p for p in parts if p and not p.lower().startswith(SYSTEM_NOTE) and not MACHINE_ALT.search(p)]
    return " ; ".join([m.get("alternatives") or ""] + own)


def says_not_a_place(m: dict) -> bool:
    return bool(NOT_PLACE.search(user_text(m)))


def is_generic(name: str) -> bool:
    toks = assist.norm_tokens(name)
    return bool(toks) and all(t in GENERIC for t in toks)


# ---------------------------------------------------------------- transcript context
def phrase_followed_by_name(words: list[dict], heard_as: str, onset: float, gidx: dict) -> str | None:
    """If the generic phrase is directly followed by a gazetteer name or a state ('South Mississippi', 'west Lamar
    County'), return that continuation: the row may be a fragment of a longer name and must not be retyped blindly."""
    toks = assist.norm_tokens(heard_as)
    seq = [(assist.norm(w["text"]), w["start"]) for w in words]
    seq = [(t, s) for t, s in seq if t]
    states = {assist.norm(v) for v in assist.STATES.values()}
    for i in range(len(seq)):
        if abs(seq[i][1] - onset) > 2.0 or seq[i][0].split()[0] != toks[0]:
            continue
        flat, j = [], i
        while j < len(seq) and len(flat) < len(toks):
            flat += seq[j][0].split()
            j += 1
        if flat[:len(toks)] != toks:
            continue
        nxt = [seq[k][0] for k in range(j, min(j + 3, len(seq)))]
        for n in range(len(nxt), 0, -1):
            cand = " ".join(nxt[:n])
            if cand in gidx or cand in states:
                return cand
    return None


# ---------------------------------------------------------------- gazetteer lookup
HOME_STATE = {"WHLT": "MS", "WKRN": "TN", "WLBT": "MS"}


def home_state(broadcast: str, override: dict | None = None) -> str | None:
    if override and broadcast in override:
        return override[broadcast]
    for k, v in HOME_STATE.items():
        if broadcast.upper().startswith(k):
            return v
    return None


def load_gazetteer(gaz_csv: Path) -> list[dict]:
    with open(gaz_csv, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("historical") != "True"]


def _key(name: str, kind: str) -> str:
    n = assist.norm(name)
    return re.sub(r"\s+(county|parish)$", "", n) if kind == "county" else n


def build_lookup(gaz: list[dict]) -> dict:
    """(kind, key) -> gazetteer rows. County keys drop the 'county'/'parish' word."""
    out: dict = {}
    for r in gaz:
        out.setdefault((r["kind"], _key(r["name"], r["kind"])), []).append(r)
    return out


def _pick(rows: list[dict]) -> dict | None:
    """One entity from several rows for the same name in the same state: Census before GNIS; still several -> None."""
    if not rows:
        return None
    census = [r for r in rows if r["source"] == "census2020"]
    pool = census or rows
    return pool[0] if len(pool) == 1 else None


COUNTY_FUZZY, PLACE_FUZZY, MARGIN = 0.75, 0.85, 0.10

US_STATES = {"alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware",
             "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
             "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana",
             "nebraska", "nevada", "new hampshire", "new jersey", "new mexico", "new york", "north carolina",
             "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina",
             "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington", "west virginia",
             "wisconsin", "wyoming"}


def soundex(word: str) -> str:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return ""
    codes = {**dict.fromkeys("bfpv", "1"), **dict.fromkeys("cgjkqsxz", "2"), **dict.fromkeys("dt", "3"),
             "l": "4", **dict.fromkeys("mn", "5"), "r": "6"}
    out, prev = w[0].upper(), codes.get(w[0], "")
    for ch in w[1:]:
        c = codes.get(ch, "")
        if c and c != prev:
            out += c
        if ch not in "hw":
            prev = c
    return (out + "000")[:4]


def _home_candidate(look: dict, key: str, kind: str, home: str):
    """Spelling (similarity) or sound-alike (Soundex) candidate among the home state's names of this kind."""
    flat = key.replace(" ", "")
    names = [k for k, rs in look.items() if k[0] == kind and any(r["state"] == home for r in rs)]
    thr = COUNTY_FUZZY if kind == "county" else PLACE_FUZZY
    scored = sorted(((SequenceMatcher(None, flat, k[1].replace(" ", "")).ratio(), k) for k in names), reverse=True)
    if len(flat) >= 5 and scored and scored[0][0] >= thr and (len(scored) == 1 or scored[0][0] - scored[1][0] >= MARGIN):
        return scored[0][1], f"spelling candidate ({scored[0][0]:.2f})"
    sx = " ".join(soundex(t) for t in key.split())
    same = [k for k in names if " ".join(soundex(t) for t in k[1].split()) == sx
            and abs(len(k[1].replace(" ", "")) - len(flat)) <= 2          # Soundex keeps 4 characters only
            and SequenceMatcher(None, flat, k[1].replace(" ", "")).ratio() >= 0.6]
    if len(same) == 1:
        return same[0], f"sound-alike candidate ({sx})"
    return None, ""


def lookup(look: dict, heard_as: str, kind: str, home: str | None) -> dict:
    """Canonical spelling and, only when safe, a gazetteer ID for a reviewed county/place mention.
    - ID: only if the exact name exists in the recording's home state (WHLT -> MS, WKRN -> TN) and in NO other
      gazetteer state, as one entity (Census before GNIS).
    - Exact name also (or only) in other states: no ID; the gazetteer spelling is kept as text (canonical_name).
    - No exact name in the home state: a home-state spelling or sound-alike CANDIDATE ('Forest County' -> Forrest
      County, 'Dixon County' -> Dickson County) is returned for review; it is applied only when accepted by number.
    Scoring uses the text of canonical_name (or heard_as), never the ID, so the same name always gets the same key."""
    key = _key(heard_as, kind)
    rows = look.get((kind, key), [])
    by_state: dict = {}
    for r in rows:
        by_state.setdefault(r["state"], []).append(r)
    if home in by_state:
        p = _pick(by_state[home])
        if p and len(by_state) == 1:
            return {"id": p["id"], "name": p["name"], "state": home, "method": "exact"}
        why = (f"ambiguous ({len(by_state[home])} in {home})" if not p else
               f"name in several states ({', '.join(sorted(by_state))})")
        return {"id": "none", "name": (p or by_state[home][0])["name"], "state": "", "method": why}
    if home:
        k, how = _home_candidate(look, key, kind, home)
        if k:
            p = _pick([r for r in look[k] if r["state"] == home])
            if p:
                return {"id": "none", "name": p["name"], "state": home, "method": how, "candidate": True}
    if rows:
        return {"id": "none", "name": rows[0]["name"], "state": "",
                "method": f"name only outside {home or 'home'} ({', '.join(sorted(by_state))}): text only"}
    return {"id": "none", "name": "", "state": "", "method": "no gazetteer match"}


ROADISH = re.compile(r"\b(" + "|".join(sorted(assist.ROAD_SUFFIX | assist.ROAD_NUMBERED)) + r")\b|\d", re.I)


def type_from_gazetteer(look: dict, heard_as: str, home: str | None) -> str | None:
    """A non-primary row whose text is EXACTLY one home-state county ('X County') or place: its primary type."""
    if not home or ROADISH.search(heard_as) or is_generic(heard_as):
        return None
    toks = assist.norm_tokens(heard_as)
    if toks and toks[-1] in ("county", "parish"):
        rs = [r for r in look.get(("county", _key(heard_as, "county")), []) if r["state"] == home]
        return "county" if _pick(rs) else None
    rs = [r for r in look.get(("place", assist.norm(heard_as)), []) if r["state"] == home]
    return "place" if _pick(rs) else None
