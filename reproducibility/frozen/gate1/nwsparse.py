"""Parse raw NWS warning products (TOR, SVR, SVS) into timestamped updates.

Each product is split into segments (separated by '$$'). Each segment carries
one or more P-VTEC strings, UGC zone/county codes, a polygon, and free text
from which we extract the place names a captioning system could be given:
  * 'Locations impacted include...' lists (and older variants),
  * 'This dangerous storm will be near... <place> around <time>' lines,
  * county / parish names.

Nothing here reads IEM's event database; times come from each product's own
WMO header, so a product's information is only usable after it was issued.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

WMO_RE = re.compile(r"(?m)^([A-Z]{4}\d{2}) ([A-Z]{4}) (\d{2})(\d{2})(\d{2})(?: [A-Z]{3})?[ \t]*$")
VTEC_RE = re.compile(
    r"/([OTEX])\.(NEW|CON|EXT|EXA|EXB|UPG|CAN|EXP|COR|ROU)\.([A-Z]{4})\.([A-Z]{2})\.([A-Z])\."
    r"(\d{4})\.(\d{6}T\d{4}Z)-(\d{6}T\d{4}Z)/"
)
UGC_LINE_RE = re.compile(r"^[A-Z]{2}[CZ][0-9A-Z>\-]*$")
POLY_RE = re.compile(r"LAT\.\.\.LON((?:\s+\d{4,5})+)")
INCLUDE_RE = re.compile(
    r"(?is)(?:locations impacted include|other locations impacted by (?:this|these)[a-z ]*?include"
    r"|other locations in the warning include|this includes the following locations?|locations in the warning include)"
    r"\s*(?:\.{2,3})?\s*(.+?)(?:\n[ \t]*\n|\n[ \t]*\*|\Z)"
)
# "...will be near..." block: runs until a blank line; entries may wrap across lines
# ("Spokane around 610\n  PM CDT."), and one entry can name several places ("A, B and C around 610 PM").
NEAR_BLOCK_RE = re.compile(r"(?is)will be near\.{2,3}[ \t]*\n(.+?)(?:\n[ \t]*\n|\Z)")
NEAR_ENTRY_RE = re.compile(r"(?is)\s*(.+?)\s+around\s+\d{3,4}\s*[AP]M(?:\s+[A-Z]{3})?\.?")
COUNTY_RE = re.compile(r"(?i)\b([A-Za-z\.'\-]+(?: [A-Za-z\.'\-]+){0,3}) (County|Parish)\b")

ENDING_ACTIONS = {"CAN", "EXP", "UPG"}
DIRECTION_WORDS = {
    "northern", "southern", "eastern", "western", "northeastern", "northwestern",
    "southeastern", "southwestern", "central", "north", "south", "east", "west",
    "northeast", "northwest", "southeast", "southwest", "extreme", "far", "upper", "lower",
}
STOP_WORDS = {
    "the", "of", "in", "for", "and", "warning", "tornado", "severe", "thunderstorm", "a",
    "portions", "portion", "includes", "include", "including", "remains", "effect", "until",
    "is", "cancelled", "canceled", "expired", "this", "that", "at", "near", "over", "into",
    "is", "has", "have", "been", "will", "allowed", "expire", "parts", "part",
}
# County/parish names that START with a direction word; these must not be trimmed to "Feliciana Parish"
DIRECTIONAL_PROPER = {"east baton rouge", "west baton rouge", "east feliciana", "west feliciana",
                      "east carroll", "west carroll"}
NAME_PREFIX_RE = re.compile(r"(?i)^(?:\d+\s+miles?\s+\w+\s+of\s+|near\s+|the city of\s+|city of\s+)")


@dataclass
class Vtec:
    product_class: str
    action: str
    office: str
    phenomena: str
    significance: str
    etn: int
    begin: datetime | None
    end: datetime | None

    def event_key(self, year: int) -> str:
        return f"{self.office}.{self.phenomena}.{self.significance}.{self.etn:04d}.{year}"


@dataclass
class Segment:
    product_id: str
    pil: str
    issue: datetime
    vtecs: list[Vtec]
    ugcs: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    counties: list[str] = field(default_factory=list)
    polygon: list[tuple[float, float]] = field(default_factory=list)
    storm_names: list[str] = field(default_factory=list)   # storm-POSITION places ("was located over X")


def _vtec_time(s: str) -> datetime | None:
    if s.startswith("000000"):
        return None
    return datetime.strptime(s, "%y%m%dT%H%MZ").replace(tzinfo=timezone.utc)


def resolve_header_time(day: int, hour: int, minute: int, ref: datetime) -> datetime:
    """WMO headers give only DDHHMM (UTC). Pick the year/month that puts it nearest ref."""
    best = None
    for dm in (-1, 0, 1):
        y, m = ref.year, ref.month + dm
        if m == 0:
            y, m = y - 1, 12
        elif m == 13:
            y, m = y + 1, 1
        try:
            cand = datetime(y, m, day, hour, minute, tzinfo=timezone.utc)
        except ValueError:
            continue
        if best is None or abs(cand - ref) < abs(best - ref):
            best = cand
    if best is None:
        raise ValueError(f"cannot resolve header day {day} near {ref}")
    return best


def split_products(raw: str) -> list[str]:
    """Split a multi-product text dump on WMO header lines; strip control characters."""
    raw = raw.replace("\r", "").replace("\x01", "").replace("\x03", "")
    starts = [m.start() for m in WMO_RE.finditer(raw)]
    if not starts:
        return []
    starts.append(len(raw))
    return [raw[a:b].strip("\n") for a, b in zip(starts, starts[1:])]


def parse_ugc(segment_text: str) -> list[str]:
    """Expand UGC strings such as 'MSC035-067>069-192345-' into ['MSC035','MSC067','MSC068','MSC069']."""
    lines = segment_text.split("\n")
    buf, collecting = "", False
    for line in lines:
        s = line.strip()
        if not collecting and UGC_LINE_RE.match(s) and s.endswith("-"):
            collecting = True
        if collecting:
            buf += s
            if re.search(r"\d{6}-$", s):
                break
    if not buf:
        return []
    codes, prefix = [], None
    for tok in buf.split("-"):
        if not tok or re.fullmatch(r"\d{6}", tok):
            continue
        m = re.fullmatch(r"([A-Z]{2}[CZ])?(\d{3})(?:>(\d{3}))?", tok)
        if not m:
            continue
        if m.group(1):
            prefix = m.group(1)
        if prefix is None:
            continue
        lo = int(m.group(2))
        hi = int(m.group(3)) if m.group(3) else lo
        codes.extend(f"{prefix}{n:03d}" for n in range(lo, hi + 1))
    return codes


def clean_name(s: str) -> str | None:
    s = re.sub(r"\(.*?\)", "", s)
    s = s.replace("\n", " ").strip(" .,;:*")
    s = NAME_PREFIX_RE.sub("", s).strip(" .,;:")
    s = re.sub(r"\s+", " ", s)
    if not s or len(s) > 60 or re.search(r"\d", s):
        return None
    words = s.split()
    if any(w.lower() in {"mph", "miles", "pm", "am"} for w in words):
        return None
    return " ".join(w if any(c.islower() for c in w) else w.capitalize() for w in words)


def normalize_name(s: str) -> str:
    s = s.lower().replace("-", " ")
    s = re.sub(r"[^a-z0-9 ]", "", s)
    s = re.sub(r"\bsaint\b", "st", s)
    s = re.sub(r"\bmount\b", "mt", s)
    s = re.sub(r"\bfort\b", "ft", s)
    return re.sub(r"\s+", " ", s).strip()


def _split_list(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r",| and ", text)
    out = []
    for p in parts:
        c = clean_name(p)
        if c:
            out.append(c)
    return out


STORM_LOC_RE = re.compile(r"(?is)\b(?:was|were) (?:located|confirmed|reported)\b(.+?)\bmoving\b")
_LOC_PREFIX_RE = re.compile(r"(?i)^(?:along a line extending from|over|near|\d+ miles? [a-z]+ of|over or near"
                            r"|(?:just\s+)?(?:north|south|east|west|northeast|northwest|southeast|southwest)\s+of)\s+")


def extract_storm_locations(seg_text: str) -> list[str]:
    """Places in the storm-position sentence ("At 613 PM CDT, a severe thunderstorm was located over
    Little Springs, or 17 miles north of Liberty, moving east"). Part of the warning text, so causally
    available at issue time."""
    out: list[str] = []
    for m in STORM_LOC_RE.finditer(seg_text):
        body = re.sub(r"\s+", " ", m.group(1)).strip(" ,.")
        for piece in re.split(r",\s*or\s+|\s+to\s+|,", body):
            piece = piece.strip()
            for _ in range(3):  # peel stacked prefixes: "along a line extending from near X", "7 miles north of X"
                piece = _LOC_PREFIX_RE.sub("", piece).strip()
            c = clean_name(piece)
            if c and len(c.split()) <= 4:
                out.append(c)
    return out


def extract_names(seg_text: str) -> list[str]:
    names: list[str] = []
    for m in INCLUDE_RE.finditer(seg_text):
        names.extend(_split_list(m.group(1)))
    for m in NEAR_BLOCK_RE.finditer(seg_text):
        block = re.sub(r"\s+", " ", m.group(1))
        for em in NEAR_ENTRY_RE.finditer(block):
            names.extend(_split_list(em.group(1)))
    return _dedupe(names)


def extract_counties(seg_text: str) -> list[str]:
    out = []
    if re.search(r"(?i)\bst\.? john the baptist parish\b", seg_text):
        out.append("St. John the Baptist Parish")
        seg_text = re.sub(r"(?i)\bst\.? john the baptist parish\b", " ", seg_text)
    for m in COUNTY_RE.finditer(seg_text):
        words = m.group(1).split()
        # keep the trailing run of words that are neither direction words nor stop words
        keep: list[str] = []
        for w in reversed(words):
            wl = w.lower().strip(".")
            if wl in DIRECTION_WORDS or wl in STOP_WORDS:
                if " ".join([wl] + [k.lower() for k in keep]) in DIRECTIONAL_PROPER:
                    keep.insert(0, w)
                break
            keep.insert(0, w)
        if not keep or len(keep) > 3:
            continue
        name = " ".join(w if any(c.islower() for c in w) else w.capitalize() for w in keep)
        out.append(f"{name} {m.group(2).capitalize()}")
    return _dedupe(out)


def extract_polygon(seg_text: str) -> list[tuple[float, float]]:
    m = POLY_RE.search(seg_text)
    if not m:
        return []
    nums = [int(x) for x in m.group(1).split()]
    pts = []
    for lat, lon in zip(nums[0::2], nums[1::2]):
        pts.append((lat / 100.0, -lon / 100.0))
    return pts


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for it in items:
        k = normalize_name(it)
        if k and k not in seen:
            seen.add(k)
            out.append(it)
    return out


def parse_product(text: str, ref: datetime) -> list[Segment]:
    """Parse one product. ref (UTC) is any time near the outbreak, used to resolve the header date."""
    m = WMO_RE.search(text)
    if not m:
        return []
    ttaaii, cccc = m.group(1), m.group(2)
    issue = resolve_header_time(int(m.group(3)), int(m.group(4)), int(m.group(5)), ref)
    after = text[m.end():].lstrip("\n").split("\n")
    pil = after[0].strip() if after else ""
    product_id = f"{issue:%Y%m%d%H%M}-{cccc}-{ttaaii}-{pil}"
    segments = []
    for seg_text in text.split("$$"):
        vtecs = []
        for v in VTEC_RE.finditer(seg_text):
            vtecs.append(Vtec(v.group(1), v.group(2), v.group(3), v.group(4), v.group(5),
                              int(v.group(6)), _vtec_time(v.group(7)), _vtec_time(v.group(8))))
        vtecs = [v for v in vtecs if v.product_class == "O" and v.significance == "W"]
        if not vtecs:
            continue
        segments.append(Segment(
            product_id=product_id, pil=pil, issue=issue, vtecs=vtecs,
            ugcs=parse_ugc(seg_text), names=extract_names(seg_text),
            counties=extract_counties(seg_text), polygon=extract_polygon(seg_text),
            storm_names=extract_storm_locations(seg_text),
        ))
    return segments


def parse_dump(raw: str, ref: datetime, phenomena: tuple[str, ...] = ("TO", "SV")) -> list[Segment]:
    segs: list[Segment] = []
    for prod in split_products(raw):
        for s in parse_product(prod, ref):
            s.vtecs = [v for v in s.vtecs if v.phenomena in phenomena]
            if s.vtecs:
                segs.append(s)
    return segs


def to_utc(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)
