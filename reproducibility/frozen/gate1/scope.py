"""Station-scope rule (frozen before any ASR run).

DATASET INCLUSION: a warning event is in a station's scope if its ISSUANCE polygon (first product of
the event, i.e. its largest extent, known at issue time) INTERSECTS the disk of `radius_km` around the
station city: the city is inside the polygon, or some polygon EDGE comes within radius_km (a vertex test
alone misses polygons that cross the disk between vertices). Events without a polygon are not dropped
silently; they are reported for review (UGC/county check).

This is inclusion only. Which places of an included event are warned at each moment (shrinking polygons,
partial cancellations) is reconstructed causally by replay.event_state from every product in order.
The rule uses NWS data only (never the broadcast), so it cannot be tuned to what the anchors said.
"""
from __future__ import annotations

import math


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (la1, lo1), (la2, lo2) = a, b
    p1, p2 = math.radians(la1), math.radians(la2)
    dp, dl = p2 - p1, math.radians(lo2 - lo1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def _xy_km(p, center):
    """Local equirectangular projection around the center, in km (error < 0.5 % within 300 km)."""
    lat0 = math.radians(center[0])
    return ((p[1] - center[1]) * 111.195 * math.cos(lat0), (p[0] - center[0]) * 111.195)


def _point_in_polygon(x, y, pts) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _seg_dist(px, py, a, b) -> float:
    (x1, y1), (x2, y2) = a, b
    dx, dy = x2 - x1, y2 - y1
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def polygon_distance_km(poly, center) -> float:
    """0 if the center lies inside the polygon, else the distance from the center to the nearest edge."""
    pts = [_xy_km(v, center) for v in poly]
    if len(pts) >= 3 and _point_in_polygon(0.0, 0.0, pts):
        return 0.0
    if len(pts) == 1:
        return math.hypot(*pts[0])
    return min(_seg_dist(0.0, 0.0, pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts)))


def issuance_polygon(ups) -> list:
    for u in sorted(ups, key=lambda u: u.issue):
        if getattr(u, "polygon", None):
            return u.polygon
    return []


def event_distance_km(ups, center) -> float | None:
    """Distance from the station to the event's issuance polygon (0 = station inside it)."""
    poly = issuance_polygon(ups)
    if not poly:
        return None
    return polygon_distance_km(poly, center)


def event_min_vertex_km(ups, center) -> float | None:
    poly = issuance_polygon(ups)
    return min(haversine_km(center, v) for v in poly) if poly else None


def scope_table(events: dict, center, radii_km) -> list[dict]:
    rows = []
    for key, ups in sorted(events.items()):
        d = event_distance_km(ups, center)
        mv = event_min_vertex_km(ups, center)
        rows.append({"event_key": key, "distance_km": None if d is None else round(d, 1),
                     "min_vertex_km": None if mv is None else round(mv, 1),
                     "has_polygon": d is not None,
                     **{f"in_{int(r)}km": (d is not None and d <= r) for r in radii_km}})
    return rows


def filter_events(events: dict, center, radius_km: float) -> tuple[dict, list[str]]:
    """Returns (in-scope events, keys without any polygon). Events without a polygon cannot be placed by
    this rule: they are left out of the context feed AND returned so the caller reports them for a
    county-level (UGC) review; on the two study nights there are none."""
    kept, nopoly = {}, []
    for k, ups in events.items():
        d = event_distance_km(ups, center)
        if d is None:
            nopoly.append(k)
        elif d <= radius_km:
            kept[k] = ups
    return kept, sorted(nopoly)


def transition_times(events: dict, delay_s: float = 60.0) -> list:
    """Moments when what is known about an in-scope event changes: each product's arrival
    (issue + delivery delay) and each VTEC end time. Used for boundary flags."""
    from datetime import timedelta
    ts = set()
    for ups in events.values():
        for u in ups:
            ts.add(u.issue + timedelta(seconds=delay_s))
            if u.end is not None:
                ts.add(u.end)
    return sorted(ts)
