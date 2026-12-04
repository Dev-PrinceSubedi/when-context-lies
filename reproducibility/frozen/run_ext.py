"""Extension experiments, POST-HOC: motivated by the frozen Step 4 results (see docs/EXTENSION_PROTOCOL.md).

The original freeze, reference, runs, scores and analysis are only READ here; nothing under data/step4/{runs,scores,
analysis,cache} or any frozen file is changed. Everything new goes to data/step4/ext/.

  python3 run_ext.py --config config.yaml mech              # E1 mechanism statistics (no new inference)
  python3 run_ext.py --config config.yaml std-probe         # E2 decoders on the SYNTHETIC probe audio only
  python3 run_ext.py --config config.yaml protocol-freeze   # hash protocol + this code (once, before inference)
  python3 run_ext.py --config config.yaml standard          # E2a mlx_whisper.transcribe defaults (3 policies)
  python3 run_ext.py --config config.yaml fallback          # E2b single-pass decoder + temperature fallback
  python3 run_ext.py --config config.yaml irrelevant        # E3 mismatched-geography names, matched length
  python3 run_ext.py --config config.yaml dosage            # E5 first 5 / 10 / 20 active names
  python3 run_ext.py --config config.yaml format            # E6 same names in one fixed sentence
  python3 run_ext.py --config config.yaml analyze           # scoring + pre-specified contrasts + bootstrap
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import random
import sys
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml

import run_step4 as r4
from gate1 import policies as pol, step3, step4score as sc, step5, whisper_mlx as wm

S4 = r4.S4
EXT = S4 / "ext"
PROTOCOL = Path("docs/EXTENSION_PROTOCOL.md")
EXT_CODE = ["run_ext.py", "docs/EXTENSION_PROTOCOL.md"]
SEED = 20261201
TEMPS = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
LOGPROB_THR, CR_THR, NOSPEECH_THR = -1.0, 2.4, 0.6        # Whisper's published defaults; never tuned here
PROMPTED, ACCUM = "active_only", "accumulate_60m"
DOSES = (5, 10, 20)
NL_TEMPLATE = "Live tornado coverage. Tornado warnings are in effect for {names}."
# every extension run, the experiment it belongs to, and the frozen policy whose windows/prompts it starts from
RUNS = {"none_d2": "E2a", "active_only_d2": "E2a", "accumulate_60m_d2": "E2a",
        "none_fb": "E2b", "active_only_fb": "E2b", "accumulate_60m_fb": "E2b",
        "irrelevant_d0": "E3",
        **{f"dose{k}_d0": "E5" for k in DOSES},
        "nl_d0": "E6"}


# ---------------------------------------------------------------- helpers
def compression_ratio(text: str) -> float:
    b = text.encode("utf-8")
    return len(b) / len(zlib.compress(b)) if b else 0.0


def needs_fallback(text: str, avg_logprob: float, no_speech_prob: float) -> bool:
    """Whisper's own rule (transcribe.decode_with_fallback): retry if compression ratio > 2.4 or average log-prob
    < -1.0, except when the window looks like silence (no-speech prob > 0.6 and log-prob < -1.0)."""
    bad = compression_ratio(text) > CR_THR or avg_logprob < LOGPROB_THR
    if no_speech_prob > NOSPEECH_THR and avg_logprob < LOGPROB_THR:
        bad = False
    return bad


def frozen_runs(s3) -> dict:
    """Frozen runs, verified against the frozen manifest and freeze (read-only)."""
    return r4.load_runs(s3, check_freeze=True)


def tier1_keys(runs) -> list:
    return sorted(runs["none"])


def last_word_end(r) -> float:
    return max((float(w["end"]) for w in r["words"]), default=0.0)


def largest_gap(r) -> float:
    ws = r["words"]
    if not ws:
        return r4.WINDOW_S
    gaps = [float(b["start"]) - float(a["end"]) for a, b in zip(ws, ws[1:])]
    return max([float(ws[0]["start"]), r4.WINDOW_S - float(ws[-1]["end"])] + gaps)


def ext_vocab(cfg, s3, get_events=r4.default_events):
    return sc.build_vocab(Path(s3.get("gazetteer", "data/step3/gazetteer.csv")), r4.warning_names(cfg, get_events),
                          step3._rows(Path(s3.get("reference_dir", "data/step3/reference_v1")) / "mentions.csv"))


def window_wav(k, hashes) -> tuple[Path, str]:
    wav = S4 / "audio" / k[0] / f"w{k[1]:04d}.wav"
    h = step3.sha256(wav)
    if h != hashes[f"{k[0]}/{k[1]}"]:
        raise SystemExit(f"{wav} changed since the audio check")
    return wav, h


def contiguous_copy(words: list[dict], names: list[str], n: int = 3) -> bool:
    """True if >= n CONSECUTIVE prompt names appear in the output as one contiguous token run, in prompt order,
    with nothing between them except list separators ("," and "and"). This is literal list copying."""
    stream = [t for w in words for t in sc.assist.norm_tokens(w["word"]) if t != "and"]
    toks = [sc.assist.norm_tokens(x) for x in names]
    for i in range(len(toks) - n + 1):
        pat = [t for x in toks[i:i + n] for t in x]
        if pat and any(stream[j:j + len(pat)] == pat for j in range(len(stream) - len(pat) + 1)):
            return True
    return False


def clip_hashes(s3) -> dict:
    """Frozen hashes of the annotated clips (data/step3/private/clip_audio_sha256.json, bound by the audio check)."""
    p = Path(s3.get("plan_dir", "data/step3/private")) / "clip_audio_sha256.json"
    return json.loads(p.read_text()) if p.exists() else {}


def parakeet_words(s3, plan_row, hashes: dict | None = None) -> tuple[list | None, str, dict | None]:
    """Independent ASR (Parakeet, Step 3 cache) word onsets in WINDOW time [0, 30).
    Used only if the cache records the SAME clip audio (sha256) as the frozen clip hash; otherwise excluded.
    Returns (onsets or None, status, cache meta)."""
    p = Path(s3.get("local_dir", "data/step3/local")) / "parakeet" / f"{plan_row['clip_id']}.json"
    if not p.exists():
        return None, "missing", None
    c = json.loads(p.read_text())
    meta = c.get("meta") if isinstance(c, dict) else None
    if not meta or not meta.get("wav_sha256"):
        return None, "no_provenance", meta
    if hashes is not None and meta["wav_sha256"] != hashes.get(plan_row["clip_id"]):
        return None, "hash_mismatch", meta
    pre = float(plan_row["pad_pre_s"])
    return ([float(w["start"]) - pre for w in c.get("words", []) if 0.0 <= float(w["start"]) - pre < r4.WINDOW_S],
            "ok", meta)


def uncovered(onsets: list[float], whisper_words: list[dict], tol: float = 0.5) -> int:
    """Independent-ASR words with no Whisper word within +-0.5 s: speech Whisper left untranscribed (a proxy)."""
    spans = [(float(w["start"]) - tol, float(w["end"]) + tol) for w in whisper_words]
    return sum(not any(a <= t <= b for a, b in spans) for t in onsets)


# ---------------------------------------------------------------- E1 mechanism (descriptive, no inference)
def cmd_mech(cfg, s3, get_events=r4.default_events) -> int:
    vocab = ext_vocab(cfg, s3, get_events)
    runs = frozen_runs(s3)
    plan, _ = r4._plan(s3)
    prow = {(r["broadcast"], int(r["window_index"])): r for r in plan if r["tier"] == "1"}
    sdir = S4 / "scores"
    ent = step3._rows(sdir / "window_entity.csv")
    t1 = tier1_keys(runs)
    unsup_w = defaultdict(lambda: defaultdict(int))
    for e in ent:
        if e["dont_care"] not in ("True", "true", "1"):
            unsup_w[e["policy"]][(e["broadcast"], int(e["window_index"]))] += int(e["unsupported"])
    ch = clip_hashes(s3)
    pk_all = {k: parakeet_words(s3, prow[k], ch) for k in t1}
    pk = {k: v[0] for k, v in pk_all.items()}
    pk_ok = [k for k in t1 if pk[k] is not None]
    status = defaultdict(int)
    for v in pk_all.values():
        status[v[1]] += 1
    models = sorted({f"{v[2].get('model')} {v[2].get('package')}" for v in pk_all.values() if v[1] == "ok"})
    out = {"note": "POST-HOC descriptive; proxies, not verified word deletions", "policies": {},
           "parakeet_windows": len(pk_ok), "parakeet_status": dict(status), "parakeet_models": models}
    print(f"E1 MECHANISM (post-hoc, descriptive; {len(t1)} tier-1 windows; aggregates only; proxies, not verified "
          f"deletions)\nindependent-ASR coverage proxy: Parakeet cache verified against the frozen clip hashes in "
          f"{len(pk_ok)}/{len(t1)} windows {dict(status)}; model {models}\n")
    print("policy          words ratio_med early>=5s gap>=5s consec_prompted>=3 contiguous_copy>=3 "
          "top10%_unsup  uncovered_parakeet_words")
    for p in pol.ALL_POLICIES:
        rr = {k: runs[p][k] for k in t1}
        ratios = sorted(len(rr[k]["words"]) / max(1, len(runs["none"][k]["words"])) for k in t1)
        early = sum(last_word_end(runs["none"][k]) - last_word_end(rr[k]) >= 5.0 for k in t1)
        gaps = sum(largest_gap(rr[k]) >= 5.0 for k in t1)
        consec = copy = 0
        for k in t1:
            used = {sc.key(n) for n in rr[k]["names_used"]}
            best = cur = 0
            for h in sc.extract(rr[k]["words"], vocab):
                cur = cur + 1 if h["key"] in used else 0
                best = max(best, cur)
            consec += best >= 3
            copy += contiguous_copy(rr[k]["words"], rr[k]["names_used"])
        u = sorted(unsup_w[p].values(), reverse=True)
        top = sum(u[:max(1, len(t1) // 10)]) / sum(u) if sum(u) else 0.0
        n_pk = sum(len(pk[k]) for k in pk_ok)
        unc = sum(uncovered(pk[k], rr[k]["words"]) for k in pk_ok)
        o = {"words_per_window": sum(len(rr[k]["words"]) for k in t1) / len(t1),
             "median_word_ratio_to_none": ratios[len(ratios) // 2], "stops_ge5s_before_none": early,
             "windows_gap_ge5s": gaps, "consecutive_prompted_entities_ge3": consec,
             "contiguous_list_copy_ge3": copy, "top10pct_windows_share_of_unsupported": round(top, 3),
             "parakeet_words": n_pk, "parakeet_words_uncovered": unc,
             "uncovered_share": round(unc / n_pk, 4) if n_pk else None}
        out["policies"][p] = o
        print(f"  {p:15s}{o['words_per_window']:5.1f} {o['median_word_ratio_to_none']:9.2f} {early:9d} {gaps:7d}"
              f" {consec:18d} {copy:18d} {top:12.2f}  {unc}/{n_pk} = {o['uncovered_share']}")
    win = {(r["policy"], r["broadcast"], int(r["window_index"])): r for r in step3._rows(sdir / "window_policy.csv")}
    out["by_recording"] = {}
    print("\nby recording (unweighted): recall none / active_only | unsupported none / active_only")
    for rec in sorted({k[0] for k in t1}):
        ks = [k for k in t1 if k[0] == rec]

        def t(p, f):
            return sum(int(win[(p, b, k)][f]) for b, k in ks)
        ref = t("none", "ref")
        d = {"windows": len(ks), "ref": ref, "recall_none": t("none", "matched") / ref if ref else None,
             "recall_active": t(PROMPTED, "matched") / ref if ref else None,
             "unsup_none": t("none", "unsupported"), "unsup_active": t(PROMPTED, "unsupported")}
        out["by_recording"][rec] = d
        print(f"  {rec:22s} n={len(ks):3d} ref={ref:3d}  {d['recall_none'] or 0:.3f} / {d['recall_active'] or 0:.3f} | "
              f"{d['unsup_none']} / {d['unsup_active']}")
    EXT.mkdir(parents=True, exist_ok=True)
    (EXT / "mechanism.json").write_text(json.dumps(out, indent=1))
    return 0


# ---------------------------------------------------------------- engines
NAN_LOGPROB = -99.0     # Amendment 1: a segment whose average log-prob is NaN (no scored tokens) counts as degenerate


def _seg_logprob(s) -> float:
    v = float(s.get("avg_logprob", 0.0))
    return NAN_LOGPROB if v != v else v


def std_postprocess(res: dict, window_s: float = r4.WINDOW_S) -> dict:
    """Amendment 1 (written after the 2 none_d2 check failures were diagnosed, BEFORE any E2a outcome was seen).
    transcribe() can keep decoding past the end of the 30 s audio at temperature 1.0 and returns segments that start
    at or after 30 s (beyond the audio, no word timestamps). Those segments are excluded and reported; text, words and
    segment statistics use only segments that start inside the audio. The word/text check is done per segment (each
    kept segment's words must spell its own text), which removes artefacts from joining words across segment
    boundaries. Raw outputs of the superseded decoder version are preserved, not overwritten."""
    segs = res.get("segments", [])
    keep = [s for s in segs if float(s["start"]) < window_s]
    drop = [s for s in segs if float(s["start"]) >= window_s]
    words = [{"word": w["word"], "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
             for s in keep for w in s.get("words", [])]
    seg_info = []
    for s in keep:
        tt = sc.assist.norm_tokens(s.get("text", ""))
        wt = sc.assist.norm_tokens("".join(w["word"] for w in s.get("words", [])))
        ops = difflib.SequenceMatcher(a=tt, b=wt, autojunk=False).get_opcodes()
        seg_info.append({"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2),
                         "temperature": float(s.get("temperature", 0.0)), "avg_logprob": round(_seg_logprob(s), 4),
                         "match": tt == wt,
                         "untimed_text_tokens": sum(i2 - i1 for op, i1, i2, j1, j2 in ops if op in ("delete", "replace")),
                         "words_not_in_text": sum(j2 - j1 for op, i1, i2, j1, j2 in ops if op in ("insert", "replace"))})
    # Amendment 2: words of segments whose words do not spell their own text (only tolerated at t > 0, see
    # output_checks) are kept in `words` (scored, as in the frozen convention) and removed in `words_consistent`
    # (sensitivity analysis)
    words_consistent = [{"word": w["word"], "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                        for s, i in zip(keep, seg_info) if i["match"] for w in s.get("words", [])]
    lp = min((_seg_logprob(s) for s in keep), default=0.0)
    return {"text": "".join(s.get("text", "") for s in keep).strip(), "words": words, "n_segments": len(keep),
            "n_tokens": sum(len(s.get("tokens", [])) for s in keep),
            "segments_fallback": sum(float(s.get("temperature", 0.0)) > 0 for s in keep),
            "max_temperature": max((float(s.get("temperature", 0.0)) for s in keep), default=0.0),
            "nan_logprob_segments": sum(float(s.get("avg_logprob", 0.0)) != float(s.get("avg_logprob", 0.0))
                                        for s in keep),
            "segments_beyond_audio": len(drop),
            "beyond_audio_text_tokens": sum(len(sc.assist.norm_tokens(s.get("text", ""))) for s in drop),
            "segments": seg_info, "words_consistent": words_consistent,
            "inconsistent_fallback_segments": sum(not i["match"] for i in seg_info),
            "untimed_text_tokens": sum(i["untimed_text_tokens"] for i in seg_info),
            "words_not_in_text": sum(i["words_not_in_text"] for i in seg_info),
            "min_segment_avg_logprob": lp, "avg_logprob": lp}


def output_checks(r: dict) -> dict:
    """Word/text integrity. Rows that carry per-segment info (transcribe() outputs, d2) are checked per segment:
    Amendment 1 — every kept segment decoded at temperature 0 must have words that spell its own text.
    Amendment 2 — disagreement is tolerated ONLY in segments decoded at temperature > 0 (Whisper's fallback), where
    transcribe() misassigns words to segments after zero-length segments; it is reported, never repaired, and a
    sensitivity analysis drops the words of those segments. Any t = 0 disagreement still fails (and stops the run)."""
    c = sc.words_check(r["text"], r["words"])
    if "segments" in r:
        c["words_match_text"] = all(s["match"] or s["temperature"] > 0 for s in r["segments"])
    return c


class StdEngine:
    """E2a: mlx_whisper.transcribe() as a practitioner calls it: temperature fallback (0, 0.2, ..., 1.0), compression
    ratio 2.4, log-prob -1.0, no-speech 0.6, condition_on_previous_text True (defaults), word timestamps, language en,
    initial_prompt = the policy's frozen prompt. Changes fallback AND segmentation (a decoder robustness comparison,
    not an isolated fallback ablation). Sampling at t > 0 is reproducible via a fixed seed per call."""

    def __init__(self, lock: dict):
        import mlx.core as mx
        from mlx_whisper.tokenizer import get_tokenizer
        from mlx_whisper.transcribe import ModelHolder
        self.lock, self.path = lock, wm.verified_snapshot(lock)
        model = ModelHolder.get_model(self.path, mx.float16)
        self.tokenizer = get_tokenizer(model.is_multilingual, num_languages=model.num_languages, language="en",
                                       task="transcribe")

    def provenance(self) -> dict:
        return {**wm.engine_provenance(self.lock), "decoder": "mlx_transcribe_defaults_v3_amendment2",
                "decode": {"language": "en", "word_timestamps": True, "defaults": "mlx_whisper 0.4.3"}, "seed": SEED}

    def transcribe_full(self, wav, prompt: str) -> dict:
        import mlx.core as mx
        import mlx_whisper
        mx.random.seed(SEED)
        res = mlx_whisper.transcribe(str(wav), path_or_hf_repo=self.path, language="en", word_timestamps=True,
                                     initial_prompt=prompt if prompt.strip() else None, verbose=None)
        return std_postprocess(res)


class FallbackEngine(wm.Engine):
    """E2b: the frozen single-pass decoder (one pass, whole 30 s window, unfinished tail kept) with Whisper's
    temperature fallback added and nothing else changed: decode at t = 0; if compression ratio > 2.4 or average
    log-prob < -1.0 (and not 'no speech': no-speech prob > 0.6 with log-prob < -1.0), decode again at the next
    temperature; keep the last attempt. One sample per temperature (best_of=None, as in mlx_whisper.transcribe()
    called from Python). Seeded per attempt. Isolates fallback from segmentation."""

    def provenance(self) -> dict:
        return {**wm.engine_provenance(self.lock), "decoder": "single_pass_fallback_v1", "temps": list(TEMPS),
                "thresholds": [LOGPROB_THR, CR_THR, NOSPEECH_THR], "seed": SEED}

    def transcribe_full(self, wav, prompt: str) -> dict:
        import mlx.core as mx
        from mlx_whisper.audio import N_FRAMES, N_SAMPLES, HOP_LENGTH, SAMPLE_RATE, load_audio, \
            log_mel_spectrogram, pad_or_trim
        from mlx_whisper.decoding import DecodingOptions
        from mlx_whisper.timing import add_word_timestamps
        tok = self.tokenizer
        mel = log_mel_spectrogram(load_audio(str(wav)), n_mels=self.model.dims.n_mels, padding=N_SAMPLES)
        n = min(N_FRAMES, mel.shape[-2] - N_FRAMES)
        seg = pad_or_trim(mel[:n], N_FRAMES, axis=-2).astype(mx.float16)
        attempts = 0
        for t in TEMPS:
            mx.random.seed(SEED + attempts)
            attempts += 1
            res = self.model.decode(seg, DecodingOptions(task="transcribe", language="en", temperature=t,
                                                         prompt=prompt if prompt.strip() else None, fp16=True,
                                                         without_timestamps=False))
            text = tok.decode([int(x) for x in res.tokens if int(x) < tok.eot]).strip()
            lp, ns = float(res.avg_logprob), float(res.no_speech_prob)
            if attempts == 1:
                t0_text = text
            if not needs_fallback(text, lp, ns):
                break
        tokens = [int(x) for x in res.tokens]
        segs = wm.segments_from_tokens(tokens, tok.timestamp_begin, tok.eot, n * HOP_LENGTH / SAMPLE_RATE)
        if segs:
            add_word_timestamps(segments=segs, model=self.model, tokenizer=tok, mel=seg, num_frames=n,
                                last_speech_timestamp=0.0)
        words = [{"word": w["word"], "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                 for s_ in segs for w in s_.get("words", [])]
        return {"text": text, "words": words, "n_segments": len(segs), "n_tokens": len(tokens),
                "avg_logprob": round(lp, 4), "no_speech_prob": round(ns, 4), "attempts": attempts,
                "final_temperature": t, "t0_text": t0_text}


def cmd_std_probe(s3) -> int:
    """Synthetic `say` audio from the Step 4 probe only. Both new decoders: run twice, same output, words == text."""
    wav = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe" / "probe.wav"
    if not wav.exists():
        raise SystemExit(f"{wav} missing (the Step 4 probe audio)")
    lock = json.loads(Path(s3.get("engine_lock", S4 / "engine_lock.json")).read_text())
    frozen_probe = json.loads((wav.parent / "probe.json").read_text())["runs"]
    ok = True
    for name, cls in (("standard", StdEngine), ("fallback", FallbackEngine)):
        eng = cls(lock)
        # exactly the frozen probe's prompts: none, and the 9 real names through the same 223-token builder
        for label, prompt in (("none", ""), ("short", wm.build_prompt(r4.PROBE_NAMES[:9], eng.tokenizer)["prompt"])):
            a, b = eng.transcribe_full(wav, prompt), eng.transcribe_full(wav, prompt)
            chk = sc.words_check(a["text"], a["words"])
            good = a == b and all(chk.values()) and len(a["words"]) > 20
            line = f"[{name}, {label}] identical={a == b} {chk} words={len(a['words'])}"
            if name == "fallback":       # t = 0 passes on clean speech, so this IS the frozen single-pass decode
                same = (a["attempts"] == 1 and a["text"] == frozen_probe[label]["text"]
                        and a["words"] == frozen_probe[label]["words"])
                good &= same
                line += f" attempts={a['attempts']} reproduces_frozen_probe={same}"
            else:
                line += f" segments_fallback={a['segments_fallback']}"
            ok &= good
            print(f"{line}\n   {a['text']}")
    print("EXT PROBE OK" if ok else "EXT PROBE FAILED — send this to Claude")
    return 0 if ok else 1


# ---------------------------------------------------------------- protocol freeze
def ext_inputs(cfg_path, s3, cfg) -> dict:
    r4.check_frozen(cfg_path, s3, cfg)                 # the original experiment is unchanged
    meta = json.loads((S4 / "scores" / "score_meta.json").read_text())
    for f, h in meta["files"].items():                 # the actual frozen score files, not only their metadata
        if step3.sha256(S4 / "scores" / f) != h:
            raise SystemExit(f"frozen score file {f} changed")
    if meta["runs_manifest_sha256"] != step3.sha256(S4 / "runs" / "manifest.json"):
        raise SystemExit("frozen runs manifest changed")
    h = {f"ext/{c}": step3.sha256(Path(c)) for c in EXT_CODE}
    h.update({"freeze.json": step3.sha256(S4 / "freeze.json"),
              "runs/manifest.json": step3.sha256(S4 / "runs" / "manifest.json"),
              "scores/score_meta.json": step3.sha256(S4 / "scores" / "score_meta.json"),
              "analysis/results.json": step3.sha256(S4 / "analysis" / "results.json")})
    return h


def cmd_protocol_freeze(cfg_path, s3, cfg) -> int:
    dst = EXT / "ext_freeze.json"
    if dst.exists():
        raise SystemExit(f"{dst} exists — the extension protocol is frozen")
    import time
    h = ext_inputs(cfg_path, s3, cfg)
    EXT.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sha256": h}, indent=1))
    dst.chmod(0o444)
    print(f"extension protocol frozen: {dst} sha256 {step3.sha256(dst)}. Record this in EXPERIMENT_LOG.")
    return 0


def check_ext_frozen(cfg_path, s3, cfg) -> None:
    p = EXT / "ext_freeze.json"
    if not p.exists():
        raise SystemExit("run `protocol-freeze` first (after Claude and ChatGPT agree)")
    want = json.loads(p.read_text())["sha256"]
    now = ext_inputs(cfg_path, s3, cfg)
    diff = sorted(k for k in set(want) | set(now) if want.get(k) != now.get(k))
    if diff:
        raise SystemExit(f"changed since the extension freeze: {diff}")


# ---------------------------------------------------------------- prompt builders (fixed, reference-free)
def matched_distractors(pool: list[str], n: int, target_tokens: int, tokenizer, key: tuple) -> list[str]:
    """E3: n UNIQUE names from `pool` (another outbreak's warning names, local ones removed), in a window-seeded
    order, then swapped one at a time against unused pool names while that brings the prompt's token count closer
    to target_tokens (the active_only prompt). Deterministic. Fewer than n only if the pool is smaller."""
    uniq = {}
    for x in sorted(set(pool)):                        # one name per normalized key ("Dickson" ~ "Dickson County")
        uniq.setdefault(sc.key(x), x)
    pool = sorted(uniq.values())
    rng = random.Random(int(hashlib.sha256(f"{key[0]}/{key[1]}".encode()).hexdigest(), 16) % (2 ** 32))
    rng.shuffle(pool)
    chosen, rest = pool[:n], pool[n:]

    def cost(lst):
        return abs(wm.prompt_tokens(tokenizer, ", ".join(lst)) - target_tokens)
    while len(chosen) > 1 and wm.prompt_tokens(tokenizer, ", ".join(chosen)) > wm.PROMPT_TOKEN_BUDGET:
        rest.insert(0, chosen.pop())                   # never over the 223-token budget (reported as a deviation)
    best = cost(chosen)
    for _ in range(3):
        improved = False
        for i in range(len(chosen)):
            for j in range(len(rest)):
                trial = chosen[:i] + [rest[j]] + chosen[i + 1:]
                c = cost(trial)
                if c < best and wm.prompt_tokens(tokenizer, ", ".join(trial)) <= wm.PROMPT_TOKEN_BUDGET:
                    chosen[i], rest[j], best, improved = rest[j], chosen[i], c, True
            if best == 0:
                return chosen
        if not improved:
            break
    return chosen


def outbreak_names(cfg, get_events=r4.default_events) -> dict:
    by = defaultdict(set)
    for b in cfg["broadcasts"]:
        events, _, _ = get_events(cfg, b)
        for ups in events.values():
            for u in ups:
                by[b["outbreak"]].update(u.names + u.counties)
    return by


def nl_prompt(names: list[str]) -> str:
    return NL_TEMPLATE.format(names=", ".join(names)) if names else ""


# ---------------------------------------------------------------- generic runner for new decodes
def run_policy(name: str, prompts: dict, runs: dict, dec, extra: dict | None = None, reuse: dict | None = None):
    """prompts: {window key: (prompt string, names list)} for every tier-1 window. reuse: {key: frozen row} when the
    frozen decoder already produced this exact output (same audio, same prompt, deterministic t = 0): no decode."""
    hashes = json.loads(r4.HASHES.read_text())
    c0, h0 = dec.calls, dec.hits
    rows = []
    for k in tier1_keys(runs):
        fr = runs[PROMPTED][k]
        prompt, names = prompts[k]
        if reuse and k in reuse:
            r = {f: reuse[k][f] for f in ("text", "words", "n_segments", "n_tokens", "avg_logprob", "no_speech_prob",
                                          "fingerprint") if f in reuse[k]}
            r["reused_frozen_output"] = reuse[k]["policy"]
            h = fr["audio_sha256"]
        else:
            wav, h = window_wav(k, hashes)
            r = dec(wav, h, prompt)
        rows.append({**{f: fr[f] for f in ("broadcast", "window_index", "media_start", "utc_start", "clip_id", "tier1",
                                            "delay_sensitive", "alignment_sensitive")},
                     "policy": name, "names_used": names, "prompt": prompt,
                     "prompt_tokens": wm.prompt_tokens(dec.engine.tokenizer, prompt) if prompt else 0,
                     "active_prompt_tokens": fr["prompt_tokens"], "active_names": len(fr["names_used"]),
                     "audio_sha256": h, "checks": output_checks(r), **(extra or {}).get(k, {}),
                     **r})
        if "t0_text" in r:            # E2b: the first (t = 0) attempt must reproduce the frozen decode exactly
            rows[-1]["t0_reproduces_frozen"] = r["t0_text"] == runs[name.rsplit("_", 1)[0]][k]["text"]
    write_runs(name, rows, dec, dec.calls - c0, dec.hits - h0)


def write_runs(name: str, rows: list, dec, calls: int, hits: int) -> None:
    d = EXT / "runs"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    man_p = d / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {"files": {}}
    fails = [{"window": f"{r['broadcast']}/{r['window_index']}", **r["checks"]} for r in rows
             if not all(r["checks"].values())]
    man["files"][f.name] = {"rows": len(rows), "sha256": step3.sha256(f), "top_level_decode_calls": calls,
                            "cached": hits, "reused_frozen": sum(bool(r.get("reused_frozen_output")) for r in rows),
                            "internal_attempts": sum(int(r.get("attempts") or 0) for r in rows) if "attempts" in rows[0] else None,
                            "check_failures": fails,
                            "provenance_sha256": hashlib.sha256(json.dumps(dec.prov, sort_keys=True)
                                                                .encode()).hexdigest()}
    man_p.write_text(json.dumps(man, indent=1))
    print(f"{name}: {len(rows)} rows, {calls} new decodes, {hits} cached, "
          f"{man['files'][f.name]['reused_frozen']} reused frozen; word/text check failures {len(fails)} -> {f}")
    if fails:                         # stop the whole chain: every failure is investigated before anything else runs
        raise SystemExit(f"{name}: {len(fails)} word/text check failure(s) — STOP and investigate before continuing")


def frozen_same_prompt(runs: dict, k, prompt: str) -> dict | None:
    """The frozen d0 output for this window and prompt, if one exists (active_only, or none for an empty prompt)."""
    if prompt == runs[PROMPTED][k]["prompt"]:
        return runs[PROMPTED][k]
    if prompt == "":
        return runs["none"][k]
    return None


def _lock(s3):
    return json.loads(Path(s3.get("engine_lock", S4 / "engine_lock.json")).read_text())


def cmd_standard(cfg, cfg_path, s3, engine=None, check=True) -> int:
    if check:
        check_ext_frozen(cfg_path, s3, cfg)
    runs = frozen_runs(s3)
    dec = r4.Decoder(engine or StdEngine(_lock(s3)), EXT / "cache_d2")
    for src in ("none", PROMPTED, ACCUM):              # exactly the frozen prompts of each policy and window
        run_policy(f"{src}_d2", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"]) for k in tier1_keys(runs)},
                   runs, dec)
    return 0


def cmd_fallback(cfg, cfg_path, s3, engine=None, check=True) -> int:
    if check:
        check_ext_frozen(cfg_path, s3, cfg)
    runs = frozen_runs(s3)
    dec = r4.Decoder(engine or FallbackEngine(_lock(s3)), EXT / "cache_fb")
    for src in ("none", PROMPTED, ACCUM):
        fr = {k: runs[src][k] for k in tier1_keys(runs)}
        # attempt 1 (t = 0) IS the frozen decode; where it passes Whisper's rule the output is the frozen one
        reuse = {k: r for k, r in fr.items() if not needs_fallback(r["text"], float(r.get("avg_logprob", 0.0)),
                                                                   float(r.get("no_speech_prob", 0.0)))}
        extra = {k: {"attempts": 0 if k in reuse else None} for k in fr}
        run_policy(f"{src}_fb", {k: (r["prompt"], r["names_used"]) for k, r in fr.items()}, runs, dec, extra, reuse)
    return 0


def cmd_irrelevant(cfg, cfg_path, s3, engine=None, get_events=r4.default_events, check=True) -> int:
    if check:
        check_ext_frozen(cfg_path, s3, cfg)
    runs = frozen_runs(s3)
    eng = engine or wm.Engine(_lock(s3))
    dec = r4.Decoder(eng, EXT / "cache_d0")
    obn = outbreak_names(cfg, get_events)
    ob_of = {b["id"]: b["outbreak"] for b in cfg["broadcasts"]}
    prompts, extra = {}, {}
    for k in tier1_keys(runs):
        act = runs[PROMPTED][k]
        own = {sc.key(x) for x in obn[ob_of[k[0]]]}
        pool = [x for o, v in obn.items() if o != ob_of[k[0]] for x in v if sc.key(x) not in own]
        names = matched_distractors(pool, len(act["names_used"]), act["prompt_tokens"], eng.tokenizer, k)
        p = ", ".join(names)
        keys = [sc.key(x) for x in names]
        if len(keys) != len(set(keys)) or own & set(keys) or (p and wm.prompt_tokens(eng.tokenizer, p)
                                                               > wm.PROMPT_TOKEN_BUDGET):
            raise SystemExit(f"{k}: distractor prompt fails uniqueness / exclusion / budget — nothing decoded")
        prompts[k] = (p, names)
        extra[k] = {"name_count_deviation": len(names) - len(act["names_used"]),
                    "token_deviation": (wm.prompt_tokens(eng.tokenizer, p) if p else 0) - act["prompt_tokens"]}
    reuse = {k: r for k in prompts if (r := frozen_same_prompt(runs, k, prompts[k][0]))}
    run_policy("irrelevant_d0", prompts, runs, dec, extra, reuse)
    return 0


def cmd_dosage(cfg, cfg_path, s3, engine=None, check=True) -> int:
    if check:
        check_ext_frozen(cfg_path, s3, cfg)
    runs = frozen_runs(s3)
    eng = engine or wm.Engine(_lock(s3))
    dec = r4.Decoder(eng, EXT / "cache_d0")
    for d in DOSES:
        prompts, reuse = {}, {}
        for k in tier1_keys(runs):
            act = runs[PROMPTED][k]
            names = act["names_used"][:d]               # the frozen active-first order, first d names
            p = r4.prompt_for(names, eng.tokenizer)["prompt"]
            prompts[k] = (p, names)
            if (r := frozen_same_prompt(runs, k, p)):
                reuse[k] = r                            # identical prompt: the frozen output is reused, not redone
        run_policy(f"dose{d}_d0", prompts, runs, dec, reuse=reuse)
    return 0


def cmd_format(cfg, cfg_path, s3, engine=None, check=True) -> int:
    if check:
        check_ext_frozen(cfg_path, s3, cfg)
    runs = frozen_runs(s3)
    eng = engine or wm.Engine(_lock(s3))
    dec = r4.Decoder(eng, EXT / "cache_d0")
    prompts, extra = {}, {}
    for k in tier1_keys(runs):
        act = runs[PROMPTED][k]
        p = nl_prompt(act["names_used"])
        if p and wm.prompt_tokens(eng.tokenizer, p) > wm.PROMPT_TOKEN_BUDGET:
            raise SystemExit(f"{k}: natural-language prompt exceeds the token budget")
        prompts[k] = (p, act["names_used"])
        extra[k] = {"token_deviation": (wm.prompt_tokens(eng.tokenizer, p) if p else 0) - act["prompt_tokens"]}
    reuse = {k: r for k in prompts if (r := frozen_same_prompt(runs, k, prompts[k][0]))}
    run_policy("nl_d0", prompts, runs, dec, extra, reuse)
    return 0


# ---------------------------------------------------------------- E4 gating (reference-free rules, fixed in advance)
def gate_g1(prompted: dict, unprompted: dict) -> tuple[dict, bool]:
    """G1: keep the prompted output unless Whisper's own default thresholds flag it (log-prob < -1.0 or compression
    ratio > 2.4); then use the unprompted output. For d2 outputs the log-prob is the MINIMUM segment average."""
    bad = float(prompted.get("avg_logprob", 0.0)) < LOGPROB_THR or compression_ratio(prompted["text"]) > CR_THR
    return (unprompted if bad else prompted), bad


def gate_g2(prompted: dict, unprompted: dict) -> tuple[dict, bool]:
    """G2: keep whichever of the two outputs has more words (ties -> prompted). Needs both decodes."""
    use_u = len(unprompted["words"]) > len(prompted["words"])
    return (unprompted if use_u else prompted), use_u


# ---------------------------------------------------------------- scoring + analysis
def score_rows(runs_by_policy: dict, cfg, s3, get_events=r4.default_events) -> tuple[list, list]:
    """Score run rows exactly like the frozen `score` (same vocabulary, extractor, edge rule) -> window rows."""
    ref_dir = Path(s3.get("reference_dir", "data/step3/reference_v1"))
    rw = {(r["broadcast"], int(r["window_index"])): r for r in step3._rows(ref_dir / "windows.csv")}
    by_win = defaultdict(list)
    for r in step3._rows(ref_dir / "mentions.csv"):
        w = rw[(r["broadcast"], int(r["window_index"]))]
        r["onset_win_s"] = float(r["onset_media_s"]) - float(w["media_start"])
        by_win[(r["broadcast"], int(r["window_index"]))].append(r)
    vocab = ext_vocab(cfg, s3, get_events)
    win, ent = [], []
    for p, rows in runs_by_policy.items():
        for key in sorted(rw):
            run, w = rows[key], rw[key]
            prompted = {sc.key(n) for n in run["names_used"]}
            base = {"policy": p, "broadcast": key[0], "window_index": key[1], "clip_id": w["clip_id"],
                    "stratum": w["stratum"], "in_zone": w["in_zone"], "pi_R_fallback": w["pi_R_fallback"],
                    "N_full": w["N_full"], "zone_size": w["zone_size"], "delay_sensitive": run["delay_sensitive"],
                    "alignment_sensitive": run["alignment_sensitive"]}
            rr = sc.score_window(by_win.get(key, []), sc.extract(run["words"], vocab))
            scored = [e for e in rr if not e["dont_care"]]
            ent += [{**base, **e, "prompted": e["entity"] in prompted} for e in rr]
            win.append({**base, "eligible_s": sc.WINDOW_S - 2 * sc.EDGE_S, "audio_s": sc.WINDOW_S,
                        **{f: sum(e[f] for e in scored) for f in r4.WIN_SUM},
                        "unsupported_prompted": sum(e["unsupported"] for e in scored if e["entity"] in prompted),
                        "words": len(run["words"]), "low_logprob": float(run.get("avg_logprob", 0)) < LOGPROB_THR})
    return win, ent


def load_ext_runs(t1: list) -> tuple[dict, dict, list]:
    """Extension runs, verified against their manifest; each must cover exactly the tier-1 windows once."""
    edir = EXT / "runs"
    man_p = edir / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {"files": {}}
    ext, missing = {}, []
    for name in RUNS:
        f = f"{name}.jsonl"
        if f not in man["files"]:
            missing.append(name)
            continue
        m = man["files"][f]
        if step3.sha256(edir / f) != m["sha256"]:
            raise SystemExit(f"{f} changed after its run")
        if m["check_failures"]:
            raise SystemExit(f"{f}: {len(m['check_failures'])} word/text check failures")
        rows = [json.loads(x) for x in (edir / f).read_text().splitlines()]
        keys = [(r["broadcast"], r["window_index"]) for r in rows]
        if len(keys) != len(set(keys)) or sorted(keys) != t1:
            raise SystemExit(f"{f}: {len(keys)} rows for {len(set(keys))} windows, expected exactly the {len(t1)} "
                             f"tier-1 windows")
        ext[name] = dict(zip(keys, rows))
    return ext, man, missing


def cmd_analyze(cfg, cfg_path, s3, get_events=r4.default_events, check=True, n_boot=None) -> int:
    if check:
        check_ext_frozen(cfg_path, s3, cfg)
    runs = frozen_runs(s3)
    t1 = tier1_keys(runs)
    ext, man, missing = load_ext_runs(t1)
    pols = {p: {k: runs[p][k] for k in t1} for p in ("none", PROMPTED, ACCUM)}
    pols.update(ext)
    for p in [p for p in ext if p.endswith("_d2")]:       # Amendment 2 sensitivity: drop words of inconsistent segments
        pols[p + "_cons"] = {k: {**r, "words": r.get("words_consistent", r["words"])} for k, r in ext[p].items()}
    gates = {}
    for tag, (u, pr) in {"d0": ("none", PROMPTED), "d2": ("none_d2", "active_only_d2"),
                         "fb": ("none_fb", "active_only_fb")}.items():
        if u in pols and pr in pols:
            for g, fn in (("g1", gate_g1), ("g2", gate_g2)):
                chosen, fell = {}, 0
                for k in t1:
                    c, f = fn(pols[pr][k], pols[u][k])
                    chosen[k], fell = c, fell + f
                pols[f"gate_{g}_{tag}"] = chosen
                gates[f"gate_{g}_{tag}"] = {"windows_using_unprompted": fell, "windows": len(t1),
                                            "decodes_per_window": round(1 + fell / len(t1), 3) if g == "g1" else 2.0}
    win, ent = score_rows(pols, cfg, s3, get_events)
    sdir = EXT / "scores"
    sdir.mkdir(parents=True, exist_ok=True)
    step3._rewrite(sdir / "window_policy.csv", list(win[0]), win)
    step3._rewrite(sdir / "window_entity.csv", list(ent[0]), ent)
    frozen = {(r["policy"], r["broadcast"], int(r["window_index"])): r
              for r in step3._rows(S4 / "scores" / "window_policy.csv")}
    for r in win:                     # re-scoring frozen outputs must reproduce the frozen scores exactly
        if r["policy"] in ("none", PROMPTED, ACCUM):
            f = frozen[(r["policy"], r["broadcast"], r["window_index"])]
            if any(int(f[x]) != int(r[x]) for x in ("ref", "matched", "unsupported")):
                raise SystemExit("re-scoring does not reproduce the frozen scores — stop")
    keys, info, by_p = step5.load_windows(sdir / "window_policy.csv")
    E = step5.Estimator(keys, info, by_p)
    M = step5.multiplicities(keys, info, n_boot or step5.N_BOOT)
    one = np.ones(len(keys))

    def con(a, b, zone=False):
        if a not in by_p or b not in by_p:
            return None
        return {m: step5.summarize(f(a, one, zone) - f(b, one, zone), f(a, M, zone) - f(b, M, zone))
                for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall))}

    def did(a, b, c, d, zone=False):
        """Paired difference-in-differences (a - b) - (c - d) on the same bootstrap replicates: does the decoder
        change the prompting penalty itself? (Comparing two separate intervals would not answer that.)"""
        if not {a, b, c, d} <= set(by_p):
            return None
        return {m: step5.summarize(f(a, one, zone) - f(b, one, zone) - f(c, one, zone) + f(d, one, zone),
                                   f(a, M, zone) - f(b, M, zone) - f(c, M, zone) + f(d, M, zone))
                for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall))}
    C = {"REF frozen R0 active_only - none (R), recomputed": con(PROMPTED, "none"),
         "REF frozen S1 accumulate_60m - active_only (zone), recomputed": con(ACCUM, PROMPTED, True),
         "E2a X1 active_only_d2 - none_d2 (R)": con("active_only_d2", "none_d2"),
         "E2a X1s accumulate_60m_d2 - active_only_d2 (zone, S1 under standard decoding)":
             con("accumulate_60m_d2", "active_only_d2", True),
         "E2a X1b decoder effect: none_d2 - none (R)": con("none_d2", "none"),
         "E2a-A2 sensitivity X1 (words of t>0 segments whose words do not spell their text removed) (R)":
             con("active_only_d2_cons", "none_d2_cons"),
         "E2a-A2 sensitivity X1s (zone)": con("accumulate_60m_d2_cons", "active_only_d2_cons", True),
         "E2a X1c decoder effect: active_only_d2 - active_only (R)": con("active_only_d2", PROMPTED),
         "E2b X1f active_only_fb - none_fb (R)": con("active_only_fb", "none_fb"),
         "E2b fallback effect: active_only_fb - active_only (R)": con("active_only_fb", PROMPTED),
         "E2b X1fs accumulate_60m_fb - active_only_fb (zone, S1 under fallback)":
             con("accumulate_60m_fb", "active_only_fb", True),
         "DiD E2a prompting penalty change: (active_only_d2 - none_d2) - (active_only - none) (R)":
             did("active_only_d2", "none_d2", PROMPTED, "none"),
         "DiD E2a-A2 sensitivity: (active_only_d2_cons - none_d2_cons) - (active_only - none) (R)":
             did("active_only_d2_cons", "none_d2_cons", PROMPTED, "none"),
         "DiD E2b prompting penalty change: (active_only_fb - none_fb) - (active_only - none) (R)":
             did("active_only_fb", "none_fb", PROMPTED, "none"),
         "DiD E2a stale-list penalty change: (accumulate_60m_d2 - active_only_d2) - (accumulate_60m - active_only)"
         " (zone)": did("accumulate_60m_d2", "active_only_d2", ACCUM, PROMPTED, True),
         "DiD E2b stale-list penalty change: (accumulate_60m_fb - active_only_fb) - (accumulate_60m - active_only)"
         " (zone)": did("accumulate_60m_fb", "active_only_fb", ACCUM, PROMPTED, True),
         "E3 X2a irrelevant_d0 - none (R)": con("irrelevant_d0", "none"),
         "E3 X2b active_only - irrelevant_d0 (R)": con(PROMPTED, "irrelevant_d0"),
         **{f"E5 dose{d}_d0 - none (R)": con(f"dose{d}_d0", "none") for d in DOSES},
         **{f"E5 active_only(full) - dose{d}_d0 (R)": con(PROMPTED, f"dose{d}_d0") for d in DOSES},
         "E6 nl_d0 - active_only (R)": con("nl_d0", PROMPTED),
         "E6 nl_d0 - none (R)": con("nl_d0", "none"),
         **{f"E4 {g} - {'none' if '_d0' in g else 'none_' + g[-2:]} (R)":
            con(g, "none" if g.endswith("d0") else f"none_{g[-2:]}") for g in gates},
         **{f"E4 {g} - {'active_only' if g.endswith('d0') else 'active_only_' + g[-2:]} (R)":
            con(g, PROMPTED if g.endswith("d0") else f"active_only_{g[-2:]}") for g in gates}}
    wrow = defaultdict(list)
    for r in win:
        wrow[r["policy"]].append(r)
    desc = {p: {"words_per_window": round(sum(r["words"] for r in rs) / len(rs), 2),
                "low_logprob_windows": sum(r["low_logprob"] for r in rs), "windows": len(rs)}
            for p, rs in wrow.items()}
    for e in ent:                      # prompted names that the reference says were spoken in that window
        if e["prompted"] and not e["dont_care"] and int(e["ref"]) > 0:
            desc[e["policy"]]["prompted_names_in_reference"] = desc[e["policy"]].get("prompted_names_in_reference",
                                                                                     0) + 1
    for p in ext:
        rs = list(ext[p].values())
        for f in ("token_deviation", "name_count_deviation"):
            if f in rs[0]:
                v = sorted(int(r[f]) for r in rs)
                desc[p][f] = {"median": v[len(v) // 2], "min": v[0], "max": v[-1]}
        if "segments_fallback" in rs[0]:
            desc[p]["windows_with_fallback"] = sum(int(r["segments_fallback"]) > 0 for r in rs)
            desc[p]["windows_with_segments_beyond_audio"] = sum(int(r.get("segments_beyond_audio", 0)) > 0 for r in rs)
            desc[p]["beyond_audio_text_tokens"] = sum(int(r.get("beyond_audio_text_tokens", 0)) for r in rs)
            desc[p]["windows_with_nan_logprob_segment"] = sum(int(r.get("nan_logprob_segments", 0)) > 0 for r in rs)
            desc[p]["windows_with_inconsistent_fallback_segments"] = sum(
                int(r.get("inconsistent_fallback_segments", 0)) > 0 for r in rs)
            desc[p]["untimed_text_tokens"] = sum(int(r.get("untimed_text_tokens", 0)) for r in rs)
            desc[p]["words_not_in_text"] = sum(int(r.get("words_not_in_text", 0)) for r in rs)
        if "attempts" in rs[0]:
            desc[p]["windows_decoded"] = sum(not r.get("reused_frozen_output") for r in rs)
            desc[p]["windows_with_fallback"] = sum(int(r["attempts"] or 0) > 1 for r in rs)
            desc[p]["internal_attempts"] = sum(int(r["attempts"] or 0) for r in rs)
            bad = [r for r in rs if r.get("t0_reproduces_frozen") is False]
            if bad:
                raise SystemExit(f"{p}: the t = 0 attempt did not reproduce the frozen decode in {len(bad)} windows")
    res = {"note": "POST-HOC extension (docs/EXTENSION_PROTOCOL.md); frozen estimators and bootstrap",
           "not_run": missing, "contrasts": {k: v for k, v in C.items() if v},
           "contrasts_not_available": [k for k, v in C.items() if not v],
           "levels_R": {p: {"unsupported_per_hour": step5.summarize(E.rate(p, one), E.rate(p, M)),
                            "recall": step5.summarize(E.recall(p, one), E.recall(p, M))} for p in sorted(by_p)},
           "gates": gates, "descriptives": desc,
           "decoding_cost": {f: {k: m[k] for k in ("top_level_decode_calls", "cached", "reused_frozen",
                                                    "internal_attempts")} for f, m in man["files"].items()}}
    adir = EXT / "analysis"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "results.json").write_text(json.dumps(res, indent=1))
    print("EXTENSION RESULTS (post-hoc; frozen estimators; 95% block-bootstrap CI)")
    print(f"NOT RUN: {missing or 'none'}\n")
    for name, c in res["contrasts"].items():
        print(f"  {name}\n      unsupported/h {c['unsupported_per_hour']['estimate']} "
              f"{c['unsupported_per_hour']['ci95']}   recall {c['recall']['estimate']} {c['recall']['ci95']}")
    print("\nlevels (R):")
    for p, d in res["levels_R"].items():
        print(f"  {p:20s} recall {d['recall']['estimate']} {d['recall']['ci95']}   unsupported/h "
              f"{d['unsupported_per_hour']['estimate']} {d['unsupported_per_hour']['ci95']}   "
              f"words/win {desc[p]['words_per_window']}  low-logprob {desc[p]['low_logprob_windows']}/{len(t1)}")
    print(f"\ngates: {json.dumps(gates)}")
    print(f"descriptives: {json.dumps({p: {k: v for k, v in d.items() if k not in ('words_per_window', 'low_logprob_windows', 'windows')} for p, d in desc.items() if len(d) > 3})}")
    print(f"decoding cost: {json.dumps(res['decoding_cost'])}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("cmd", choices=["mech", "std-probe", "protocol-freeze", "standard", "fallback", "irrelevant",
                                    "dosage", "format", "analyze"])
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    sys.exit({"mech": lambda: cmd_mech(cfg, s3),
              "std-probe": lambda: cmd_std_probe(s3),
              "protocol-freeze": lambda: cmd_protocol_freeze(a.config, s3, cfg),
              "standard": lambda: cmd_standard(cfg, a.config, s3),
              "fallback": lambda: cmd_fallback(cfg, a.config, s3),
              "irrelevant": lambda: cmd_irrelevant(cfg, a.config, s3),
              "dosage": lambda: cmd_dosage(cfg, a.config, s3),
              "format": lambda: cmd_format(cfg, a.config, s3),
              "analyze": lambda: cmd_analyze(cfg, a.config, s3)}[a.cmd]())


if __name__ == "__main__":
    main()
