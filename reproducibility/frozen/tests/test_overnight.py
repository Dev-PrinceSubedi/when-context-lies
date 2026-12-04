"""Overnight extension (E7-E9): fake engines end to end, plus real-MLX checks on a tiny random model (skipped if MLX
is not installed). No Whisper checkpoint and no broadcast audio is used."""
import json
import math
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_ext as rx  # noqa: E402
import run_overnight as ov  # noqa: E402
from gate1 import step3, whisper_mlx as wm  # noqa: E402
from tests import test_step4_runner as T  # noqa: E402
from tests.test_extension import FakeFb, _frozen  # noqa: E402


class FakeSP(T.FakeEngine):
    """Unprompted sample at temperature T: the fake says one extra word per 0.2 of temperature."""

    def __init__(self, temp=0.0, tag="v3"):
        super().__init__()
        self.temp, self.tag = temp, tag

    def provenance(self):
        return {**super().provenance(), "temperature": self.temp, "tag": self.tag}

    def transcribe_full(self, wav, prompt):
        out = super().transcribe_full(wav, prompt)
        extra = [{"word": " filler", "start": 20.0 + i, "end": 20.5 + i} for i in range(round(self.temp / 0.2))]
        words = out["words"] + extra
        return {**out, "words": words, "text": " ".join(w["word"].strip() for w in words),
                "avg_logprob": -0.3 - self.temp, "no_speech_prob": 0.01, "seconds": 1.0 + self.temp}


class FakeFbT(FakeFb):
    def __init__(self, tag="v3"):
        super().__init__()
        self.tag = tag

    def provenance(self):
        return {**super().provenance(), "tag": self.tag}

    def transcribe_full(self, wav, prompt):
        return {**super().transcribe_full(wav, prompt), "avg_logprob": -0.4, "no_speech_prob": 0.01, "seconds": 2.0}


def test_selection_rules():
    c = [{"words": [1, 2], "text": "a b", "avg_logprob": -0.2},
         {"words": [1, 2, 3], "text": "a b c", "avg_logprob": float("nan")},
         {"words": [1, 2, 3], "text": "a b x", "avg_logprob": -0.5}]
    assert ov.select(c, "L") == 1                       # most words, tie -> lowest index
    assert ov.select(c[:1] + [{**c[0]}], "L") == 0 and ov.select(c[:1] + [{**c[0]}], "Lt") == 1   # G2-style ties
    assert ov.select(c, "Lt") == 1 and ov.select([c[1], c[0], c[2]], "Lt") == 2     # never c0 on a tie
    assert ov.select(c, "P") == 0                       # NaN never wins
    assert ov.select(c[:2], "C") == 0                   # two candidates: symmetric -> candidate 0
    assert ov.select(c, "C") == 0                       # "a b" is closest to both others on average
    assert ov.passes({"attempts": 0}) == 1 and ov.passes({}) == 1 and ov.passes({"attempts": 3}) == 3


def test_sample_seed_depends_on_audio_and_temperature_only():
    assert ov.sample_seed("ab", 0.2) == ov.sample_seed("ab", 0.2)
    assert ov.sample_seed("ab", 0.2) != ov.sample_seed("ab", 0.4) != ov.sample_seed("ac", 0.4)


def _ext_done(tmp_path, monkeypatch):
    cfg, ev = _frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(rx, "EXT_CODE", ["code.py"])
    monkeypatch.setattr(rx.r4, "check_frozen", lambda *a, **k: None)
    rx.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    rx.cmd_fallback(cfg, "cfg.yaml", {}, engine=FakeFb())
    fixed = lambda k, i, n=20, s=1: np.ones((20, len(k)))  # noqa: E731
    monkeypatch.setattr(rx.step5, "multiplicities", fixed)
    rx.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    return cfg, ev


