"""Annotation Studio: the browser app must keep every Step 3 safeguard."""
import http.client
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import step3, studio  # noqa: E402
import run_step3  # noqa: E402
from tests.test_assist import _setup, _fake_factory, _cfg  # noqa: E402


@pytest.fixture
def srv(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    fake = _fake_factory([])
    Path("cap.json3").write_text(json.dumps({"events": [{"tStartMs": 0, "segs": [{"utf8": "hello"}]}]}))
    cfg = {"broadcasts": [{"id": "X", "captions_json3": "cap.json3"}]}
    run_step3.cmd_assist(cfg, s3, 2, True, fake)          # release all non-blind clips

    def rel(cid):
        try:
            return run_step3.cmd_assist(cfg, s3, 2, True, fake, only={cid}, quiet=True)
        except SystemExit as e:
            raise studio.StudioError(str(e), 409)
    st = studio.Studio(cfg, s3, rel, max_tier=2)
    import http.server
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), studio.make_handler(st))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    port = httpd.server_address[1]

    def call(method, path, body=None, headers=None):
        # assisted saves: unless a test sets played_bins itself, pretend the whole clip was heard
        if path.startswith("/api/save") and isinstance(body, dict) and "window" in body \
                and "played_bins" not in body["window"] and "_no_bins" not in body:
            cid = path.split("id=")[1]
            body = {**body, "window": {**body["window"], "played_bins": "1" * _nbins(port, cid)}}
        body = {k: v for k, v in body.items() if k != "_no_bins"} if isinstance(body, dict) else body
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        return r.status, dict(r.getheaders()), data
    yield call, p, s3, port
    httpd.shutdown()


def J(resp):
    return json.loads(resp[2])


def _nbins(port, cid):
    import math
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("GET", f"/api/clip?id={cid}")
    r = c.getresponse()
    d = json.loads(r.read())
    return math.ceil(d["clip_len"] / d["bin_s"]) + 1 if "clip_len" in d else 0


def _bins(c, frac):
    """played_bins covering the first `frac` of the scored part (and nothing else)."""
    import math
    n = math.ceil(c["clip_len"] / c["bin_s"]) + 1
    a, b = math.ceil(c["scored_from"] / c["bin_s"]), math.floor(c["scored_to"] / c["bin_s"])
    k = a + int(round((b - a) * frac))
    return "".join("1" if a <= i < k else "0" for i in range(n))


def _ids(call):
    st = J(call("GET", "/api/state"))
    blind = [c["clip_id"] for c in st["clips"] if c["blind_first"]]
    normal = [c["clip_id"] for c in st["clips"] if not c["blind_first"]]
    return st, blind, normal


def test_state_hides_recording_info(srv):
    call, p, s3, _ = srv
    raw = call("GET", "/api/state")[2].decode()
    st = json.loads(raw)
    assert len(st["clips"]) == len(p["rows"])
    cid = st["clips"][0]["clip_id"]
    clip_raw = call("GET", f"/api/clip?id={cid}")[2].decode()
    for secret in ("broadcast", "media_start", "stratum", "clip_start", '"X"'):
        assert secret not in raw and secret not in clip_raw


def test_blind_clip_has_no_transcript_until_released(srv):
    call, p, s3, _ = srv
    st, blind, normal = _ids(call)
    b = blind[0]
    c = J(call("GET", f"/api/clip?id={b}"))
    assert c["stage"] == "blind" and c["transcript"] is None and c["rows"] == []
    assert call("POST", f"/api/release?id={b}", {})[0] == 409          # not finished yet
    lo = c["scored_from"]
    body = {"version": c["version"], "finish": True,
            "rows": [{"onset_s": str(lo + 1.0), "heard_as": "Bude", "type": "place", "confidence": "clear",
                      "status": "accept", "source": "parakeet"}],        # client cannot smuggle status/source in
            "window": {"content": "weather", "audio_quality": "good", "minutes": "2.5"}}
    r = J(call("POST", f"/api/save?id={b}", body))
    assert r["finished"] and r["problems"] == []
    m = [x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == b]
    assert m[0]["status"] == "" and m[0]["source"] == ""
    w = next(x for x in step3._rows(Path("ann/windows.csv")) if x["clip_id"] == b)
    assert w["done"] == "Y" and w["any_place_names"] == "Y" and w["minutes_spent"] == "2.5"
    r = J(call("POST", f"/api/release?id={b}", {}))
    assert r["clip"]["stage"] == "assisted" and r["clip"]["transcript"] is not None
    assert Path(f"local/blind_records/{b}.csv").exists()
    srcs = sorted(x["source"] for x in r["clip"]["rows"])
    assert "blind" in " ".join(srcs)


