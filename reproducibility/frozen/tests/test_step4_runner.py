"""Step 4 runner, policies and scorer with a FAKE engine (no audio, no Whisper)."""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_step4 as r4  # noqa: E402
from gate1 import policies as pol, replay, step3, step4score as sc, step5, whisper_mlx as wm  # noqa: E402

T0 = datetime(2020, 4, 19, 23, 0, tzinfo=timezone.utc)


def U(key, action, issue_min, end_min, names, pid=None):
    return replay.Update(event_key=key, action=action, issue=T0 + timedelta(minutes=issue_min),
                         end=T0 + timedelta(minutes=end_min) if end_min is not None else None, names=names,
                         counties=[], ugcs=[], product_id=pid or f"{key}-{issue_min}", phenomena="TO")


EVENTS = {"A": [U("A", "NEW", 0, 21, ["Purvis", "Lumberton"])],
          "B": [U("B", "NEW", 15, 50, ["Petal"])],
          "Z": [U("Z", "NEW", -300, -250, ["Sumrall"])]}      # long over: a vocabulary name never offered
RC = replay.ReplayConfig()


class Tok:
    eot = 50257

    def encode(self, s):
        return list(range(len(s.split()) + 1))


class FakeEngine:
    """Says every prompted name back, plus 'Sumrall' (never prompted), and the window index."""
    tokenizer = Tok()

    def __init__(self):
        self.calls = 0

    def provenance(self):
        return {"repo": "fake", "revision": "0", "files": {}, "decode": wm.DECODE, "decoder": "single_pass_v1"}

    def transcribe_full(self, wav, prompt):
        self.calls += 1
        names = [n.strip() for n in prompt.split(",") if n.strip()]
        words, t = [], 2.0
        for n in names + ["Sumrall"]:
            words.append({"word": " " + n, "start": t, "end": t + 0.5})
            t += 1.0
        return {"text": " ".join(w["word"].strip() for w in words), "words": words, "n_segments": 1}


def test_lists_policies_and_delay():
    L = pol.lists_at(EVENTS, T0 + timedelta(minutes=10), RC)
    assert L["active_only"] == ["Purvis", "Lumberton"] and L["none"] == []
    assert L["delayed_15m"] == []                          # nothing was known 16 min earlier
    L = pol.lists_at(EVENTS, T0 + timedelta(minutes=30), RC)
    assert L["active_only"] == ["Petal"]
    assert set(L["accumulate_60m"]) == {"Petal", "Purvis", "Lumberton"}
    assert set(L["_candidates"]) == {"Purvis", "Lumberton"}
    L = pol.lists_at(EVENTS, T0 + timedelta(minutes=45), RC)
    assert "Purvis" not in L["recency_15m"] and "Purvis" in L["accumulate_60m"]


def test_history_select_uses_only_own_past_outputs_in_window():
    t = T0 + timedelta(minutes=30)
    hist = [(t - timedelta(minutes=12), "Lumberton"), (t - timedelta(minutes=3), "storm near Purvis"),
            (t, "Lumberton now")]                          # same-time and too-old outputs ignored
    lst, picked = pol.history_select(["Petal"], ["Purvis", "Lumberton"], hist, t)
    assert lst == ["Petal", "Purvis"] and picked == ["Purvis"]
    assert pol.history_select(["Petal"], ["Purvis"], [(t - timedelta(minutes=1), "Purvisville")], t)[1] == []


