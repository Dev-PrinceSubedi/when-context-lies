"""Tests for the safeguards added after ChatGPT's adversarial audit."""

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_gate1  # noqa: E402
from gate1 import crosscheck, nwsparse, replay, report, score  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "synthetic_products.txt"
REF = datetime(2020, 4, 20, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def events():
    segs = nwsparse.parse_dump(FIX.read_text(), REF)
    return replay.group_by_event(replay.segments_to_updates(segs))


def _index_csv(tmp_path, rows):
    p = tmp_path / "idx.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["WFO", "PHENOM", "SIG", "ETN", "STATUS", "ISSUED", "INIT_ISS", "UPDATED"])
        w.writeheader()
        w.writerows(rows)
    return p


def test_crosscheck_clean(tmp_path, events):
    p = _index_csv(tmp_path, [
        {"WFO": "JAN", "PHENOM": "TO", "SIG": "W", "ETN": "101", "STATUS": "EXP",
         "ISSUED": "202004200105", "INIT_ISS": "202004200105", "UPDATED": "202004200146"},
        {"WFO": "JAN", "PHENOM": "TO", "SIG": "W", "ETN": "102", "STATUS": "NEW",
         "ISSUED": "202004200130", "INIT_ISS": "202004200130", "UPDATED": "202004200130"}])
    cc = crosscheck.compare(events, crosscheck.load_vtec_index(p))
    assert cc["clean"], cc


def test_crosscheck_flags_missing_event_and_missing_update(tmp_path, events):
    p = _index_csv(tmp_path, [
        {"WFO": "JAN", "PHENOM": "TO", "SIG": "W", "ETN": "101", "STATUS": "EXP",
         "ISSUED": "202004200105", "INIT_ISS": "202004200105", "UPDATED": "202004200146"},
        # 102 was updated at 01:58 per the index, but we only have its 01:30 product
        {"WFO": "JAN", "PHENOM": "TO", "SIG": "W", "ETN": "102", "STATUS": "CON",
         "ISSUED": "202004200130", "INIT_ISS": "202004200130", "UPDATED": "202004200158"},
        # 103 exists in the index but not in our raw products
        {"WFO": "JAN", "PHENOM": "TO", "SIG": "W", "ETN": "103", "STATUS": "NEW",
         "ISSUED": "202004200200", "INIT_ISS": "202004200200", "UPDATED": "202004200200"}])
    cc = crosscheck.compare(events, crosscheck.load_vtec_index(p))
    assert not cc["clean"]
    assert cc["missing_in_replay"] == ["KJAN.TO.W.0103.2020"]
    assert cc["updates_maybe_missing"][0]["event"] == "KJAN.TO.W.0102.2020"


def test_check1_status_levels():
    d = {"n_events": 2, "events_missing_new": [], "etn_gaps": {}, "segments_without_names_frac": 0.0,
         "events_end_inferred_from_vtec": []}
    assert report.check1_status({}, {"A": d}, ["A", "B"], None)[0] == "FAIL"        # B never loaded
    assert report.check1_status({}, {"A": dict(d, n_events=0)}, ["A"], None)[0] == "FAIL"
    assert report.check1_status({}, {"A": d}, ["A"], None)[0] == "PROVISIONAL"      # no independent check
    # a clean FINAL-STATE index alone cannot certify intermediate updates (ChatGPT round 2)
    assert report.check1_status({}, {"A": d}, ["A"], {"A": {"clean": True}})[0] == "PROVISIONAL"
    ok = {"clean": True, "inventory": {"inventory_clean": True, "missing_updates": []}}
    assert report.check1_status({}, {"A": d}, ["A"], {"A": ok})[0] == "PASS"
    assert report.check1_status({}, {"A": dict(d, update_gaps=[{"minutes": 41}])}, ["A"], {"A": ok})[0] == "REVIEW"
    bad = {"clean": False, "missing_in_replay": ["x"], "updates_maybe_missing": []}
    assert report.check1_status({}, {"A": d}, ["A"], {"A": bad})[0] == "FAIL"
    inv_bad = {"clean": True, "inventory": {"inventory_clean": False, "missing_updates": [{"event": "e"}]}}
    assert report.check1_status({}, {"A": d}, ["A"], {"A": inv_bad})[0] == "FAIL"


def test_inventory_catches_deleted_intermediate_update(tmp_path, events):
    corrupted = {k: [u for u in ups if u.issue.minute != 25] for k, ups in events.items()}
    p = tmp_path / "inv.csv"
    p.write_text("event_key,issue_utc,source\n"
                 "KJAN.TO.W.0101.2020,2020-04-20T01:05Z,synthetic event page\n"
                 "KJAN.TO.W.0101.2020,2020-04-20T01:25Z,synthetic event page\n"
                 "KJAN.TO.W.0101.2020,2020-04-20T01:46Z,synthetic event page\n")
    inv = crosscheck.load_inventory(p)
    assert crosscheck.compare_inventory(events, inv)["inventory_clean"]
    res = crosscheck.compare_inventory(corrupted, inv)
    assert not res["inventory_clean"] and res["missing_updates"][0]["issue_utc"].startswith("2020-04-20T01:25")
    # the heuristic also flags the resulting 41-minute silence
    assert any(g["minutes"] == 41 for g in crosscheck.update_gaps(corrupted))


def test_placeholder_anchors_are_rejected():
    b = {"id": "B", "anchors": [{"media": "0", "clock": "2020-04-19 16:00:00", "source": "REPLACE: clock"}]}
    with pytest.raises(SystemExit):
        run_gate1.validated_anchors(b)
    b["anchors"][0]["source"] = ""
    with pytest.raises(SystemExit):
        run_gate1.validated_anchors(b)
    b["anchors"][0]["source"] = "on-screen clock, lower right"
    assert run_gate1.validated_anchors(b)


def test_asr_refuses_without_prereg_or_labels(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "clips.jsonl").write_text('{"clip_id": "c1", "lists": {}, "history_candidates": []}\n')
    th = tmp_path / "th.yaml"
    th.write_text("check3_min_verified_names: 40\n")
    cfg = {"_out": out, "thresholds_file": str(th)}
    with pytest.raises(SystemExit, match="pre-registered"):
        run_gate1.cmd_asr(cfg)
    report.preregister(th, out)
    with open(out / "annotations.csv", "w", newline="") as f:
        csv.writer(f).writerows([["clip_id", "heard_place_names", "roles", "unsure", "annotator", "notes"],
                                 ["c1", "", "", "", "", ""]])
    with pytest.raises(SystemExit, match="not labelled"):
        run_gate1.cmd_asr(cfg)


def test_longest_name_first_and_repeats():
    c = score.count_mentions("Jones County then Jones again, Jones County", {"jones county", "jones"})
    assert c["jones county"] == 2 and c["jones"] == 1


def test_occurrence_level_changes():
    from collections import Counter
    ref = Counter({"jackson": 2})
    ch = score.compare_counts(ref, Counter({"jackson": 2}), Counter({"jackson": 1, "pearl": 1}))
    assert ch["lost"] == 1 and ch["inserted"] == 1 and ch["substitutions_est"] == 1


class _FakeTr:
    calls = []

    def __init__(self, *a, **k):
        self.counter = type("C", (), {"exact": True, "count": lambda self, t: len(t.split())})()

    def transcribe(self, wav, prompt):
        _FakeTr.calls.append((wav, prompt))
        return f"heard {Path(wav).read_bytes().decode()} {prompt or ''}"


def _setup_asr(tmp_path, audio=b"A"):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    th = tmp_path / "th.yaml"
    th.write_text("x: 1\n")
    if not (out / "prereg").exists():
        report.preregister(th, out)
    wav = out / "c1.wav"
    wav.write_bytes(audio)
    (out / "clips.jsonl").write_text(json.dumps(
        {"clip_id": "c1", "outbreak": "ob", "wav": str(wav), "media_start": 0, "media_end": 30,
         "lists": {"active_only": ["Elmwood"]}, "history_candidates": []}) + "\n")
    with open(out / "annotations.csv", "w", newline="") as f:
        csv.writer(f).writerows([["clip_id", "heard_place_names", "roles", "unsure", "annotator", "notes"],
                                 ["c1", "Elmwood", "in_danger", "", "me", ""]])
    return {"_out": out, "thresholds_file": str(th), "asr": {"backend": "faster-whisper"}}


def test_asr_cache_reused_only_for_identical_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(run_gate1.asr, "Transcriber", _FakeTr)
    cfg = _setup_asr(tmp_path, b"A")
    _FakeTr.calls.clear()
    run_gate1.cmd_asr(cfg)
    n = len(_FakeTr.calls)
    assert n > 0
    run_gate1.cmd_asr(cfg)                      # identical inputs: nothing recomputed
    assert len(_FakeTr.calls) == n
    cfg = _setup_asr(tmp_path, b"B")            # same clip id, new audio
    with pytest.raises(SystemExit, match="different audio"):
        run_gate1.cmd_asr(cfg)
    run_gate1.cmd_asr(cfg, discard_stale=True)  # archives old rows, recomputes
    rows = [json.loads(l) for l in (cfg["_out"] / "asr.jsonl").read_text().splitlines()]
    assert all("heard B" in r["text"] for r in rows)
    assert list(cfg["_out"].glob("asr_stale_*.jsonl"))


def test_score_excludes_results_from_changed_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(run_gate1.asr, "Transcriber", _FakeTr)
    cfg = _setup_asr(tmp_path, b"A")
    run_gate1.cmd_asr(cfg)
    (cfg["_out"] / "c1.wav").write_bytes(b"CHANGED")   # audio swapped behind the pipeline's back
    run_gate1.cmd_score(cfg)
    res = json.loads((cfg["_out"] / "score.json").read_text())
    assert res["check3"]["clips_annotated"] == 0
    assert any("do not match" in f or "does not match" in f for f in res["integrity_flags"])


def test_resample_refuses_to_overwrite_labelled_clips(tmp_path):
    cfg = _setup_asr(tmp_path)
    cfg.update({"outbreaks": [], "broadcasts": []})
    with pytest.raises(SystemExit, match="force-resample"):
        run_gate1.cmd_sample(cfg)
    run_gate1.cmd_sample(cfg, force_resample=True)
    assert list((cfg["_out"] / "archive").glob("*/annotations.csv"))


def test_p1_gate_passes_only_with_primary_pair_changes():
    clips, rows, anns = [], [], {}
    for i in range(6):
        cid = f"c{i}"
        clips.append({"clip_id": cid, "outbreak": f"ob{i % 2}", "media_start": 0, "media_end": 30,
                      "lists": {"active_only": ["Elmwood"], "accumulate": ["Elmwood", "Brookmere"]},
                      "history_candidates": ["Brookmere"]})
        anns[cid] = {"complete": True, "names": ["Brookmere"], "roles": ["safe"], "unsure": False}
        rows += [{"clip_id": cid, "condition": "none", "text": "near brook mere", "prompt": ""},
                 {"clip_id": cid, "condition": "active_only", "text": "near brook mere", "prompt": "Elmwood"},
                 {"clip_id": cid, "condition": "history_aware", "text": "near Brookmere", "prompt": "Elmwood, Brookmere"},
                 {"clip_id": cid, "condition": "accumulate", "text": "near Brookmere", "prompt": "Elmwood, Brookmere"}]
    s = score.score(clips, rows, anns)
    assert s["p1"]["corrected"] == 6 and s["p1"]["prompts_differ"] == 6
    md = report.build_report({"check4_min_verified_changes": 5}, "t", {}, {}, {}, {}, s)
    assert "**Status: PASS.**" in md.split("## Check 4:")[1].split("## Check 5:")[0]


def test_alignment_fixed_rate_absorbs_minute_rounding():
    """Two minute-resolution clock readings must not tilt the clock rate (videos play in real time)."""
    from gate1 import align
    anchors = [{"media": "00:02:53", "clock": "2020-03-02 23:13:30", "tz": "America/Chicago", "source": "t"},
               {"media": "01:01:18", "clock": "2020-03-03 00:12:30", "tz": "America/Chicago", "source": "t"}]
    al = align.fit_alignment(anchors)
    assert al.b == 1.0
    assert al.uncertainty_s >= 30.0
    free = align.fit_alignment(anchors, fixed_rate=False)
    assert abs(free.b - 1.0) > 1e-4          # the free fit does tilt, which is why it is not the default


def test_alignment_flags_disagreeing_anchors():
    from gate1 import align
    anchors = [{"media": "00:00:00", "utc": "2020-04-20T01:00:00Z", "source": "t"},
               {"media": "01:00:00", "utc": "2020-04-20T02:05:00Z", "source": "t"}]   # 5 min off
    al = align.fit_alignment(anchors)
    assert al.uncertainty_s >= 150 and "disagree" in al.note


def test_interval_alignment_intersects_minute_readings():
    """Minute-resolution clock readings -> feasible start = intersection of [clock - media, clock + 60 - media]."""
    from gate1 import align
    an = [{"media": "00:02:22", "clock": "2020-04-19 18:11:00", "resolution_s": 60, "tz": "America/Chicago", "source": "t"},
          {"media": "00:26:09", "clock": "2020-04-19 18:34:00", "resolution_s": 60, "tz": "America/Chicago", "source": "t"},
          {"media": "01:30:00", "clock": "2020-04-19 19:38:00", "resolution_s": 60, "tz": "America/Chicago", "source": "t"}]
    al = align.fit_alignment(an, 30)
    lo = align.datetime.fromtimestamp(al.start_lo, tz=align.timezone.utc)
    hi = align.datetime.fromtimestamp(al.start_hi, tz=align.timezone.utc)
    assert (lo.hour, lo.minute, lo.second) == (23, 8, 38)      # 18:11:00 - 2:22  (CDT = UTC-5)
    assert (hi.hour, hi.minute, hi.second) == (23, 8, 51)      # 18:34:60 - 26:09
    assert al.b == 1.0 and al.uncertainty_s == 30 and al.note.startswith("ok")


def test_interval_alignment_flags_inconsistent_readings():
    from gate1 import align
    an = [{"media": "00:00:00", "clock": "2020-04-19 18:00:00", "resolution_s": 60, "tz": "America/Chicago", "source": "t"},
          {"media": "00:10:00", "clock": "2020-04-19 18:15:00", "resolution_s": 60, "tz": "America/Chicago", "source": "t"}]
    al = align.fit_alignment(an, 30)
    assert "INCONSISTENT" in al.note and al.uncertainty_s > 30
