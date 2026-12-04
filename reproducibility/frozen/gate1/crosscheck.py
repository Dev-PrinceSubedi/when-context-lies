"""Independent completeness check for the replayed warning history (gate check 1).

The replay never reads IEM's event database. Here, and ONLY here, we use that
database's final state as an independent index, to detect raw products that our
download missed. Using it for diagnostics cannot leak future information into
the experiment, because nothing from it enters any context list.

Input: the CSV inside the zip from IEM's 'Archived NWS Watch, Warnings, Advisories'
download page (https://mesonet.agron.iastate.edu/request/gis/watchwarn.phtml),
for the outbreak's dates and offices. Expected columns (case-insensitive):
WFO, PHENOM, SIG, ETN, STATUS, ISSUED, EXPIRED, UPDATED, and INIT_ISS if present.
If IEM renames a column, the loader stops and prints the columns it found.

Flags:
  missing_in_replay   event in the index, absent from our raw products  -> FAIL
  updates_maybe_missing  index says the event was updated after our last raw product -> FAIL
  extra_in_replay     event in our products, not in the index (often outside the dates) -> note
"""

from __future__ import annotations

from pathlib import Path

import csv
from datetime import datetime, timedelta, timezone

REQUIRED = ("WFO", "PHENOM", "SIG", "ETN", "UPDATED")


