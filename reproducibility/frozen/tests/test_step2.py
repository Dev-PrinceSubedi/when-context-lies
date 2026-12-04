"""Step 2 additions: station-scope rule, independent SBW cross-check, boundary flags, CLI wiring.
Synthetic data only (fictional towns, made-up polygons near Hattiesburg)."""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gate1 import crosscheck, iem, nwsparse, replay, scope  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "synthetic_products.txt"
REF = datetime(2020, 4, 20, tzinfo=timezone.utc)
HATTIESBURG = (31.3271, -89.2903)
NASHVILLE = (36.1627, -86.7816)


@pytest.fixture(scope="module")
def events():
    return replay.group_by_event(replay.segments_to_updates(nwsparse.parse_dump(FIX.read_text(), REF)))


def test_haversine_known_distance():
    import math
    assert abs(scope.haversine_km((31.0, -89.0), (32.0, -89.0)) - 111.2) < 0.2   # 1 degree of latitude
    # independent equirectangular estimate for Hattiesburg-Nashville (~585 km); must agree within 1 %
    (a1, o1), (a2, o2) = HATTIESBURG, NASHVILLE
    approx = 111.2 * math.hypot(a2 - a1, (o2 - o1) * math.cos(math.radians((a1 + a2) / 2)))
    assert abs(scope.haversine_km(HATTIESBURG, NASHVILLE) - approx) / approx < 0.01


def test_updates_carry_polygons(events):
    assert all(scope.issuance_polygon(ups) for ups in events.values())


def test_scope_keeps_near_drops_far(events):
    near, nopoly = scope.filter_events(events, HATTIESBURG, 200)
    far, _ = scope.filter_events(events, NASHVILLE, 200)
    assert set(near) == set(events) and nopoly == []
    assert far == {}
    tab = scope.scope_table(events, HATTIESBURG, [150, 200, 250])
    assert all(r["in_200km"] for r in tab) and all(r["min_vertex_km"] < 60 for r in tab)


def test_scope_uses_issuance_polygon_not_later_ones(events):
    key = sorted(events)[0]
    ups = sorted(events[key], key=lambda u: u.issue)
    moved = [replay.Update(**{**u.__dict__, "polygon": [(36.0, -86.8)]}) if i > 0 else u for i, u in enumerate(ups)]
    assert scope.event_distance_km(moved, HATTIESBURG) == scope.event_distance_km(ups, HATTIESBURG)


def _sbw_geojson(events, drop=None, extra=None):
    feats = []
    for key, ups in events.items():
        office, ph, sig, etn, year = key.split(".")
        for u in ups:
            if drop and (key, u.issue) == drop:
                continue
            feats.append({"type": "Feature", "geometry": None, "properties": {
                "wfo": office[1:], "phenomena": ph, "significance": sig, "eventid": int(etn), "year": int(year),
                "status": u.action, "utc_issue": ups[0].issue.isoformat(),
                "utc_polygon_begin": u.issue.isoformat(), "utc_polygon_end": (u.end or u.issue).isoformat(),
                "product_id": u.product_id}})
    if extra:
        feats.append({"type": "Feature", "geometry": None, "properties": extra})
    return {"type": "FeatureCollection", "features": feats}


def test_sbw_crosscheck_clean(events, tmp_path):
    p = tmp_path / "sbw.geojson"
    p.write_text(json.dumps(_sbw_geojson(events)))
    cc = crosscheck.compare_sbw(events, crosscheck.load_sbw([p]))
    assert cc["clean"] and cc["events_missing_in_parse"] == [] and cc["updates_missing_in_parse"] == []


def test_sbw_crosscheck_detects_missing_event_and_update(events, tmp_path):
    p = tmp_path / "sbw.geojson"
    extra = {"wfo": "JAN", "phenomena": "TO", "significance": "W", "eventid": 999, "year": 2020,
             "status": "NEW", "utc_issue": "2020-04-20T02:00:00Z", "utc_polygon_begin": "2020-04-20T02:00:00Z"}
    p.write_text(json.dumps(_sbw_geojson(events, extra=extra)))
    later = {k: [u for u in v if u.issue == min(x.issue for x in v)] for k, v in events.items()}
    cc = crosscheck.compare_sbw(later, crosscheck.load_sbw([p]))
    assert not cc["clean"]
    assert "KJAN.TO.W.0999.2020" in cc["events_missing_in_parse"]
    assert cc["updates_missing_in_parse"]      # the follow-up statements we removed are reported