def _ovn_frozen(tmp_path, monkeypatch, feasible=None):
    cfg, ev = _ext_done(tmp_path, monkeypatch)
    monkeypatch.setattr(ov, "OVN_CODE", ["code.py"])
    monkeypatch.setattr(ov, "EXT_FREEZE_SHA256", step3.sha256(tmp_path / "data/step4/ext/ext_freeze.json"))
    (tmp_path / "data/step4/overnight").mkdir(parents=True, exist_ok=True)
    ov.turbo_lock_path().write_text(json.dumps({"repo": "fake-turbo", "revision": "1", "files": {}}))
    with pytest.raises(SystemExit, match="probe"):
        ov.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    ov.probe_report_path().write_text(json.dumps({"feasible": feasible or {"E7": True, "E8": True, "E9": True}}))
    ov.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    return cfg, ev


def _stages(runs):
    return {"E7": lambda: ov.stage_e7({}, runs, engine=FakeSP(tag="fp32")),
            "E8": lambda: ov.stage_e8({}, runs, make_sp=lambda t: FakeSP(t), make_fb=lambda: FakeFbT()),
            "E9": lambda: ov.stage_e9({}, runs, make_sp=lambda: FakeSP(tag="turbo"),
                                      make_fb=lambda: FakeFbT("turbo"))}


def test_overnight_end_to_end(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    frozen_before = {str(p): step3.sha256(p) for d in ("runs", "scores", "analysis", "ext/runs", "ext/analysis",
                                                       "ext/scores") for p in (tmp_path / "data/step4" / d).glob("*")}
    runs = rx.frozen_runs({})
    assert ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_stages(runs), analyze=False) == 0
    status = json.loads((tmp_path / "data/step4/overnight/status.json").read_text())
    assert all(status[s].startswith("complete") for s in ov.STAGES), status
    man = json.loads((tmp_path / "data/step4/overnight/runs/manifest.json").read_text())["files"]
    assert set(man) == {f"{n}.jsonl" for n in ov.OVN_RUNS}
    # resumable: interrupted ('running') stages resume from the cache and decode nothing new
    calls = {}
    sp = tmp_path / "data/step4/overnight/status.json"
    sp.write_text(json.dumps({**status, **{s: "running" for s in ov.STAGES}}))
    st = _stages(runs)
    assert ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=st, analyze=False) == 0
    man2 = json.loads((tmp_path / "data/step4/overnight/runs/manifest.json").read_text())["files"]
    assert all(m["top_level_decode_calls"] == 0 for n, m in man2.items()), calls
    timing = json.loads((tmp_path / "data/step4/overnight/timing_subset.json").read_text())
    assert timing and all(r["none_reproduces_frozen"] and r["active_fb_reproduces_ext"] for r in timing)
    assert ov.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20) == 0
    res = json.loads((tmp_path / "data/step4/overnight/analysis/results.json").read_text())
    assert res["not_run_or_failed"] == [] and res["contrasts_not_available"] == []
    c = res["contrasts"]
    p7 = c["E7 P7a [primary] fp32_active_only - fp32_none (R)"]["original"]["recall"]["estimate"]
    r0 = res["levels_R"]["active_only"]["recall"]["estimate"] - res["levels_R"]["none"]["recall"]["estimate"]
    did = c["E7 DiD7a [primary] precision x prompt: (fp32_active_only - fp32_none) - (active_only - none) (R)"]
    assert math.isclose(did["original"]["recall"]["estimate"], round(p7 - r0, 4), abs_tol=2e-4)
    # E8: rule L with more samples picks the longest sample (the fake adds words with temperature)
    assert res["e8_selection_frequency"]["e8_L4"] == {"u_s3": 120} or set(res["e8_selection_frequency"]["e8_L4"]) \
        == {"u_s3"}
    assert res["descriptives"]["e8_L4"]["model_passes_per_window"] == pytest.approx(
        res["descriptives"]["none_fb"]["model_passes_per_window"] + 3)
    assert res["descriptives"]["u_s1"]["recorded_seconds_per_window"] == pytest.approx(1.2)
    assert res["descriptives"]["gate_g2_fb"]["recorded_seconds_per_window"] is None     # ext runs were not timed
    assert "gate_g2_fb_turbo" in res["gates"]
    # nothing frozen before was changed
    after = {str(p): step3.sha256(p) for d in ("runs", "scores", "analysis", "ext/runs", "ext/analysis", "ext/scores")
             for p in (tmp_path / "data/step4" / d).glob("*")}
    assert after == frozen_before


