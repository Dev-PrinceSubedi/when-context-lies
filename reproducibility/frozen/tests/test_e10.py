"""E10 pipeline with fake engines end to end (no MLX needed)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_e10 as e10  # noqa: E402
import run_ext as rx  # noqa: E402
import run_overnight as ov  # noqa: E402
from gate1 import step3  # noqa: E402
from tests.test_overnight import FakeFbT, FakeSP, _ovn_frozen, _stages  # noqa: E402

FIXED = lambda k, i, n=20, s=1: np.ones((20, len(k)))  # noqa: E731


class NanSP(FakeSP):
    def transcribe_full(self, wav, prompt):
        out = super().transcribe_full(wav, prompt)
        return {**out, "avg_logprob": float("nan")} if prompt else out


def _ready(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(ov.step5, "multiplicities", FIXED)
    runs = rx.frozen_runs({})
    ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_stages(runs), analyze=False)
    ov.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    d = tmp_path / "data/step4/analysis_posthoc"
    d.mkdir(parents=True, exist_ok=True)
    (d / "diag_timestamp_rules.json").write_text("{}")
    monkeypatch.setattr(e10, "CODE", ["code.py"])
    monkeypatch.setattr(e10, "OVN_FREEZE_SHA256", step3.sha256(tmp_path / "data/step4/overnight/overnight_freeze.json"))
    e10.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    return cfg, ev, runs


def _fns(runs, sp=FakeSP):
    return {"E10a": lambda: e10.stage_e10a({}, runs, None, make_sp=lambda: sp(tag="ab")),
            "E10b": lambda: e10.stage_e10b({}, runs, None, make_fb=lambda: FakeFbT("abfb"),
                                           make_sp=lambda: sp(tag="ab")),
            "E11": lambda: e10.stage_e11({}, runs, None, make_fb=lambda: FakeFbT("abfbn")),
            "E10c": lambda: e10.stage_e10c({}, runs, None, make_sp=lambda: sp(tag="b")),
            "E10d": lambda: e10.stage_e10d({}, runs, None, make_sp=lambda T: sp(T, tag="abu"))}


def test_e10_pipeline_end_to_end(tmp_path, monkeypatch):
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    before = {str(p): step3.sha256(p) for p in (tmp_path / "data/step4").rglob("*")
              if p.is_file() and "/e10/" not in str(p)}
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs), gate_fn=lambda: {"ok": True}, analyze=False)
    st = json.loads((tmp_path / "data/step4/e10/status.json").read_text())
    assert st["gate_P"]["passed"] and st["E10a"].startswith("complete") and st["E10b"].startswith("complete")
    assert st["E11"].startswith("not run: no non-finite") and st["E10c"].startswith("complete")
    assert st["E12"].startswith("not run: by design")
    e10.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    res = json.loads((tmp_path / "data/step4/e10/analysis/results.json").read_text())
    assert "E10 P10a [primary] ab_active_only - ab_none (R)" in res["contrasts"]
    assert "E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R)" in res["contrasts"]
    assert any(k.startswith("E11") for k in res["contrasts_not_available"])
    assert st["E10d"].startswith("complete")
    for k in ("E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R)",
              "E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R)",
              "E10c P10c-stale (fix B only) b_accumulate_60m - b_active_only (zone)",
              "E10c fix A x stale list: (ab_accumulate_60m - ab_active_only) - (b_accumulate_60m - b_active_only) (zone)"):
        assert k in res["contrasts"], k
    assert {"windows_with_sampled_retry", "sampled_retry_windows_reproducing"} <= set(res["repro_subset"])
    assert res["descriptives"]["ab_e8_L4"]["model_passes_per_window"] == pytest.approx(
        res["descriptives"]["ab_none_fb"]["model_passes_per_window"] + 3)
    assert res["repro_subset"]["greedy_reproduces"] == res["repro_subset"]["windows"] > 0
    after = {str(p): step3.sha256(p) for p in (tmp_path / "data/step4").rglob("*")
             if p.is_file() and "/e10/" not in str(p)}
    assert after == before                                         # nothing outside e10/ changed


def test_e11_runs_when_nonfinite_remains_and_gate_failure_blocks(tmp_path, monkeypatch):
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs, NanSP), gate_fn=lambda: {"ok": True}, analyze=False)
    st = json.loads((tmp_path / "data/step4/e10/status.json").read_text())
    assert st["E11"].startswith("complete"), st
    man = json.loads((tmp_path / "data/step4/e10/runs/manifest.json").read_text())["files"]
    assert man[f"ab_{rx.PROMPTED}_fbn.jsonl"]["reused"] == 0                # non-finite t=0 is never reused
    (tmp_path / "data/step4/e10/status.json").unlink()
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs), gate_fn=lambda: {"ok": False}, analyze=False)
    st = json.loads((tmp_path / "data/step4/e10/status.json").read_text())
    assert all(st[s] == "not run: gate P failed" for s in e10.STAGES)


def test_e10_refuses_changed_overnight_results(tmp_path, monkeypatch):
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    (tmp_path / "data/step4/overnight/analysis/results.json").write_text("{}")
    with pytest.raises(SystemExit, match="changed since the E10 freeze"):
        e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs), gate_fn=lambda: {"ok": True}, analyze=False)


def test_fixed_engines_and_gate_on_tiny_model(tmp_path, monkeypatch):
    from tests.test_overnight import _tiny
    from tests.test_extension import _frozen
    from gate1 import whisper_mlx as wm
    mx, d, wav = _tiny(tmp_path)
    import mlx_whisper.decoding as D
    cfg, ev = _frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(wm, "verified_snapshot", lambda lock: str(d))
    lock = {"repo": "tiny", "revision": "0", "files": {}}
    monkeypatch.setattr(rx, "_lock", lambda s3: lock)
    shared = ov.load(lock, "float16")
    orig_rules, orig_nf = D.ApplyTimestampRules, rx.needs_fallback
    ab = e10.FixedSP(lock, True, True, shared)
    x, y = ab.transcribe_full(wav, "Purvis"), ab.transcribe_full(wav, "Purvis")
    assert (x["text"], x["words"]) == (y["text"], y["words"])
    assert ab.provenance()["timestamp_rules"] == "A1B1" and D.ApplyTimestampRules is orig_rules
    fb = e10.FixedFB(lock, True, True, shared, nonfinite_retry=True)
    f = fb.transcribe_full(wav, "Purvis")
    assert f["t0_text"] == x["text"] and rx.needs_fallback is orig_nf and D.ApplyTimestampRules is orig_rules
    assert fb.provenance()["nonfinite_retry"] is True and fb.provenance()["decoder"] == "single_pass_fallback_v1"
    # neutral variant reproduces the stock decoder exactly
    plain = ov.single_pass(shared[0], shared[1], wav, "Purvis")
    n = e10.FixedSP(lock, False, False, shared).transcribe_full(wav, "Purvis")
    assert json.dumps({k: v for k, v in n.items() if k != "seconds"}, sort_keys=True) == \
        json.dumps({k: v for k, v in plain.items() if k != "seconds"}, sort_keys=True)
    # gate P runs on the harness (dummy frozen probe -> reproduction check False, reported)
    pdir = tmp_path / "data/step3/local/step4_probe"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "probe.wav").write_bytes(wav.read_bytes())
    (pdir / "probe.json").write_text(json.dumps({"runs": {"none": {"text": "x", "words": []}}}))
    chk = e10.gate_p({}, rx.frozen_runs({}), shared)
    assert chk["A0B0_reproduces_frozen_probe"] is False and "A1B1_identical_twice" in chk
    assert chk["A1B1_identical_twice"] and chk["A0B1_identical_twice"]


def test_dependencies_follow_completed_status(tmp_path, monkeypatch):
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    fns = _fns(runs)

    def fail_check():
        raise ov.StageCheckFailure("ab_none: 1 check failure(s)")
    fns["E10a"] = fail_check
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=fns, gate_fn=lambda: {"ok": True}, analyze=False)
    st = json.loads((tmp_path / "data/step4/e10/status.json").read_text())
    assert st["E10a"].startswith("stopped: check failure")
    for s in ("E10b", "E11", "E10d"):
        assert st[s].startswith("not run: dependency not complete: E10a = stopped"), st[s]
    assert st["E10c"].startswith("complete")


def test_runtime_failure_in_e10b_blocks_dependants_even_if_files_exist(tmp_path, monkeypatch):
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    fns = _fns(runs)
    real_b = fns["E10b"]

    def b_then_crash():
        real_b()                                      # run files are written ...
        raise RuntimeError("crash after writing")      # ... but the stage is not complete
    fns["E10b"] = b_then_crash
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=fns, gate_fn=lambda: {"ok": True}, analyze=False)
    st = json.loads((tmp_path / "data/step4/e10/status.json").read_text())
    assert st["E10b"].startswith("failed: runtime error")
    assert st["E11"].startswith("not run: dependency not complete: E10b = failed")
    assert st["E10d"].startswith("not run: dependency not complete: E10b = failed")
    e10.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    res = json.loads((tmp_path / "data/step4/e10/analysis/results.json").read_text())
    assert any("ab_none_fb (stage E10b: failed" in m for m in res["not_run_or_failed"])


def test_freeze_validates_earlier_run_files_against_manifests(tmp_path, monkeypatch):
    cfg, ev = _ovn_frozen(tmp_path, monkeypatch)
    monkeypatch.setattr(ov.step5, "multiplicities", FIXED)
    runs = rx.frozen_runs({})
    ov.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_stages(runs), analyze=False)
    ov.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    d = tmp_path / "data/step4/analysis_posthoc"
    d.mkdir(parents=True, exist_ok=True)
    (d / "diag_timestamp_rules.json").write_text("{}")
    monkeypatch.setattr(e10, "CODE", ["code.py"])
    monkeypatch.setattr(e10, "OVN_FREEZE_SHA256", step3.sha256(tmp_path / "data/step4/overnight/overnight_freeze.json"))
    f = tmp_path / "data/step4/overnight/runs/u_s2.jsonl"
    f.write_text(f.read_text() + "\n")
    with pytest.raises(SystemExit, match="does not match its manifest"):
        e10.cmd_protocol_freeze("cfg.yaml", {}, cfg)
