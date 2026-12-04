"""Step 3 assistance: gazetteer parsing, candidate finding, json3 mapping, blind-first release."""
import csv
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import assist, step3  # noqa: E402
import run_step3  # noqa: E402


def _gaz(tmp_path):
    c = tmp_path / "2020_Gaz_counties_national.txt"
    c.write_text("USPS\tGEOID\tANSICODE\tNAME\tALAND\tINTPTLONG                                     \n"
                 "MS\t28035\t1\tForrest County\t1\t-89\nMS\t28073\t1\tLamar County\t1\t-89\n"
                 "MS\t28005\t1\tAmite County\t1\t-90\nLA\t22105\t1\tTangipahoa Parish\t1\t-90\n"
                 "TX\t48001\t1\tAnderson County\t1\t-95\n")
    p = tmp_path / "places.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("2020_Gaz_place_national.txt",
                   "USPS\tGEOID\tANSICODE\tNAME\tLSAD\n"
                   "MS\t2831020\t1\tHattiesburg city\t25\nMS\t2809980\t1\tBude town\t43\n"
                   "LA\t2267320\t1\tSt. Joseph town\t43\nTN\t4752006\t1\tNashville-Davidson metropolitan government (balance)\t00\n"
                   "MS\t2840000\t1\tLiberty town\t43\n")
    g = tmp_path / "PopulatedPlaces_National.txt"
    g.write_text("feature_id|feature_name|feature_class|state_name|state_numeric|county_name\n"
                 "1|Gillsburg|Populated Place|Mississippi|28|Amite\n"
                 "2|Old Town (historical)|Populated Place|Mississippi|28|Amite\n"
                 "3|Leaf River|Stream|Mississippi|28|Forrest\n")
    dst = tmp_path / "gaz.csv"
    info = assist.build_gazetteer(c, p, g, dst)
    return dst, info


def test_build_gazetteer_parses_census_and_gnis(tmp_path):
    dst, info = _gaz(tmp_path)
    rows = list(csv.DictReader(open(dst)))
    names = {r["name"] for r in rows}
    assert {"Forrest County", "Hattiesburg", "Bude", "St. Joseph", "Nashville-Davidson", "Gillsburg"} <= names
    assert "Anderson County" not in names and "Leaf River" not in names       # TX; not a populated place
    assert any(r["name"] == "Old Town" and r["historical"] == "True" for r in rows)
    idx = assist.load_index(dst)
    assert idx["forrest"] == {"county"} and "saint joseph" in idx and "old town" not in idx


def _w(text, step=0.5):
    return [{"text": t, "start": round(i * step, 2)} for i, t in enumerate(text.split())]


def test_find_candidates_rules(tmp_path):
    idx = assist.load_index(_gaz(tmp_path)[0])
    c = assist.find_candidates(_w("storms over Forrest and Lamar counties near Hattiesburg and St. Joseph"), idx)
    assert [(x["text"], x["type"]) for x in c] == [("Forrest", "county"), ("Lamar counties", "county"),
                                                   ("Hattiesburg", "place"), ("St. Joseph", "place")]
    c = assist.find_candidates(_w("the southern part of a mitt County and the county line, liberty and freedom"), idx)
    assert [(x["text"], x["in_gazetteer"]) for x in c] == [("mitt County", False)]   # lowercase 'liberty' skipped
    c = assist.find_candidates(_w("toward Liberty and Gillsburg"), idx)
    assert [x["text"] for x in c] == ["Liberty", "Gillsburg"]


def test_json3_times_are_not_invented(tmp_path):
    j = tmp_path / "c.json3"
    j.write_text(json.dumps({"events": [
        {"tStartMs": 99000, "dDurationMs": 3000,
         "segs": [{"utf8": "near"}, {"utf8": " Bude", "tOffsetMs": 500}, {"utf8": " and Gloster", "tOffsetMs": 900}]},
        {"tStartMs": 140000, "segs": [{"utf8": "later"}]}]}))
    ws = assist.json3_words(j, 97.0, 133.0)
    assert [(w["text"], w["start"], w["start_hi"], w["t_res"]) for w in ws] == [
        ("near", 2.0, 2.0, "word"), ("Bude", 2.5, 2.5, "word"),
        ("and", 2.9, 5.0, "segment"), ("Gloster", 2.9, 5.0, "segment")]   # no fake 0.3 s steps