def test_assisted_save_rules(srv):
    call, p, s3, _ = srv
    st, blind, normal = _ids(call)
    n = normal[0]
    c = J(call("GET", f"/api/clip?id={n}"))
    assert c["stage"] == "assisted" and len(c["rows"]) == 2 and all(r["source"] == "parakeet" for r in c["rows"])
    # suggested rows can't be deleted
    body = {"version": c["version"], "rows": [c["rows"][0]], "window": {}}
    assert call("POST", f"/api/save?id={n}", body)[0] == 400
    # finishing with an unreviewed suggestion is refused (but progress is saved)
    rows = [dict(c["rows"][0], status="accept"), dict(c["rows"][1])]
    body = {"version": c["version"], "finish": True, "rows": rows,
            "window": {"content": "weather", "audio_quality": "good"}}
    r = J(call("POST", f"/api/save?id={n}", body))
    assert not r["finished"] and any("draft row not reviewed" in x for x in r["problems"])
    c = r["clip"]
    # source can't be changed by the client; new rows become 'added'
    rows = [dict(c["rows"][0], source="youtube"), dict(c["rows"][1], status="reject"),
            {"onset_s": str(c["scored_from"] + 20), "heard_as": "Highway 98", "type": "road", "status": "accept"}]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows,
                                             "window": {"content": "weather", "audio_quality": "good"}}))
    assert r["finished"] and r["problems"] == []
    m = [x for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == n]
    assert sorted((x["source"], x["status"]) for x in m) == [("", "added"), ("parakeet", "accept"), ("parakeet", "reject")]
    assert list(Path("ann/.backups").glob("*_mentions.csv"))
    # stale version -> conflict, nothing written
    before = Path("ann/mentions.csv").read_text()
    assert call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": [], "window": {}})[0] == 409
    assert Path("ann/mentions.csv").read_text() == before


def test_audio_range_and_bad_ids(srv):
    call, p, s3, _ = srv
    st, blind, normal = _ids(call)
    cid = normal[0]
    Path(f"ann/clips/{cid}.wav").write_bytes(bytes(range(256)) * 4)
    s, h, d = call("GET", f"/audio?id={cid}", headers={"Range": "bytes=10-19"})
    assert s == 206 and d == bytes(range(10, 20)) and h["Content-Range"] == "bytes 10-19/1024"
    assert call("GET", f"/audio?id={cid}")[0] == 200
    for bad in ("../priv/sample_plan", "CZZZZZ", "C288PE%2F..%2F"):
        assert call("GET", f"/audio?id={bad}")[0] == 404
        assert call("GET", f"/api/clip?id={bad}")[0] == 404


def test_check_cli_agrees_with_studio(srv):
    call, p, s3, _ = srv
    res = step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))
    assert res["problems"] == []


