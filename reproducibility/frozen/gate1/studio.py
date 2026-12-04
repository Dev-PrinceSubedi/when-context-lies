"""Annotation Studio: one local browser page for Step 3 labelling (audio + read-along + mention rows).

Runs only on 127.0.0.1, uses the Python standard library, and edits the same annotation CSVs as the
command-line workflow, under the same rules:
  * blind-first clips show NO transcript and NO suggestions until their blind pass is finished and
    released (release = the audited `assist` code path, which writes the read-only blind record first);
  * draft rows (machine or blind-sourced) cannot be deleted, only given a status; their `source` is kept;
  * every save is validated by the same `check_labels` used on the command line; a clip can only be
    marked finished when it has no problems;
  * every save first copies the CSVs to annotation/.backups/, then replaces them atomically;
  * recording names, media times and strata are never sent to the page.
"""
from __future__ import annotations

import csv
import hashlib
import http.server
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import assist, step3

CLIP_RE = re.compile(r"^C[A-Z0-9]{5}$")
EDITABLE = ["onset_s", "heard_as", "type", "confidence", "alternatives", "boundary_cut", "speaker", "notes"]
MAX_BACKUPS = 300


class StudioError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


class Studio:
    def __init__(self, cfg: dict, s3: dict, release_fn=None, max_tier: int = 0):
        self.cfg, self.s3 = cfg, s3
        self.max_tier = max_tier          # 0 = practice only; raised explicitly once the pilot is approved
        self.pdir = Path(s3.get("plan_dir", "data/step3/private"))
        self.adir = Path(s3.get("annotation_dir", "annotation"))
        self.ldir = Path(s3.get("local_dir", "data/step3/local"))
        self.release_fn = release_fn
        self.lock = threading.Lock()
        with open(self.pdir / "sample_plan.csv", newline="") as f:
            self._plan = {r["clip_id"]: r for r in csv.DictReader(f)}   # server-side only
        nb = step3.backfill_suggested(self.adir)
        if nb:
            print(f"recorded the original suggestion for {nb} existing unreviewed draft row(s)")
        self._caps = {b["id"]: Path(b["captions_json3"]) for b in cfg.get("broadcasts", []) if b.get("captions_json3")}

    # ------------------------------------------------------------ loading
    def _load(self):
        idx = {r["clip_id"]: r for r in step3._rows(self.adir / "clips_index.csv")}
        if not idx or "blind_first" not in next(iter(idx.values())):
            raise StudioError("run `run_step3.py blind` first", 500)
        wins = {r["clip_id"]: r for r in step3._rows(self.adir / "windows.csv")}
        ments = step3._rows(self.adir / "mentions.csv")
        rel = step3._release_events(self.ldir / "release_log.jsonl")
        return idx, wins, ments, rel

    def _check_id(self, cid, idx):
        if not CLIP_RE.match(cid or "") or cid not in idx:
            raise StudioError("unknown clip", 404)
        if int(idx[cid]["tier"]) > self.max_tier:
            raise StudioError(f"this clip is above the allowed tier ({self.max_tier}); restart the studio with "
                              f"--max-tier when that tier is approved", 403)

    @staticmethod
    def stage(cid, idx, wins, rel):
        w = wins.get(cid, {})
        if idx[cid]["blind_first"] == "Y" and cid not in rel:
            return "blind-done" if w.get("done") == "Y" else "blind"
        if cid not in rel:
            return "not-released"
        fin = w.get("assisted_done") == "Y" if idx[cid]["blind_first"] == "Y" else w.get("done") == "Y"
        return "assisted-done" if fin else "assisted"

    @staticmethod
    def _version(rows, win):
        blob = json.dumps([rows, win], sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()[:16]

    # ------------------------------------------------------------ read API
    def state(self):
        idx, wins, ments, rel = self._load()
        clips = []
        for r in sorted(idx.values(), key=lambda r: int(r["order"])):
            cid = r["clip_id"]
            if int(r["tier"]) > self.max_tier:
                continue
            clips.append({"order": int(r["order"]), "clip_id": cid, "tier": int(r["tier"]),
                          "practice": r["practice"] == "Y", "blind_first": r["blind_first"] == "Y",
                          "stage": self.stage(cid, idx, wins, rel)})
        counts = {}
        for c in clips:
            counts[c["stage"]] = counts.get(c["stage"], 0) + 1
        return {"clips": clips, "counts": counts, "max_tier": self.max_tier}

    def clip(self, cid):
        idx, wins, ments, rel = self._load()
        self._check_id(cid, idx)
        st = self.stage(cid, idx, wins, rel)
        rows = [m for m in ments if m["clip_id"] == cid]
        win = wins.get(cid, {})
        out = {"clip_id": cid, "stage": st, "order": int(idx[cid]["order"]), "practice": idx[cid]["practice"] == "Y",
               "blind_first": idx[cid]["blind_first"] == "Y", "tier": int(idx[cid]["tier"]),
               "scored_from": float(idx[cid]["scored_from_s"]), "scored_to": float(idx[cid]["scored_to_s"]),
               "clip_len": float(idx[cid]["clip_len_s"]),
               "window": {k: win.get(k, "") for k in step3.WINDOW_FIELDS},
               "rows": [{**{k: m.get(k, "") for k in step3.MENTION_FIELDS}, "_key": i,
                         "_batch_ok": step3.batch_eligible(m, float(idx[cid]["scored_from_s"]),
                                                           float(idx[cid]["scored_to_s"]))}
                        for i, m in enumerate(rows)],
               "edge_s": step3.EDGE_S, "batch_min_played": step3.BATCH_MIN_PLAYED, "bin_s": step3.BIN_S,
               "version": self._version(rows, win), "transcript": None}
        if st in ("assisted", "assisted-done"):
            out["transcript"] = self._transcript(cid)
        return out

    def _transcript(self, cid):
        pk = []
        cache = self.ldir / "parakeet" / f"{cid}.json"
        if cache.exists():
            c = json.loads(cache.read_text())
            pk = c["words"] if isinstance(c, dict) else c
        yt = []
        p = self._plan[cid]
        cp = self._caps.get(p["broadcast"])
        if cp and cp.exists():
            start = float(p["clip_start"])
            yt = assist.json3_words(cp, start, start + float(p["clip_len_s"]))
        strip = lambda ws: [{"text": w["text"], "start": w["start"], "approx": w.get("t_res") == "segment"} for w in ws]
        return {"parakeet": strip(pk), "youtube": strip(yt)}

    def audio_path(self, cid):
        idx = {r["clip_id"]: r for r in step3._rows(self.adir / "clips_index.csv")}
        self._check_id(cid, idx)
        p = self.adir / "clips" / f"{cid}.wav"
        if not p.exists():
            raise StudioError("clip audio missing — run `clips`", 404)
        return p

    # ------------------------------------------------------------ write API
    def save(self, cid, payload):
        with self.lock:
            idx, wins, ments, rel = self._load()
            self._check_id(cid, idx)
            st = self.stage(cid, idx, wins, rel)
            old_rows = [m for m in ments if m["clip_id"] == cid]
            old_win = wins.get(cid, {})
            if payload.get("version") != self._version(old_rows, old_win):
                raise StudioError("this clip changed on disk since you opened it (another window or a CSV "
                                  "editor?). Reload the clip; your edits were not saved.", 409)
            if st == "not-released":
                raise StudioError("no transcript yet: run `run_step3.py assist` for this tier first", 409)
            blind_stage = st in ("blind", "blind-done")
            confirm_all = bool(payload.get("confirm_all"))
            pw = payload.get("window", {})
            lo_s, hi_s = float(idx[cid]["scored_from_s"]), float(idx[cid]["scored_to_s"])
            nbins = math.ceil(float(idx[cid]["clip_len_s"]) / step3.BIN_S) + 1
            played = None
            bins_out = old_win.get("played_bins", "")
            if not blind_stage:
                sent = str(pw.get("played_bins", "") or "")
                if sent and (len(sent) != nbins or set(sent) - {"0", "1"}):
                    raise StudioError("bad played_bins")
                old = bins_out if len(bins_out) == nbins else "0" * nbins
                new = sent or "0" * nbins
                bins_out = "".join("1" if a == "1" or b == "1" else "0" for a, b in zip(old, new))
                played = step3.played_fraction_from_bins(bins_out, lo_s, hi_s)   # computed here, union of sessions
            if confirm_all:
                if blind_stage:
                    raise StudioError("confirm-all is not available in a blind pass")
                if played is None or played < step3.BATCH_MIN_PLAYED:
                    raise StudioError(f"play the whole scored part first (at least {step3.BATCH_MIN_PLAYED:.0%} "
                                      f"heard; now {0 if played is None else played:.0%})")
            new_rows = []
            seen = set()
            for r in payload.get("rows", []):
                vals = {k: str(r.get(k, "")).strip() for k in EDITABLE}
                key = r.get("_key")
                if key is not None:
                    if not isinstance(key, int) or not 0 <= key < len(old_rows) or key in seen:
                        raise StudioError("bad row key")
                    seen.add(key)
                    base = dict(old_rows[key])
                    base.update(vals)
                    # compared with the ORIGINAL suggestion (immutable `suggested`), not the last save
                    changed = step3.suggestion_changed(base) if base.get("source") else []
                    if base.get("source") and not base.get("suggested"):
                        changed = ["no original-suggestion record"]
                    if not blind_stage:
                        stv = str(r.get("status", "")).strip()
                        if base.get("source"):
                            if stv not in ("", "accept", "correct", "reject", "uncertain", "duplicate"):
                                raise StudioError(f"a suggested row can't have status {stv!r}")
                            if stv == "accept" and changed:
                                raise StudioError("you edited a suggested row; choose 'correct' (or another status) "
                                                  "after listening — 'accept' means it was said exactly as suggested")
                        elif stv != "added":
                            raise StudioError("rows you added yourself always have status 'added'")
                        if stv != old_rows[key].get("status", ""):
                            base["review_action"] = "item" if stv else ""
                        base["status"] = stv
                    new_rows.append(base)
                else:
                    row = {k: "" for k in step3.MENTION_FIELDS}
                    row.update(vals)
                    row["clip_id"] = cid
                    row["status"] = "" if blind_stage else "added"
                    row["review_action"] = "" if blind_stage else "item"
                    new_rows.append(row)
            if not blind_stage:
                lost = [k for k, m in enumerate(old_rows) if m.get("source") and k not in seen]
                if lost:
                    raise StudioError("suggested rows cannot be deleted — mark them reject or duplicate instead")
            n_batch = 0
            for m in new_rows:
                m["clip_id"] = cid
                if blind_stage:
                    m["status"], m["source"], m["review_action"] = "", "", ""
                    if not m.get("confidence"):
                        m["confidence"] = "clear"   # a typed name not marked unsure is a clear hearing
                elif confirm_all and m.get("source") and not m.get("status") and step3.batch_eligible(m, lo_s, hi_s):
                    m["status"], m["review_action"] = "accept", "confirm_all"
                    n_batch += 1
            win = {k: old_win.get(k, "") for k in step3.WINDOW_FIELDS}
            if played is not None:
                win["played_fraction"] = f"{played:.3f}"
                win["played_bins"] = bins_out
            for k in ("content", "audio_quality", "notes"):
                if k in pw:
                    win[k] = str(pw[k]).strip()
            mkey = "assisted_minutes" if (not blind_stage and idx[cid]["blind_first"] == "Y") else "minutes_spent"
            if "minutes" in pw:
                try:
                    mv = float(pw["minutes"])
                except (TypeError, ValueError):
                    mv = float("nan")
                if not math.isfinite(mv) or mv < 0:
                    raise StudioError("minutes must be a finite number >= 0")
                win[mkey] = f"{mv:.1f}"
            kept = new_rows if blind_stage else [m for m in new_rows if m.get("status") in step3.KEEP_STATUS]
            win["any_place_names"] = "Y" if kept else "N"
            fkey = "done" if (blind_stage or idx[cid]["blind_first"] != "Y") else "assisted_done"
            want_finish = bool(payload.get("finish"))
            if want_finish and not blind_stage and (played or 0) < step3.BATCH_MIN_PLAYED:
                raise StudioError(f"listen to the whole blue part before finishing (at least "
                                  f"{step3.BATCH_MIN_PLAYED:.0%}; now {(played or 0):.0%}) — gaps show on the bar")
            if st == "blind-done" and not want_finish:
                want_finish = True   # stays finished until released; edits allowed, the flag is kept
            all_rows = [m for m in ments if m["clip_id"] != cid] + new_rows
            wins_out = {**wins, cid: win}
            problems = self._validate(cid, wins_out, all_rows, fkey, want_finish)
            finished = want_finish and not problems
            win[fkey] = "Y" if finished else ""
            if blind_stage and not finished and st == "blind-done" and problems:
                win["done"] = ""   # a released-not-yet clip with new problems goes back to in-progress
            self._write(wins_out, all_rows)
            return {"saved": True, "finished": finished, "problems": problems, "batch_accepted": n_batch,
                    "clip": self.clip(cid)}

    def _validate(self, cid, wins, rows, fkey, finish):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            shutil.copy(self.adir / "clips_index.csv", td / "clips_index.csv")
            w = dict(wins)
            w[cid] = {**w[cid], fkey: "Y" if finish else ""}
            step3._rewrite(td / "windows.csv", step3.WINDOW_FIELDS, list(w.values()))
            step3._rewrite(td / "mentions.csv", step3.MENTION_FIELDS, rows)
            res = step3.check_labels(td, self.ldir / "release_log.jsonl")
        return [p for p in res["problems"] if cid in p]

    def _write(self, wins, rows):
        bdir = self.adir / ".backups"
        bdir.mkdir(exist_ok=True)
        ts = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
        for name in ("windows.csv", "mentions.csv"):
            shutil.copy(self.adir / name, bdir / f"{ts}_{name}")
        olds = sorted(bdir.glob("*.csv"))
        for p in olds[:-MAX_BACKUPS]:
            p.unlink()
        order = [r["clip_id"] for r in step3._rows(self.adir / "windows.csv")]
        for name, fields, data in (("windows.csv", step3.WINDOW_FIELDS, [wins[c] for c in order if c in wins]),
                                   ("mentions.csv", step3.MENTION_FIELDS, rows)):
            tmp = self.adir / f".{name}.tmp"
            step3._rewrite(tmp, fields, data)
            os.replace(tmp, self.adir / name)

    def release(self, cid):
        with self.lock:
            idx, wins, ments, rel = self._load()
            self._check_id(cid, idx)
            if self.stage(cid, idx, wins, rel) != "blind-done":
                raise StudioError("only a finished blind pass can be released", 409)
            if self.release_fn is None:
                raise StudioError("release is not available", 500)
            info = self.release_fn(cid)
        return {"released": True, "info": {k: info.get(k) for k in ("released", "draft_rows")} if info else {},
                "clip": self.clip(cid)}


# ---------------------------------------------------------------- HTTP
def make_handler(studio: Studio):
    page = (Path(__file__).with_name("studio.html")).read_text(encoding="utf-8")

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def _guard(self, fn):
            try:
                return fn()
            except StudioError as e:
                self._json({"error": str(e)}, e.code)
            except Exception as e:  # noqa: BLE001
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                b = page.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            elif u.path == "/api/state":
                self._guard(lambda: self._json(studio.state()))
            elif u.path == "/api/clip":
                cid = parse_qs(u.query).get("id", [""])[0]
                self._guard(lambda: self._json(studio.clip(cid)))
            elif u.path == "/audio":
                cid = parse_qs(u.query).get("id", [""])[0]
                self._guard(lambda: self._audio(studio.audio_path(cid)))
            else:
                self._json({"error": "not found"}, 404)

        def _audio(self, p: Path):
            size = p.stat().st_size
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            with open(p, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_POST(self):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n > 2_000_000:
                return self._json({"error": "request too large"}, 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "bad json"}, 400)
            cid = parse_qs(u.query).get("id", [""])[0]
            if u.path == "/api/save":
                self._guard(lambda: self._json(studio.save(cid, body)))
            elif u.path == "/api/release":
                self._guard(lambda: self._json(studio.release(cid)))
            else:
                self._json({"error": "not found"}, 404)

    return H


def serve(studio: Studio, port: int = 8765, open_browser: bool = True):
    print(f"Studio shows clips up to tier {studio.max_tier} (0 = practice only).")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), make_handler(studio))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Annotation Studio running at {url}  (Ctrl+C to stop; your work is saved on every Save)")
    if open_browser:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
