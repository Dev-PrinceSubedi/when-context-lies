"""Final round (E15, E16, E18) with fake engines end to end, and E17 on the harness (no MLX needed)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import run_e10 as e10  # noqa: E402
import run_ext as rx  # noqa: E402
import run_final as fin  # noqa: E402
import run_overnight as ov  # noqa: E402
from gate1 import step3  # noqa: E402
from tests.test_e10 import _fns, _ready  # noqa: E402
from tests.test_overnight import FakeFbT, FakeSP  # noqa: E402


def _final_ready(tmp_path, monkeypatch):
    cfg, ev, runs = _ready(tmp_path, monkeypatch)
    e10.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_fns(runs), gate_fn=lambda: {"ok": True}, analyze=False)
    e10.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    (tmp_path / "data/step4/e10/repro_subset.json").exists() or \
        (tmp_path / "data/step4/e10/repro_subset.json").write_text("[]")
    monkeypatch.setattr(fin, "CODE", ["code.py"])
    monkeypatch.setattr(fin, "E10_FREEZE_SHA256", step3.sha256(tmp_path / "data/step4/e10/e10_freeze.json"))
    fin.cmd_protocol_freeze("cfg.yaml", {}, cfg)
    return cfg, ev, runs


def _stages(cfg, runs, ev):
    tf = lambda T=0.0: FakeSP(T, tag="turbo_ab")  # noqa: E731
    return {"E15": lambda: fin.stage_e15({}, runs, None, make_sp=tf, make_fb=lambda: FakeFbT("turbo_ab_fb")),
            "E16": lambda: fin.stage_e16(cfg, {}, runs, None, make_sp=lambda: FakeSP(tag="ab"), get_events=ev),
            "E18": lambda: fin.stage_e18({}, runs, models={m: (FakeSP(tag=m), FakeFbT(m)) for m in ("v3", "turbo")},
                                         loaders={"v3": lambda: None, "turbo": lambda: None})}


def test_final_round_end_to_end(tmp_path, monkeypatch):
    cfg, ev, runs = _final_ready(tmp_path, monkeypatch)
    pdir = tmp_path / "data/step3/local/step4_probe"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "probe.wav").write_bytes(b"")
    before = {str(p): step3.sha256(p) for p in (tmp_path / "data/step4").rglob("*")
              if p.is_file() and "/final/" not in str(p) and "/evidence/" not in str(p)}
    fin.cmd_run(cfg, "cfg.yaml", {}, stage_fns=_stages(cfg, runs, ev), gate_fn=lambda: {"ok": True}, analyze=False,
                get_events=ev)
    st = json.loads((tmp_path / "data/step4/final/status.json").read_text())
    assert all(st[s].startswith("complete") for s in fin.STAGES), st
    fin.cmd_analyze(cfg, "cfg.yaml", {}, get_events=ev, n_boot=20)
    res = json.loads((tmp_path / "data/step4/final/analysis/results.json").read_text())
    for k in ("E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - turbo_ab_none_fb (R)",
              "E15 [primary] turbo stale list, corrected: turbo_ab_accumulate_60m - turbo_ab_active_only (zone)",
              "E15 turbo pass-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L4 (R)"):
        assert k in res["contrasts"], k
    prim = ("E16 [primary] stale vs matched distractors, well-matched eligible zone windows: ab_accumulate_60m - "
            "ab_active_plus_distractors (zone)")
    assert prim in res["contrasts"] or prim in res["contrasts_not_available"]
    assert res["e16_matching"]["primary_support_sufficient"] == (res["e16_matching"]["primary_domain_windows"] >= 10)
    assert res["e18_latency"]["summary"]["v3/g2"]["trials"] == 2 * len(fin.timing_windows({}, runs))
    s1 = res["e18_latency"]["summary"]["turbo/single"]
    assert s1["text_reproduces_stored"].startswith(str(s1["trials"]))
    assert s1["words_and_timestamps_reproduce_stored"].startswith(str(s1["trials"]))
    w = fin.timing_windows({}, runs)
    assert len(w) == len(set(w)) and w == fin.timing_windows({}, runs)             # fixed, distinct
    assert "checkpoint" in res["e18_latency"]["model_load_s"]["note"]
    assert "NOT live streaming" in res["e18_latency"]["boundary"]
    assert set(res["e16_matching"]) >= {"eligible_windows", "well_matched", "token_deviation_max_abs"}
    lat = json.loads((tmp_path / "data/step4/final/e18_latency.json").read_text())
    perms = {(t["window"], t["rep"], t["model"]): [] for t in lat["trials"]}
    assert len(perms) == 2 * 2 * len(lat["windows"])        # every window x rep x model timed
    after = {str(p): step3.sha256(p) for p in (tmp_path / "data/step4").rglob("*")
             if p.is_file() and "/final/" not in str(p) and "/evidence/" not in str(p)}
    assert after == before                                   # nothing outside final/ changed
    import build_evidence as be
    monkeypatch.setattr(be.yaml, "safe_load", lambda f: cfg)
    monkeypatch.setattr(be, "E10_FREEZE_SHA256", step3.sha256(tmp_path / "data/step4/e10/e10_freeze.json"))
    try:
        be.main(["--config", "cfg.yaml"])                    # K18 (E3) is absent from the harness
    except SystemExit:
        pass
    reg = json.loads((tmp_path / "data/step4/evidence/evidence_registry.json").read_text())
    assert {"K19", "K20"} <= {k["id"] for k in reg["key"]} and "K21" in reg["not_available"]
    assert "final" in reg["contrasts"] and "final/final_freeze.json" in reg["integrity"]
    assert "E18 latency" in (tmp_path / "data/step4/evidence/evidence_registry.md").read_text()


def test_e16_prompt_rules(tmp_path, monkeypatch):
    cfg, ev, runs = _final_ready(tmp_path, monkeypatch)
    tok = FakeSP().tokenizer
    prompts, rep = fin.e16_prompts(cfg, runs, tok, ev)
    for k, r in rep.items():
        if r["eligible"]:
            assert r["active_prefix_kept"] and r["distractors_unique"] and r["active_token_prefix"]
            assert not r["distractor_overlap_with_active_or_historical"]
            assert prompts[k][1][:r["n_active"]] == runs[rx.PROMPTED][k]["names_used"]
        else:
            assert prompts[k][0] == runs[rx.PROMPTED][k]["prompt"]
    assert fin.delivered(tok, "") == []


def test_e18_depends_on_e15_and_freeze_binds_e10(tmp_path, monkeypatch):
    cfg, ev, runs = _final_ready(tmp_path, monkeypatch)
    st = _stages(cfg, runs, ev)
    st["E15"] = lambda: (_ for _ in ()).throw(RuntimeError("out of memory"))
    fin.cmd_run(cfg, "cfg.yaml", {}, stage_fns=st, gate_fn=lambda: {"ok": True}, analyze=False, get_events=ev)
    s = json.loads((tmp_path / "data/step4/final/status.json").read_text())
    assert s["E15"].startswith("failed") and s["E18"].startswith("not run: dependency not complete: E15")
    assert s["E16"].startswith("complete")
    (tmp_path / "data/step4/e10/analysis/results.json").write_text("{}")
    with pytest.raises(SystemExit, match="changed since the final freeze"):
        fin.check_frozen("cfg.yaml", {}, cfg)


def test_e17_blind_on_harness(tmp_path, monkeypatch):
    import build_evidence as be
    import e17_blind as eb
    cfg, ev, runs = _final_ready(tmp_path, monkeypatch)
    monkeypatch.setattr(be, "integrity", lambda *a: {})            # integrity is tested in test_evidence
    monkeypatch.setattr(eb.yaml, "safe_load", lambda f: cfg)
    import run_step4 as r4
    plan, meta = r4._plan({})
    plan = [{**r, "clip_start": r.get("clip_start", str(float(r["media_start"]) - 2.0))} for r in plan]
    monkeypatch.setattr(r4, "_plan", lambda s3: (plan, meta))           # harness plan has no clip offsets
    t1 = set(rx.tier1_keys(runs))
    clips = [r for r in plan if int(r["tier"]) == 1 and r["stratum"] == "R"
             and (r["broadcast"], int(r["window_index"])) in t1]
    pdir = tmp_path / "data/step3/private"
    if not clips:
        pytest.skip("harness has no tier-1 R clip")
    c = clips[0]
    (pdir / "blind_audit.csv").write_text("clip_id\n" + c["clip_id"] + "\n")
    with pytest.raises(SystemExit, match="blind_meta.json"):
        eb.main(["--config", "cfg.yaml"], get_events=ev)
    (pdir / "blind_meta.json").write_text(json.dumps({"blind_audit_sha256": step3.sha256(pdir / "blind_audit.csv")}))
    with pytest.raises(SystemExit, match="exactly 20"):
        eb.main(["--config", "cfg.yaml"], get_events=ev)
    monkeypatch.setattr(eb, "main", eb.main)
    ref = tmp_path / "data/step3/reference_v1"
    step3._rewrite(ref / "blind_audit_mentions.csv", step3.MENTION_FIELDS + ["broadcast", "window_index"],
                   [{"clip_id": c["clip_id"], "onset_s": float(c["media_start"]) - float(c["clip_start"]) + 5.0,
                     "heard_as": "Sumrall", "type": "place", "confidence": "clear", "status": "",
                     "broadcast": c["broadcast"], "window_index": c["window_index"]}])
    cfg_n1 = {**cfg, "step3": {"n_blind_audit": 1}}
    monkeypatch.setattr(eb.yaml, "safe_load", lambda f: cfg_n1)
    monkeypatch.setattr(eb.be, "integrity", lambda *a: {})
    eb.main(["--config", "cfg.yaml"], get_events=ev)
    res = json.loads((tmp_path / "data/step4/evidence/e17_blind.json").read_text())
    assert res["windows"] == 1 and res["recall"]["blind"]["none"]["reference"] == 1
    assert res["recall"]["blind"]["none"]["matched"] == 1          # the fake always says Sumrall
    assert len(res["directions"]) == 6
    with pytest.raises(SystemExit, match="preserved"):                  # never overwrites
        eb.main(["--config", "cfg.yaml"], get_events=ev)
    import e17_diag as ed
    monkeypatch.setattr(ed.yaml, "safe_load", lambda f: cfg_n1)
    ed.main(["--config", "cfg.yaml"])
    d = json.loads((tmp_path / "data/step4/evidence/e17_diag.json").read_text())
    assert d["blind_rows_in_audit_clips"] == 1 and d["blind"]["type"] == {"place": 1}
    assert d["blind"]["e17_conversion_outcome"] == {"would be scored if inside the window": 1}
    # E17 post-hoc A + B: the blind pass typed nothing ("other"); N1 types by exact Census/NWS match only
    import e17_n1 as en
    on = float(c["media_start"]) - float(c["clip_start"]) + 5.0
    step3._rewrite(ref / "blind_audit_mentions.csv", step3.MENTION_FIELDS + ["broadcast", "window_index"],
                   [{"clip_id": c["clip_id"], "onset_s": on, "heard_as": h, "type": "other", "confidence": "clear",
                     "status": "", "broadcast": c["broadcast"], "window_index": c["window_index"]}
                    for h in ("Sumrall", "Xyzzy Hollow")])
    orig = en.n1_names
    monkeypatch.setattr(en, "n1_names", lambda g, w: orig(g, [*w, "Sumrall"]))
    monkeypatch.setattr(en.eb.yaml, "safe_load", lambda f: cfg_n1)
    final_before = step3.sha256(ref / "mentions.csv")
    en.main(["--config", "cfg.yaml"], get_events=ev)
    r = json.loads((tmp_path / "data/step4/evidence/e17_blind_n1.json").read_text())
    assert r["n1_steps"]["3 typed primary by N1 (place)"] == 1
    assert r["n1_steps"]["3x no exact Census-2020 / NWS-name match (non-primary)"] == 1
    assert r["n1_steps"]["6 scorable N1 occurrences"] == 1 and r["status"].startswith("INSUFFICIENT SUPPORT")
    assert r["recall"]["blind_n1"]["none"] == {**r["recall"]["blind_n1"]["none"], "reference": 1, "matched": 1}
    assert r["provenance_A"]["eligible_occurrences"] == r["reference_agreement"]["scored_reference_occurrences"]["final"]
    assert len(r["directions"]) == 6 and all("blind_n1_diff_weighted" in x for x in r["directions"])
    assert "Sumrall" not in json.dumps(r) and "Xyzzy" not in json.dumps(r)          # aggregates only
    assert step3.sha256(ref / "mentions.csv") == final_before                       # read-only
    assert json.loads((tmp_path / "data/step4/evidence/e17_blind.json").read_text()) == res   # original kept
    with pytest.raises(SystemExit, match="preserved"):
        en.main(["--config", "cfg.yaml"], get_events=ev)


def test_e17_n1_typing_rule(tmp_path):
    import e17_n1 as en
    g = tmp_path / "gaz.csv"
    g.write_text("id,name,norm,kind,state,source,historical,county\n"
                 "a,Pike County,,county,MS,census2020,False,\nb,Petal,,place,MS,census2020,False,\n"
                 "c,Old Town,,place,MS,census2020,True,\nd,Soso Creek,,place,MS,gnis,False,\n")
    county, place, n = en.n1_names(g, ["Lamar County", "Purvis"])
    assert n == {"census2020_county": 1, "census2020_place": 1, "nws_warning_names": 2}
    t = lambda h: en.n1_type(h, county, place)  # noqa: E731
    assert (t("Pike County"), t("pike  county"), t("Pike")) == ("county", "county", None)   # no bare Census county
    assert (t("Lamar"), t("Lamar County"), t("Purvis"), t("Petal")) == ("county", "county", "place", "place")
    assert (t("Old Town"), t("Soso Creek"), t("Petals")) == (None, None, None)   # historical, GNIS, misspelling


def test_e17_provenance_follows_scorer_rules():
    import e17_n1 as en
    k = ("B", 1)
    row = lambda key, on, src, dc="False", bc="N": {"entity_key": f"text:{key}", "primary": "True",  # noqa: E731
                                                    "dont_care": dc, "onset_win_s": on, "source": src,
                                                    "boundary_cut": bc}
    rows = [row("petal", 5, "blind+parakeet"), row("petal", 9, "youtube"), row("purvis", 0.5, "blind"),  # edge
            row("lamar county", 6, "blind"), row("lamar", 8, "parakeet", dc="True"),     # entity-level don't-care
            row("soso", 7, "blind", bc="Y"), row("seminary", 12, "")]
    p = en.provenance({"wins": [k], "final": {k: rows}})
    assert (p["eligible_occurrences"], p["with_blind_provenance"], p["assisted_only"],
            p["provenance_unrecorded"]) == (3, 1, 1, 1)
    assert p["entity_window_pairs_dont_care"] == 1 and p["by_source"] == {"blind+parakeet": 1, "youtube": 1,
                                                                          "<unrecorded>": 1}


def _e16_case(monkeypatch):
    k = ("WKRN_2020-03-03_p1", 7)
    act = ["Hendersonville", "Gallatin"]
    acc = act + ["Lebanon", "Mount Juliet", "Donelson"]
    runs = {"none": {k: {}}, rx.PROMPTED: {k: {"names_used": act, "prompt": ", ".join(act)}},
            rx.ACCUM: {k: {"names_used": acc, "prompt": ", ".join(acc)}}}
    other = ["Purvis", "Petal", "Sumrall", "Lumberton", "Bassfield", "Soso", "Columbia", "Prentiss", "Seminary"]
    monkeypatch.setattr(fin.rx, "outbreak_names", lambda cfg, ge=None: {"TN": set(acc), "MS": set(other)})
    cfg = {"broadcasts": [{"id": k[0], "outbreak": "TN"}, {"id": "WHLT_2020-04-19", "outbreak": "MS"}]}
    return k, act, cfg, runs


def _tokenizers():
    toks = [FakeSP().tokenizer]
    try:
        from mlx_whisper.tokenizer import get_tokenizer
        toks.append(get_tokenizer(True, num_languages=100, language="en", task="transcribe"))   # the real BPE
    except ImportError:
        pass
    return toks


def test_e16_construction_on_an_eligible_window(monkeypatch):
    k, act, cfg, runs = _e16_case(monkeypatch)
    for tok in _tokenizers():
        prompts, rep = fin.e16_prompts(cfg, runs, tok)
        r = rep[k]
        assert r["eligible"] and r["n_historical"] == 3 and r["n_distractors"] == 3
        assert r["active_token_prefix"] and r["active_prefix_kept"] and not r["builder_truncated"]
        assert prompts[k][1][:2] == act and all(x in {"Purvis", "Petal", "Sumrall", "Lumberton", "Bassfield", "Soso",
                                                       "Columbia", "Prentiss", "Seminary"} for x in prompts[k][1][2:])
        assert isinstance(r["well_matched"], bool)


def test_e16_construction_failure_is_a_stage_failure(monkeypatch):
    k, act, cfg, runs = _e16_case(monkeypatch)
    monkeypatch.setattr(fin, "delivered", lambda tok, p, n=448: [1] if p.strip() else [])   # breaks the prefix check
    with pytest.raises(fin.E16ConstructionError, match="construction check"):
        fin.e16_prompts(cfg, runs, FakeSP().tokenizer)
    assert issubclass(fin.E16ConstructionError, ov.StageCheckFailure)     # -> "stopped", other stages continue