def signal(start: float, seconds: float, rate: int = 16000):
    """Deterministic 'broadcast' audio: the same media time always gives the same samples."""
    import numpy as np
    t = np.arange(int(round(start * rate)), int(round((start + seconds) * rate)))
    return (3000 * np.sin(t * 0.013) + 2000 * np.sin(t * 0.0071 + (t // 4000) % 7)).astype("<i2")


def write_wav(dst: Path, x, rate: int = 16000):
    import wave
    dst.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(x.tobytes())


def fake_clip_reader(clip, pre):
    return r4.wav_samples(clip)[int(pre * 16000):int((pre + 30) * 16000)]


def _setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pdir = tmp_path / "data/step3/private"
    pdir.mkdir(parents=True)
    monkeypatch.setattr(r4, "HASHES", tmp_path / "data/step4/audio_sha256.json")
    plan = [{"broadcast": "B1", "window_index": "1", "tier": "1", "clip_id": "c1", "stratum": "R",
             "media_start": "30.0", "pad_pre_s": "3.0"},
            {"broadcast": "B1", "window_index": "3", "tier": "2", "clip_id": "c3", "stratum": "R",
             "media_start": "90.0", "pad_pre_s": "3.0"}]
    with open(pdir / "sample_plan.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(plan[0]))
        w.writeheader()
        w.writerows(plan)
    meta = {"allocation": [{"id": "B1", "N_full": 4}], "sample_plan_sha256": step3.sha256(pdir / "sample_plan.csv"),
            "inputs": {"B1": {"utc_at_media0": (T0 + timedelta(minutes=20)).isoformat()}}}
    (pdir / "sample_meta.json").write_text(json.dumps(meta))
    cfg = {"broadcasts": [{"id": "B1", "audio_path": "src.m4a"}]}

    class Al:
        def media_to_utc(self, s):
            return T0 + timedelta(minutes=20, seconds=s)

    def ev(cfg_, b):
        return EVENTS, Al(), RC

    def cut(src, start, dst):
        write_wav(dst, signal(start, 30.0))

    return cfg, ev, cut


def test_run_rollout_cache_and_manifest(tmp_path, monkeypatch):
    cfg, ev, cut = _setup(tmp_path, monkeypatch)
    eng = FakeEngine()
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=eng, get_events=ev, cut=cut, check=False)
    runs = {p: [json.loads(x) for x in (tmp_path / "data/step4/runs" / f"{p}.jsonl").read_text().splitlines()]
            for p in pol.ALL_POLICIES}
    assert [r["window_index"] for r in runs["history_aware"]] == [0, 1, 2, 3]       # every full window
    assert all([r["window_index"] for r in runs[p]] == [1] for p in pol.STATIC_POLICIES)  # tier 1 only
    h = runs["history_aware"]
    # t = 23:20, 23:20:30, 23:21, 23:21:30. Purvis/Lumberton are active until 23:21, then candidates;
    # the policy's own window-0/1 outputs said them, so they are re-offered after the active name.
    assert h[0]["names_used"] == ["Petal", "Purvis", "Lumberton"] and h[0]["history_names"] == []
    assert any("Purvis" in r.get("history_names", []) for r in h[2:])
    assert all(r["history_names"] == [] or r["names_used"][0] == "Petal" for r in h[2:])
    man = json.loads((tmp_path / "data/step4/runs/manifest.json").read_text())
    assert man["decodes_new"] == eng.calls and man["decodes_new"] < sum(len(v) for v in runs.values())  # cache used
    calls = eng.calls
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=eng, get_events=ev, cut=cut, check=False)
    assert eng.calls == calls                                                       # second run all cached


def test_run_refuses_changed_audio_and_alignment(tmp_path, monkeypatch):
    cfg, ev, cut = _setup(tmp_path, monkeypatch)
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=FakeEngine(), get_events=ev, cut=cut, check=False)
    write_wav(tmp_path / "data/step4/audio/B1/w0001.wav", signal(31.0, 30.0))
    with pytest.raises(SystemExit, match="audio bytes changed"):
        r4.cmd_run(cfg, "cfg.yaml", {}, engine=FakeEngine(), get_events=ev, cut=cut, check=False)
    meta_p = tmp_path / "data/step3/private/sample_meta.json"
    m = json.loads(meta_p.read_text())
    m["inputs"]["B1"]["utc_at_media0"] = (T0 + timedelta(minutes=25)).isoformat()
    meta_p.write_text(json.dumps(m))
    with pytest.raises(SystemExit, match="clock alignment changed"):
        r4.recording_windows(cfg, m, ev)


def _reference(tmp_path, onsets=((33.0, "Petal"), (40.0, "Purvis"))):
    ref = tmp_path / "data/step3/reference_v1"
    ref.mkdir(parents=True, exist_ok=True)
    step3._rewrite(ref / "windows.csv", ["broadcast", "window_index", "clip_id", "stratum", "in_zone", "media_start",
                                         "pi_R_fallback", "N_full", "zone_size"],
                   [{"broadcast": "B1", "window_index": 1, "clip_id": "c1", "stratum": "R", "in_zone": "True",
                     "media_start": 30.0, "pi_R_fallback": 0.25, "N_full": 4, "zone_size": 2}])
    F = ["broadcast", "window_index", "onset_media_s", "entity_key", "primary", "dont_care", "type", "heard_as",
         "canonical_name"]
    step3._rewrite(ref / "mentions.csv", F, [
        {"broadcast": "B1", "window_index": 1, "onset_media_s": o, "entity_key": "text:" + n.lower(),
         "primary": "True", "dont_care": "False", "type": "place", "heard_as": n, "canonical_name": ""}
        for o, n in onsets])
    (ref / "blind_audit_mentions.csv").write_text("x\n")
    pdir = tmp_path / "data/step3/private"
    gz = tmp_path / "data/step3/gazetteer.csv"
    if not gz.exists():
        gz.parent.mkdir(parents=True, exist_ok=True)
        gz.write_text("x")
    meta = {"max_tier": 1, "clips": 1, "inputs": {"sample_plan": step3.sha256(pdir / "sample_plan.csv")},
            "gazetteer": {"sha256": step3.sha256(gz)},
            "files": {f: step3.sha256(ref / f) for f in ("mentions.csv", "windows.csv", "blind_audit_mentions.csv")}}
    (ref / "reference_meta.json").write_text(json.dumps(meta))
    return ref


ENV_OK = lambda s3: {"probe": "p1", "requirements_lock": "r1", "engine_provenance": "e1"}  # noqa: E731


def _freezable(tmp_path, monkeypatch):
    cfg, ev, cut = _setup(tmp_path, monkeypatch)
    _reference(tmp_path)
    monkeypatch.setattr(r4, "FROZEN_CODE", ["code.py"])
    for f in ("code.py", "cfg.yaml", "docs/STEP4_ANALYSIS_PLAN.md", "data/step4/engine_lock.json", "src.m4a"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    annotated_clip(tmp_path)                                                  # clip = window 1 with 3 s padding
    assert r4.cmd_audio_check(cfg, {}, ev, cut, fake_clip_reader) == 0
    return cfg, ev, cut


def test_run_refuses_without_or_after_changed_freeze(tmp_path, monkeypatch):
    cfg, ev, cut = _freezable(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="not frozen"):
        r4.cmd_run(cfg, "cfg.yaml", {}, engine=FakeEngine(), get_events=ev, cut=cut, env=ENV_OK)
    r4.cmd_freeze("cfg.yaml", {}, cfg, ev, ENV_OK)
    with pytest.raises(SystemExit, match="exists"):
        r4.cmd_freeze("cfg.yaml", {}, cfg, ev, ENV_OK)
    r4.check_frozen("cfg.yaml", {}, cfg, ev, ENV_OK)
    (tmp_path / "code.py").write_text("y")
    with pytest.raises(SystemExit, match="code/code.py"):
        r4.check_frozen("cfg.yaml", {}, cfg, ev, ENV_OK)
    (tmp_path / "code.py").write_text("x")
    EVENTS2 = {**EVENTS, "C": [U("C", "NEW", 5, 9, ["Bude"])]}
    with pytest.raises(SystemExit, match="events/B1"):
        r4.check_frozen("cfg.yaml", {}, cfg, lambda c, b: (EVENTS2, ev(c, b)[1], RC), ENV_OK)
    with pytest.raises(SystemExit, match="env/requirements_lock"):
        r4.check_frozen("cfg.yaml", {}, cfg, ev, lambda s3: {**ENV_OK(s3), "requirements_lock": "r2"})
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=FakeEngine(), get_events=ev, cut=cut, env=ENV_OK)
    r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev, env=ENV_OK)            # full chain under the freeze
    r4.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, env=ENV_OK, n_boot=50)
    res = json.loads((tmp_path / "data/step4/analysis/results.json").read_text())
    assert set(res["variants"]) == set(step5.VARIANTS)


