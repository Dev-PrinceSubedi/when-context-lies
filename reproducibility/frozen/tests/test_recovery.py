"""Post-review recovery: qa-clean, canonicalize, finish-ready --below-threshold, export provenance."""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import canon, step3  # noqa: E402
import run_step3  # noqa: E402
from tests.test_assist import _setup, _fake_factory, _cfg, _set_window  # noqa: E402


# ---------------------------------------------------------------- unit rules
def test_not_a_place_matches_the_annotators_spellings_but_not_machine_notes():
    for t in ("not a place", "Not a secific place", "not a speciic place", "Not a specfic place its persons name",
              "this is a person title not a place", "not a proper place", "Not a secific place but name"):
        assert canon.says_not_a_place({"alternatives": t}), t
    assert not canon.says_not_a_place({"notes": "not in gazetteer; different name near same time: Kent (youtube)"})
    assert not canon.says_not_a_place({"alternatives": "Collins; Colleen"})
    assert canon.says_not_a_place({"notes": "not in gazetteer; not a place"})
    m = {"notes": "different name near same time: Highway 49 (parakeet+youtube); Hattiesburg (parakeet+youtube)"}
    assert canon.user_text(m).strip(" ;") == ""


def test_placeholder_and_generic():
    assert all(canon.PLACEHOLDER.match(x) for x in ("no name", "No names", "none", "n/a"))
    assert not canon.PLACEHOLDER.match("Noxapater")
    assert canon.is_generic("South") and canon.is_generic("western counties") and canon.is_generic("county line")
    assert not canon.is_generic("South Mississippi") and not canon.is_generic("Lamar County")


def test_generic_word_followed_by_a_name_is_not_retyped():
    gidx = {"lamar": {"county"}, "lamar county": {"county"}}
    ws = [{"text": "in", "start": 1.0}, {"text": "western", "start": 1.3}, {"text": "Lamar", "start": 1.8},
          {"text": "County", "start": 2.1}]
    assert canon.phrase_followed_by_name(ws, "western", 1.3, gidx) == "lamar county"
    ws2 = [{"text": "South", "start": 5.0}, {"text": "Mississippi", "start": 5.4}]
    assert canon.phrase_followed_by_name(ws2, "South", 5.0, {}) == "mississippi"
    ws3 = [{"text": "the", "start": 5.0}, {"text": "South", "start": 5.2}, {"text": "is", "start": 5.6}]
    assert canon.phrase_followed_by_name(ws3, "South", 5.2, gidx) is None


def _gaz(rows):
    return canon.build_lookup([{"historical": "False", "county": "", **r} for r in rows])


def test_lookup_exact_spelling_other_state_ambiguous_and_none():
    look = _gaz([
        {"id": "c1", "name": "Walthall County", "kind": "county", "state": "MS", "source": "census2020"},
        {"id": "c2", "name": "Forrest County", "kind": "county", "state": "MS", "source": "census2020"},
        {"id": "c3", "name": "Wilson County", "kind": "county", "state": "TN", "source": "census2020"},
        {"id": "c4", "name": "Wilson County", "kind": "county", "state": "KY", "source": "census2020"},
        {"id": "c5", "name": "Simpson County", "kind": "county", "state": "KY", "source": "census2020"},
        {"id": "p1", "name": "Osyka", "kind": "place", "state": "MS", "source": "census2020"},
        {"id": "g1", "name": "Osyka", "kind": "place", "state": "MS", "source": "gnis"},
        {"id": "g2", "name": "Center", "kind": "place", "state": "TN", "source": "gnis"},
        {"id": "g3", "name": "Center", "kind": "place", "state": "TN", "source": "gnis"},
        {"id": "p2", "name": "Mount Juliet", "kind": "place", "state": "TN", "source": "census2020"}])
    assert canon.lookup(look, "Walthall County", "county", "MS")["id"] == "c1"
    h = canon.lookup(look, "Walfall County", "county", "MS")            # a candidate, never applied unreviewed
    assert h["candidate"] and h["method"].startswith("spelling candidate") and h["name"] == "Walthall County"
    assert canon.lookup(look, "Osyka", "place", "MS")["id"] == "p1"                    # Census before GNIS
    h = canon.lookup(look, "Wilson County", "county", "TN")             # home state never breaks a tie
    assert h["id"] == "none" and h["name"] == "Wilson County" and "several states (KY, TN)" in h["method"]
    h = canon.lookup(look, "Simpson County", "county", "TN")            # only in another state: text, no ID
    assert h["id"] == "none" and h["name"] == "Simpson County" and "text only" in h["method"]
    assert canon.lookup(look, "Center", "place", "TN")["method"].startswith("ambiguous")
    assert canon.lookup(look, "mount juliet", "place", "TN")["id"] == "p2"
    assert canon.lookup(look, "Gooden County", "county", "MS")["id"] == "none"
    assert canon.soundex("Dixon") == canon.soundex("Dickson") == "D250"
    look2 = _gaz([{"id": "g9", "name": "Fosterville", "kind": "place", "state": "TN", "source": "gnis"}])
    assert canon.lookup(look2, "Foster", "place", "TN")["id"] == "none" and \
        not canon.lookup(look2, "Foster", "place", "TN").get("candidate")       # Soundex truncation guard
    assert canon.type_from_gazetteer(look, "Osyka", "MS") == "place"
    assert canon.type_from_gazetteer(look, "Highway 49", "MS") is None
    assert canon.type_from_gazetteer(look, "Walthall County", "MS") == "county"
    assert canon.type_from_gazetteer(look, "South", "MS") is None


