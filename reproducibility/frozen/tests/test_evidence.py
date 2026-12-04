"""Evidence registry + figures on the fake end-to-end harness (aggregates only)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_e10 as e10  # noqa: E402
from tests.test_e10 import _fns, _ready  # noqa: E402


def test_registry_and_figures(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    import build_evidence as be
    import make_figures as mf
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs), gate_fn=lambda: {"ok": True}, analyze=False)
    e10.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    monkeypatch.setattr(be.yaml, "safe_load", lambda f: cfg)        # the harness config is an in-memory dict
    import e13a_oracle as eo
    monkeypatch.setattr(eo.yaml, "safe_load", lambda f: cfg)
    with pytest.raises(SystemExit, match="recorded in the run log"):
        be.main(["--config", "cfg.yaml"])
    from gate1 import step3 as s3m
    monkeypatch.setattr(be, "E10_FREEZE_SHA256", s3m.sha256(tmp_path / "data/step4/e10/e10_freeze.json"))
    eo.main(["--config", "cfg.yaml", "--n-boot", "20"])
    import g2_breakdown as gb
    monkeypatch.setattr(gb.yaml, "safe_load", lambda f: cfg)
    gb.main(["--config", "cfg.yaml", "--n-boot", "20"])
    ob = json.loads((tmp_path / "data/step4/evidence/g2_by_outbreak.json").read_text())
    assert ob["outbreaks"] and all("g2_minus_fallback_recall" in x for x in ob["outbreaks"].values())
    assert (tmp_path / "data/step4/evidence/local_only/g2_examples.md").exists()
    o = json.loads((tmp_path / "data/step4/evidence/e13a/e13a.json").read_text())
    u = o["R_windows_unweighted"]
    assert u["oracle_matched"] >= u["g2_matched"] and u["additional_recoverable"] == u["oracle_matched"] - u["g2_matched"]
    assert u["unrecoverable_by_either"] == u["reference_mentions"] - u["oracle_matched"]
    try:                                               # the harness has no E3 runs: K18 is not estimable / missing
        be.main(["--config", "cfg.yaml"])
    except SystemExit:
        pass
    reg = json.loads((tmp_path / "data/step4/evidence/evidence_registry.json").read_text())
    assert "K18" in reg["missing"] + reg["not_available"] and any(k["id"] == "K3" for k in reg["key"])
    assert {"K19", "K20", "K21"} <= set(reg["pending"])          # the final round has not run in this test
    assert set(reg["contrasts"]) == {"ext", "ovn", "e10"} and reg["sources"]["e10"]["sha256"]
    md = (tmp_path / "data/step4/evidence/evidence_registry.md").read_text()
    assert "| K3 |" in md and "E13a oracle ceiling for per-entity candidate selection" in md
    assert "## Pre-specified outcomes (Step 4" in md and "| P1 (primary exploratory) |" in md
    assert reg["sources"]["step4"]["sha256"] and len(reg["prespecified"]["primary"]) == 5
    import make_archive as ma                                  # real result files survive the transcript filter
    for f in [tmp_path / "data/step4/evidence/evidence_registry.json", tmp_path / "data/step4/evidence/evidence_registry.md",
              *sorted((tmp_path / "data/step4").glob("**/analysis/results.json")),
              *sorted((tmp_path / "data/step4").glob("**/*freeze*.json"))]:
        rel = f.relative_to(tmp_path).as_posix()
        ok, why = ma.classify(rel, f, 50 * 2**20, False)
        assert ok, (rel, why)
    assert reg["passes_R_weighted"]["ab_e8_L4"] == pytest.approx(reg["passes_R_weighted"]["ab_none_fb"] + 3)
    assert "gate_g2_fb_ab" in reg["passes_R_weighted"]
    assert reg["integrity"]["e10_levels_reestimated_from_saved_scores"]["equal"] is True
    assert reg["integrity"]["key_contrasts_recomputed"]["max_abs_deviation"] <= 1.5e-4
    assert "g2_by_outbreak" in reg and "per outbreak" in md
    monkeypatch.setattr(be, "KEY", [k for k in be.KEY if k[0] != "K18"])
    ev_dir = tmp_path / "data/step4/evidence"                # E17 as run on the Mac (written before the null fix)
    d0 = [{"contrast": "c", "final_diff_weighted": 0.19, "blind_diff_weighted": None, "same_sign": False}]
    (ev_dir / "e17_blind.json").write_text(json.dumps({"windows": 20, "directions": d0, "reference_agreement": {
        "scored_reference_occurrences": {"final": 37, "blind": 0}}}))
    (ev_dir / "e17_blind_n1.json").write_text(json.dumps({
        "windows": 20, "status": "estimable descriptively (12 scorable N1 occurrences; n = 20 windows; no CIs)",
        "provenance_A": {"label": "blind-pass provenance coverage (not independent annotation recall or accuracy)",
                         "eligible_occurrences": 37, "with_blind_provenance": 33, "assisted_only": 4,
                         "provenance_unrecorded": 0, "share_with_blind_provenance": 0.8919, "by_source": {}},
        "n1_steps": {"6 scorable N1 occurrences": 12},
        "directions": [{"contrast": "c", "final_diff_weighted": 0.19, "blind_n1_diff_weighted": -0.02,
                        "same_sign": False}], "reference_agreement": {}}))
    be.main(["--config", "cfg.yaml"])
    reg = json.loads((ev_dir / "evidence_registry.json").read_text())
    md = (ev_dir / "evidence_registry.md").read_text()
    assert reg["e17_status"].startswith("NOT ESTIMABLE") and "| c | +19.0 | — | not estimable |" in md
    assert "33/37 eligible final-reference occurrences (89.2%)" in md and "| c | +19.0 | -2.0 | False |" in md
    assert reg["sources"]["e17n1"]["sha256"]
    mf.main()
    figs = tmp_path / "data/step4/evidence/figures"
    assert {f.name for f in figs.glob("*.png")} == {"F1_recall_by_decoder.png", "F2_contrasts_before_after.png",
                                                    "F3_accuracy_vs_compute.png", "F4_nonfinite_by_decoder.png",
                                                    "F5_unsupported_by_decoder.png"}
    # integrity failure: a changed E10 run file stops the tool before writing
    f = tmp_path / "data/step4/e10/runs/b_none.jsonl"
    f.write_text(f.read_text() + "\n")
    with pytest.raises(SystemExit, match="manifest"):
        be.main(["--config", "cfg.yaml"])


def test_step4_run_file_change_is_caught(tmp_path, monkeypatch):
    import build_evidence as be
    from gate1 import step3 as s3m
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs), gate_fn=lambda: {"ok": True}, analyze=False)
    monkeypatch.setattr(be, "E10_FREEZE_SHA256", s3m.sha256(tmp_path / "data/step4/e10/e10_freeze.json"))
    be.integrity("cfg.yaml", {}, cfg)
    monkeypatch.setattr(be.e10, "check_frozen", lambda *a: None)    # isolate the per-file rehash of Step 4 runs
    f = tmp_path / "data/step4/runs/none.jsonl"
    f.write_text(f.read_text() + "\n")
    with pytest.raises(SystemExit, match="manifest"):
        be.integrity("cfg.yaml", {}, cfg)


def test_prespecified_reads_frozen_step4_as_written():
    import build_evidence as be
    s = lambda e: {"estimate": e, "ci95": [e - 1, e + 1]}  # noqa: E731
    c = {"unsupported_per_hour": s(161.3), "recall": s(-0.013)}
    res = {"variants": {"primary": {"P1_history_minus_active": c, "R0_active_minus_none": c,
                                    "S1_stale_minus_active_in_zone": {"accumulate_60m": c, "delayed_5m": c,
                                                                      "delayed_15m": c}},
                        "strict_no_edge_rule": {"P1_history_minus_active": c}}}
    p = be.prespecified(res)
    assert [r["id"] for r in p["primary"]] == ["P1 (primary exploratory)", "R0 (manipulation check)", "S1", "S1", "S1"]
    assert p["primary"][0]["unsupported_per_hour"] is c["unsupported_per_hour"]          # not recomputed
    assert set(p["p1_variants"]) == {"strict_no_edge_rule"}


def test_report_figures_and_tables(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    import make_pub_figures as mp
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mp, "EV", tmp_path / "ev")
    monkeypatch.setattr(mp, "OUT", tmp_path / "ev" / "pub")
    s = lambda e, k=1.0: {"estimate": e * k, "ci95": [(e - 0.05) * k, (e + 0.05) * k]}  # noqa: E731
    metric = {"recall": s(0.08), "unsupported_per_hour": s(2.0, 10)}
    reg = {"generated_utc": "t", "sources": {"e10": {"sha256": "x"}}, "contrasts": {}, "levels_R": {},
           "passes_R_weighted": {"ab_none": 1.0, "ab_none_fb": 1.05, "gate_g2_fb_ab": 3.16},
           "descriptives": {"ovn": {p: {"nonfinite_logprob_windows": 7} for p in
                                    ("none", "active_only", "accumulate_60m", "fp32_none", "fp32_active_only",
                                     "fp32_accumulate_60m")},
                            "e10": {f"{a}{p}": {"nonfinite_any_constituent": 0} for a in ("b_", "ab_")
                                    for p in ("none", "active_only", "accumulate_60m")},
                            "final": {p: {"model_passes_R_weighted": 1.0} for p in
                                      ("turbo_ab_none", "turbo_ab_none_fb", "gate_g2_fb_turbo_ab")}},
           "diag": {"summary": {"orig": {"decodes": 28, "nonfinite": 28, "first_bad_is_all_masked": 28},
                                "A": {"nonfinite": 27}, "B": {"nonfinite": 0}, "AB": {"nonfinite": 0}}},
           "e18_latency": {"summary": {f"{m}/{x}": {"median_s": 10.0, "p90_s": 15.0, "max_s": 20.0,
                                                    "mean_passes": 1.0}
                                       for m in ("v3", "turbo") for x in ("single", "fallback", "g2")}},
           "prespecified": {"primary": [{"id": "P1 (primary exploratory)", "contrast": "c", "domain": "R",
                                         **metric}]},
           "e17n1": {"provenance_A": {"with_blind_provenance": 31, "eligible_occurrences": 37},
                     "directions": [{"same_sign": True}] * 6}}
    monkeypatch.setattr(mp, "con", lambda r, src, name: metric)
    monkeypatch.setattr(mp, "lvl", lambda r, src, pol: {"recall": s(0.8), "unsupported_per_hour": s(7.0, 10)})
    (tmp_path / "ev").mkdir()
    (tmp_path / "ev" / "evidence_registry.json").write_text(json.dumps(reg))
    mp.main()
    out = tmp_path / "ev" / "pub"
    assert {f.name for f in out.glob("*.png")} == {"Fig1_framework_and_G2.png", "Fig2_harms_and_G2.png",
                                                   "Fig3_decoder_failure.png", "Fig4_deployment.png"}
    t = (out / "tables.md").read_text()
    assert "| P1 (primary exploratory) |" in t and "3.16 passes" in t and "31/37" in t and "6/6" in t
    monkeypatch.undo()
    with pytest.raises(SystemExit, match="registry has no contrast"):
        mp.con({"contrasts": {}}, "final", "missing")