def test_merge_requires_compatible_names():
    # previously failing case (ChatGPT audit): different names 0.4 s apart were merged
    m = assist.merge_candidates({"parakeet": [{"text": "Amite County", "start": 10.0, "type": "county"}],
                                 "youtube": [{"text": "Pike County", "start": 10.4, "type": "county"}]})
    assert [(r["text"], r["sources"]) for r in m] == [("Amite County", "parakeet"), ("Pike County", "youtube")]
    assert "Pike County" in m[0]["conflicts"] and "Amite County" in m[1]["conflicts"]
    # one garbled recognition of the same name does merge
    m = assist.merge_candidates({"parakeet": [{"text": "Amite County", "start": 10.0}],
                                 "youtube": [{"text": "mitt County", "start": 10.3, "in_gazetteer": False}]})
    assert len(m) == 1 and m[0]["sources"] == "parakeet+youtube" and "mitt County (youtube)" in m[0]["alternatives"]
    # the same name said twice, 8 s apart, stays two occurrences
    m = assist.merge_candidates({"parakeet": [{"text": "Bude", "start": 3.0}, {"text": "Bude", "start": 11.0}],
                                 "youtube": [{"text": "Bude", "start": 3.2}, {"text": "Bude", "start": 11.1}]})
    assert [r["sources"] for r in m] == ["parakeet+youtube", "parakeet+youtube"]
    # approximate caption time: interval overlap, timed source wins the onset
    m = assist.merge_candidates({"parakeet": [{"text": "Gloster", "start": 4.6}],
                                 "youtube": [{"text": "Gloster", "start": 2.9, "start_hi": 5.0, "t_res": "segment"}]})
    assert len(m) == 1 and m[0]["start"] == 4.6 and not m[0]["approx_time"]


def test_compatible():
    assert assist.compatible("Bud", "Bude") and assist.compatible("St. Joseph", "Saint Joseph")
    assert not assist.compatible("Amite County", "Pike County") and not assist.compatible("Lamar", "Jones")


def test_parakeet_words_without_space_markers():
    # previously failing edge case: word-start tokens without a leading space
    toks = [NS(text="Near", start=1.0), NS(text="Hatt", start=1.4), NS(text="ies", start=1.6),
            NS(text="burg", start=1.7), NS(text=".", start=1.9)]
    res = NS(sentences=[NS(text="Near Hattiesburg.", start=1.0, tokens=toks)])
    assert assist.parakeet_words(res) == [{"text": "Near", "start": 1.0, "t_res": "token"},
                                          {"text": "Hattiesburg.", "start": 1.4, "t_res": "token"}]
    toks = [NS(text="▁Near", start=1.0), NS(text="▁Bu", start=1.3), NS(text="de", start=1.5)]
    assert [w["start"] for w in assist.parakeet_words(NS(sentences=[NS(text="Near Bude", start=1.0, tokens=toks)]))] == [1.0, 1.3]
    bad = NS(sentences=[NS(text="Near Bude", start=1.0, tokens=[NS(text=" Neer", start=1.0), NS(text=" Bude", start=1.3)])])
    assert {w["t_res"] for w in assist.parakeet_words(bad)} == {"token-fallback"}


def test_offset_uses_word_timed_captions_only():
    pk = [{"text": w, "start": i * 0.7} for i, w in enumerate("storm moving toward Hattiesburg quickly tonight folks".split())]
    yt = [{"text": w["text"], "start": w["start"] + 0.2, "t_res": "word"} for w in pk]
    assert assist.estimate_offset(pk, yt) == {"n": 7, "median_s": 0.2, "measurable": True}
    seg = [dict(w, t_res="segment") for w in yt]
    assert assist.estimate_offset(pk, seg)["measurable"] is False
    shifted = [dict(w, start=w["start"] + 2.8) for w in yt]
    assert assist.estimate_offset(pk, shifted)["median_s"] == 3.0


def test_entity_key_never_collapses_unmatched_names():
    assert assist.entity_key("census:28035", "Forrest", "Forrest County") == "text:forrest county"
    assert assist.entity_key("none", "Highway 98") != assist.entity_key("none", "Oak Grove")
    assert assist.entity_key("", "Oak  Grove") == assist.entity_key("none", "oak grove") == "text:oak grove"
    assert assist.entity_key("none", "Lamar Couny", "Lamar County") == "text:lamar county"


