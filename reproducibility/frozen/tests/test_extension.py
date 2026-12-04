"""Extension (post-hoc) code with fake engines: no audio model, no Whisper."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_ext as rx  # noqa: E402
import run_step4 as r4  # noqa: E402
from gate1 import step3, whisper_mlx as wm  # noqa: E402
from tests import test_step4_runner as T  # noqa: E402

OTHER = {"Q": [T.U("Q", "NEW", -400, -350, ["Nashville", "Dickson", "Purvis", "Franklin", "Brentwood"])]}


def _frozen(tmp_path, monkeypatch):
    cfg, ev, cut = T._freezable(tmp_path, monkeypatch)
    cfg["broadcasts"][0]["outbreak"] = "MS"
    cfg["broadcasts"].append({"id": "B2", "outbreak": "TN"})                 # not sampled; supplies other names

    def ev2(c, b):
        return (OTHER, ev(c, b)[1], T.RC) if b["id"] == "B2" else ev(c, b)
    r4.cmd_freeze("cfg.yaml", {}, cfg, ev2, T.ENV_OK)
    r4.cmd_run(cfg, "cfg.yaml", {}, engine=T.FakeEngine(), get_events=ev2, cut=cut, env=T.ENV_OK)
    r4.cmd_score(cfg, "cfg.yaml", {}, get_events=ev2, env=T.ENV_OK)
    r4.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev2, env=T.ENV_OK, n_boot=20)
    return cfg, ev2


class FakeStd(T.FakeEngine):
    def provenance(self):
        return {**super().provenance(), "decoder": "fake_std"}

    def transcribe_full(self, wav, prompt):
        out = super().transcribe_full(wav, prompt)
        return {**out, "segments_fallback": 1 if prompt else 0, "avg_logprob": -0.5}


class FakeFb(T.FakeEngine):
    def provenance(self):
        return {**super().provenance(), "decoder": "fake_fb"}

    t0 = None

    def transcribe_full(self, wav, prompt):
        out = super().transcribe_full(wav, prompt)
        return {**out, "attempts": 2 if prompt else 1, "t0_text": self.t0 or out["text"]}


class FakeFbBad(FakeFb):
    t0 = "not what the frozen decoder said"

    def provenance(self):
        return {**super().provenance(), "decoder": "fake_fb_bad"}


def W(*names, t=0.0):
    out = []
    for n in names:
        out.append({"word": " " + n, "start": t, "end": t + 0.4})
        t += 0.5
    return out


def test_contiguous_copy_needs_adjacent_names_in_prompt_order():
    names = ["Purvis", "Lumberton", "Petal", "Forrest County"]
    assert rx.contiguous_copy(W("Purvis,", "Lumberton,", "and", "Petal."), names)
    assert rx.contiguous_copy(W("in", "Lumberton", "Petal", "Forrest", "County", "now"), names)
    assert not rx.contiguous_copy(W("Purvis", "Petal", "Lumberton"), names)              # wrong order
    assert not rx.contiguous_copy(W("Purvis", "near", "Lumberton", "Petal"), names)      # a real word between
    assert not rx.contiguous_copy(W("Purvis", "Lumberton"), names)


def test_uncovered_speech_proxy():
    ww = [{"word": "a", "start": 1.0, "end": 2.0}, {"word": "b", "start": 10.0, "end": 11.0}]
    assert rx.uncovered([1.2, 2.4, 5.0, 10.6, 20.0], ww) == 2                           # 5.0 and 20.0
    assert rx.uncovered([3.0], []) == 1


def test_parakeet_words_in_window_time(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "loc/parakeet"
    p.mkdir(parents=True)
    words = [{"text": "x", "start": s, "end": s + .2} for s in (1.0, 3.5, 32.9, 33.1)]
    (p / "c1.json").write_text(json.dumps({"meta": {"wav_sha256": "h1", "model": "pk", "package": "0.8.0"},
                                           "words": words}))
    (p / "c2.json").write_text(json.dumps({"words": words}))                  # old cache without provenance
    row = {"clip_id": "c1", "pad_pre_s": "3.0"}
    got, st, _ = rx.parakeet_words({"local_dir": "loc"}, row, {"c1": "h1"})
    assert st == "ok" and got == [0.5, 29.9]                                  # pad removed, [0, 30) kept
    assert rx.parakeet_words({"local_dir": "loc"}, row, {"c1": "other"})[:2] == (None, "hash_mismatch")
    assert rx.parakeet_words({"local_dir": "loc"}, {**row, "clip_id": "c2"}, {})[:2] == (None, "no_provenance")
    assert rx.parakeet_words({"local_dir": "loc"}, {**row, "clip_id": "nope"}, {})[:2] == (None, "missing")


def test_matched_distractors_unique_deterministic_and_token_matched():
    tok = T.Tok()                                              # tokens = words + 1
    pool = ["Nashville", "Dickson", "Franklin", "Spring Hill", "Mount Juliet", "Nashville"]
    a = rx.matched_distractors(pool, 2, 5, tok, ("B1", 4))
    assert len(a) == len(set(a)) == 2 and set(a) <= set(pool)
    assert a == rx.matched_distractors(list(reversed(pool)), 2, 5, tok, ("B1", 4))      # order-free, seeded
    assert sorted(a) == ["Mount Juliet", "Spring Hill"]                     # the two-word names hit 5 tokens
    assert rx.matched_distractors(["Dickson"], 3, 9, tok, ("B1", 4)) == ["Dickson"]     # pool too small: short
    got = rx.matched_distractors(["Dickson", "Dickson County", "Franklin"], 3, 5, tok, ("B1", 4))
    assert len(got) == 2 and "Franklin" in got                                # one name per normalized key
    big = [f"Name{i} Extra Words Here" for i in range(80)]                    # 4 words each -> over 223 tokens
    lst = rx.matched_distractors(big, 60, 400, tok, ("B1", 4))
    assert wm.prompt_tokens(tok, ", ".join(lst)) <= wm.PROMPT_TOKEN_BUDGET < 400  # budget wins over matching


def test_nl_prompt_is_one_fixed_sentence():
    assert rx.nl_prompt(["Purvis", "Petal"]) == ("Live tornado coverage. Tornado warnings are in effect for "
                                                 "Purvis, Petal.")
    assert rx.nl_prompt([]) == ""


def test_amendment1_std_postprocess_and_checks():
    nan = float("nan")
    res = {"text": " A B. C D. hallucinated tail", "segments": [
        {"start": 0.0, "end": 5.0, "text": " A B.", "temperature": 0.0, "avg_logprob": -0.2, "tokens": [1, 2],
         "words": [{"word": " A", "start": 0.1, "end": 0.4}, {"word": " B.", "start": 0.5, "end": 0.9}]},
        {"start": 29.7, "end": 29.7, "text": "", "temperature": 1.0, "avg_logprob": nan, "tokens": [], "words": []},
        {"start": 29.8, "end": 29.98, "text": "C D.", "temperature": 1.0, "avg_logprob": -0.5, "tokens": [3],
         "words": [{"word": "C", "start": 29.8, "end": 29.9}, {"word": " D.", "start": 29.9, "end": 29.98}]},
        {"start": 58.0, "end": 58.7, "text": " hallucinated tail", "temperature": 1.0, "avg_logprob": -0.4,
         "tokens": [4], "words": []}]}
    out = rx.std_postprocess(res)
    assert out["segments_beyond_audio"] == 1 and out["beyond_audio_text_tokens"] == 2
    assert out["n_segments"] == 3 and "hallucinated" not in out["text"]
    assert out["avg_logprob"] == rx.NAN_LOGPROB and out["nan_logprob_segments"] == 1     # NaN never hides as "ok"
    assert all(x["match"] for x in out["segments"])
    assert rx.output_checks(out) == {"words_match_text": True, "word_times_ok": True}    # per-segment check passes
    bad = {**out, "segments": [{**out["segments"][0], "match": False}] + out["segments"][1:]}
    assert rx.output_checks(bad)["words_match_text"] is False                          # t = 0 mismatch: fails
    # Amendment 2: a t > 0 segment whose words belong to the neighbouring segment is tolerated, reported, and its
    # words are removed only in the sensitivity copy
    res2 = {"text": "", "segments": [res["segments"][0], {**res["segments"][2], "text": " E F G", "words": [
        {"word": " F", "start": 29.8, "end": 29.85}, {"word": " G", "start": 29.85, "end": 29.9},
        {"word": " H", "start": 29.9, "end": 29.95}]}]}
    out2 = rx.std_postprocess(res2)
    assert rx.output_checks(out2) == {"words_match_text": True, "word_times_ok": True}
    assert out2["inconsistent_fallback_segments"] == 1 and out2["untimed_text_tokens"] == 1 \
        and out2["words_not_in_text"] == 1
    assert [w["word"] for w in out2["words"]] == [" A", " B.", " F", " G", " H"]       # scored as decoded
    assert [w["word"] for w in out2["words_consistent"]] == [" A", " B."]              # sensitivity copy
    assert rx.output_checks({"text": " A B", "words": [{"word": " A", "start": 0, "end": 1}]})["words_match_text"] \
        is False                                                                        # d0 rows: unchanged check


def test_gates():
    p = {"text": "Purvis Purvis", "words": [1, 2], "avg_logprob": -1.5}
    u = {"text": "a b c", "words": [1, 2, 3], "avg_logprob": -0.2}
    assert rx.gate_g1(p, u) == (u, True)
    assert rx.gate_g1({**p, "avg_logprob": -0.3}, u)[1] is False
    assert rx.gate_g2(p, u) == (u, True) and rx.gate_g2(u, p) == (u, False)
    rep = {"text": "Purvis, " * 60, "words": [], "avg_logprob": -0.1}
    assert rx.gate_g1(rep, u) == (u, True)                                    # compression ratio > 2.4


def test_extension_end_to_end(tmp_path, monkeypatch):
    cfg, ev = _frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(rx, "EXT_CODE", ["code.py"])
    frozen_before = {p.name: step3.sha256(p) for d in ("runs", "scores", "analysis")
                     for p in (tmp_path / "data/step4" / d).glob("*")}
    monkeypatch.setattr(rx.r4, "check_frozen", lambda *a, **k: None)
    with pytest.raises(SystemExit, match="protocol-freeze"):
        rx.cmd_irrelevant(cfg, "cfg.yaml", {}, engine=T.FakeEngine(), get_events=ev)
    rx.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    with pytest.raises(SystemExit, match="exists"):
        rx.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    assert rx.cmd_mech(cfg, {}, ev) == 0
    mech = json.loads((tmp_path / "data/step4/ext/mechanism.json").read_text())
    assert mech["policies"]["active_only"]["contiguous_list_copy_ge3"] == 1   # fake echoes the 3-name list

    rx.cmd_standard(cfg, "cfg.yaml", {}, engine=FakeStd())
    rx.cmd_irrelevant(cfg, "cfg.yaml", {}, engine=T.FakeEngine(), get_events=ev)
    # analyze before every block has run: missing blocks are listed, never silently dropped
    rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=30)
    res = json.loads((tmp_path / "data/step4/ext/analysis/results.json").read_text())
    assert set(res["not_run"]) == {"none_fb", "active_only_fb", "accumulate_60m_fb", "dose5_d0", "dose10_d0",
                                   "dose20_d0", "nl_d0"}
    assert "E6 nl_d0 - active_only (R)" in res["contrasts_not_available"]

    eng = T.FakeEngine()
    # pretend Whisper's rule flags the frozen prompted output (it contains prompt names) but not the unprompted one
    monkeypatch.setattr(rx, "needs_fallback", lambda text, lp, ns: "Purvis" in text)
    rx.cmd_fallback(cfg, "cfg.yaml", {}, engine=FakeFbBad())
    rx.cmd_dosage(cfg, "cfg.yaml", {}, engine=eng)
    rx.cmd_format(cfg, "cfg.yaml", {}, engine=eng)
    with pytest.raises(SystemExit, match="did not reproduce the frozen decode in 1 windows"):
        rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=30)
    rx.cmd_fallback(cfg, "cfg.yaml", {}, engine=FakeFb())
    rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=30)
    res = json.loads((tmp_path / "data/step4/ext/analysis/results.json").read_text())
    assert res["not_run"] == [] and res["contrasts_not_available"] == []
    c = res["contrasts"]
    # DiD is the paired difference of the two contrasts (point estimate)
    x = c["DiD E2a prompting penalty change: (active_only_d2 - none_d2) - (active_only - none) (R)"]
    a = c["E2a X1 active_only_d2 - none_d2 (R)"]["recall"]["estimate"]
    b = c["REF frozen R0 active_only - none (R), recomputed"]["recall"]["estimate"]
    assert abs(x["recall"]["estimate"] - (a - b)) < 1e-3
    for k in ("E2a X1 active_only_d2 - none_d2 (R)", "E2a X1s accumulate_60m_d2 - active_only_d2 (zone, S1 under "
              "standard decoding)", "E2b X1f active_only_fb - none_fb (R)", "E3 X2b active_only - irrelevant_d0 (R)",
              "E5 dose5_d0 - none (R)", "E6 nl_d0 - none (R)",
              "E2a-A2 sensitivity X1 (words of t>0 segments whose words do not spell their text removed) (R)",
              "E2b X1fs accumulate_60m_fb - active_only_fb (zone, S1 under fallback)",
              "DiD E2a prompting penalty change: (active_only_d2 - none_d2) - (active_only - none) (R)",
              "DiD E2b stale-list penalty change: (accumulate_60m_fb - active_only_fb) - (accumulate_60m - "
              "active_only) (zone)"):
        assert c[k]["recall"]["estimate"] is not None
    assert {f"gate_{g}_{t}" for g in ("g1", "g2") for t in ("d0", "d2", "fb")} == set(res["gates"])
    assert res["descriptives"]["active_only_d2"]["windows_with_fallback"] == 1
    assert res["descriptives"]["active_only_fb"]["internal_attempts"] == 2
    assert res["descriptives"]["none_fb"]["windows_decoded"] == 0
    assert res["descriptives"]["irrelevant_d0"].get("prompted_names_in_reference", 0) == 0
    assert "token_deviation" in res["descriptives"]["irrelevant_d0"]

    runs = {n: [json.loads(x) for x in (tmp_path / f"data/step4/ext/runs/{n}.jsonl").read_text().splitlines()]
            for n in rx.RUNS}
    irr = runs["irrelevant_d0"][0]
    act = json.loads((tmp_path / "data/step4/runs/active_only.jsonl").read_text().splitlines()[0])
    assert irr["names_used"] and not {"Purvis", "Lumberton", "Petal"} & set(irr["names_used"])   # local excluded
    assert len(irr["names_used"]) == len(act["names_used"])
    assert runs["dose5_d0"][0]["reused_frozen_output"] == "active_only" and runs["dose5_d0"][0]["words"] == act["words"]
    assert runs["nl_d0"][0]["prompt"].startswith("Live tornado coverage.")
    assert runs["accumulate_60m_d2"][0]["prompt"] == json.loads(
        (tmp_path / "data/step4/runs/accumulate_60m.jsonl").read_text().splitlines()[0])["prompt"]
    man = json.loads((tmp_path / "data/step4/ext/runs/manifest.json").read_text())
    assert man["files"]["dose5_d0.jsonl"]["reused_frozen"] == 1 and man["files"]["dose5_d0.jsonl"][
        "top_level_decode_calls"] == 0
    assert man["files"]["active_only_fb.jsonl"]["internal_attempts"] == 2
    assert man["files"]["active_only_fb.jsonl"]["top_level_decode_calls"] == 1      # per run, not cumulative
    assert man["files"]["accumulate_60m_d2.jsonl"]["top_level_decode_calls"] + man["files"][
        "accumulate_60m_d2.jsonl"]["cached"] == 1

    after = {p.name: step3.sha256(p) for d in ("runs", "scores", "analysis")
             for p in (tmp_path / "data/step4" / d).glob("*")}
    assert after == frozen_before                                             # frozen outputs untouched

    # a run with a word/text check failure stops the chain immediately
    class FakeBad(T.FakeEngine):
        def provenance(self):
            return {**super().provenance(), "decoder": "fake_bad"}

        def transcribe_full(self, wav, prompt):
            return {**super().transcribe_full(wav, prompt), "text": "something else entirely"}
    with pytest.raises(SystemExit, match="STOP and investigate"):
        rx.cmd_format(cfg, "cfg.yaml", {}, engine=FakeBad())
    rx.cmd_format(cfg, "cfg.yaml", {}, engine=eng)
    man = json.loads((tmp_path / "data/step4/ext/runs/manifest.json").read_text())
    # an extension run with a duplicated window is refused
    f = tmp_path / "data/step4/ext/runs/nl_d0.jsonl"
    f.write_text(f.read_text() * 2)
    man["files"]["nl_d0.jsonl"]["sha256"] = step3.sha256(f)
    (tmp_path / "data/step4/ext/runs/manifest.json").write_text(json.dumps(man))
    with pytest.raises(SystemExit, match="expected exactly"):
        rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=30)
    # a changed frozen score file is caught by the extension's own input check
    s = tmp_path / "data/step4/scores/window_policy.csv"
    orig = s.read_bytes()
    s.write_bytes(orig + b"\n")
    with pytest.raises(SystemExit, match="frozen score file"):
        rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=30)
    (tmp_path / "code.py").write_text("changed")
    s.write_bytes(orig)
    with pytest.raises(SystemExit, match="changed since the extension freeze"):
        rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=30)


def test_nan_sensitivity_tool(tmp_path, monkeypatch, capsys):
    cfg, ev = _frozen(tmp_path, monkeypatch)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import nan_sensitivity as ns
    f = tmp_path / "data/step4/runs/none.jsonl"
    rows = [json.loads(x) for x in f.read_text().splitlines()]
    rows[0]["avg_logprob"] = float("nan")
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(ns.step5, "N_BOOT", 20)
    monkeypatch.setattr(ns.step5, "multiplicities", lambda k, i, n=20, s=1: np.ones((20, len(k))))
    # the frozen analysis in the fixture used n_boot=20 random multiplicities; make the tool's originals comparable by
    # rewriting the frozen results with the same deterministic multiplicities
    ns.step5.write_report(ns.step5.analyze(tmp_path / "data/step4/scores", 20), tmp_path / "data/step4/analysis")
    ns.main()
    out = json.loads((tmp_path / "data/step4/analysis_posthoc/nan_sensitivity.json").read_text())
    assert out["nonfinite_windows"]["none"] == 1 and out["any_policy"] == 1
    r0 = out["contrasts"]["R0 active_only − none (R)"]
    assert r0["paired_exclusion"]["excluded_windows_in_R"] == 1 and out["originals_equal_frozen"] is True
    assert r0["paired_exclusion"]["retained_ref_occurrences"] == 0 < r0["original"]["retained_ref_occurrences"]
    assert r0["original"]["recall"]["estimate"] is not None
    assert r0["paired_exclusion"]["recall"]["estimate"] is None             # the only R window is excluded
    p1 = out["contrasts"]["P1 history_aware − active_only (R)"]
    assert p1["paired_exclusion"]["excluded_windows_in_R"] == 0 and p1["any_policy_exclusion"]["excluded_windows_in_R"] == 1


def test_nan_sensitivity_ext_tool(tmp_path, monkeypatch):
    cfg, ev = _frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(rx, "EXT_CODE", ["code.py"])
    monkeypatch.setattr(rx.r4, "check_frozen", lambda *a, **k: None)
    rx.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    eng = T.FakeEngine()
    rx.cmd_irrelevant(cfg, "cfg.yaml", {}, engine=eng, get_events=ev)
    rx.cmd_fallback(cfg, "cfg.yaml", {}, engine=FakeFb())
    rx.cmd_dosage(cfg, "cfg.yaml", {}, engine=eng)
    f = tmp_path / "data/step4/ext/runs/dose5_d0.jsonl"           # mark one decode non-finite (manifest re-hashed)
    rows = [json.loads(x) for x in f.read_text().splitlines()]
    rows[0]["avg_logprob"] = float("nan")
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    man_p = tmp_path / "data/step4/ext/runs/manifest.json"
    man = json.loads(man_p.read_text())
    man["files"]["dose5_d0.jsonl"]["sha256"] = step3.sha256(f)
    man_p.write_text(json.dumps(man))
    rx.cmd_format(cfg, "cfg.yaml", {}, engine=eng)
    fixed = lambda k, i, n=20, s=1: np.ones((20, len(k)))  # noqa: E731
    monkeypatch.setattr(rx.step5, "multiplicities", fixed)
    rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import nan_sensitivity_ext as nse
    nse.main()
    out = json.loads((tmp_path / "data/step4/analysis_posthoc/nan_sensitivity_ext.json").read_text())
    assert out["originals_equal_ext_results"] is True and out["nonfinite_windows"]["dose5_d0"] == 1
    c = out["contrasts"]["E5 dose5_d0 - none (R)"]
    assert c["paired_exclusion"]["excluded"] == 1 and c["original"]["excluded"] == 0
    assert out["contrasts"]["E6 nl_d0 - none (R)"]["paired_exclusion"]["excluded"] == 0
