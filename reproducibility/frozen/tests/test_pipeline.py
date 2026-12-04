"""Tests on SYNTHETIC products (fictional towns). They check parsing and the no-leakage rule,
not real-world accuracy; run the pipeline on real IEM data for that."""

import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gate1 import align, asr, nwsparse, replay, score  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "synthetic_products.txt"
REF = datetime(2020, 4, 20, tzinfo=timezone.utc)


def utc(h, m):
    return datetime(2020, 4, 20, h, m, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def segs():
    return nwsparse.parse_dump(FIX.read_text(), REF)


@pytest.fixture(scope="module")
def events(segs):
    return replay.group_by_event(replay.segments_to_updates(segs))


def test_split_and_parse(segs):
    assert len(nwsparse.split_products(FIX.read_text())) == 4
    assert len(segs) == 5
    first = segs[0]
    assert first.issue == utc(1, 5)
    assert first.vtecs[0].action == "NEW" and first.vtecs[0].etn == 101
    assert first.names == ["Alderton", "Brookmere", "Cedar Point", "Dunlow"]
    assert first.counties == ["Forrest County", "Jones County"]
    assert first.ugcs == ["MSC035", "MSC067"]
    assert len(first.polygon) == 4 and first.polygon[0] == (31.31, -89.30)


def test_old_uppercase_near_format(segs):
    s = [x for x in segs if x.vtecs[0].etn == 102][0]
    assert s.names == ["Elmwood", "Fairhaven"]
    assert s.counties == ["Perry County"]


def test_header_month_rollover():
    t = nwsparse.resolve_header_time(31, 23, 50, datetime(2020, 4, 1, 2, tzinfo=timezone.utc))
    assert t == datetime(2020, 3, 31, 23, 50, tzinfo=timezone.utc)


def test_no_future_leakage(events):
    ups = events["KJAN.TO.W.0101.2020"]
    # before the partial cancellation is known, all four towns are listed
    st = replay.event_state(ups, utc(1, 20), utc(1, 20))
    assert st.active and st.names == ["Alderton", "Brookmere", "Cedar Point", "Dunlow"]
    # after it, only the continuing segment's towns remain
    st = replay.event_state(ups, utc(1, 30), utc(1, 30))
    assert st.active and st.names == ["Brookmere", "Dunlow"]
    assert st.counties == ["Jones County"]  # Forrest County was cancelled
    # at 01:45 the VTEC end time passes before the EXP product exists: inferred end, not hindsight
    st = replay.event_state(ups, utc(1, 45), utc(1, 45))
    assert not st.active and st.end_reason == "vtec_end"
    # a product issued at 01:05 is invisible at 01:04
    assert replay.event_state(ups, utc(1, 4), utc(1, 4)) is None


def test_policies_and_windows(events):
    cfg = replay.ReplayConfig(delivery_delay_min=1, recency_decay_min=15, delayed_feeds_min=(30,))
    pl = replay.policy_lists(events, utc(1, 50), cfg)
    assert "Brookmere" not in pl["active_only"]            # 0101 ended at 01:45
    assert "Brookmere" in pl["recency_decay"]               # ended < 15 min ago
    assert "Brookmere" in pl["accumulate"]
    assert "Elmwood" in pl["active_only"]                    # 0102 active
    assert "Brookmere" in pl["_history_candidates"]
    assert "Elmwood" not in pl["delayed_30"]                 # issued 01:30, seen 30 min late
    assert "Elmwood" not in pl["_history_candidates"]        # active now, so not a history candidate
    # after the 01:25 partial cancellation (known 01:26): Alderton dropped from active,
    # kept by the naive cache and by recency decay
    pl = replay.policy_lists(events, utc(1, 32), cfg)
    assert "Alderton" not in pl["active_only"] and "Brookmere" in pl["active_only"]
    assert "Alderton" in pl["accumulate"] and "Alderton" in pl["recency_decay"]
    assert "Alderton" in pl["_history_candidates"]
    pl = replay.policy_lists(events, utc(1, 50), cfg)
    rows = replay.timeline(events, utc(1, 0), utc(2, 30), cfg)
    wins = replay.windows_from_timeline(rows, cfg.step_seconds)
    assert wins and all(w["minutes"] > 0 for w in wins)
    eps = replay.episodes(events, utc(1, 0), utc(2, 30), cfg)
    kinds = {(e["event_key"], e["kind"]) for e in eps}
    assert ("KJAN.TO.W.0101.2020", "end") in kinds
    assert ("KJAN.TO.W.0101.2020", "update") in kinds


def test_diagnostics(events, segs):
    d = replay.diagnostics(events, segs)
    assert d["n_events"] == 2
    assert d["events_missing_new"] == []
    assert "KJAN.TO.W.0102.2020" in d["events_end_inferred_from_vtec"]


def test_alignment_fit():
    anchors = [{"media": "00:00:00", "utc": "2020-04-20T01:00:00Z"},
               {"media": "01:00:00", "utc": "2020-04-20T02:00:00Z"},
               {"media": "00:30:00", "clock": "2020-04-19 20:30:00", "tz": "America/Chicago"}]
    al = align.fit_alignment(anchors)
    assert abs(al.b - 1.0) < 1e-6 and al.uncertainty_s == 30.0
    assert al.media_to_utc(1800) == utc(1, 30)


def test_sampling_is_inside_windows_and_reproducible():
    ivs = [(100.0, 400.0), (1000.0, 1100.0)]
    a = align.sample_clips(ivs, 5, 30, seed=7)
    b = align.sample_clips(ivs, 5, 30, seed=7)
    assert a == b and len(a) == 5
    for s, e in a:
        assert any(lo <= s and e <= hi for lo, hi in ivs)
    assert all(x[1] <= y[0] for x, y in zip(a, a[1:]))


def test_prompt_budget_never_pads():
    class Fake(asr.TokenCounter):
        def __init__(self):
            self.exact = True

        def count(self, text):
            return len(text.split())

    p, n, used = asr.build_prompt(["Alderton", "Cedar Point", "Dunlow"], 3, Fake())
    assert p == "Alderton, Cedar Point" and used == 2 and n == 3
    p, n, used = asr.build_prompt([], 3, Fake())
    assert p == "" and used == 0


def test_history_aware_uses_only_past_text():
    out = asr.history_aware_list(["Elmwood"], ["Brookmere", "Dunlow"], "the storm moved past Brookmere earlier")
    assert out == ["Elmwood", "Brookmere"]


def test_scoring_counts_entity_changes():
    clips = [{"clip_id": "c1", "outbreak": "ob", "media_start": 0, "media_end": 30,
              "lists": {"active_only": ["Elmwood"], "accumulate": ["Elmwood", "Brookmere"]},
              "history_candidates": []}]
    rows = [{"clip_id": "c1", "condition": "none", "text": "tornado near elm wood heading east"},
            {"clip_id": "c1", "condition": "active_only", "text": "tornado near Elmwood heading east"},
            {"clip_id": "c1", "condition": "accumulate", "text": "tornado near Elmwood and Brookmere heading east"}]
    ann = {"c1": {"complete": True, "names": ["Elmwood"], "roles": ["in_danger"], "unsure": False}}
    s = score.score(clips, rows, ann)
    assert s["check3"]["verified_names"] == 1 and s["check3"]["missed_by_no_context"] == 1
    assert s["check4"]["active_only"]["corrected"] == 1
    assert s["check4"]["accumulate"]["inserted"] == 1


def test_wav_extraction_and_duration(tmp_path):
    src = tmp_path / "tone.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=90",
                    str(src)], check=True)
    assert abs(align.media_duration(src) - 90) < 0.5
    out = tmp_path / "clip.wav"
    align.extract_wav(src, 10, 30, out)
    assert abs(align.media_duration(out) - 30) < 0.5