def _setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gaz, _ = _gaz(tmp_path)
    p = step3.draw_plan([{"id": "X", "duration_s": 600.0, "zone": list(range(5, 12))}], 6, 2, 4, 1, 2, 9)
    step3.write_plan(p, Path("priv"), Path("ann"), {})
    s3 = {"plan_dir": "priv", "annotation_dir": "ann", "local_dir": "local", "n_blind_audit": 2,
          "gazetteer": str(gaz), "reference_dir": "ref_v1"}
    run_step3.cmd_blind(s3)
    Path("ann/clips").mkdir(parents=True, exist_ok=True)
    for r in p["rows"]:
        Path(f"ann/clips/{r['clip_id']}.wav").write_bytes(r["clip_id"].encode())
    return p, s3


def _cfg():
    """A config whose single recording 'X' has a (tiny) caption file, as scored releases require."""
    Path("cap.json3").write_text(json.dumps({"events": [{"tStartMs": 0, "segs": [{"utf8": "hello"}]}]}))
    return {"broadcasts": [{"id": "X", "captions_json3": "cap.json3"}]}


def _fake_factory(calls):
    def fake(model, wav):
        calls.append(wav.stem)
        return [{"text": "near", "start": 4.0}, {"text": "Bude", "start": 4.5}, {"text": "and", "start": 5.0},
                {"text": "Lamar", "start": 9.0}, {"text": "County", "start": 9.4}]
    return fake


def _set_window(cid, **kw):
    wins = step3._rows(Path("ann/windows.csv"))
    for w in wins:
        if w["clip_id"] == cid:
            w.update(kw)
    step3._rewrite(Path("ann/windows.csv"), step3.WINDOW_FIELDS, wins)


def test_blind_then_assisted_gives_one_row_per_occurrence(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    calls = []
    fake = _fake_factory(calls)
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    blind = [c for c, r in idx.items() if r["blind_first"] == "Y"]
    assert len(blind) == 4                                     # 2 practice + 2 audit
    run_step3.cmd_assist(_cfg(), s3, 2, True, fake)
    assert not (set(calls) & set(blind)) and not any(Path(f"ann/readalong/{c}.txt").exists() for c in blind)
    # blind pass on one blind-first clip: the human heard Bude (same occurrence Parakeet finds) and Gloster
    b = blind[0]
    _set_window(b, content="weather", audio_quality="good", any_place_names="Y", done="Y", minutes_spent="3")
    m = step3._rows(Path("ann/mentions.csv"))
    m += [{"clip_id": b, "onset_s": "4.6", "heard_as": "Bude", "type": "place", "confidence": "clear"},
          {"clip_id": b, "onset_s": "20.0", "heard_as": "Gloster", "type": "place", "confidence": "uncertain",
           "alternatives": "Glouster"}]
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    run_step3.cmd_assist(_cfg(), s3, 2, True, fake)
    rows = [r for r in step3._rows(Path("ann/mentions.csv")) if r["clip_id"] == b]
    assert sorted((r["heard_as"], r["source"]) for r in rows) == [
        ("Bude", "blind+parakeet"), ("Gloster", "blind"), ("Lamar County", "parakeet")]
    g = next(r for r in rows if r["heard_as"] == "Gloster")
    assert g["confidence"] == "uncertain" and "Glouster" in g["alternatives"]
    rec = Path(f"local/blind_records/{b}.csv")
    assert [r["heard_as"] for r in step3._rows(rec)] == ["Bude", "Gloster"] and not (rec.stat().st_mode & 0o222)
    # reviewing: accept all -> checker clean; final key has 3 occurrences, not 4
    for r in rows:
        r["status"] = "accept"
    others = [r for r in step3._rows(Path("ann/mentions.csv")) if r["clip_id"] != b]
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, others + rows)
    _set_window(b, assisted_done="Y", assisted_minutes="1.5")
    res = step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))
    assert not [x for x in res["problems"] if b in x]
    # tampering with the blind record is detected
    rec.chmod(0o644)
    rec.write_text(rec.read_text().replace("Gloster", "Liberty"))
    res = step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))
    assert any("blind record missing or changed" in x for x in res["problems"])
    n = len(calls)
    run_step3.cmd_assist(_cfg(), s3, 2, True, fake)   # nothing re-released
    assert len(calls) == n