def test_practice_only_mode(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    st = studio.Studio({"broadcasts": []}, s3, None)            # default max_tier = 0
    assert {c["tier"] for c in st.state()["clips"]} == {0}
    t1 = next(r["clip_id"] for r in p["rows"] if r["tier"] == 1)
    with pytest.raises(studio.StudioError, match="above the allowed tier"):
        st.clip(t1)


def _open_normal(call):
    st, blind, normal = _ids(call)
    n = normal[0]
    return n, J(call("GET", f"/api/clip?id={n}"))


def test_chatgpt_adversarial_regressions(srv):
    call, p, s3, _ = srv
    n, c = _open_normal(call)
    W = {"content": "weather", "audio_quality": "good"}
    # 1. a machine row cannot be submitted as 'added'
    rows = [dict(c["rows"][0], status="added"), dict(c["rows"][1], status="reject")]
    r = call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": rows, "window": W})
    assert r[0] == 400 and b"can't have status" in r[2]
    # 2. minutes must be finite and >= 0
    for bad in ("NaN", "inf", "-1", "abc"):
        r = call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True,
                                               "rows": [dict(x, status="reject") for x in c["rows"]],
                                               "window": {**W, "minutes": bad}})
        assert r[0] == 400 and b"finite" in r[2]
    # 3. uncertain must be consistent
    rows = [dict(c["rows"][0], status="uncertain", confidence="clear"), dict(c["rows"][1], status="reject")]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows, "window": W}))
    assert not r["finished"] and any("needs confidence uncertain" in x for x in r["problems"])
    c = r["clip"]
    rows = [dict(c["rows"][0], status="uncertain", confidence="uncertain", alternatives=""), dict(c["rows"][1], status="reject")]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows, "window": W}))
    assert not r["finished"] and any("needs alternatives" in x for x in r["problems"])
    c = r["clip"]
    # 4. an edited suggestion cannot be saved as 'accept'
    rows = [dict(c["rows"][0], heard_as="Bude Town", status="accept"), dict(c["rows"][1], status="reject")]
    r = call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": rows, "window": W})
    assert r[0] == 400 and b"choose 'correct'" in r[2]
    rows = [dict(c["rows"][0], onset_s=str(float(c["rows"][0]["onset_s"]) + 0.3), status="accept"),
            dict(c["rows"][1], status="reject")]
    assert call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": rows, "window": W})[0] == 400
    rows = [dict(c["rows"][0], heard_as="Bude Town", status="correct", confidence="", alternatives=""),
            dict(c["rows"][1], status="reject")]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows,
                                             "window": {**W, "minutes": "1.25"}}))
    assert r["finished"] and r["problems"] == []
    w = next(x for x in step3._rows(Path("ann/windows.csv")) if x["clip_id"] == n)
    assert w["minutes_spent"] == "1.2" or w["minutes_spent"] == "1.3"


def test_checker_flags_nan_minutes_and_wrong_status(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    run_step3.cmd_assist(_cfg(), s3, 2, True, _fake_factory([]))
    m = step3._rows(Path("ann/mentions.csv"))
    m[0]["status"] = "added"
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    w = step3._rows(Path("ann/windows.csv"))
    w[0]["minutes_spent"] = "nan"
    step3._rewrite(Path("ann/windows.csv"), step3.WINDOW_FIELDS, w)
    probs = " | ".join(step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"])
    assert "cannot be 'added'" in probs and "finite number" in probs


def test_onset_precision_never_crosses_the_edge(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    n = next(c for c, r in idx.items() if r["blind_first"] == "N")
    hi = float(idx[n]["scored_to_s"])
    fake = lambda m, w: [{"text": "Bude", "start": round(hi - 0.05, 2)}]
    run_step3.cmd_assist(_cfg(), s3, 2, True, fake, only={n})
    row = next(r for r in step3._rows(Path("ann/mentions.csv")) if r["clip_id"] == n)
    assert row["onset_s"] == f"{hi - 0.05:.2f}" and float(row["onset_s"]) < hi


def test_edited_suggestion_cannot_be_accepted_after_a_blank_save(srv):
    # ChatGPT's reproduction: edit, save with blank status, reload, then 'accept'
    call, p, s3, _ = srv
    n, c = _open_normal(call)
    W = {"content": "weather", "audio_quality": "good"}
    rows = [dict(c["rows"][0], heard_as="Bude Town", status=""), dict(c["rows"][1], status="reject")]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": rows, "window": W}))
    c = J(call("GET", f"/api/clip?id={n}"))                       # reload
    assert c["rows"][0]["heard_as"] == "Bude Town" and c["rows"][0]["status"] == ""
    rows = [dict(c["rows"][0], status="accept"), dict(c["rows"][1], status="reject")]
    resp = call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows, "window": W})
    assert resp[0] == 400 and b"choose 'correct'" in resp[2]
    # the client cannot overwrite the original-suggestion record either
    rows = [dict(c["rows"][0], status="accept", suggested='["Bude Town", "4.50", "place"]'),
            dict(c["rows"][1], status="reject")]
    assert call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": rows, "window": W})[0] == 400
    # restoring the exact suggestion makes 'accept' valid again
    orig = json.loads(c["rows"][0]["suggested"])
    rows = [dict(c["rows"][0], heard_as=orig[0], status="accept"), dict(c["rows"][1], status="reject")]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows, "window": W}))
    assert r["finished"]


