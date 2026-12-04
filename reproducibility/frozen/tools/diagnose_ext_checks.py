"""POST-HOC diagnostic for word/text check failures in extension runs. Not part of the frozen extension code
(run_ext.py / EXTENSION_PROTOCOL.md are untouched; this file is not in the extension freeze).

Prints STRUCTURE ONLY (counts, positions, booleans, times) — never transcript words or names.

  python3 tools/diagnose_ext_checks.py                 # reads ext/runs/manifest.json + run rows; no decoding
  python3 tools/diagnose_ext_checks.py --redecode      # ALSO re-runs the identical, deterministic transcribe() call
                                                       # on ONLY the failing windows and prints per-segment structure
  python3 tools/diagnose_ext_checks.py --amended       # re-runs ONLY the failing windows through Amendment 1
                                                       # (rx.std_postprocess + rx.output_checks); for any segment that
                                                       # still fails, prints the SHAPE of the differing tokens
                                                       # (letters->a, digits->9, punctuation kept), never the words
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_ext as rx  # noqa: E402
from gate1 import assist, step4score as sc  # noqa: E402


def structure(row: dict) -> dict:
    words = row["words"]
    wt = assist.norm_tokens("".join(w.get("word", "") for w in words))
    tt = assist.norm_tokens(row["text"])
    ops = [(op, i2 - i1, j2 - j1, round(i1 / max(1, len(tt)), 2)) for op, i1, i2, j1, j2 in
           difflib.SequenceMatcher(a=tt, b=wt, autojunk=False).get_opcodes() if op != "equal"]
    starts = [float(w["start"]) for w in words]
    segs = row.get("segments") or []
    bad_segs = [{"seg": i, **{k: x[k] for k in ("start", "end", "temperature", "avg_logprob", "untimed_text_tokens",
                                                "words_not_in_text") if k in x}}
                for i, x in enumerate(segs) if not x.get("match", True)]
    late = [{"word_index": i, "start": float(w["start"]), "end": float(w["end"])} for i, w in enumerate(words)
            if not (0.0 <= float(w["start"]) <= float(w["end"]) <= 30.02)]
    inv = [{"word_index": i + 1, "prev_start": float(a["start"]), "start": float(b["start"])}
           for i, (a, b) in enumerate(zip(words, words[1:])) if float(b["start"]) < float(a["start"])]
    return {"checks_as_run": rx.output_checks(row), "global_text_check": sc.words_check(row["text"], words),
            "n_kept_segments": len(segs), "segments_t0": sum(x.get("temperature", 0) == 0 for x in segs),
            "mismatching_segments": bad_segs, "out_of_range_word_times": late[:5], "start_inversions_detail": inv[:5],
            "segments_beyond_audio": row.get("segments_beyond_audio"),
            "n_segments": row.get("n_segments"), "segments_fallback": row.get("segments_fallback"),
            "max_temperature": row.get("max_temperature"), "min_segment_avg_logprob": row.get("avg_logprob"),
            "text_tokens": len(tt), "word_tokens": len(wt),
            "diff_ops(op, text_tokens, word_tokens, rel_position_in_text)": ops,
            "max_word_end": max((float(w["end"]) for w in words), default=None),
            "words_end_after_30.02s": sum(float(w["end"]) > 30.02 for w in words),
            "start_inversions": sum(b < a for a, b in zip(starts, starts[1:])),
            "start_gt_end": sum(float(w["start"]) > float(w["end"]) for w in words)}


def shape(tok: str) -> str:
    return "".join("a" if c.isalpha() else "9" if c.isdigit() else c for c in tok)


def amended(wav: Path, prompt: str, lock: dict) -> list[dict]:
    """Amendment 1 on one window: same transcribe() call as StdEngine, then rx.std_postprocess / rx.output_checks."""
    import mlx.core as mx
    import mlx_whisper
    eng = rx.StdEngine(lock)
    mx.random.seed(rx.SEED)
    res = mlx_whisper.transcribe(str(wav), path_or_hf_repo=eng.path, language="en", word_timestamps=True,
                                 initial_prompt=prompt if prompt.strip() else None, verbose=None)
    out = rx.std_postprocess(res)
    lines = [{"amended_checks": rx.output_checks(out), "kept_segments": out["n_segments"],
              "segments_beyond_audio": out["segments_beyond_audio"],
              "beyond_audio_text_tokens": out["beyond_audio_text_tokens"],
              "nan_logprob_segments": out["nan_logprob_segments"], "avg_logprob_used_by_G1": out["avg_logprob"],
              "inconsistent_fallback_segments": out["inconsistent_fallback_segments"],
              "inconsistent_t0_segments": sum(not x["match"] and x["temperature"] == 0 for x in out["segments"]),
              "untimed_text_tokens": out["untimed_text_tokens"], "words_not_in_text": out["words_not_in_text"],
              "words_scored": len(out["words"]), "words_in_sensitivity": len(out["words_consistent"])}]
    keep = [s for s in res.get("segments", []) if float(s["start"]) < rx.r4.WINDOW_S]
    for i, (s, info) in enumerate(zip(keep, out["segments"])):
        if info["match"]:
            continue
        tt = assist.norm_tokens(s.get("text", ""))
        wt = assist.norm_tokens("".join(w["word"] for w in s.get("words", [])))
        ops = [{"op": op, "text_shapes": [shape(x) for x in tt[i1:i2]], "word_shapes": [shape(x) for x in wt[j1:j2]],
                "rel_pos": round(i1 / max(1, len(tt)), 2)}
               for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=tt, b=wt, autojunk=False).get_opcodes()
               if op != "equal"]
        raw_words = [shape(w["word"]) for w in s.get("words", [])]
        lines.append({"failing_kept_segment": i, "start": info["start"], "end": info["end"],
                      "temperature": info["temperature"], "text_tokens": len(tt), "word_tokens": len(wt),
                      "n_word_objects": len(s.get("words", [])), "token_ids": len(s.get("tokens", [])),
                      "diff": ops, "raw_word_shapes": raw_words, "raw_text_shape": shape(s.get("text", ""))})
    return lines


def redecode(wav: Path, prompt: str, lock: dict) -> list[dict]:
    """The same call as StdEngine.transcribe_full (same seed, same arguments), returning per-segment structure."""
    import mlx.core as mx
    import mlx_whisper
    eng = rx.StdEngine(lock)
    mx.random.seed(rx.SEED)
    res = mlx_whisper.transcribe(str(wav), path_or_hf_repo=eng.path, language="en", word_timestamps=True,
                                 initial_prompt=prompt if prompt.strip() else None, verbose=None)
    segs = res.get("segments", [])
    joined_seg_text = assist.norm_tokens("".join(s.get("text", "") for s in segs))
    out = [{"seg": i, "start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2),
            "zero_length": float(s["start"]) == float(s["end"]), "text_tokens": len(assist.norm_tokens(s["text"])),
            "n_words": len(s.get("words", [])), "temperature": s.get("temperature"),
            "avg_logprob": round(float(s.get("avg_logprob", 0)), 3),
            "compression_ratio": round(float(s.get("compression_ratio", 0)), 2),
            "no_speech_prob": round(float(s.get("no_speech_prob", 0)), 3)} for i, s in enumerate(segs)]
    out.append({"result_text_equals_joined_segment_texts": joined_seg_text == assist.norm_tokens(res["text"]),
                "result_text_tokens": len(assist.norm_tokens(res["text"])),
                "joined_segment_text_tokens": len(joined_seg_text)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--redecode", action="store_true")
    ap.add_argument("--amended", action="store_true")
    ap.add_argument("--runs", default=str(rx.EXT / "runs"), help="runs folder (e.g. ext/superseded_A1/runs)")
    a = ap.parse_args()
    edir = Path(a.runs)
    man = json.loads((edir / "manifest.json").read_text())
    hashes = json.loads(rx.r4.HASHES.read_text())
    lock = json.loads(Path(rx.S4 / "engine_lock.json").read_text()) if (a.redecode or a.amended) else None
    print("POST-HOC: word/text check failures in extension runs (structure only, no transcript text)\n")
    for f, m in man["files"].items():
        fails = m.get("check_failures") or []
        print(f"{f}: rows {m['rows']}, failures {len(fails)}")
        if not fails:
            continue
        rows = {f"{r['broadcast']}/{r['window_index']}": r
                for r in (json.loads(x) for x in (edir / f).read_text().splitlines())}
        for fl in fails:
            w = fl["window"]
            print(f"  window {w}: {json.dumps(structure(rows[w]))}")
            if a.redecode or a.amended:
                b, i = w.rsplit("/", 1)
                wav, _ = rx.window_wav((b, int(i)), hashes)
                for s in (amended if a.amended else redecode)(wav, rows[w]["prompt"], lock):
                    print(f"      {json.dumps(s)}")


if __name__ == "__main__":
    main()