def test_freeze_validates_reference_audio_and_sample(tmp_path, monkeypatch):
    cfg, ev, cut = _freezable(tmp_path, monkeypatch)
    ref = tmp_path / "data/step3/reference_v1"
    (ref / "mentions.csv").write_text((ref / "mentions.csv").read_text() + "\n")
    with pytest.raises(SystemExit, match="differs from the hash"):
        r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    _reference(tmp_path)
    step3._rewrite(ref / "windows.csv", ["broadcast", "window_index", "clip_id", "stratum", "in_zone",
                                         "media_start"], [])
    m = json.loads((ref / "reference_meta.json").read_text())
    m["files"]["windows.csv"] = step3.sha256(ref / "windows.csv")
    (ref / "reference_meta.json").write_text(json.dumps(m))
    with pytest.raises(SystemExit, match="exactly the plan's tier-1"):
        r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    _reference(tmp_path)
    (ref / "blind_audit_mentions.csv").unlink()
    with pytest.raises(SystemExit, match="missing"):
        r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    _reference(tmp_path)
    (tmp_path / "data/step3/gazetteer.csv").write_text("changed")
    with pytest.raises(SystemExit, match="gazetteer differs"):
        r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    (tmp_path / "data/step3/gazetteer.csv").write_text("x")
    (tmp_path / "src.m4a").unlink()
    with pytest.raises(SystemExit, match="source audio"):
        r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    (tmp_path / "src.m4a").write_text("other bytes")
    with pytest.raises(SystemExit, match="differs from the one the audio check"):
        r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    (tmp_path / "src.m4a").write_text("x")
    h = r4.freeze_inputs("cfg.yaml", {}, cfg, ev, ENV_OK)
    assert {"sample_meta", "reference/reference_meta.json", "audio/B1", "env/probe", "audio_check",
            "audio_window_hashes"} <= set(h)


