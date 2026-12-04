"""Regression tests on short excerpts of REAL NWS products (public domain, US government works),
taken from the IEM archive for 19 Apr 2020 (JAN, LIX) during Step 2. Each test pins one parser bug found
on real data that the synthetic fixture did not exercise."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import nwsparse  # noqa: E402

NEAR_MULTI = """These severe storms will be near...
  Newlight and Helena around 600 PM CDT.
  Newellton, St. Joseph, Somerset, Lake Bruin and Spokane around 610 
  PM CDT.
  Waterproof around 615 PM CDT.

Other locations impacted by these severe thunderstorms include
Gilbert and Sicily Island.

PRECAUTIONARY/PREPAREDNESS ACTIONS...
"""

STORM_POS = """At 613 PM CDT, a severe thunderstorm was located over Little Springs,
or 17 miles north of Liberty, moving east at 45 mph.

This severe thunderstorm will remain over mainly rural areas of
southeastern Franklin County.
"""

LINE_POS = """At 614 PM CDT, severe thunderstorms were located along a line
extending from Somerset to near Lake Bruin to near Spokane, moving
east at 60 mph.
"""

PARISH = """...THE TORNADO WARNING FOR NORTHEASTERN EAST FELICIANA PARISH IS
CANCELLED... and for St. John the Baptist Parish and West Carroll Parish."""


def test_near_block_splits_lists_and_wrapped_lines():
    names = nwsparse.extract_names(NEAR_MULTI)
    for n in ["Newlight", "Helena", "Newellton", "St. Joseph", "Somerset", "Lake Bruin", "Spokane",
              "Waterproof", "Gilbert", "Sicily Island"]:
        assert n in names, (n, names)
    assert not any("," in n or " and " in n for n in names)


def test_storm_position_sentence_is_a_separate_field():
    sp = nwsparse.extract_storm_locations(STORM_POS)
    assert "Little Springs" in sp and "Liberty" in sp
    assert "Little Springs" not in nwsparse.extract_names(STORM_POS)   # impacted/near names stay separate


def test_storm_line_sentence():
    assert {"Somerset", "Lake Bruin", "Spokane"} <= set(nwsparse.extract_storm_locations(LINE_POS))


def test_directional_parish_names_kept_whole():
    c = nwsparse.extract_counties(PARISH)
    assert "East Feliciana Parish" in c and "West Carroll Parish" in c
    assert "St. John the Baptist Parish" in c
    assert "Feliciana Parish" not in c and "Baptist Parish" not in c


def test_directional_prefix_still_stripped_for_ordinary_counties():
    c = nwsparse.extract_counties("FOR SOUTHEASTERN FRANKLIN COUNTY... and central Tensas Parish")
    assert "Franklin County" in c and "Tensas Parish" in c


def test_just_south_of_is_stripped():
    names = nwsparse.extract_storm_locations("a severe thunderstorm was located just south of Columbia, moving east")
    assert "Columbia" in names and not any(n.lower().startswith("just") for n in names)


def test_storm_positions_toggle_is_identical_for_every_policy():
    from datetime import datetime, timezone
    from gate1 import replay
    seg = nwsparse.Segment(product_id="p", pil="SVSJAN", issue=datetime(2020, 4, 19, 23, 14, tzinfo=timezone.utc),
                           vtecs=[], names=["Gloster"], storm_names=["Little Springs", "Liberty"])
    v = nwsparse.Vtec(product_class="O", action="CON", office="KJAN", phenomena="SV", significance="W", etn=172,
                      begin=None, end=datetime(2020, 4, 19, 23, 30, tzinfo=timezone.utc))
    seg.vtecs = [v]
    ev = replay.group_by_event(replay.segments_to_updates([seg]))
    on = replay.with_storm_positions(ev, True)
    off = replay.with_storm_positions(ev, False)
    k = next(iter(ev))
    assert on[k][0].names == ["Gloster", "Little Springs", "Liberty"] and off[k][0].names == ["Gloster"]
    assert on[k][0].storm_names == off[k][0].storm_names == ["Little Springs", "Liberty"]