# ---------------------------------------------------------------- the commands on a released project
def _released(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    s3["home_states"] = {"X": "MS"}
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    t1 = [c for c, r in idx.items() if r["tier"] == "1"]
    for c in t1:
        if idx[c]["blind_first"] == "Y":
            _set_window(c, content="weather", audio_quality="good", any_place_names="N", done="Y")
    run_step3.cmd_assist(_cfg(), s3, 1, True, _fake_factory([]))
    return p, s3, idx, t1


def _row(cid, t, name, typ="place", **kw):
    return {"clip_id": cid, "onset_s": f"{t:.2f}", "heard_as": name, "type": typ, "source": kw.pop("source", "parakeet"),
            "suggested": json.dumps([name, f"{t:.2f}", typ]), **kw}


def test_qa_clean_canonicalize_finish_and_export(tmp_path, monkeypatch):
    p, s3, idx, t1 = _released(tmp_path, monkeypatch)
    a = next(c for c in t1 if idx[c]["blind_first"] == "N")
    lo = float(idx[a]["scored_from_s"])
    m = [x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] in t1]
    for x in m:
        x.update(status="accept", review_action="item")
    m += [_row(a, lo + 2, "Mary", status="uncertain", confidence="uncertain", alternatives="Not a secific place but name",
               review_action="item"),
          _row(a, lo + 3, "no name", typ="other", source="blind", status="accept", review_action="item"),
          _row(a, lo + 5, "South", status="accept", review_action="item"),
          _row(a, lo + 6, "Liberty", typ="other", status="accept", review_action="item"),
          _row(a, lo + 8, "Hatiesburg", status="uncertain", confidence="uncertain",
               alternatives="heard it, dont know spelling", review_action="item"),
          {"clip_id": a, "onset_s": f"{lo + 9:.2f}", "heard_as": "not a specific place mentioned", "type": "place",
           "status": "added", "review_action": "item"}]
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    nb = lambda c: math.ceil(float(idx[c]["clip_len_s"]) / step3.BIN_S) + 1
    for c in t1:
        part = "1" * nb(c) if c != a else "1" * 20 + "0" * (nb(c) - 20)    # clip a: low recorded playback
        _set_window(c, content="weather", audio_quality="good", any_place_names="Y", played_bins=part)
    before = Path("ann/mentions.csv").read_text()

    assert run_step3.cmd_qa_clean(s3) == 0 and Path("ann/mentions.csv").read_text() == before     # dry run
    assert run_step3.cmd_qa_clean(s3, apply=True, ask=lambda _: "no") == 1
    assert Path("ann/mentions.csv").read_text() == before
    assert run_step3.cmd_qa_clean(s3, apply=True, ask=lambda _: "YES") == 0
    orig = json.loads(Path("local/annotation_originals/originals.json").read_text())
    assert orig["files"]["mentions.csv"] == step3.sha256(Path("local/annotation_originals/mentions.csv"))
    assert Path("local/annotation_originals/mentions.csv").read_text() == before
    got = {x["heard_as"]: x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == a}
    assert got["Mary"]["status"] == "reject" and got["Mary"]["review_action"] == "auto"
    assert got["no name"]["status"] == "reject"
    assert (got["South"]["status"], got["South"]["type"]) == ("correct", "other")   # no accept-on-edited conflict
    assert "not a specific place mentioned" not in got
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []
    log = [json.loads(l) for l in Path("local/qa_clean_log.jsonl").read_text().splitlines()]
    assert {e["rule"] for e in log[0]["changes"]} >= {"R1", "R2a", "R2b", "R3"}
    assert any(e["before"]["heard_as"] == "not a specific place mentioned" for e in log[0]["changes"])

    # pass 2 with the automatic step only (no proposals accepted)
    assert run_step3.cmd_canonicalize(s3) == 0
    import pytest
    with pytest.raises(SystemExit, match="decisions file"):
        run_step3.cmd_canonicalize(s3, apply=True, ask=lambda _: "YES")
    Path("dec0.csv").write_text("rule,clip_id,heard_as,decision,reason\n")
    assert run_step3.cmd_canonicalize(s3, apply=True, ask=lambda _: "YES", decisions="dec0.csv") == 0
    got = {x["heard_as"]: x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == a}
    assert got["Bude"]["canonical_id"].startswith("census:") and got["Bude"]["status"] == "accept"
    assert (got["Liberty"]["type"], got["Liberty"]["status"]) == ("place", "correct")
    h = got["Hatiesburg"]                      # spelling candidate not accepted: no spelling, uncertain kept
    assert h["canonical_id"] == "none" and h["canonical_name"] == "" and h["status"] == "uncertain"
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []

    # finish: the strict rule leaves clip a open; --below-threshold finishes it and logs its real coverage
    assert run_step3.cmd_finish_ready(s3, 1, apply=True, ask=lambda _: "YES") == 0
    w = {x["clip_id"]: x for x in step3._rows(Path("ann/windows.csv"))}
    assert w[a]["done"] != "Y"
    bins_before = w[a]["played_bins"]
    assert run_step3.cmd_finish_ready(s3, 1, apply=True, ask=lambda _: "YES", below_threshold=True) == 0
    w = {x["clip_id"]: x for x in step3._rows(Path("ann/windows.csv"))}
    assert w[a]["done"] == "Y" and w[a]["played_bins"] == bins_before          # coverage is never altered
    rec = [json.loads(l) for l in Path("local/recovery_log.jsonl").read_text().splitlines()][-1]
    assert rec["finished"][a]["basis"] == "below_threshold" and rec["finished"][a]["recorded_playback"] < 0.95

    run_step3.cmd_export(s3, 1)
    meta = json.loads(Path("ref_v1/reference_meta.json").read_text())
    assert meta["recorded_playback"]["clips_below"] == 1
    assert meta["recorded_playback"]["clips_at_or_above"] == len(t1) - 1
    assert set(meta["automated_changes"]) == {"qa_clean_log.jsonl", "canonicalize_log.jsonl", "recovery_log.jsonl"}
    assert meta["annotation_originals"]["files"]["mentions.csv"] == orig["files"]["mentions.csv"]
    ref = {x["heard_as"]: x for x in step3._rows(Path("ref_v1/mentions.csv")) if x["clip_id"] == a}
    assert ref["Hatiesburg"]["entity_key"] == "text:hatiesburg" and ref["Bude"]["entity_key"] == "text:bude"
    wr = {x["clip_id"]: x for x in step3._rows(Path("ref_v1/windows.csv"))}
    assert float(wr[a]["recorded_playback"]) < 0.95