def annotated_clip(tmp_path, start=27.0):
    """Write the Step 3 clip for window 1 and record its hash like `run_step3.py clips` does."""
    c = tmp_path / "annotation/clips/c1.wav"
    write_wav(c, signal(start, 36.0))
    (tmp_path / "data/step3/private/clip_audio_sha256.json").write_text(json.dumps({"c1": step3.sha256(c)}))


def test_audio_check_detects_wrong_audio_and_format(tmp_path, monkeypatch):
    cfg, ev, cut = _setup(tmp_path, monkeypatch)
    (tmp_path / "src.m4a").write_text("x")
    annotated_clip(tmp_path)
    assert r4.cmd_audio_check(cfg, {}, ev, cut, fake_clip_reader) == 0
    ac = json.loads((tmp_path / "data/step4/audio_check.json").read_text())
    assert ac["ok"] and ac["windows_cut_and_checked"] == 4 and ac["min_corr"] > 0.999
    assert set(json.loads(r4.HASHES.read_text())) == {f"B1/{k}" for k in range(4)}     # persisted per cut
    annotated_clip(tmp_path, 57.0)                                            # a clip of different audio
    assert r4.cmd_audio_check(cfg, {}, ev, cut, fake_clip_reader) == 1
    assert not json.loads((tmp_path / "data/step4/audio_check.json").read_text())["ok"]
    annotated_clip(tmp_path)
    write_wav(tmp_path / "annotation/clips/c1.wav", signal(27.0, 36.0) // 2)   # clip changed after Step 3
    assert r4.cmd_audio_check(cfg, {}, ev, cut, fake_clip_reader) == 1
    annotated_clip(tmp_path)
    full = r4.wav_samples(tmp_path / "data/step4/audio/B1/w0001.wav")
    assert r4.match_score(full, full) > 0.9999
    assert r4.match_score(full, full[:240000]) == 0.0                         # ChatGPT's half-length case
    assert r4.match_score(full[:240000], full[:240000]) == 0.0
    (tmp_path / "data/step4/audio/B1/w0002.wav").unlink()
    with pytest.raises(SystemExit, match="format"):
        r4.cmd_audio_check(cfg, {}, ev, lambda src, st, dst: write_wav(dst, signal(st, 29.0)), fake_clip_reader)


def test_requirement_lock_check(tmp_path):
    from importlib.metadata import version
    lock = tmp_path / "req.txt"
    lock.write_text(f"PyYAML=={version('pyyaml')}\npytest=={version('pytest')}\n# comment\n")
    assert r4.requirement_mismatches(lock) == []
    lock.write_text("pytest==0.0.1\nnot-a-real-package-xyz==1.0\n")
    bad = r4.requirement_mismatches(lock)
    assert len(bad) == 2 and "installed none" in bad[1]


def test_segments_keep_unfinished_tail():
    B, E = 50364, 50257
    segs = wm.segments_from_tokens([B, 1, 2, B + 50, B + 50, 3, 4], B, E, 30.0)
    assert [(s["start"], s["end"]) for s in segs] == [(0.0, 1.0), (1.0, 30.0)]   # tail kept, ends at window end
    assert all(s["seek"] == 0 for s in segs)


def test_score_extract_and_edges():
    vocab = sc.build_vocab(None, ["Purvis", "Lamar County", "Sumrall"], [])
    words = [{"word": " in", "start": 0.2, "end": 0.3}, {"word": " Purvis", "start": 0.5, "end": 0.9},
             {"word": " Lamar", "start": 5.0, "end": 5.3}, {"word": " County,", "start": 5.3, "end": 5.6},
             {"word": " sumrall", "start": 9.0, "end": 9.4}, {"word": " Sumrall", "start": 29.5, "end": 29.9}]
    hyp = sc.extract(words, vocab)
    assert [h["key"] for h in hyp] == ["text:purvis", "text:lamar", "text:sumrall"]   # lower-case skipped
    assert len(sc.extract(words, vocab, require_cap=False)) == 4                         # sensitivity version
    ref = [{"entity_key": "text:lamar county", "primary": "True", "dont_care": "False", "onset_win_s": 5.1},
           {"entity_key": "text:petal", "primary": "True", "dont_care": "False", "onset_win_s": 29.6}]
    rows = {r["entity"]: r for r in sc.score_window(ref, hyp)}
    assert rows["text:lamar"]["matched"] == 1
    assert rows["text:purvis"]["unsupported"] == 0 and rows["text:purvis"]["hyp_edge"] == 1        # first second
    assert rows["text:purvis"]["strict_unsupported"] == 1
    assert rows["text:sumrall"]["unsupported"] == 0 and rows["text:sumrall"]["hyp_edge"] == 1      # last second
    assert rows["text:petal"]["ref"] == 0 and rows["text:petal"]["ref_edge"] == 1


def test_score_end_to_end(tmp_path, monkeypatch):
    cfg, ev, cut = _setup(tmp_path, monkeypatch)
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=FakeEngine(), get_events=ev, cut=cut, check=False)
    _reference(tmp_path)
    r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev, check=False)
    rows = step3._rows(tmp_path / "data/step4/scores/window_entity.csv")
    got = {(r["policy"], r["entity"]): r for r in rows}
    assert got[("none", "text:petal")]["missed"] == "1" and got[("none", "text:sumrall")]["unsupported"] == "1"
    a = got[("active_only", "text:petal")]
    assert a["matched"] == "1" and a["prompted"] == "True"
    assert got[("active_only", "text:sumrall")]["prompted"] == "False"
    for r in rows:                                                     # bookkeeping identities, every row
        assert int(r["ref"]) == int(r["matched"]) + int(r["missed"])
        assert int(r["hyp"]) == int(r["matched"]) + int(r["unsupported"])
        assert int(r["strict_ref"]) == int(r["strict_matched"]) + int(r["strict_missed"])
    win = step3._rows(tmp_path / "data/step4/scores/window_policy.csv")
    assert len(win) == len(pol.ALL_POLICIES)                          # one row per policy and reference window
    assert all(w["delay_sensitive"] in ("True", "False") for w in win)
    assert (tmp_path / "data/step4/scores/window_policy_anycase.csv").exists()