def test_stage_failure_stops_only_that_stage_and_infeasible_stage_is_skipped(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch, feasible={"E7": False, "E8": True, "E9": True})
    runs = rx.frozen_runs({})

    class Bad(FakeSP):
        def transcribe_full(self, wav, prompt):
            out = super().transcribe_full(wav, prompt)
            return {**out, "text": out["text"] + " extra"}          # words no longer spell the text
    st = _stages(runs)
    st["E8"] = lambda: ov.stage_e8({}, runs, make_sp=lambda t: Bad(t), make_fb=lambda: FakeFbT())
    assert ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=st, analyze=False) == 0
    status = json.loads((tmp_path / "data/step4/overnight/status.json").read_text())
    assert status["E7"].startswith("not run: infeasible") and status["E8"].startswith("stopped")
    assert status["E9"].startswith("complete")
    fixed = lambda k, i, n=20, s=1: np.ones((20, len(k)))  # noqa: E731
    monkeypatch.setattr(ov.step5, "multiplicities", fixed)
    ov.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    res = json.loads((tmp_path / "data/step4/overnight/analysis/results.json").read_text())
    assert any("u_s1" in m for m in res["not_run_or_failed"]) and "fp32_none" in res["not_run_or_failed"]
    assert "E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R)" in res["contrasts_not_available"]
    assert "E9 P9a [primary] turbo_active_only - turbo_none (R)" in res["contrasts"]


def test_run_refuses_if_code_changed_after_freeze(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    (tmp_path / "code.py").write_text("changed")
    with pytest.raises(SystemExit, match="changed since"):
        ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns={})