def test_sbw_ignores_other_phenomena(tmp_path):
    p = tmp_path / "sbw.geojson"
    p.write_text(json.dumps({"features": [{"properties": {"wfo": "JAN", "phenomena": "FF", "significance": "W",
                                                          "eventid": 5, "year": 2020, "utc_issue": "2020-04-20T01:00:00Z"}}]}))
    assert crosscheck.load_sbw([p]) == []


def test_transition_times_include_arrival_and_end(events):
    ts = scope.transition_times(events, 60)
    ups = [u for v in events.values() for u in v]
    assert min(ts) == min(u.issue for u in ups) + timedelta(seconds=60)
    assert all(u.end in ts for u in ups if u.end)


def test_replay_cli_writes_scope_crosscheck_and_flags(tmp_path):
    """End to end through run_gate1.py replay with a synthetic cache and fixed UTC span."""
    cache = tmp_path / "raw"
    cache.mkdir()
    sd, ed = "2020-04-19", "2020-04-21"
    for pil in ("TORJAN", "SVRJAN", "SVSJAN"):
        (cache / f"{pil}_{sd}_{ed}.txt").write_text(FIX.read_text() if pil == "TORJAN" else "")
    evs = replay.group_by_event(replay.segments_to_updates(nwsparse.parse_dump(FIX.read_text(), REF)))
    iem.sbw_cache_path(cache, "JAN", f"{sd}T00:00Z", f"{ed}T00:00Z").write_text(json.dumps(_sbw_geojson(evs)))
    cfg = {"cache_dir": str(cache), "out_dir": str(tmp_path / "out"),
           "outbreaks": [{"id": "syn", "wfos": ["JAN"], "fetch_sdate": sd, "fetch_edate": ed,
                          "ref_utc": "2020-04-20T00:00:00Z", "phenomena": ["TO", "SV"],
                          "scope": {"center": list(HATTIESBURG), "radius_km": 200, "sensitivity_km": [150, 250]}}],
           "broadcasts": [{"id": "B", "outbreak": "syn", "utc_start": "2020-04-20T01:00:00Z",
                           "utc_end": "2020-04-20T02:00:00Z"}]}
    cp = tmp_path / "config.yaml"
    import yaml
    cp.write_text(yaml.safe_dump(cfg))
    r = subprocess.run([sys.executable, str(ROOT / "run_gate1.py"), "replay", "--config", str(cp)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert "SBW cross-check: CLEAN" in r.stdout and "in scope: 200 km=2" in r.stdout
    out = tmp_path / "out"
    assert (out / "outbreaks" / "syn" / "scope.json").exists()
    rows = [json.loads(l) for l in (out / "broadcasts" / "B" / "timeline.jsonl").read_text().splitlines()]
    assert any(r_["near_transition"] for r_ in rows) and not all(r_["near_transition"] for r_ in rows)
    meta = json.loads((out / "broadcasts" / "B" / "broadcast_meta.json").read_text())
    assert meta["scope"]["kept"] == 2 and meta["boundary_flag_s"] == 60


def test_polygon_containing_station_is_in_scope_even_if_all_vertices_far():
    # a 600 km square centred on Hattiesburg: every vertex is > 200 km away, the station is inside
    la, lo = HATTIESBURG
    big = [(la - 2.7, lo - 3.2), (la - 2.7, lo + 3.2), (la + 2.7, lo + 3.2), (la + 2.7, lo - 3.2)]
    assert min(scope.haversine_km(HATTIESBURG, v) for v in big) > 200
    assert scope.polygon_distance_km(big, HATTIESBURG) == 0.0


def test_polygon_crossing_disk_between_vertices_is_in_scope():
    # long thin polygon passing 100 km north of the station, both ends ~400 km away
    la, lo = HATTIESBURG
    d_lat = 100 / 111.195
    thin = [(la + d_lat, lo - 4.5), (la + d_lat, lo + 4.5), (la + d_lat + 0.05, lo + 4.5), (la + d_lat + 0.05, lo - 4.5)]
    assert min(scope.haversine_km(HATTIESBURG, v) for v in thin) > 300
    assert 95 < scope.polygon_distance_km(thin, HATTIESBURG) < 105


def test_scope_table_reports_both_distances(events):
    tab = scope.scope_table(events, HATTIESBURG, [200])
    assert all(r["distance_km"] <= r["min_vertex_km"] for r in tab)