def test_originals_are_saved_once(tmp_path, monkeypatch):
    p, s3, idx, t1 = _released(tmp_path, monkeypatch)
    adir, ldir = Path("ann"), Path("local")
    run_step3._snapshot_originals(adir, ldir)
    first = Path("local/annotation_originals/mentions.csv").read_text()
    m = step3._rows(adir / "mentions.csv")
    m[0]["notes"] = "changed"
    step3._rewrite(adir / "mentions.csv", step3.MENTION_FIELDS, m)
    run_step3._snapshot_originals(adir, ldir)
    assert Path("local/annotation_originals/mentions.csv").read_text() == first


def _custom_gaz(path):
    rows = [("c1", "Forrest County", "county", "MS", "census2020"), ("c2", "Lamar County", "county", "MS", "census2020"),
            ("c3", "Lamar County", "county", "AL", "census2020"), ("c4", "Marion County", "county", "MS", "census2020"),
            ("c5", "Dickson County", "county", "MS", "census2020"),
            ("c6", "Mississippi County", "county", "AR", "census2020"),
            ("p1", "Hattiesburg", "place", "MS", "census2020"), ("p2", "Bude", "place", "MS", "census2020"),
            ("p3", "Liberty", "place", "MS", "census2020"), ("g1", "Pinebur", "place", "MS", "gnis"),
            ("g2", "Lair", "place", "KY", "gnis")]
    import csv as _csv
    with open(path, "w", newline="") as f:
        w = _csv.DictWriter(f, fieldnames=["id", "name", "norm", "kind", "state", "source", "historical", "county"])
        w.writeheader()
        for i, n, k, st, src in rows:
            w.writerow({"id": i, "name": n, "norm": n.lower(), "kind": k, "state": st, "source": src,
                        "historical": "False", "county": ""})