def test_turbo_fallback_t0_must_reproduce_d0(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    runs = rx.frozen_runs({})
    monkeypatch.setattr(rx, "needs_fallback", lambda text, lp, ns: "Purvis" in text)

    class FbWrong(FakeFbT):
        def transcribe_full(self, wav, prompt):
            return {**super().transcribe_full(wav, prompt), "t0_text": "something else"}
    with pytest.raises(SystemExit, match="check failure"):
        ov.stage_e9({}, runs, make_sp=lambda: FakeSP(tag="turbo"), make_fb=lambda: FbWrong("turbo"))


# ---------------------------------------------------------------- real MLX on a tiny random model
def _tiny(tmp_path):
    mx = pytest.importorskip("mlx.core")
    pytest.importorskip("mlx_whisper")
    from mlx.utils import tree_flatten
    from mlx_whisper import whisper
    dims = whisper.ModelDimensions(n_mels=128, n_audio_ctx=1500, n_audio_state=64, n_audio_head=2, n_audio_layer=1,
                                   n_vocab=51866, n_text_ctx=448, n_text_state=64, n_text_head=2, n_text_layer=2)
    mx.random.seed(0)
    m = whisper.Whisper(dims, mx.float16)
    d = tmp_path / "tiny"
    d.mkdir()
    w = {k: (v.astype(mx.float16) if mx.issubdtype(v.dtype, mx.floating) else v)
         for k, v in tree_flatten(m.parameters()) if k != "alignment_heads"}
    mx.save_safetensors(str(d / "weights.safetensors"), w)
    (d / "config.json").write_text(json.dumps(dims.__dict__))
    wav = tmp_path / "tone.wav"
    t = np.arange(16000 * 30) / 16000
    x = (0.3 * np.sin(2 * np.pi * 440 * t) * (np.sin(2 * np.pi * 0.5 * t) > 0)).astype(np.float64)
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes((x * 32767).astype(np.int16).tobytes())
    return mx, d, wav


def J(d):
    return json.dumps(d, sort_keys=True)          # NaN-safe equality ("NaN" == "NaN")


def test_mlx_fp32_cast_is_real_and_decoding_deterministic(tmp_path, monkeypatch):
    mx, d, wav = _tiny(tmp_path)
    from mlx_whisper.load_models import load_model
    monkeypatch.setattr(wm, "verified_snapshot", lambda lock: str(d))
    lock = {"repo": "tiny", "revision": "0", "files": {}}
    assert ov.stored_dtypes(str(d)) == {"mlx.core.float16": len(mx.load(str(d / "weights.safetensors")))}
    naive = load_model(str(d), dtype=mx.float32)              # the pitfall: weights stay float16
    assert "mlx.core.float16" in ov.param_dtypes(naive)
    m32, tok, _ = ov.load(lock, "float32")
    floats = {k for k in ov.param_dtypes(m32) if "float" in k}
    assert floats == {"mlx.core.float32"}
    enc = m32.encoder(mx.zeros((1, 3000, 128), dtype=mx.float32))
    assert enc.dtype == mx.float32 and m32.decoder(mx.array([[tok.sot]]), enc)[0].dtype == mx.float32
    shared16 = ov.load(lock, "float16")
    assert {k for k in ov.param_dtypes(shared16[0]) if "float" in k} == {"mlx.core.float16"}
    # the parametrized decoder reproduces the frozen engine exactly in its frozen configuration
    eng = wm.Engine(lock)
    a = eng.transcribe_full(wav, "Purvis, Petal")
    b = ov.single_pass(shared16[0], shared16[1], wav, "Purvis, Petal")
    assert J({k: v for k, v in b.items() if k != "seconds"}) == J(a)
    for dtype, sh in (("float32", (m32, tok, None)), ("float16", shared16)):
        x = ov.single_pass(sh[0], sh[1], wav, "Purvis, Petal", dtype)
        y = ov.single_pass(sh[0], sh[1], wav, "Purvis, Petal", dtype)
        assert J({k: v for k, v in x.items() if k != "seconds"}) == J({k: v for k, v in y.items() if k != "seconds"})
    s = ov.SP(lock, "float16", 0.6, shared16)
    u, v = s.transcribe_full(wav, ""), s.transcribe_full(wav, "")
    assert u["seed"] == v["seed"] == ov.sample_seed(step3.sha256(wav), 0.6)
    assert (u["text"], u["words"]) == (v["text"], v["words"])
    assert s.provenance()["temperature"] == 0.6 and ov.SP(lock, "float32", 0.0, (m32, tok, None)).provenance()[
        "decode"]["fp16"] is False
    f = ov.FB(lock, shared16).transcribe_full(wav, "Purvis, Petal")
    assert f["t0_text"] == a["text"] and f["attempts"] >= 1


def test_probe_command_on_tiny_model(tmp_path, monkeypatch):
    mx, d, wav = _tiny(tmp_path)
    cfg, ev = _frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(wm, "verified_snapshot", lambda lock: str(d))
    lock = {"repo": "tiny", "revision": "0", "files": {}}
    monkeypatch.setattr(rx, "_lock", lambda s3: lock)
    pdir = tmp_path / "data/step3/local/step4_probe"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "probe.wav").write_bytes(wav.read_bytes())
    (pdir / "probe.json").write_text(json.dumps({"runs": {"none": {"text": "x", "words": []},
                                                          "short": {"text": "x", "words": []}}}))
    (tmp_path / "data/step4/overnight").mkdir(parents=True, exist_ok=True)
    ov.turbo_lock_path().write_text(json.dumps(lock))
    assert ov.cmd_probe({}, cfg) == 0
    rep = json.loads(ov.probe_report_path().read_text())
    c32 = rep["configs"]["v3_fp32"]
    assert "error" not in c32, c32
    assert c32["checks"]["all_float_params_float32"] and c32["checks"]["encoder_output_float32"]
    assert c32["checks"]["decoder_output_float32"] and c32["checks"]["none_identical_twice"]
    c16 = rep["configs"]["v3_fp16_frozen_path"]
    assert "error" not in c16, c16
    assert c16["checks"]["sample_identical_with_same_seed"]
    assert "memory_measured" in c32 and (c32["memory_measured"] or c32["ok"] is False)   # fp32 fails closed
    assert c16["checks"]["none_reproduces_frozen_probe"] is False        # dummy probe.json: reported, not hidden
    assert rep["feasible"]["E8"] is False and set(rep["estimated_hours_rough"]) == {"E7", "E8", "E9"}


