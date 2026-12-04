"""Step 3: window grid, nested sampling, stale zone, label checks and the clip cutter."""
import collections
import csv
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import step3  # noqa: E402
import run_step3  # noqa: E402

REAL = {"WHLT": 9198.60, "P1": 4066.91, "P2": 6887.67}


def test_real_window_counts_exclude_partial_tail():
    n = {k: len(step3.full_windows(v)) for k, v in REAL.items()}
    assert n == {"WHLT": 306, "P1": 135, "P2": 229} and sum(n.values()) == 670
    assert step3.partial_tail(REAL["WHLT"]) == pytest.approx(18.6)
    assert step3.full_windows(REAL["WHLT"])[-1][1] <= REAL["WHLT"]


def test_largest_remainder_matches_protocol():
    assert step3.largest_remainder(130, [306, 135, 229]) == [59, 26, 45]
    assert step3.largest_remainder(80, [306, 135, 229]) == [37, 16, 27]
    assert step3.largest_remainder(70, [90, 18, 64]) == [37, 7, 26]
    assert step3.largest_remainder(40, [90, 18, 64]) == [21, 4, 15]
    with pytest.raises(ValueError):
        step3.largest_remainder(10, [3, 4])


def _recs():
    return [{"id": "A", "duration_s": 9198.6, "zone": list(range(10, 100))},
            {"id": "B", "duration_s": 4066.91, "zone": list(range(50, 68))},
            {"id": "C", "duration_s": 6887.67, "zone": list(range(0, 64))}]


def _plan(seed=1):
    return step3.draw_plan(_recs(), 130, 70, 80, 40, 5, seed)


def test_plan_structure():
    p = _plan()
    rows = p["rows"]
    assert len(rows) == 205 and len({r["clip_id"] for r in rows}) == 205
    assert [r["order"] for r in rows] == list(range(1, 206))
    tiers = [r["tier"] for r in rows]
    assert tiers == sorted(tiers) and tiers.count(0) == 5 and tiers.count(1) == 120
    for rid, rec in zip("ABC", _recs()):
        mine = [r for r in rows if r["broadcast"] == rid]
        R = {r["window_index"] for r in mine if r["stratum"] == "R"}
        R1 = {r["window_index"] for r in mine if r["stratum"] == "R" and r["tier"] == 1}
        E = {r["window_index"] for r in mine if r["stratum"] == "E"}
        Pr = {r["window_index"] for r in mine if r["stratum"] == "practice"}
        assert R1 <= R and not (R & E) and not (Pr & (R | E))
        assert E <= set(rec["zone"])
        assert all(r["media_end"] <= rec["duration_s"] for r in mine)
    assert _plan()["rows"] == rows                      # deterministic
    assert _plan(2)["rows"] != rows


def test_padding_at_edges():
    p = step3.draw_plan([{"id": "A", "duration_s": 95.0, "zone": [0, 1, 2]}], 3, 0, 3, 0, 0, 7)
    by = {r["window_index"]: r for r in p["rows"]}
    assert by[0]["pad_pre_s"] == 0 and by[0]["clip_start"] == 0 and by[0]["clip_len_s"] == 33
    assert by[2]["pad_post_s"] == 3 and by[2]["clip_len_s"] == 36   # 60-90 s, audio runs to 95 s


def test_zone_union_and_fallback_are_uniform_over_zone():
    """(R ∩ zone) ∪ E must give every zone window the same inclusion chance, in the full plan
    and in the nested fallback (R80 ∪ E40). Fails if E (or the fallback subset) were picked
    non-randomly, e.g. the earliest zone windows."""
    rec = [{"id": "A", "duration_s": 60 * 30, "zone": list(range(20, 40))}]  # 60 windows, 20 in zone
    full, fb = collections.Counter(), collections.Counter()
    runs = 4000
    for s in range(runs):
        rows = step3.draw_plan(rec, 15, 6, 9, 3, 0, s)["rows"]
        for r in rows:
            if r["in_zone"]:
                full[r["window_index"]] += 1
                if r["tier"] == 1:
                    fb[r["window_index"]] += 1
    for c, expect in ((full, None), (fb, None)):
        v = [c[i] / runs for i in range(20, 40)]
        m = sum(v) / len(v)
        assert max(abs(x - m) for x in v) < 0.035, (min(v), max(v))