def test_pass2_rules_fragment_merge_list_county_state_spelling(tmp_path, monkeypatch):
    p, s3, idx, t1 = _released(tmp_path, monkeypatch)
    _custom_gaz(Path("gaz2.csv"))
    s3["gazetteer"] = "gaz2.csv"
    a = next(c for c in t1 if idx[c]["blind_first"] == "N")
    lo = float(idx[a]["scored_from_s"])
    m = [x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] in t1]
    for x in m:
        x.update(status="accept", review_action="item")
    add = [(10.0, "South"), (10.3, "Hattiesburg"), (12.0, "Pine"), (12.5, "Burr"), (14.0, "Marion"),
           (15.0, "Lamar counties", "county"), (17.0, "Mississippi", "county"), (19.0, "Forrest"),
           (21.0, "Hatiesburg"), (23.0, "Lair"), (25.0, "Liberty", "other"), (27.0, "Dixon County", "county"),
           (28.0, "Bude"), (28.3, "Bude")]
    for t, name, *ty in add:
        m.append(_row(a, lo + t, name, typ=(ty or ["place"])[0], status="accept", review_action="item"))
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    for c in t1:
        _set_window(c, content="weather", audio_quality="good", any_place_names="Y")
    plan = {r["clip_id"]: r for r in run_step3._plan_rows(Path("priv"))}
    look = canon.build_lookup(canon.load_gazetteer(Path("gaz2.csv")))
    base, props = run_step3.pass2_plan(step3._rows(Path("ann/mentions.csv")), plan, look, {"X": "MS"})
    mine = [q for q in props if q["clip"] == a]
    rules = {q["rule"]: q for q in mine}
    assert [q["rule"] for q in mine] == ["FRAGMENT", "MERGE", "DUP", "LIST", "COUNTY", "SPELLING", "SPELLING"]
    assert "Marion County" in rules["LIST"]["text"] and "Lamar County" in rules["LIST"]["text"]
    lines = ["rule,clip_id,heard_as,decision,reason"] + [
        f"{r},{c},{n},{'reject' if r == 'COUNTY' else 'accept'},test" for r, c, n in (q["key"] for q in mine)]
    Path("dec.csv").write_text("\n".join(lines) + "\n")
    before = Path("ann/mentions.csv").read_text()
    assert run_step3.cmd_canonicalize(s3, decisions="dec.csv") == 0 and Path("ann/mentions.csv").read_text() == before
    assert run_step3.cmd_canonicalize(s3, apply=True, ask=lambda _: "YES", decisions="dec.csv") == 0
    g = {x["heard_as"]: x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == a}
    assert g["South"]["status"] == "reject"                                            # counted once
    assert (g["Hattiesburg"]["canonical_name"], g["Hattiesburg"]["heard_as"]) == ("South Hattiesburg", "Hattiesburg")
    assert g["Pine"]["canonical_name"] == "Pinebur" and g["Burr"]["status"] == "reject"
    assert (g["Marion"]["type"], g["Marion"]["canonical_name"], g["Marion"]["canonical_id"]) == \
        ("county", "Marion County", "c4")
    assert (g["Lamar counties"]["canonical_name"], g["Lamar counties"]["canonical_id"]) == ("Lamar County", "none")
    assert g["Mississippi"]["type"] == "state"                       # never 'Mississippi County, AR'
    assert g["Forrest"]["type"] == "place"                           # COUNTY proposal not accepted
    assert g["Hatiesburg"]["canonical_name"] == "Hattiesburg" and g["Hatiesburg"]["status"] == "accept"
    assert (g["Lair"]["canonical_id"], g["Lair"]["canonical_name"]) == ("none", "Lair")      # other state: text
    assert (g["Liberty"]["type"], g["Liberty"]["canonical_id"]) == ("place", "p3")
    assert g["Dixon County"]["canonical_name"] == "Dickson County"   # sound-alike, accepted
    bude = sorted((x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == a and x["heard_as"] == "Bude"
                   and float(x["onset_s"]) > lo + 27), key=lambda x: float(x["onset_s"]))
    assert [x["status"] for x in bude] == ["accept", "duplicate"]
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []
