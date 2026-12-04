"""Summarize YouTube caption files WITHOUT printing their text (keeps copyrighted text local).

For each .json3 file reports: track type (auto 'en-orig' vs translated 'en'), number of caption
events and word segments, how many segments carry their own word timing (tOffsetMs), the time span
covered, and total words. Optionally compares the caption words with the Sherman-Morris DOCX
transcript (similarity ratio only) and counts a few known place names / garbles in both.

Usage (on your Mac, from gate1_feasibility/):
  python3 tools/caption_summary.py data/captions/*.json3 --docx path/to/Transcript.docx
Output is numbers only; it is safe to paste the output into the chat.
"""
from __future__ import annotations
import argparse, difflib, json, re, sys, zipfile
from pathlib import Path

PROBES = ["amite", "a mitt", "a mid", "walthall", "waffle", "gillsburg", "gil's burg",
          "dickson", "dixon", "forrest", "osyka", "tylertown", "humphreys", "cheatham"]


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def load_json3(p: Path) -> dict:
    d = json.loads(p.read_text(encoding="utf-8"))
    ev = [e for e in d.get("events", []) if e.get("segs")]
    segs = [s for e in ev for s in e["segs"] if s.get("utf8", "").strip()]
    timed = [s for s in segs if "tOffsetMs" in s]
    starts = [e.get("tStartMs", 0) for e in ev]
    ends = [e.get("tStartMs", 0) + e.get("dDurationMs", 0) for e in ev]
    text = " ".join(s["utf8"] for s in segs)
    w = words(text)
    multiword = sum(1 for s in segs if len(words(s["utf8"])) > 1)
    return {"file": p.name, "events": len(ev), "segments": len(segs),
            "segments_with_word_timing": len(timed),
            "segments_with_multiple_words": multiword,
            "span_s": [round(min(starts) / 1000, 1) if starts else None, round(max(ends) / 1000, 1) if ends else None],
            "words": len(w), "_w": w, "_text": " ".join(w)}


def load_docx_words(p: Path) -> list[str]:
    with zipfile.ZipFile(p) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
    lines = ["".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", para, flags=re.S)) for para in paras]
    # drop timestamp-only lines like 12:34 or 1:02:03
    lines = [l for l in lines if not re.fullmatch(r"\s*\d{1,3}:\d{2}(:\d{2})?\s*", l)]
    return words(" ".join(lines))


def probe_counts(text: str) -> dict:
    return {k: text.count(k) for k in PROBES if text.count(k)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("json3", nargs="+", type=Path)
    ap.add_argument("--docx", type=Path, action="append", default=[],
                    help="Sherman-Morris transcript(s); similarity is computed against each")
    a = ap.parse_args()
    docs = {d.name: load_docx_words(d) for d in a.docx}
    for p in a.json3:
        s = load_json3(p)
        w, text = s.pop("_w"), s.pop("_text")
        s["track"] = "auto-original (en-orig)" if ".en-orig." in p.name else ("auto/translated (en)" if ".en." in p.name else "other")
        s["word_timing_fraction"] = round(s["segments_with_word_timing"] / max(1, s["segments"]), 3)
        s["probe_counts"] = probe_counts(text)
        for name, dw in docs.items():
            sm = difflib.SequenceMatcher(None, w, dw, autojunk=False)
            s[f"similarity_to::{name}"] = round(sm.ratio(), 3)
        print(json.dumps(s, indent=1))
    for name, dw in docs.items():
        print(json.dumps({"docx": name, "words": len(dw), "probe_counts": probe_counts(" ".join(dw))}, indent=1))


if __name__ == "__main__":
    sys.exit(main())