def test_stale_zone_requires_a_name_to_leave():
    rows = [{"utc": f"2020-01-01T00:{m:02d}:00+00:00",
             "lists": {"active_only": (["Amite", "Pike"] if m < 5 else ["Pike"]) if m < 20 else ["Pike"]}}
            for m in range(30)]
    eps = [{"kind": "end", "utc": "2020-01-01T00:05:00+00:00"},   # Amite leaves -> qualifies
           {"kind": "end", "utc": "2020-01-01T00:20:00+00:00"}]   # Pike still covered -> does not
    z = step3.stale_zone(rows, eps, "2020-01-01T00:00:00+00:00", 60, 1800)
    assert z["ends_in_audio"] == 2 and z["qualifying_ends"] == 1
    assert z["zone"] == list(range(10, 20))                         # 300-570 s starts


def _write(path, fields, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def test_check_labels(tmp_path):
    p = step3.draw_plan([{"id": "A", "duration_s": 300.0, "zone": []}], 3, 0, 2, 0, 0, 3)
    step3.write_plan(p, tmp_path / "priv", tmp_path / "ann", {})
    ids = [r["clip_id"] for r in p["rows"]]
    lo = {r["clip_id"]: r["pad_pre_s"] for r in p["rows"]}
    wins = [{"order": 1, "clip_id": ids[0], "practice": "N", "content": "weather", "audio_quality": "good",
             "any_place_names": "Y", "minutes_spent": "2.5", "done": "Y"},
            {"order": 2, "clip_id": ids[1], "practice": "N", "content": "weather", "audio_quality": "good",
             "any_place_names": "N", "minutes_spent": "1", "done": "Y"},
            {"order": 3, "clip_id": ids[2], "practice": "N", "content": "radio", "done": ""}]
    _write(tmp_path / "ann" / "windows.csv", step3.WINDOW_FIELDS, wins)
    good = {"clip_id": ids[0], "onset_s": lo[ids[0]] + 4, "heard_as": "Amite County", "type": "county",
            "confidence": "clear", "boundary_cut": "N", "status": "added"}
    _write(tmp_path / "ann" / "mentions.csv", step3.MENTION_FIELDS, [good])
    res = step3.check_labels(tmp_path / "ann")
    assert [x for x in res["problems"] if "radio" in x] and len(res["problems"]) == 1
    assert res["clips_done"] == 2 and res["mean_minutes_per_clip"] == 1.75
    bad = [dict(good, onset_s=lo[ids[0]] + 30.5), dict(good, clip_id=ids[1], type="town")]
    _write(tmp_path / "ann" / "mentions.csv", step3.MENTION_FIELDS, [good] + bad)
    msgs = " | ".join(step3.check_labels(tmp_path / "ann")["problems"])
    assert "outside scored part" in msgs and "type='town'" in msgs and "any_place_names=N but 1" in msgs


def test_write_plan_never_overwrites_labels(tmp_path):
    p = step3.draw_plan([{"id": "A", "duration_s": 300.0, "zone": []}], 3, 0, 2, 0, 0, 3)
    step3.write_plan(p, tmp_path / "priv", tmp_path / "ann", {})
    (tmp_path / "ann" / "mentions.csv").write_text("mine\n")
    step3.write_plan(p, tmp_path / "priv", tmp_path / "ann", {})
    assert (tmp_path / "ann" / "mentions.csv").read_text() == "mine\n"
    idx = (tmp_path / "ann" / "clips_index.csv").read_text()
    assert "media_start" not in idx and "broadcast" not in idx and "stratum" not in idx


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def _samples(p):
    with wave.open(str(p)) as w:
        import array
        a = array.array("h", w.readframes(w.getnframes()))
        return w.getframerate(), a


@needs_ffmpeg
def test_clip_cutter_alignment_and_quiet_padding(tmp_path):
    src = tmp_path / "src.m4a"
    # tone everywhere + a loud click at exactly 100.0 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc=0.2*sin(2*PI*440*t)+if(between(t\\,100\\,100.02)\\,0.7\\,0):s=16000:d=200",
                    "-c:a", "aac", "-b:a", "128k", str(src)], check=True)
    dst = tmp_path / "c.wav"
    run_step3.cut_clip(src, 87.0, 36.0, 3.0, 30.0, dst)     # window 90-120 s, clip 87-123 s
    assert run_step3.ffprobe_duration(dst) == pytest.approx(36.0, abs=0.05)
    sr, a = _samples(dst)
    peak = max(range(len(a)), key=lambda i: abs(a[i]))
    assert peak / sr == pytest.approx(13.0, abs=0.05)          # 100 s -> 13 s into the clip
    rms = lambda lo, hi: (sum(x * x for x in a[int(lo * sr):int(hi * sr)]) / ((hi - lo) * sr)) ** 0.5
    ratio = rms(0.5, 2.5) / rms(20, 30)
    assert ratio == pytest.approx(0.3, abs=0.05)               # padding is quieter
    assert rms(33.5, 35.5) / rms(20, 30) == pytest.approx(0.3, abs=0.05)


@needs_ffmpeg
def test_clips_command_end_to_end(tmp_path, monkeypatch):
    src = tmp_path / "rec.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=16000:duration=320",
                    "-c:a", "aac", str(src)], check=True)
    dur = run_step3.ffprobe_duration(src)
    monkeypatch.chdir(tmp_path)
    p = step3.draw_plan([{"id": "X", "duration_s": dur, "zone": []}], 4, 0, 2, 0, 1, 5)
    step3.write_plan(p, Path("priv"), Path("ann"), {})
    cfg = {"broadcasts": [{"id": "X", "audio_path": str(src), "media_duration_s": dur}]}
    s3 = {"plan_dir": "priv", "annotation_dir": "ann"}
    run_step3.cmd_clips(cfg, s3, {}, 2, False)
    wavs = sorted(Path("ann/clips").glob("*.wav"))
    assert len(wavs) == 5
    h = json.loads(Path("priv/clip_audio_sha256.json").read_text())
    assert set(h) == {w.stem for w in wavs}
    bad = dict(cfg["broadcasts"][0], media_duration_s=dur + 5)
    with pytest.raises(SystemExit, match="wrong file"):
        run_step3.cmd_clips({"broadcasts": [bad]}, s3, {}, 2, True)
    Path("priv/sample_plan.csv").write_text(Path("priv/sample_plan.csv").read_text() + "\n")
    with pytest.raises(SystemExit, match="changed after it was drawn"):
        run_step3.cmd_clips(cfg, s3, {}, 2, True)


def test_batch_eligible_requires_both_models_and_certainty():
    import json as _j
    def row(src, **kw):
        r = {"source": src, "onset_s": "10.00", "heard_as": "Bude", "type": "place",
             "suggested": _j.dumps(["Bude", "10.00", "place"]), "alternatives": "", "notes": ""}
        r.update(kw)
        return r
    ok = lambda r: step3.batch_eligible(r, 3.0, 33.0)
    assert ok(row("parakeet+youtube")) and ok(row("blind+parakeet+youtube"))
    assert not ok(row("blind+parakeet")) and not ok(row("blind+youtube")) and not ok(row("parakeet"))
    assert not ok(row("parakeet+youtube", confidence="uncertain"))
    assert not ok(row("parakeet+youtube", confidence="inaudible"))
    assert not ok(row("parakeet+youtube", boundary_cut="Y"))
    assert not ok(row("parakeet+youtube", onset_s="3.50", suggested=_j.dumps(["Bude", "3.50", "place"])))