def test_parakeet_cache_is_bound_to_audio_and_model(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    calls = []
    fake = _fake_factory(calls)
    c = next(r["clip_id"] for r in step3._rows(Path("ann/clips_index.csv")) if r["blind_first"] == "N")
    wav = Path(f"ann/clips/{c}.wav")
    run_step3._cached_parakeet(Path("local"), c, wav, "m1", fake)
    run_step3._cached_parakeet(Path("local"), c, wav, "m1", fake)
    assert calls == [c]                                         # reused
    run_step3._cached_parakeet(Path("local"), c, wav, "m2", fake)
    wav.write_bytes(b"different audio")
    run_step3._cached_parakeet(Path("local"), c, wav, "m2", fake)
    assert calls == [c, c, c]                                   # new model, new audio -> recomputed


def test_unreviewed_drafts_block_completion_and_export(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    run_step3.cmd_assist(_cfg(), s3, 2, True, _fake_factory([]))
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    c = next(k for k, r in idx.items() if r["blind_first"] == "N")
    _set_window(c, content="weather", audio_quality="good", any_place_names="Y", done="Y")
    res = step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))
    assert any("draft row not reviewed" in x for x in res["problems"])
    with pytest.raises(SystemExit, match="problem"):
        run_step3.cmd_export(s3, 1)