def test_checker_catches_accept_on_edited_row_in_csv(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    run_step3.cmd_assist(_cfg(), s3, 2, True, _fake_factory([]))
    m = step3._rows(Path("ann/mentions.csv"))
    m[0].update(heard_as="Somewhere Else", status="accept")
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    probs = " | ".join(step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"])
    assert "differ(s) from the original suggestion" in probs


def test_backfill_only_touches_unreviewed_old_drafts(tmp_path):
    ann = tmp_path
    (ann / "mentions.csv").write_text(
        "clip_id,onset_s,heard_as,type,confidence,alternatives,boundary_cut,speaker,notes,status,source,canonical_id,canonical_name\n"
        "CAAAAA,4.5,Bude,place,,,,,,,parakeet,,\n"
        "CAAAAA,9.0,Lamar County,county,,,,,,accept,parakeet,,\n"
        "CAAAAA,12.0,Oak Grove,place,,,,,,added,,,\n")
    assert step3.backfill_suggested(ann) == 1
    rows = step3._rows(ann / "mentions.csv")
    assert json.loads(rows[0]["suggested"]) == ["Bude", "4.5", "place"]
    assert rows[1]["suggested"] == "" and rows[2]["suggested"] == ""
    assert step3.backfill_suggested(ann) == 0


def test_scored_single_release_refuses_without_captions(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    cfg = {"broadcasts": [{"id": "X"}]}                     # no captions configured
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    audit = next(c for c, r in idx.items() if r["blind_first"] == "Y" and r["tier"] != "0")
    practice = next(c for c, r in idx.items() if r["tier"] == "0")
    wins = step3._rows(Path("ann/windows.csv"))
    for w in wins:
        if w["clip_id"] in (audit, practice):
            w.update(content="weather", audio_quality="good", any_place_names="N", done="Y")
    step3._rewrite(Path("ann/windows.csv"), step3.WINDOW_FIELDS, wins)
    with pytest.raises(SystemExit, match="nothing was released"):
        run_step3.cmd_assist(cfg, s3, 2, True, _fake_factory([]), only={audit}, quiet=True)
    assert not Path(f"local/blind_records/{audit}.csv").exists()       # nothing half-written
    r = run_step3.cmd_assist(cfg, s3, 2, True, _fake_factory([]), only={practice}, quiet=True)
    assert r["released"] == 1                                            # practice: warning only


def test_merge_captions_tool(tmp_path):
    import subprocess
    ex = Path(__file__).resolve().parents[1] / "config.example.yaml"
    mine = tmp_path / "config.yaml"
    txt = "\n".join(l for l in ex.read_text().splitlines() if "captions_json3" not in l) + "\n"
    txt = txt.replace("n_blind_audit: 20", "n_blind_audit: 20   # my comment kept")
    mine.write_text(txt)
    tool = Path(__file__).resolve().parents[1] / "tools" / "merge_captions.py"
    r = subprocess.run([sys.executable, str(tool), "--config", str(mine), "--example", str(ex), "--write"],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    new = mine.read_text()
    assert new.count("captions_json3:") == 3 and "# my comment kept" in new
    assert "everything except captions_json3 unchanged: True" in r.stdout
    assert len(list(tmp_path.glob("config.backup.*.yaml"))) == 1


def _rows_for(n):
    return [r for r in step3._rows(Path("ann/mentions.csv")) if r["clip_id"] == n]


def _agreed_setup(call):
    """Rewrite one normal clip's drafts into: agreed+clean, agreed-but-edge, single-source, agreed-with-alternatives."""
    n, c = _open_normal(call)
    lo, hi = c["scored_from"], c["scored_to"]
    def d(name, t, src, alts=""):
        on = f"{t:.2f}"
        return {"clip_id": n, "onset_s": on, "heard_as": name, "type": "place", "source": src, "alternatives": alts,
                "suggested": json.dumps([name, on, "place"])}
    others = [r for r in step3._rows(Path("ann/mentions.csv")) if r["clip_id"] != n]
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, others + [
        d("Bude", lo + 5, "parakeet+youtube"), d("Gloster", lo + 0.4, "parakeet+youtube"),
        d("Liberty", lo + 12, "parakeet"), d("Amite County", lo + 20, "parakeet+youtube", "Amid County (youtube)")])
    return n, J(call("GET", f"/api/clip?id={n}"))


def test_confirm_all_rules(srv):
    call, p, s3, _ = srv
    n, c = _agreed_setup(call)
    assert [r["_batch_ok"] for r in c["rows"]] == [True, False, False, False]
    W = {"content": "weather", "audio_quality": "good"}
    rows = [{k: v for k, v in r.items() if k != "_batch_ok"} for r in c["rows"]]
    # not enough listening -> refused, nothing written
    before = Path("ann/mentions.csv").read_text()
    r = call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "confirm_all": True,
                                           "rows": rows, "window": {**W, "played_bins": _bins(c, 0.8)}})
    assert r[0] == 400 and b"play the whole scored part" in r[2] and Path("ann/mentions.csv").read_text() == before
    assert call("POST", f"/api/save?id={n}", {"version": c["version"], "confirm_all": True, "rows": rows,
                                              "window": {**W, "played_bins": "2" * len(_bins(c, 1))}})[0] == 400
    # enough listening: only the agreed, clean row is accepted; finishing is refused until the rest are decided
    # coverage is the UNION over sessions, computed by the server: 60% now + the rest later
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "rows": rows,
                                             "window": {**W, "played_bins": _bins(c, 0.6)}}))
    c = r["clip"]
    assert c["window"]["played_fraction"] == "0.600"
    rest = "".join("1" if (x == "1" and y == "0") else "0" for x, y in zip(_bins(c, 1.0), _bins(c, 0.6)))
    rows = [{k: v for k, v in x.items() if k != "_batch_ok"} for x in c["rows"]]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "confirm_all": True,
                                             "rows": rows, "window": {**W, "played_bins": rest}}))
    assert r["batch_accepted"] == 1 and not r["finished"]
    got = {x["heard_as"]: (x["status"], x["review_action"]) for x in _rows_for(n)}
    assert got == {"Bude": ("accept", "confirm_all"), "Gloster": ("", ""), "Liberty": ("", ""), "Amite County": ("", "")}
    w = next(x for x in step3._rows(Path("ann/windows.csv")) if x["clip_id"] == n)
    assert w["played_fraction"] == "1.000"
    # individual decisions are marked 'item'; then finishing works
    c = r["clip"]
    rows = [{k: v for k, v in x.items() if k != "_batch_ok"} for x in c["rows"]]
    for x in rows:
        if x["heard_as"] == "Gloster":
            x["status"] = "accept"
        elif x["heard_as"] == "Liberty":
            x["status"] = "reject"
        elif x["heard_as"] == "Amite County":
            x.update(status="uncertain", confidence="uncertain")
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows,
                                             "window": W}))
    assert r["finished"], r["problems"]
    got = {x["heard_as"]: (x["status"], x["review_action"]) for x in _rows_for(n)}
    assert got == {"Bude": ("accept", "confirm_all"), "Gloster": ("accept", "item"),
                   "Liberty": ("reject", "item"), "Amite County": ("uncertain", "item")}
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []


def test_confirm_all_not_in_blind_pass_and_checker_catches_misuse(srv):
    call, p, s3, _ = srv
    st, blind, normal = _ids(call)
    c = J(call("GET", f"/api/clip?id={blind[0]}"))
    r = call("POST", f"/api/save?id={blind[0]}", {"version": c["version"], "confirm_all": True, "rows": [],
                                                  "window": {"played_bins": ""}})
    assert r[0] == 400 and b"blind pass" in r[2]
    n, c = _agreed_setup(call)
    m = step3._rows(Path("ann/mentions.csv"))
    for x in m:
        if x["clip_id"] == n and x["heard_as"] == "Liberty":      # single source: must not be batch-accepted
            x.update(status="accept", review_action="confirm_all")
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    probs = " | ".join(step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"])
    assert "confirm_all used on a row that needs an individual decision" in probs


def test_pilot_summary_runs_and_prints_no_names(srv, capsys):
    call, p, s3, _ = srv
    n, c = _agreed_setup(call)
    run_step3.cmd_pilot_summary(s3, max_tier=2)
    out = capsys.readouterr().out
    assert "TOTAL" in out and "third-model rule" in out
    for name in ("Bude", "Gloster", "Liberty", "Amite"):
        assert name not in out



def test_every_assisted_finish_needs_full_listening(srv):
    # pilot finding: a practice clip was finished with 35.8% coverage via the plain Finish button
    call, p, s3, _ = srv
    n, c = _open_normal(call)
    rows = [dict(x, status="reject") for x in c["rows"]]
    W = {"content": "weather", "audio_quality": "good"}
    r = call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows,
                                           "window": {**W, "played_bins": _bins(c, 0.36)}})
    assert r[0] == 400 and b"listen to the whole blue part" in r[2]
    r = J(call("POST", f"/api/save?id={n}", {"version": c["version"], "finish": True, "rows": rows,
                                             "window": {**W, "played_bins": _bins(c, 0.96)}}))
    assert r["finished"]


def _ui_default_row(t, name):
    """Exactly the object studio.html addMissing() creates (kept in sync by test_ui_defaults_match_test)."""
    return {"onset_s": f"{t:.2f}", "heard_as": name, "type": "place", "confidence": "clear", "alternatives": "",
            "boundary_cut": "N", "speaker": "", "notes": "onset approximate (playhead)", "status": "", "source": ""}


def test_ui_defaults_match_test():
    html = (Path(__file__).resolve().parents[1] / "gate1" / "studio.html").read_text()
    seg = html[html.index("function addMissing()"):html.index("function rerenderNames()")]
    assert 'confidence: "clear"' in seg and 'notes: "onset approximate (playhead)"' in seg


def test_blind_pass_with_ui_defaults_finishes(srv):
    # user-found bug: blind names were saved with confidence "" so 'Finish blind pass' never finished
    call, p, s3, _ = srv
    st, blind, normal = _ids(call)
    b = blind[0]
    c = J(call("GET", f"/api/clip?id={b}"))
    rows = [_ui_default_row(c["scored_from"] + 2, "Bude"), _ui_default_row(c["scored_from"] + 9, "Gloster")]
    rows[1]["confidence"] = ""          # even an empty confidence (old page) is now saved as 'clear'
    r = J(call("POST", f"/api/save?id={b}", {"version": c["version"], "finish": True, "rows": rows,
                                             "window": {"content": "weather", "audio_quality": "good", "minutes": "2"},
                                             "_no_bins": True}))
    assert r["finished"] and r["problems"] == []
    assert {m["confidence"] for m in _rows_for(b)} == {"clear"}