def test_score_keeps_zero_mention_windows_and_refuses_bad_runs(tmp_path, monkeypatch):
    cfg, ev, cut = _setup(tmp_path, monkeypatch)
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=FakeEngine(), get_events=ev, cut=cut, check=False)
    _reference(tmp_path, onsets=())
    r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev, check=False)
    win = step3._rows(tmp_path / "data/step4/scores/window_policy.csv")
    assert len(win) == len(pol.ALL_POLICIES) and {w["ref"] for w in win} == {"0"}
    runs = tmp_path / "data/step4/runs"
    man = json.loads((runs / "manifest.json").read_text())
    line = (runs / "none.jsonl").read_text()
    (runs / "none.jsonl").write_text(line + line)                       # a duplicated result
    man["files"]["none.jsonl"]["sha256"] = step3.sha256(runs / "none.jsonl")
    (runs / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(SystemExit, match="expected exactly"):
        r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev, check=False)
    (runs / "none.jsonl").write_text(line)
    man["files"]["none.jsonl"]["sha256"] = step3.sha256(runs / "none.jsonl")
    man["check_failures"] = [{"policy": "none"}]
    (runs / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(SystemExit, match="word/text check"):
        r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev, check=False)
    man["check_failures"] = []
    (runs / "manifest.json").write_text(json.dumps(man))
    (runs / "none.jsonl").write_text("")
    with pytest.raises(SystemExit, match="changed after the run"):
        r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev, check=False)