def _parse_time(s: str) -> datetime | None:
    s = (s or "").strip()
    for fmt in ("%Y%m%d%H%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def load_vtec_index(csv_path, phenomena=("TO", "SV")) -> dict[str, dict]:
    with open(csv_path, encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f)
        cols = {c.upper().strip(): c for c in (reader.fieldnames or [])}
        missing = [c for c in REQUIRED if c not in cols]
        if missing:
            raise SystemExit(f"{csv_path}: columns {missing} not found; columns present: {sorted(cols)}")
        out: dict[str, dict] = {}
        for row in reader:
            g = lambda k: row.get(cols[k], "") if k in cols else ""  # noqa: E731
            if g("SIG").strip() != "W" or g("PHENOM").strip() not in phenomena:
                continue
            iss = _parse_time(g("INIT_ISS")) or _parse_time(g("ISSUED"))
            upd = _parse_time(g("UPDATED"))
            if iss is None:
                continue
            wfo = g("WFO").strip()
            office = wfo if len(wfo) == 4 else f"K{wfo}"
            key = f"{office}.{g('PHENOM').strip()}.W.{int(float(g('ETN'))):04d}.{iss.year}"
            rec = out.setdefault(key, {"updated": upd, "status": set()})
            if upd and (rec["updated"] is None or upd > rec["updated"]):
                rec["updated"] = upd
            rec["status"].add(g("STATUS").strip())
    return out


def compare(events: dict, index: dict[str, dict], window: tuple[datetime, datetime] | None = None,
            tolerance_min: float = 2.0) -> dict:
    tol = timedelta(minutes=tolerance_min)
    idx_keys = set(index)
    if window is not None:
        lo, hi = window
        idx_keys = {k for k in idx_keys if index[k]["updated"] is None or lo <= index[k]["updated"] <= hi}
    missing = sorted(idx_keys - set(events))
    extra = sorted(set(events) - set(index))
    maybe = []
    for k in sorted(idx_keys & set(events)):
        last_raw = max(u.issue for u in events[k])
        upd = index[k]["updated"]
        if upd is not None and last_raw < upd - tol:
            maybe.append({"event": k, "last_raw_product": last_raw.isoformat(), "index_updated": upd.isoformat()})
    return {"n_index_events": len(idx_keys), "missing_in_replay": missing,
            "updates_maybe_missing": maybe, "extra_in_replay": extra,
            "clean": not missing and not maybe}


# ---------------------------------------------------------------------------
# Update-level inventory (ChatGPT round-2 finding 1).
# A final-state index has one row per event, so it cannot show that an
# intermediate CON/CAN was lost. Only a per-product inventory from a source
# other than our download can. Accepted input: a CSV with columns
#   event_key   e.g. KJAN.TO.W.0101.2020 (as printed in diagnostics.json)
#   issue_utc   product issue time, e.g. 2020-04-20T01:25Z or 202004200125
#   source      where you read it (e.g. 'IEM VTEC browser event page', 'NCEI archive')
# For key broadcasts, build it by hand from the event pages, for a sample of events.
# ---------------------------------------------------------------------------

def load_inventory(csv_path) -> dict[str, list[datetime]]:
    out: dict[str, list[datetime]] = {}
    with open(csv_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row.get("event_key") or "").strip()
            raw = (row.get("issue_utc") or "").strip().replace("T", "").replace("Z", "").replace("-", "").replace(":", "")
            t = _parse_time(raw)
            if not key or t is None:
                continue
            if not (row.get("source") or "").strip():
                raise SystemExit(f"{csv_path}: every inventory row needs a 'source' (row for {key})")
            out.setdefault(key, []).append(t)
    return out


def compare_inventory(events: dict, inventory: dict[str, list[datetime]], tolerance_min: float = 1.0) -> dict:
    """Every product listed in the independent inventory must exist in our raw products."""
    tol = timedelta(minutes=tolerance_min)
    missing = []
    for key, times in sorted(inventory.items()):
        ours = sorted({u.issue for u in events.get(key, [])})
        for t in sorted(times):
            if not any(abs(o - t) <= tol for o in ours):
                missing.append({"event": key, "issue_utc": t.isoformat()})
    covered = sorted(set(inventory) & set(events))
    return {"events_in_inventory": len(inventory), "events_covered": len(covered),
            "events_not_in_inventory": sorted(set(events) - set(inventory)),
            "missing_updates": missing, "inventory_clean": not missing}


def update_gaps(events: dict, max_gap_min: float = 30.0) -> list[dict]:
    """Heuristic red flag: long silences between updates while a warning is still active.
    Not proof of loss (NWS need not update), but each one should be checked by hand."""
    flags = []
    for key, ups in events.items():
        times = sorted({u.issue for u in ups})
        for a, b in zip(times, times[1:]):
            if (b - a).total_seconds() / 60 > max_gap_min:
                flags.append({"event": key, "from": a.isoformat(), "to": b.isoformat(),
                              "minutes": round((b - a).total_seconds() / 60)})
    return flags


# ---------------------------------------------------------------------------------------------
# Independent storm-based-warning (SBW) record from IEM's VTEC database (iem.fetch_sbw).

def _g(props: dict, *names, default=None):
    low = {k.lower(): v for k, v in props.items()}
    for n in names:
        if n.lower() in low and low[n.lower()] not in (None, ""):
            return low[n.lower()]
    return default


def _parse_t(x):
    from datetime import datetime, timezone
    if x is None:
        return None
    x = str(x).replace("Z", "+00:00")
    t = datetime.fromisoformat(x)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def load_sbw(paths, phenomena=("TO", "SV")) -> list[dict]:
    """Rows: event_key (our format), status, polygon_begin, polygon_end, product_id."""
    import json as _json
    rows = []
    for p in paths:
        d = _json.loads(Path(p).read_text(encoding="utf-8"))
        for f in d.get("features", []):
            pr = f.get("properties", {})
            ph = str(_g(pr, "phenomena", default="")).upper()
            sig = str(_g(pr, "significance", default="W")).upper()
            if ph not in phenomena or sig != "W":
                continue
            wfo = str(_g(pr, "wfo")).upper()
            office = wfo if len(wfo) == 4 else "K" + wfo
            issue = _parse_t(_g(pr, "utc_issue", "issue"))
            year = int(_g(pr, "year", default=issue.year if issue else 0))
            etn = int(_g(pr, "eventid", "etn"))
            rows.append({"event_key": f"{office}.{ph}.W.{etn:04d}.{year}",
                         "status": str(_g(pr, "status", default="")).upper(),
                         "polygon_begin": _parse_t(_g(pr, "utc_polygon_begin", "polygon_begin")),
                         "polygon_end": _parse_t(_g(pr, "utc_polygon_end", "polygon_end")),
                         "product_id": _g(pr, "product_id", default="")})
    return rows


def compare_sbw(events: dict, sbw_rows: list[dict], tol_s: float = 120.0) -> dict:
    """Every SBW polygon (issuance or follow-up) must match one of our parsed updates of the same event
    within tol_s seconds; every parsed event must appear in the SBW record."""
    sbw_events = {r["event_key"] for r in sbw_rows}
    ours = set(events)
    missing_events = sorted(sbw_events - ours)
    extra_events = sorted(ours - sbw_events)
    missing_updates = []
    for r in sbw_rows:
        ups = events.get(r["event_key"], [])
        t = r["polygon_begin"]
        if t is None or not ups:
            continue
        if not any(abs((u.issue - t).total_seconds()) <= tol_s for u in ups):
            missing_updates.append({"event_key": r["event_key"], "status": r["status"],
                                    "polygon_begin": t.isoformat(), "product_id": r["product_id"]})
    return {"sbw_events": len(sbw_events), "sbw_polygons": len(sbw_rows), "parsed_events": len(ours),
            "events_missing_in_parse": missing_events, "events_not_in_sbw": extra_events,
            "updates_missing_in_parse": missing_updates,
            "clean": not missing_events and not missing_updates}