def test_recover_blind_repairs_only_confidence_and_needs_yes(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    blinds = [c for c, r in idx.items() if r["blind_first"] == "Y"][:2]
    m, wins = [], step3._rows(Path("ann/windows.csv"))
    for c in blinds:   # what the buggy studio left behind: rows with empty confidence, done empty
        lo = float(idx[c]["scored_from_s"])
        m += [{"clip_id": c, "onset_s": f"{lo + 2:.2f}", "heard_as": "Bude", "type": "place", "confidence": ""},
              {"clip_id": c, "onset_s": f"{lo + 5:.2f}", "heard_as": "Glostr", "type": "place",
               "confidence": "uncertain", "alternatives": "Gloster"}]
        for w in wins:
            if w["clip_id"] == c:
                w.update(content="weather", audio_quality="good", minutes_spent="2.5", any_place_names="Y")
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    step3._rewrite(Path("ann/windows.csv"), step3.WINDOW_FIELDS, wins)
    before = Path("ann/mentions.csv").read_text()
    assert run_step3.cmd_recover_blind(s3, apply=False) == 0 and Path("ann/mentions.csv").read_text() == before
    assert run_step3.cmd_recover_blind(s3, apply=True, ask=lambda _: "no") == 1
    assert Path("ann/mentions.csv").read_text() == before
    assert run_step3.cmd_recover_blind(s3, apply=True, ask=lambda _: "YES") == 0
    after = step3._rows(Path("ann/mentions.csv"))
    assert [(x["heard_as"], x["confidence"], x["alternatives"], x["onset_s"]) for x in after] == \
        [(x["heard_as"], x["confidence"] or "clear", x.get("alternatives", ""), x["onset_s"]) for x in m]
    w = {x["clip_id"]: x for x in step3._rows(Path("ann/windows.csv"))}
    assert all(w[c]["done"] == "Y" and w[c]["minutes_spent"] == "2.5" for c in blinds)
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []
    assert list(Path("ann/.backups").glob("*before-recover_mentions.csv"))
    assert json.loads(Path("local/recovery_log.jsonl").read_text())["confidence_set_clear"] == 2


def test_finish_ready_and_qa_clean(tmp_path, monkeypatch):
    p, s3 = _setup(tmp_path, monkeypatch)
    run_step3.cmd_assist(_cfg(), s3, 2, True, _fake_factory([]))
    idx = {r["clip_id"]: r for r in step3._rows(Path("ann/clips_index.csv"))}
    normal = [c for c, r in idx.items() if r["blind_first"] == "N" and r["tier"] == "1"][:3]
    import math
    full = lambda c: "1" * (math.ceil(float(idx[c]["clip_len_s"]) / step3.BIN_S) + 1)
    m = step3._rows(Path("ann/mentions.csv"))
    for x in m:
        if x["clip_id"] in normal:
            x.update(status="accept", review_action="item")
    a, b, c = normal
    lo = float(idx[a]["scored_from_s"])
    m += [{"clip_id": a, "onset_s": f"{lo + 3:.2f}", "heard_as": "Okay", "type": "place", "confidence": "uncertain",
           "alternatives": "not a place", "status": "uncertain", "source": "parakeet", "review_action": "item",
           "suggested": json.dumps(["Okay", f"{lo + 3:.2f}", "place"])},
          {"clip_id": a, "onset_s": f"{lo + 6:.2f}", "heard_as": "not a specific place mentioned", "type": "place",
           "status": "added", "review_action": "item"},
          {"clip_id": a, "onset_s": f"{lo + 8:.2f}", "heard_as": "western counties", "type": "county",
           "status": "added", "review_action": "item"}]
    step3._rewrite(Path("ann/mentions.csv"), step3.MENTION_FIELDS, m)
    w = step3._rows(Path("ann/windows.csv"))
    for x in w:
        if x["clip_id"] in (a, b):
            x.update(content="weather", audio_quality="good", any_place_names="Y", played_bins=full(x["clip_id"]))
        if x["clip_id"] == c:      # decided but only part heard
            x.update(content="weather", audio_quality="good", any_place_names="Y",
                     played_bins="1" * 20 + "0" * (len(full(c)) - 20))
    step3._rewrite(Path("ann/windows.csv"), step3.WINDOW_FIELDS, w)
    # qa-clean: dry run changes nothing, then applies the three rules
    before = Path("ann/mentions.csv").read_text()
    assert run_step3.cmd_qa_clean(s3) == 0 and Path("ann/mentions.csv").read_text() == before
    assert run_step3.cmd_qa_clean(s3, apply=True, ask=lambda _: "YES") == 0
    got = {x["heard_as"]: (x["status"], x["type"]) for x in step3._rows(Path("ann/mentions.csv")) if x["clip_id"] == a}
    assert got["Okay"] == ("reject", "place") and got["western counties"] == ("added", "other")
    assert "not a specific place mentioned" not in got
    # finish-ready: finishes a and b (fully heard), not c (gaps)
    assert run_step3.cmd_finish_ready(s3, 1, apply=True, ask=lambda _: "YES") == 0
    w = {x["clip_id"]: x for x in step3._rows(Path("ann/windows.csv"))}
    assert w[a]["done"] == "Y" and w[b]["done"] == "Y" and w[c]["done"] != "Y"
    assert step3.check_labels(Path("ann"), Path("local/release_log.jsonl"))["problems"] == []