def test_edge_rule_keeps_reference_identity():
    ref = [{"entity_key": "text:petal", "primary": "True", "dont_care": "False", "onset_win_s": 29.6},
           {"entity_key": "text:purvis", "primary": "True", "dont_care": "False", "onset_win_s": 12.0,
            "boundary_cut": "Y"},
           {"entity_key": "text:lamar", "primary": "True", "dont_care": "False", "onset_win_s": 12.0}]
    rows = {r["entity"]: r for r in sc.score_window(ref, [{"key": "text:lamar", "onset": 0.4}])}
    p = rows["text:petal"]
    assert (p["ref"], p["missed"], p["ref_edge"], p["strict_missed"]) == (0, 0, 1, 1)   # ChatGPT's case
    assert rows["text:purvis"]["ref_edge"] == 1 and rows["text:purvis"]["ref"] == 0
    lam = rows["text:lamar"]
    assert (lam["ref"], lam["missed"], lam["hyp"], lam["hyp_edge"], lam["strict_matched"]) == (1, 1, 0, 1, 1)


def test_words_check():
    w = [{"word": " Lamar", "start": 1.0, "end": 1.4}, {"word": " County,", "start": 1.4, "end": 1.8}]
    assert all(sc.words_check("Lamar County,", w).values())
    assert not sc.words_check("Lamar County, Purvis", w)["words_match_text"]
    assert not sc.words_check("Lamar County,", list(reversed(w)))["word_times_ok"]
    assert not sc.words_check("Lamar", [{"word": " Lamar", "start": 29.0, "end": 31.0}])["word_times_ok"]


def test_lists_match_step2_definitions_and_plan_settings():
    t = T0 + timedelta(minutes=30)
    L = pol.lists_at(EVENTS, t, RC)
    pl = replay.policy_lists(EVENTS, t, RC)
    assert L["accumulate_60m"] == pl["accumulate"] and L["recency_15m"] == pl["recency_decay"]
    assert L["_candidates"] == pl["_history_candidates"] and L["delayed_15m"] == pl["delayed_15"]
    with pytest.raises(ValueError, match="accumulate_window_min"):
        pol.lists_at(EVENTS, t, replay.ReplayConfig(accumulate_window_min=30.0))
    with pytest.raises(ValueError, match="delivery_delay_min"):
        pol.lists_at(EVENTS, t, replay.ReplayConfig(delivery_delay_min=0.0))
    f = pol.window_flags(EVENTS, T0 + timedelta(minutes=15, seconds=30), RC, 60.0)
    assert f["delay_sensitive"] and f["alignment_sensitive"]       # Petal issued at 23:15: delay 1 min matters
    assert pol.window_flags(EVENTS, T0 + timedelta(minutes=35), RC, 30.0) == {"delay_sensitive": False,
                                                                              "alignment_sensitive": False}