def test_overnight_freeze_refuses_a_different_extension_freeze(tmp_path, monkeypatch):
    cfg, ev = _ext_done(tmp_path, monkeypatch)
    monkeypatch.setattr(ov, "OVN_CODE", ["code.py"])
    (tmp_path / "data/step4/overnight").mkdir(parents=True, exist_ok=True)
    ov.probe_report_path().write_text(json.dumps({"feasible": {"E7": True, "E8": True, "E9": True}}))
    with pytest.raises(SystemExit, match="agreed extension freeze"):
        ov.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    monkeypatch.setattr(ov, "EXT_FREEZE_SHA256", step3.sha256(tmp_path / "data/step4/ext/ext_freeze.json"))
    ov.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    (tmp_path / "data/step4/ext/scores/window_entity.csv").write_text("tampered")     # bound by the freeze
    with pytest.raises(SystemExit, match="ext/scores/window_entity.csv"):
        ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns={}, analyze=False)


def test_runtime_failure_global_failure_budget_and_no_retry(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    runs = rx.frozen_runs({})
    st = _stages(runs)
    calls = []

    def boom():
        calls.append("E7")
        raise MemoryError("out of memory")
    st["E7"] = boom
    assert ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=st, analyze=False) == 0
    s = json.loads((tmp_path / "data/step4/overnight/status.json").read_text())
    assert s["E7"].startswith("failed: runtime error: MemoryError") and s["E8"].startswith("complete")
    assert s["E9"].startswith("complete")
    ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=st, analyze=False)          # final statuses are never retried
    assert calls == ["E7"]
    # an interrupted stage ('running') resumes; a global integrity failure stops everything
    s["E9"] = "running"
    (tmp_path / "data/step4/overnight/status.json").write_text(json.dumps(s))
    st["E9"] = lambda: (_ for _ in ()).throw(SystemExit("audio changed since the audio check"))
    with pytest.raises(SystemExit, match="audio changed"):
        ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=st, analyze=False)
    s = json.loads((tmp_path / "data/step4/overnight/status.json").read_text())
    assert s["aborted"].startswith("global integrity failure")


def test_decoding_budget(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    runs = rx.frozen_runs({})
    sp = tmp_path / "data/step4/overnight/status.json"
    sp.write_text(json.dumps({"run_started_epoch": __import__("time").time() - 11 * 3600}))
    # the stage starts (clock says start time) but the first NEW decode hits the real deadline -> unfinished
    assert ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_stages(runs), analyze=False, now=lambda: 0) == 0
    s = json.loads(sp.read_text())
    assert s["E7"].startswith("unfinished: budget") and s["E8"].startswith("unfinished: budget")
    sp.write_text(json.dumps({"run_started_epoch": __import__("time").time() - 11 * 3600}))
    ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_stages(runs), analyze=False)
    s = json.loads(sp.read_text())
    assert all(s[x] == "not run: decoding budget exhausted" for x in ("E7", "E8", "E9"))
    fixed = lambda k, i, n=20, s=1: np.ones((20, len(k)))  # noqa: E731
    monkeypatch.setattr(ov.step5, "multiplicities", fixed)
    ov.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    res = json.loads((tmp_path / "data/step4/overnight/analysis/results.json").read_text())
    assert not any(k.startswith(("E7", "E8", "E9")) for k in res["contrasts"])