def test_export_v1(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    fake = _fake_factory([])
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    plan = {r["clip_id"]: r for r in p["rows"]}
    tier1 = [c for c in idx if plan[c]["tier"] == 1]
    for c in tier1:   # blind pass for blind-first tier-1 clips (no names heard)
        if idx[c]["blind_first"] == "Y":
            _set_window(c, content="weather", audio_quality="good", any_place_names="N", done="Y")
    run_step3.cmd_assist(_cfg(), s3, 1, True, fake)
    m = step3._rows(Path("ann/mentions.csv"))
    for r in m:
        r["status"] = "reject" if r["heard_as"] == "Lamar County" else "accept"
    m.append({"clip_id": tier1[0], "onset_s": "12.0", "heard_as": "Highway 98", "type": "road", "status": "added",
              "canonical_id": "none"})
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    for c in tier1:
        if idx[c]["blind_first"] == "Y":
            _set_window(c, assisted_done="Y", any_place_names="Y")
        else:
            _set_window(c, content="weather", audio_quality="good", any_place_names="Y", done="Y")
    with pytest.raises(SystemExit, match="need a gazetteer id"):     # pass 2 not done yet
        run_step3.cmd_export(s3, 1)
    bude = next(r["id"] for r in csv.DictReader(open(s3["gazetteer"])) if r["name"] == "Bude")
    for r in m:
        if r["heard_as"] == "Bude":
            r["canonical_id"] = "census:bogus"
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    with pytest.raises(SystemExit, match="need a gazetteer id"):     # id not in the frozen gazetteer
        run_step3.cmd_export(s3, 1)
    for r in m:
        if r["heard_as"] == "Bude":
            r["canonical_id"] = bude
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    for c in tier1:
        if idx[c]["blind_first"] == "Y":
            _set_window(c, assisted_done="Y", any_place_names="Y")
        else:
            _set_window(c, content="weather", audio_quality="good", any_place_names="Y", done="Y")
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []
    run_step3.cmd_export(s3, 1)
    meta = json.loads(Path("ref_v1/reference_meta.json").read_text())
    assert meta["gazetteer"]["sha256"] == step3.sha256(Path(s3["gazetteer"]))
    ref = step3._rows(Path("ref_v1/mentions.csv"))
    assert len(ref) == len(tier1) + 1 and all(r["heard_as"] in ("Bude", "Highway 98") for r in ref)
    hw = next(r for r in ref if r["heard_as"] == "Highway 98")
    assert hw["entity_key"] == "text:highway 98" and hw["primary"] == "False"
    assert float(next(r for r in ref if r["clip_id"] == tier1[0] and r["heard_as"] == "Bude")["onset_media_s"]) == \
        pytest.approx(float(plan[tier1[0]]["clip_start"]) + 4.5)
    with pytest.raises(SystemExit, match="frozen"):
        run_step3.cmd_export(s3, 1)


def test_blind_audit_draw_is_stable(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    first = Path("priv/blind_audit.csv").read_text()
    run_step3.cmd_blind(s3)
    assert Path("priv/blind_audit.csv").read_text() == first
    rows = {r["clip_id"]: r for r in p["rows"]}
    for line in first.splitlines()[1:]:
        r = rows[line.split(",")[0]]
        assert r["stratum"] == "R" and r["tier"] == 1


def test_verify_fails_without_complete_manifest(tmp_path, monkeypatch):
    # previously failing case (ChatGPT audit): no manifest and no WAVs still printed VERIFY OK
    p, s3 = _setup(tmp_path, monkeypatch)
    assert run_step3.cmd_verify(s3) == 1                       # manifest missing
    h = {r["clip_id"]: step3.sha256(Path(f"ann/clips/{r['clip_id']}.wav")) for r in p["rows"]}
    first = p["rows"][0]["clip_id"]
    Path("priv/clip_audio_sha256.json").write_text(json.dumps({k: v for k, v in h.items() if k != first}))
    assert run_step3.cmd_verify(s3) == 1                       # incomplete manifest
    Path("priv/clip_audio_sha256.json").write_text(json.dumps({**h, "CZZZZZ": "0" * 64}))
    assert run_step3.cmd_verify(s3) == 1                       # unknown id
    Path("priv/clip_audio_sha256.json").write_text(json.dumps(h))
    Path(f"ann/clips/{first}.wav").unlink()
    assert run_step3.cmd_verify(s3) == 1                       # wav missing


def test_verify_detects_changed_clip(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    h = {r["clip_id"]: step3.sha256(Path(f"ann/clips/{r['clip_id']}.wav")) for r in p["rows"]}
    Path("priv/clip_audio_sha256.json").write_text(json.dumps(h))
    assert run_step3.cmd_verify(s3) == 0
    Path(f"ann/clips/{p['rows'][0]['clip_id']}.wav").write_bytes(b"tampered")
    assert run_step3.cmd_verify(s3) == 1


def test_batch_release_refuses_when_captions_are_not_configured(tmp_path, monkeypatch):
    # found in the pilot: config.yaml without captions_json3 silently produced Parakeet-only drafts
    p, s3 = _setup(tmp_path, monkeypatch)
    cfg = {"broadcasts": [{"id": "X"}]}
    with pytest.raises(SystemExit, match="captions_json3"):
        run_step3.cmd_assist(cfg, s3, 1, True, _fake_factory([]))
    assert not Path("local/release_log.jsonl").exists()


def test_road_names_stay_whole(tmp_path):
    idx = assist.load_index(_gaz(tmp_path)[0])
    ws = _w("Watson Road, you need to be safe. Lake Point Drive, Stamps Way and Highway 98 near Bude. any way you can")
    got = [(c["text"], c["type"]) for c in assist.find_candidates(ws, idx)]
    assert got == [("Watson Road", "road"), ("Lake Point Drive", "road"), ("Stamps Way", "road"),
                   ("Highway 98", "road"), ("Bude", "place")]


def test_redraft_practice_adds_captions_keeps_blind_record(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    plan = {r["clip_id"]: r for r in p["rows"]}
    prac = sorted((r for r in p["rows"] if r["tier"] == 0), key=lambda r: r["order"])[0]["clip_id"]
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    wins = step3._rows(Path("ann/windows.csv"))
    for w in wins:
        if w["clip_id"] == prac:
            w.update(content="weather", audio_quality="good", any_place_names="Y", done="Y")
    step3._rewrite(Path("ann/windows.csv"), step3.WINDOW_FIELDS, wins)
    lo = float(idx[prac]["scored_from_s"])
    m = [{"clip_id": prac, "onset_s": f"{lo + 1.5:.2f}", "heard_as": "Bude", "type": "place", "confidence": "clear"}]
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    cfg_none = {"broadcasts": [{"id": "X"}]}
    run_step3.cmd_assist(cfg_none, s3, 0, True, lambda mm, w: [{"text": "Bude", "start": lo + 1.5}], only={prac}, quiet=True)
    assert {r["source"] for r in step3._rows(Path("ann/mentions.csv"))} == {"blind+parakeet"}
    rec_before = Path(f"local/blind_records/{prac}.csv").read_bytes()
    log_before = Path("local/release_log.jsonl").read_text()
    # captions connected later: YouTube heard Bude at the same moment
    start = float(plan[prac]["clip_start"])
    Path("cap.json3").write_text(json.dumps({"events": [
        {"tStartMs": int((start + lo + 1.6) * 1000), "segs": [{"utf8": "Bude"}]}]}))
    cfg = {"broadcasts": [{"id": "X", "captions_json3": "cap.json3"}]}
    run_step3.cmd_redraft_practice(cfg, s3)
    rows = step3._rows(Path("ann/mentions.csv"))
    assert [(r["heard_as"], r["source"]) for r in rows] == [("Bude", "blind+parakeet+youtube")]
    assert Path(f"local/blind_records/{prac}.csv").read_bytes() == rec_before
    assert Path("local/release_log.jsonl").read_text() == log_before
    ev = json.loads(Path("local/redraft_log.jsonl").read_text().splitlines()[0])
    assert ev["old_rows"][0]["source"] == "blind+parakeet"
    # once reviewed, a redraft is refused
    rows[0]["status"] = "accept"
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, rows)
    with pytest.raises(SystemExit, match="already"):
        run_step3.cmd_redraft_practice(cfg, s3)


def test_lowercase_roads_conservative():
    # ChatGPT audit: lowercase captions with an empty gazetteer gave zero candidates
    got = [(c["text"], c["type"]) for c in assist.find_candidates(_w("watson road lake point drive stamps way"), {})]
    assert got == [("watson road", "road"), ("lake point drive", "road"), ("stamps way", "road")]
    for txt in ("you need to drive down the road on the way", "stay off the road and on the main street",
                "the long way home", "test drive"):
        assert assist.find_candidates(_w(txt), {}) == [], txt
    # merges with Parakeet's capitalized version of the same mention (same normalized name: no alternative)
    m = assist.merge_candidates({"parakeet": assist.find_candidates(_w("Lake Point Drive"), {}),
                                 "youtube": assist.find_candidates(_w("lake point drive"), {})})
    assert len(m) == 1 and m[0]["sources"] == "parakeet+youtube" and m[0]["alternatives"] == ""


def test_street_list_heard_by_both_models_is_not_a_conflict():
    # pilot finding: 44/49 rows flagged, 0 batch-confirmed, because every name in a quickly read list
    # was 'near a different name'
    pk = _w("Cherokee Drive Lakeshore Drive Stamps Way Bridgeway Drive", step=0.5)
    yt = [dict(w, text=w["text"].lower()) for w in _w("Cherokee Drive Lake Shore Drive Stamps Way Bridgeway Drive", step=0.5)]
    # the YouTube version splits 'Lake Shore' (one extra word), so its times shift slightly
    m = assist.merge_candidates({"parakeet": assist.find_candidates(pk, {}), "youtube": assist.find_candidates(yt, {})})
    assert [r["sources"] for r in m] == ["parakeet+youtube"] * 4
    assert all(r["conflicts"] == "" for r in m) and all(r["alternatives"] == "" for r in m)
    # but a name only the human heard at that moment still flags the agreed row next to it
    m = assist.merge_candidates({"blind": [{"text": "Twin Creeks Drive", "start": 3.2, "type": "road"}],
                                 "parakeet": assist.find_candidates(pk, {}), "youtube": assist.find_candidates(yt, {})})
    near = [r for r in m if r["sources"] == "parakeet+youtube" and abs(r["start"] - 3.2) <= 1.5]
    assert near and all("Twin Creeks Drive" in r["conflicts"] for r in near)
    # competing single-source readings still conflict (unchanged)
    m = assist.merge_candidates({"parakeet": [{"text": "Amite County", "start": 10.0}],
                                 "youtube": [{"text": "Pike County", "start": 10.4}]})
    assert all(r["conflicts"] for r in m)


def test_draft_rows_from_an_agreed_street_list_are_batch_eligible():
    pk = _w("Cherokee Drive Lakeshore Drive Stamps Way", step=1.0)
    for w in pk:
        w["start"] += 10
    yt = [dict(w, text=w["text"].lower(), t_res="word") for w in pk]
    rows = run_step3.build_draft_rows("CXXXXX", [], pk, yt, {}, 3.0, 33.0)
    assert len(rows) == 3 and all(step3.batch_eligible(r, 3.0, 33.0) for r in rows)
