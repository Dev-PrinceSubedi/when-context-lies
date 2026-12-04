"""Overnight extension (POST-HOC, exploratory): E7 numerical precision, E8 compute-matched unprompted baselines,
E9 same-family replication with Whisper large-v3-turbo. Protocol: docs/OVERNIGHT_PROTOCOL.md (frozen before any
broadcast decode of these experiments). Everything frozen before (original Step 4, extension ad56da62) is only READ.
New files go to data/step4/overnight/.

  python3 run_overnight.py --config config.yaml lock-turbo        # pin + hash the turbo checkpoint (once)
  python3 run_overnight.py --config config.yaml probe             # dtypes, determinism, memory, timing (no outcomes)
  python3 run_overnight.py --config config.yaml protocol-freeze   # after both reviewers agree
  python3 run_overnight.py --config config.yaml run               # resumable: E7 -> E8 -> E9 -> analyze
  python3 run_overnight.py --config config.yaml analyze
"""
from __future__ import annotations

import argparse
import difflib
import gc
import hashlib
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import yaml

import run_ext as rx
import run_step4 as r4
from gate1 import step3, step4score as sc, step5, whisper_mlx as wm

S4 = r4.S4
OVN = S4 / "overnight"
OVN_CODE = ["run_overnight.py", "docs/OVERNIGHT_PROTOCOL.md"]
TURBO_REPO = "mlx-community/whisper-large-v3-turbo"
P, A = rx.PROMPTED, rx.ACCUM
SRC = ("none", P, A)
E8_TEMPS = (0.2, 0.4, 0.6, 0.8)        # Whisper's own fallback ladder below 1.0; fixed, never tuned
E8_SEED = 20261202
E8_K = (2, 3, 4, 5)                     # candidates per window: none_fb + (k - 1) unprompted samples
TIMING_N = 10                           # first 10 tier-1 windows (sorted keys) for the wall-clock subset
MEM_FRACTION = 0.80                     # a configuration is feasible only if its peak memory <= 80% of device memory
STAGES = ("E7", "E8", "E9")
DECODE_BUDGET_H = 10.0                  # from the first `run` start; no new decode after it (>= 2 h left for analysis)
EXT_FREEZE_SHA256 = "ad56da62182bc2a83230b9dcadbeeb5bfd332f7b6d202a1f1970c96861e20a36"
DEADLINE = None                         # set by cmd_run (epoch seconds)


class StageCheckFailure(SystemExit):
    """Output validation failure inside one stage (word/text, t = 0 reproduction): that stage stops."""


class BudgetExceeded(SystemExit):
    """The fixed decoding budget ran out: the running stage is unfinished, later stages do not start."""


def budget_check():
    if DEADLINE is not None and time.time() > DEADLINE:
        raise BudgetExceeded(f"decoding budget of {DECODE_BUDGET_H} h exhausted")


def turbo_lock_path() -> Path:
    return OVN / "engine_lock_turbo.json"


def probe_report_path() -> Path:
    return OVN / "probe_report.json"


# ---------------------------------------------------------------- model loading and the one decode function
def _mx_mem():
    import mlx.core as mx
    m = getattr(mx, "metal", None)
    get_peak = getattr(mx, "get_peak_memory", None) or getattr(m, "get_peak_memory", None)
    reset = getattr(mx, "reset_peak_memory", None) or getattr(m, "reset_peak_memory", None)
    clear = getattr(mx, "clear_cache", None) or getattr(m, "clear_cache", None)
    info = getattr(mx, "device_info", None) or getattr(m, "device_info", None)
    return get_peak, reset, clear, info


def free_memory():
    gc.collect()
    try:
        _, _, clear, _ = _mx_mem()
    except ImportError:              # no MLX (tests with fake engines)
        return
    if clear:
        clear()


def is_float(a) -> bool:
    import mlx.core as mx
    return mx.issubdtype(a.dtype, mx.floating)


def param_dtypes(model) -> dict:
    from mlx.utils import tree_flatten
    return dict(Counter(str(v.dtype) for _, v in tree_flatten(model.parameters())))


def stored_dtypes(path: str) -> dict:
    """dtype of every tensor in the checkpoint file itself (what was released / converted)."""
    import mlx.core as mx
    p = Path(path)
    wf = p / "weights.safetensors" if (p / "weights.safetensors").exists() else p / "weights.npz"
    return dict(Counter(str(v.dtype) for v in mx.load(str(wf)).values()))


def load(lock: dict, dtype: str):
    """Pinned, hash-verified snapshot. float16 = exactly the frozen engine's load. float32 = the same weights cast
    LOSSLESSLY to float32 (every float16 value is exactly representable in float32): mlx_whisper.load_model(dtype=)
    only sets the dtype of the positional embedding and mask; the stored weights keep their stored dtype, so without
    the explicit cast a 'float32' run would compute in mixed precision."""
    import mlx.core as mx
    from mlx.utils import tree_map
    from mlx_whisper.load_models import load_model
    from mlx_whisper.tokenizer import get_tokenizer
    path = wm.verified_snapshot(lock)
    model = load_model(path, dtype=mx.float16 if dtype == "float16" else mx.float32)
    if dtype == "float32":
        model.update(tree_map(lambda a: a.astype(mx.float32) if is_float(a) else a, model.parameters()))
        mx.eval(model.parameters())
    tok = get_tokenizer(model.is_multilingual, num_languages=model.num_languages, language="en", task="transcribe")
    return model, tok, path


def single_pass(model, tok, wav, prompt: str, dtype: str = "float16", temperature: float = 0.0,
                seed: int | None = None) -> dict:
    """gate1.whisper_mlx.Engine.transcribe_full with the compute dtype, temperature and seed as parameters. With
    float16 / 0.0 it must reproduce the frozen engine exactly (checked by `probe`)."""
    import mlx.core as mx
    from mlx_whisper.audio import N_FRAMES, N_SAMPLES, HOP_LENGTH, SAMPLE_RATE, load_audio, log_mel_spectrogram, \
        pad_or_trim
    from mlx_whisper.decoding import DecodingOptions
    from mlx_whisper.timing import add_word_timestamps
    t_start = time.perf_counter()
    dt = mx.float16 if dtype == "float16" else mx.float32
    audio = load_audio(str(wav))
    mel = log_mel_spectrogram(audio, n_mels=model.dims.n_mels, padding=N_SAMPLES)
    content_frames = mel.shape[-2] - N_FRAMES
    if content_frames > N_FRAMES + 2:
        raise ValueError(f"{wav}: longer than one 30 s window")
    n = min(N_FRAMES, content_frames)
    seg = pad_or_trim(mel[:n], N_FRAMES, axis=-2).astype(dt)
    if seed is not None:
        mx.random.seed(seed)
    opts = DecodingOptions(task="transcribe", language="en", temperature=temperature,
                           prompt=prompt if prompt.strip() else None, fp16=dtype == "float16",
                           without_timestamps=False)
    res = model.decode(seg, opts)
    tokens = [int(t) for t in res.tokens]
    text = tok.decode([t for t in tokens if t < tok.eot]).strip()
    segs = wm.segments_from_tokens(tokens, tok.timestamp_begin, tok.eot, n * HOP_LENGTH / SAMPLE_RATE)
    if segs:
        add_word_timestamps(segments=segs, model=model, tokenizer=tok, mel=seg, num_frames=n,
                            last_speech_timestamp=0.0)
    words = [{"word": w["word"], "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
             for s_ in segs for w in s_.get("words", [])]
    return {"text": text, "words": words, "n_segments": len(segs), "n_tokens": len(tokens),
            "avg_logprob": round(float(res.avg_logprob), 4), "no_speech_prob": round(float(res.no_speech_prob), 4),
            "seconds": round(time.perf_counter() - t_start, 3)}


def sample_seed(audio_sha256: str, temperature: float) -> int:
    return (E8_SEED + int(hashlib.sha256(f"{audio_sha256}|{temperature}".encode()).hexdigest()[:8], 16)) % (2 ** 31)


class SP:
    """Single-pass engine (frozen decoder) with a configurable compute dtype / sampling temperature."""

    def __init__(self, lock: dict, dtype: str = "float16", temperature: float = 0.0, shared=None):
        self.lock, self.dtype, self.temperature = lock, dtype, temperature
        self.model, self.tokenizer, _ = shared or load(lock, dtype)

    def provenance(self) -> dict:
        p = wm.engine_provenance(self.lock)
        if self.dtype == "float32":
            p.update(decode={**wm.DECODE, "fp16": False}, weights="stored weights cast losslessly to float32",
                     param_dtypes=param_dtypes(self.model))
        if self.temperature > 0:
            p.update(decoder="single_pass_sample_v1", temperature=self.temperature,
                     seed_rule="E8_SEED + int(sha256(audio_sha256|temperature)[:8], 16) mod 2^31", e8_seed=E8_SEED)
        return p

    def transcribe_full(self, wav, prompt: str) -> dict:
        seed = sample_seed(step3.sha256(Path(wav)), self.temperature) if self.temperature > 0 else None
        out = single_pass(self.model, self.tokenizer, wav, prompt, self.dtype, self.temperature, seed)
        if seed is not None:
            out["seed"] = seed
        return out


class FB(rx.FallbackEngine):
    """The frozen E2b fallback decoder (run_ext.FallbackEngine, unchanged code) on an already-loaded model, timed."""

    def __init__(self, lock: dict, shared):
        self.lock = lock
        self.model, self.tokenizer, self.path = shared

    def transcribe_full(self, wav, prompt: str) -> dict:
        t = time.perf_counter()
        out = super().transcribe_full(wav, prompt)
        return {**out, "seconds": round(time.perf_counter() - t, 3)}


# ---------------------------------------------------------------- runs (same row format and checks as run_ext)
def ovn_run_policy(name: str, prompts: dict, runs: dict, dec, reuse: dict | None = None,
                   t0_ref: dict | None = None) -> None:
    hashes = json.loads(r4.HASHES.read_text())
    c0, h0 = dec.calls, dec.hits
    rows = []
    for k in rx.tier1_keys(runs):
        fr = runs[P][k]
        prompt, names = prompts[k]
        if reuse and k in reuse:
            r = {f: reuse[k][f] for f in ("text", "words", "n_segments", "n_tokens", "avg_logprob", "no_speech_prob",
                                          "fingerprint", "seconds") if f in reuse[k]}
            r.update(reused_output=reuse[k]["policy"], attempts=0)
            h = fr["audio_sha256"]
        else:
            wav, h = rx.window_wav(k, hashes)
            if not (dec.cache / f"{wm.call_fingerprint(h, prompt, dec.prov)}.json").exists():
                budget_check()
            r = dec(wav, h, prompt)
        row = {**{f: fr[f] for f in ("broadcast", "window_index", "media_start", "utc_start", "clip_id", "tier1",
                                      "delay_sensitive", "alignment_sensitive")},
               "policy": name, "names_used": names, "prompt": prompt,
               "prompt_tokens": wm.prompt_tokens(dec.engine.tokenizer, prompt) if prompt else 0,
               "audio_sha256": h, "checks": rx.output_checks(r), **r}
        if t0_ref is not None and "t0_text" in r:
            row["t0_reproduces_d0"] = r["t0_text"] == t0_ref[k]
            row["checks"] = {**row["checks"], "t0_reproduces_d0": row["t0_reproduces_d0"]}
        rows.append(row)
    write_ovn_runs(name, rows, dec.prov, dec.calls - c0, dec.hits - h0)


def write_ovn_runs(name: str, rows: list, prov: dict, calls: int, hits: int) -> None:
    d = OVN / "runs"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    man_p = d / "manifest.json"
    man = json.loads(man_p.read_text()) if man_p.exists() else {"files": {}}
    fails = [{"window": f"{r['broadcast']}/{r['window_index']}", **r["checks"]} for r in rows
             if not all(r["checks"].values())]
    man["files"][f.name] = {"rows": len(rows), "sha256": step3.sha256(f), "top_level_decode_calls": calls,
                            "cached": hits, "reused": sum(bool(r.get("reused_output")) for r in rows),
                            "model_passes": sum(passes(r) for r in rows),
                            "decode_seconds_recorded": round(sum(float(r.get("seconds") or 0) for r in rows), 1),
                            "check_failures": fails,
                            "provenance_sha256": hashlib.sha256(json.dumps(prov, sort_keys=True).encode()).hexdigest()}
    man_p.write_text(json.dumps(man, indent=1))
    print(f"{name}: {len(rows)} rows, {calls} new decodes, {hits} cached, {man['files'][f.name]['reused']} reused; "
          f"check failures {len(fails)} -> {f}", flush=True)
    if fails:
        raise StageCheckFailure(f"{name}: {len(fails)} check failure(s) — this stage stops (protocol: stopping rules)")


def passes(r: dict) -> int:
    """Model decoding passes behind one output row: a reused t = 0 output or a single-pass decode = 1; a fallback
    decode = its attempts."""
    a = r.get("attempts")
    return 1 if (a is None or int(a) == 0) else int(a)


# ---------------------------------------------------------------- freeze
def ovn_inputs(cfg_path, s3, cfg) -> dict:
    rx.check_ext_frozen(cfg_path, s3, cfg)             # the extension freeze still matches what it froze
    h = rx.ext_inputs(cfg_path, s3, cfg)               # original freeze, frozen scores/runs/analysis unchanged
    h["ext/ext_freeze.json"] = step3.sha256(rx.EXT / "ext_freeze.json")
    if h["ext/ext_freeze.json"] != EXT_FREEZE_SHA256:
        raise SystemExit("ext_freeze.json is not the agreed extension freeze ad56da62…")
    for f in ("runs/manifest.json", "analysis/results.json", "scores/window_policy.csv", "scores/window_entity.csv"):
        h[f"ext/{f}"] = step3.sha256(rx.EXT / f)
    for c in OVN_CODE:
        h[f"ovn/{c}"] = step3.sha256(Path(c))
    for p in (turbo_lock_path(), probe_report_path()):
        h[f"ovn/{p.name}"] = step3.sha256(p) if p.exists() else None
    return h


def cmd_protocol_freeze(cfg_path, s3, cfg) -> int:
    dst = OVN / "overnight_freeze.json"
    if dst.exists():
        raise SystemExit(f"{dst} exists — the overnight protocol is frozen")
    if not probe_report_path().exists():
        raise SystemExit("run `probe` first")
    h = ovn_inputs(cfg_path, s3, cfg)
    dst.write_text(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sha256": h}, indent=1))
    dst.chmod(0o444)
    print(f"overnight protocol frozen: {dst} sha256 {step3.sha256(dst)}. Record this in EXPERIMENT_LOG.")
    return 0


def check_ovn_frozen(cfg_path, s3, cfg) -> None:
    p = OVN / "overnight_freeze.json"
    if not p.exists():
        raise SystemExit("run `protocol-freeze` first (after Claude and ChatGPT agree)")
    want = json.loads(p.read_text())["sha256"]
    now = ovn_inputs(cfg_path, s3, cfg)
    diff = sorted(k for k in set(want) | set(now) if want.get(k) != now.get(k))
    if diff:
        raise SystemExit(f"changed since the overnight freeze: {diff}")


# ---------------------------------------------------------------- probe (no broadcast outcomes)
def cmd_lock_turbo() -> int:
    p = turbo_lock_path()
    if p.exists():
        raise SystemExit(f"{p} exists (pinned)")
    lock = wm.create_lock(p, TURBO_REPO)
    print(f"turbo pinned: {lock['repo']}@{lock['revision']} ({len(lock['files'])} files) -> {p}")
    return 0


def cmd_probe(s3, cfg) -> int:
    """Synthetic probe audio + 3 tier-1 windows (equality with frozen outputs only; no transcript, no score)."""
    import mlx.core as mx
    get_peak, reset_peak, _, dev_info = _mx_mem()
    ldir = Path(s3.get("local_dir", "data/step3/local")) / "step4_probe"
    wav = ldir / "probe.wav"
    frozen_probe = json.loads((ldir / "probe.json").read_text())["runs"]
    lock = rx._lock(s3)
    runs = rx.frozen_runs(s3)
    hashes = json.loads(r4.HASHES.read_text())
    t1 = rx.tier1_keys(runs)
    sample3 = [t1[0], t1[len(t1) // 2], t1[-1]]
    mem = None
    try:
        mem = int((dev_info() if dev_info else {}).get("memory_size"))
    except Exception:  # noqa: BLE001
        pass
    rep = {"device_memory_bytes": mem, "mlx": mx.__version__, "configs": {}}

    def peak():
        return int(get_peak()) if get_peak else None

    def same(a, b):
        return a["text"] == b["text"] and a["words"] == b["words"]

    def nosec(a):                                    # NaN-safe comparison of a whole output
        return json.dumps({k: v for k, v in a.items() if k != "seconds"}, sort_keys=True)

    def run_cfg(label, lk, dtype, extra_checks):
        if reset_peak:
            reset_peak()
        c = {"ok": False}
        try:
            shared = load(lk, dtype)
            model, tok, path = shared
            c["stored_dtypes"] = stored_dtypes(path)
            c["param_dtypes"] = param_dtypes(model)
            short = wm.build_prompt(r4.PROBE_NAMES[:9], tok)["prompt"]
            checks, secs = {}, []
            for pl, pr in (("none", ""), ("short", short)):
                a = single_pass(model, tok, wav, pr, dtype)
                b = single_pass(model, tok, wav, pr, dtype)
                secs += [a["seconds"], b["seconds"]]
                checks[f"{pl}_identical_twice"] = nosec(a) == nosec(b)
                checks[f"{pl}_words_spell_text"] = all(sc.words_check(a["text"], a["words"]).values())
                checks[f"{pl}_finite_logprob"] = math.isfinite(a["avg_logprob"])
                checks[f"{pl}_gt20_words"] = len(a["words"]) > 20
            checks.update(extra_checks(shared, short))
            c.update(checks=checks, seconds_per_decode=round(sum(secs) / len(secs), 2), peak_memory_bytes=peak())
            measured = mem is not None and c["peak_memory_bytes"] is not None
            c["memory_measured"] = measured
            # float32 fails closed: without a reliable memory measurement it is not feasible. The float16 paths
            # already ran this whole experiment on this Mac; for them an unmeasured value is reported, not blocking.
            c["ok"] = all(checks.values()) and (c["peak_memory_bytes"] <= MEM_FRACTION * mem if measured
                                                else dtype == "float16")
            del model, shared
        except Exception as e:  # noqa: BLE001  (e.g. out of memory): reported, the stage becomes infeasible
            c["error"] = f"{type(e).__name__}: {e}"
        free_memory()
        rep["configs"][label] = c
        print(f"[{label}] ok={c['ok']} " + json.dumps({k: v for k, v in c.items() if k != 'ok'}), flush=True)

    def v3_fp16(shared, short):
        model, tok, _ = shared
        out = {}
        for pl, pr in (("none", ""), ("short", short)):
            out[f"{pl}_reproduces_frozen_probe"] = same(single_pass(model, tok, wav, pr), frozen_probe[pl])
        for i, k in enumerate(sample3):          # equality with frozen broadcast outputs only (no text, no score)
            w, _ = rx.window_wav(k, hashes)
            for p in ("none", P):
                out[f"window{i}_{p}_reproduces_frozen"] = same(single_pass(model, tok, w, runs[p][k]["prompt"]),
                                                               runs[p][k])
        s = [single_pass(model, tok, wav, "", "float16", 0.4, 123) for _ in range(2)]
        out["sample_identical_with_same_seed"] = same(s[0], s[1])
        out["sample_words_spell_text"] = all(sc.words_check(s[0]["text"], s[0]["words"]).values())
        rep["v3_text_dims"] = [model.dims.n_vocab, model.num_languages, model.dims.n_text_ctx]
        fb = FB(lock, shared)
        f = fb.transcribe_full(wav, short)
        out["fallback_reproduces_frozen_probe"] = f["attempts"] == 1 and same(f, frozen_probe["short"])
        return out

    def v3_fp32(shared, short):
        import mlx.core as mx
        model, tok, _ = shared
        floats = {k: v for k, v in param_dtypes(model).items() if "float" in k}
        mel = mx.zeros((1, 3000, model.dims.n_mels), dtype=mx.float32)
        enc = model.encoder(mel)
        dec_out = model.decoder(mx.array([[tok.sot]]), enc)[0]
        return {"all_float_params_float32": set(floats) == {"mlx.core.float32"},
                "encoder_output_float32": enc.dtype == mx.float32, "decoder_output_float32": dec_out.dtype == mx.float32}

    run_cfg("v3_fp16_frozen_path", lock, "float16", v3_fp16)
    run_cfg("v3_fp32", lock, "float32", v3_fp32)
    tl = turbo_lock_path()
    if tl.exists():
        def turbo(shared, short):          # same tokenizer and context: the frozen prompts mean the same tokens
            model = shared[0]
            return {"same_vocab_languages_text_ctx_as_v3":
                    [model.dims.n_vocab, model.num_languages, model.dims.n_text_ctx] == rep.get("v3_text_dims")}
        run_cfg("turbo_fp16", json.loads(tl.read_text()), "float16", turbo)
    else:
        rep["configs"]["turbo_fp16"] = {"ok": False, "error": "not pinned (run lock-turbo)"}
    sp = {k: v.get("seconds_per_decode") for k, v in rep["configs"].items()}
    n = len(t1)
    est = {"E7": (sp.get("v3_fp32") or 0) * 3 * n,
           "E8": (sp.get("v3_fp16_frozen_path") or 0) * (len(E8_TEMPS) * n + 3 * TIMING_N * 2),
           "E9": (sp.get("turbo_fp16") or 0) * 3 * n * 2.5}
    rep["feasible"] = {"E7": rep["configs"]["v3_fp32"]["ok"] and rep["configs"]["v3_fp16_frozen_path"]["ok"],
                       "E8": rep["configs"]["v3_fp16_frozen_path"]["ok"],
                       "E9": rep["configs"]["turbo_fp16"]["ok"]}
    rep["estimated_hours_rough"] = {k: round(v / 3600, 2) for k, v in est.items()}
    OVN.mkdir(parents=True, exist_ok=True)
    probe_report_path().write_text(json.dumps(rep, indent=1))
    print(f"\nfeasible: {rep['feasible']}  rough hours (probe-clip speed; real windows may be slower): "
          f"{rep['estimated_hours_rough']}\n-> {probe_report_path()}")
    print("OVERNIGHT PROBE OK" if all(rep["feasible"].values()) else
          "OVERNIGHT PROBE: some stage infeasible — send this to Claude")
    return 0


# ---------------------------------------------------------------- stages
def stage_e7(s3, runs, engine=None):
    eng = engine or SP(rx._lock(s3), "float32")
    dec = r4.Decoder(eng, OVN / "cache_fp32")
    for src in SRC:
        ovn_run_policy(f"fp32_{src}", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"])
                                       for k in rx.tier1_keys(runs)}, runs, dec)


def stage_e8(s3, runs, base=None, make_sp=None, make_fb=None):
    """Unprompted samples (one per temperature, seeded by audio hash) + the 10-window wall-clock subset."""
    if make_sp is None or make_fb is None:
        lock = rx._lock(s3)
        shared = base or load(lock, "float16")
        make_sp = make_sp or (lambda T: SP(lock, "float16", T, shared))
        make_fb = make_fb or (lambda: FB(lock, shared))
    t1 = rx.tier1_keys(runs)
    for i, t in enumerate(E8_TEMPS, 1):
        eng = make_sp(t)
        ovn_run_policy(f"u_s{i}", {k: ("", []) for k in t1}, runs, r4.Decoder(eng, OVN / "cache_e8"))
    ext, _, _ = rx.load_ext_runs(t1)
    hashes = json.loads(r4.HASHES.read_text())
    sp, fb = make_sp(0.0), make_fb()
    out = []
    for k in t1[:TIMING_N]:                       # fresh decodes (no cache): wall-clock + reproduction of stored rows
        budget_check()
        wav, _ = rx.window_wav(k, hashes)
        a = sp.transcribe_full(wav, "")
        b = fb.transcribe_full(wav, "")
        c = fb.transcribe_full(wav, runs[P][k]["prompt"])
        out.append({"window": f"{k[0]}/{k[1]}", "none_seconds": a["seconds"], "none_fb_seconds": b["seconds"],
                    "none_fb_attempts": b["attempts"], "active_fb_seconds": c["seconds"],
                    "active_fb_attempts": c["attempts"],
                    "none_reproduces_frozen": a["text"] == runs["none"][k]["text"]
                    and a["words"] == runs["none"][k]["words"],
                    "none_fb_reproduces_ext": b["text"] == ext["none_fb"][k]["text"],
                    "active_fb_reproduces_ext": c["text"] == ext["active_only_fb"][k]["text"]})
    (OVN / "timing_subset.json").write_text(json.dumps(out, indent=1))
    bad = sum(not all(v for kk, v in r.items() if kk.endswith("reproduces_frozen") or kk.endswith("_ext"))
              for r in out)
    print(f"timing subset: {len(out)} windows, mean s/window none {np.mean([r['none_seconds'] for r in out]):.2f}, "
          f"none_fb {np.mean([r['none_fb_seconds'] for r in out]):.2f}, active_fb "
          f"{np.mean([r['active_fb_seconds'] for r in out]):.2f}; windows not reproducing stored outputs: {bad}",
          flush=True)


def stage_e9(s3, runs, base=None, make_sp=None, make_fb=None):
    if make_sp is None or make_fb is None:
        lock = json.loads(turbo_lock_path().read_text())
        shared = base or load(lock, "float16")
        make_sp = make_sp or (lambda: SP(lock, "float16", 0.0, shared))
        make_fb = make_fb or (lambda: FB(lock, shared))
    dec = r4.Decoder(make_sp(), OVN / "cache_turbo_d0")
    t1 = rx.tier1_keys(runs)
    for src in SRC:
        ovn_run_policy(f"turbo_{src}", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"]) for k in t1},
                       runs, dec)
    d0 = load_ovn_runs(t1, [f"turbo_{s}" for s in ("none", P)])[0]
    fdec = r4.Decoder(make_fb(), OVN / "cache_turbo_fb")
    for src in ("none", P):
        fr = d0[f"turbo_{src}"]
        reuse = {k: {**r, "policy": f"turbo_{src}"} for k, r in fr.items()
                 if not rx.needs_fallback(r["text"], float(r.get("avg_logprob", 0.0)),
                                         float(r.get("no_speech_prob", 0.0)))}
        ovn_run_policy(f"turbo_{src}_fb", {k: (runs[src][k]["prompt"], runs[src][k]["names_used"]) for k in t1},
                       runs, fdec, reuse=reuse, t0_ref={k: r["text"] for k, r in fr.items()})


def cmd_run(cfg, cfg_path, s3, check=True, stage_fns=None, analyze=True, now=time.time) -> int:
    """Stages run in the order E7 -> E8 -> E9, each at most once to a final status (docs/OVERNIGHT_PROTOCOL.md):
      complete | stopped: check failure | failed: runtime error | unfinished: budget | not run: infeasible / budget.
    A stage left 'running' (the process was interrupted) resumes from the cache; a stage with a final status is never
    retried. Global integrity failures (any frozen input changed, audio or run files changed) stop everything.
    Only stages marked complete are analysed."""
    global DEADLINE
    if check:
        check_ovn_frozen(cfg_path, s3, cfg)
    rep = json.loads(probe_report_path().read_text())
    runs = rx.frozen_runs(s3)
    fns = stage_fns or {"E7": lambda: stage_e7(s3, runs), "E8": lambda: stage_e8(s3, runs),
                        "E9": lambda: stage_e9(s3, runs)}
    status_p = OVN / "status.json"
    status = json.loads(status_p.read_text()) if status_p.exists() else {}
    status.setdefault("run_started_epoch", now())
    DEADLINE = status["run_started_epoch"] + DECODE_BUDGET_H * 3600
    status["decode_deadline_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(DEADLINE))

    def save():
        status_p.write_text(json.dumps(status, indent=1))
    try:
        for st in STAGES:
            if status.get(st, "running") != "running":
                print(f"{st}: {status[st]} (final; not retried)", flush=True)
                continue
            if not rep["feasible"].get(st):
                status[st] = "not run: infeasible at probe"
            elif now() > DEADLINE:
                status[st] = "not run: decoding budget exhausted"
            else:
                if check:
                    check_ovn_frozen(cfg_path, s3, cfg)        # global integrity before every stage
                status[st] = "running"
                save()
                t = time.time()
                print(f"\n=== {st} start {time.strftime('%H:%M:%S')} ===", flush=True)
                try:
                    fns[st]()
                    status[st] = f"complete ({(time.time() - t) / 3600:.2f} h in the last session)"
                except StageCheckFailure as e:
                    status[st] = f"stopped: check failure: {e}"
                except BudgetExceeded as e:
                    status[st] = f"unfinished: budget: {e}"
                except SystemExit:
                    raise                                       # global integrity failure: stop everything
                except Exception as e:  # noqa: BLE001        stage-local runtime failure (e.g. out of memory)
                    status[st] = f"failed: runtime error: {type(e).__name__}: {e}"
                free_memory()
            save()
            print(f"{st}: {status[st]}", flush=True)
    except SystemExit as e:
        status["aborted"] = f"global integrity failure: {e}"
        save()
        raise
    DEADLINE = None
    if analyze:
        return cmd_analyze(cfg, cfg_path, s3, check=check)
    return 0


# ---------------------------------------------------------------- selection rules (reference-free, fixed in advance)
def select(cands: list[dict], rule: str) -> int:
    """Index of the chosen candidate; ties -> lowest index (candidate 0 = none_fb, the deterministic decode).
    L: most words.  P: highest average log-prob (non-finite counts as -inf).  C: consensus (medoid): highest mean
    token-sequence similarity to the other candidates (with 2 candidates every score ties -> candidate 0)."""
    if rule in ("L", "Lt"):
        s = [len(c["words"]) for c in cands]
        if rule == "Lt":   # tie-matched to G2 (which prefers the prompted, i.e. non-baseline, member on ties):
            return max(range(len(cands)), key=lambda i: (s[i], i != 0, -i))
    elif rule == "P":
        lp = [float(c.get("avg_logprob", math.nan)) for c in cands]
        s = [v if math.isfinite(v) else -math.inf for v in lp]
    else:
        tk = [sc.assist.norm_tokens(c["text"]) for c in cands]
        s = [np.mean([difflib.SequenceMatcher(None, tk[i], tk[j], autojunk=False).ratio()
                      for j in range(len(cands)) if j != i]) for i in range(len(cands))]
    return max(range(len(cands)), key=lambda i: (s[i], -i))


# ---------------------------------------------------------------- analysis
STAGE_RUNS = {"E7": [f"fp32_{s}" for s in SRC], "E8": [f"u_s{i}" for i in range(1, len(E8_TEMPS) + 1)],
              "E9": [*(f"turbo_{s}" for s in SRC), "turbo_none_fb", f"turbo_{P}_fb"]}
OVN_RUNS = [n for v in STAGE_RUNS.values() for n in v]


def load_ovn_runs(t1: list, names=None) -> tuple[dict, dict, list]:
    d = OVN / "runs"
    man = json.loads((d / "manifest.json").read_text()) if (d / "manifest.json").exists() else {"files": {}}
    out, missing = {}, []
    for name in names or OVN_RUNS:
        f = f"{name}.jsonl"
        m = man["files"].get(f)
        if m is None or m["check_failures"]:
            missing.append(name if m is None else f"{name} (check failures)")
            continue
        if step3.sha256(d / f) != m["sha256"]:
            raise SystemExit(f"{f} changed after its run")
        rows = [json.loads(x) for x in (d / f).read_text().splitlines()]
        keys = [(r["broadcast"], r["window_index"]) for r in rows]
        if len(keys) != len(set(keys)) or sorted(keys) != t1:
            raise SystemExit(f"{f}: does not cover exactly the {len(t1)} tier-1 windows once")
        out[name] = dict(zip(keys, rows))
    return out, man, missing


def nonfinite(rows: dict) -> set:
    return {k for k, r in rows.items() if r.get("avg_logprob") is not None
            and not math.isfinite(float(r["avg_logprob"]))}


def cmd_analyze(cfg, cfg_path, s3, get_events=r4.default_events, check=True, n_boot=None) -> int:
    if check:
        check_ovn_frozen(cfg_path, s3, cfg)
    runs = rx.frozen_runs(s3)
    t1 = rx.tier1_keys(runs)
    ext, _, _ = rx.load_ext_runs(t1)
    ovn, man, missing = load_ovn_runs(t1)
    status = json.loads((OVN / "status.json").read_text()) if (OVN / "status.json").exists() else {}
    for st, names in STAGE_RUNS.items():               # only stages explicitly marked complete are analysed
        if not str(status.get(st, "")).startswith("complete"):
            for n in names:
                if ovn.pop(n, None) is not None:
                    missing.append(f"{n} (stage {st}: {status.get(st, 'no status')})")
    pols = {p: {k: runs[p][k] for k in t1} for p in SRC}
    pols.update({p: ext[p] for p in ("none_fb", f"{P}_fb")})
    pols.update(ovn)
    parts = {p: [p] for p in pols}                     # constituent decodes of every analysed policy
    pas = {p: {k: passes(r) for k, r in rows.items()} for p, rows in pols.items()}
    sec = {p: {k: (float(r["seconds"]) if r.get("seconds") is not None else None) for k, r in rows.items()}
           for p, rows in pols.items()}

    def add(*vals):
        return None if any(v is None for v in vals) else round(sum(vals), 3)
    gates = {}

    def gate(name, u, pr, fn):
        if u in pols and pr in pols:
            ch, fell = {}, 0
            for k in t1:
                c, f = fn(pols[pr][k], pols[u][k])
                ch[k], fell = c, fell + f
            pols[name], parts[name] = ch, [u, pr]
            both = {k: fn is rx.gate_g2 or pols[pr][k] is not ch[k] for k in t1}
            pas[name] = {k: pas[u][k] + pas[pr][k] if both[k] else pas[pr][k] for k in t1}
            sec[name] = {k: add(sec[u][k], sec[pr][k]) if both[k] else sec[pr][k] for k in t1}
            gates[name] = {"windows_using_unprompted": fell, "windows": len(t1)}
    gate("gate_g2_fb", "none_fb", f"{P}_fb", rx.gate_g2)
    gate("gate_g1_d0_turbo", "turbo_none", f"turbo_{P}", rx.gate_g1)
    gate("gate_g2_d0_turbo", "turbo_none", f"turbo_{P}", rx.gate_g2)
    gate("gate_g2_fb_turbo", "turbo_none_fb", f"turbo_{P}_fb", rx.gate_g2)
    sel_freq = {}
    for k_ in E8_K:
        pool = ["none_fb"] + [f"u_s{i}" for i in range(1, k_)]
        if not all(p in pols for p in pool):
            continue
        for rule in ("L", "Lt", "P", "C"):
            name = f"e8_{rule}{k_}"
            idx = {k: select([pols[p][k] for p in pool], rule) for k in t1}
            pols[name] = {k: pols[pool[idx[k]]][k] for k in t1}
            parts[name] = pool
            pas[name] = {k: sum(pas[p][k] for p in pool) for k in t1}
            sec[name] = {k: add(*(sec[p][k] for p in pool)) for k in t1}
            sel_freq[name] = dict(Counter(pool[i] for i in idx.values()))
    win, ent = rx.score_rows(pols, cfg, s3, get_events)
    sdir = OVN / "scores"
    sdir.mkdir(parents=True, exist_ok=True)
    step3._rewrite(sdir / "window_policy.csv", list(win[0]), win)
    step3._rewrite(sdir / "window_entity.csv", list(ent[0]), ent)
    ref_rows = {(r["policy"], r["broadcast"], int(r["window_index"])): r
                for f in (S4 / "scores" / "window_policy.csv", rx.EXT / "scores" / "window_policy.csv")
                for r in step3._rows(f)}
    for r in win:                     # frozen and extension outputs must re-score exactly as before
        f = ref_rows.get((r["policy"], r["broadcast"], r["window_index"]))
        if r["policy"] in (*SRC, "none_fb", f"{P}_fb", "gate_g2_fb") and (
                f is None or any(int(f[x]) != int(r[x]) for x in ("ref", "matched", "unsupported"))):
            raise SystemExit(f"re-scoring {r['policy']} does not reproduce its earlier scores — stop")
    keys, info, by_p = step5.load_windows(sdir / "window_policy.csv")
    M = step5.multiplicities(keys, info, n_boot or step5.N_BOOT)
    one = np.ones(len(keys))
    bad = {p: set().union(*(nonfinite(pols[q]) for q in parts[p])) for p in pols}

    def est(excl=frozenset()):
        E = step5.Estimator(keys, info, by_p)
        E.dom = np.array([k not in excl for k in keys], float)
        return E

    E0 = est()

    def con(pp, sign, zone=False):
        """sum_i sign_i * metric(policy_i): a contrast (2 terms) or a paired DiD (4 terms), same replicates; plus the
        pre-specified paired exclusion of windows where any constituent decode had a non-finite log-prob."""
        if not set(pp) <= set(by_p):
            return None
        out = {}
        excl = set().union(*(bad[p] for p in pp))
        for label, E in (("original", E0), ("nonfinite_excluded", est(excl))):
            out[label] = {m: step5.summarize(sum(s * f(p, one, zone) for p, s in zip(pp, sign)),
                                             sum(s * f(p, M, zone) for p, s in zip(pp, sign)))
                          for m, f in (("unsupported_per_hour", E.rate), ("recall", E.recall))}
        pool = [k for k in keys if (info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"]))
                ] if zone else [k for k in keys if info[k]["stratum"] == "R"]
        out["nonfinite_excluded"]["excluded_windows"] = f"{sum(k in excl for k in pool)}/{len(pool)}"
        return out

    def c2(a, b, zone=False):
        return con([a, b], [1, -1], zone)

    def did(a, b, c, d, zone=False):
        return con([a, b, c, d], [1, -1, -1, 1], zone)
    C = {"E7 P7a [primary] fp32_active_only - fp32_none (R)": c2(f"fp32_{P}", "fp32_none"),
         "E7 DiD7a [primary] precision x prompt: (fp32_active_only - fp32_none) - (active_only - none) (R)":
             did(f"fp32_{P}", "fp32_none", P, "none"),
         "E7 P7b fp32_accumulate_60m - fp32_active_only (zone)": c2(f"fp32_{A}", f"fp32_{P}", True),
         "E7 DiD7b (fp32_accumulate_60m - fp32_active_only) - (accumulate_60m - active_only) (zone)":
             did(f"fp32_{A}", f"fp32_{P}", A, P, True),
         "E7 precision effect without prompt: fp32_none - none (R)": c2("fp32_none", "none"),
         "E7 precision effect with active prompt: fp32_active_only - active_only (R)": c2(f"fp32_{P}", P),
         "E8 [primary] candidate-matched: gate_g2_fb - e8_L2 (R)": c2("gate_g2_fb", "e8_L2"),
         "E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R)": c2("gate_g2_fb", "e8_L4"),
         "E8 tie-matched sensitivity: gate_g2_fb - e8_Lt2 (R)": c2("gate_g2_fb", "e8_Lt2"),
         "E8 tie-matched sensitivity: gate_g2_fb - e8_Lt4 (R)": c2("gate_g2_fb", "e8_Lt4"),
         "E8 compute alone: e8_L2 - none_fb (R)": c2("e8_L2", "none_fb"),
         "E8 compute alone: e8_L4 - none_fb (R)": c2("e8_L4", "none_fb"),
         "E8 other rules: gate_g2_fb - e8_P4 (R)": c2("gate_g2_fb", "e8_P4"),
         "E8 other rules: gate_g2_fb - e8_C4 (R)": c2("gate_g2_fb", "e8_C4"),
         "E9 P9a [primary] turbo_active_only - turbo_none (R)": c2(f"turbo_{P}", "turbo_none"),
         "E9 P9b turbo_accumulate_60m - turbo_active_only (zone)": c2(f"turbo_{A}", f"turbo_{P}", True),
         "E9 DiD model x prompt: (turbo_active_only - turbo_none) - (active_only - none) (R)":
             did(f"turbo_{P}", "turbo_none", P, "none"),
         "E9 mitigation replication: gate_g2_fb_turbo - turbo_none_fb (R)": c2("gate_g2_fb_turbo", "turbo_none_fb"),
         "E9 fallback effect: turbo_active_only_fb - turbo_active_only (R)": c2(f"turbo_{P}_fb", f"turbo_{P}"),
         "E9 model effect without prompt: turbo_none - none (R)": c2("turbo_none", "none")}
    wrow = defaultdict(list)
    for r in win:
        wrow[r["policy"]].append(r)
    desc = {}
    Rk = [k for k in keys if info[k]["stratum"] == "R"]
    if "gate_g2_fb" in pols:
        gates["gate_g2_fb"]["equal_word_count_ties"] = sum(
            len(pols["none_fb"][k]["words"]) == len(pols[f"{P}_fb"][k]["words"]) for k in t1)
    for p in pols:
        secs = [v for v in sec[p].values() if v is not None]
        desc[p] = {"words_per_window": round(np.mean([r["words"] for r in wrow[p]]), 2),
                   "low_logprob_windows": int(sum(r["low_logprob"] for r in wrow[p])),
                   "nonfinite_logprob_windows": len(nonfinite(pols[p])) if parts[p] == [p] else None,
                   "nonfinite_any_constituent": len(bad[p]),
                   "model_passes_per_window": round(np.mean(list(pas[p].values())), 3),
                   "model_passes_per_window_R": round(np.mean([pas[p][k] for k in Rk]), 3),
                   "model_passes_per_window_R_weighted": round(
                       sum(pas[p][k] / info[k]["pi"] for k in Rk) / sum(1 / info[k]["pi"] for k in Rk), 3),
                   "recorded_seconds_per_window": round(float(np.mean(secs)), 2) if len(secs) == len(t1) else None}
    timing = json.loads((OVN / "timing_subset.json").read_text()) if (OVN / "timing_subset.json").exists() else []
    res = {"note": "POST-HOC overnight extension (docs/OVERNIGHT_PROTOCOL.md); frozen estimators and bootstrap",
           "not_run_or_failed": missing, "status": status,
           "contrasts": {k: v for k, v in C.items() if v}, "contrasts_not_available": [k for k, v in C.items() if not v],
           "levels_R": {p: {"unsupported_per_hour": step5.summarize(E0.rate(p, one), E0.rate(p, M)),
                            "recall": step5.summarize(E0.recall(p, one), E0.recall(p, M))} for p in sorted(by_p)},
           "gates": gates, "e8_selection_frequency": sel_freq, "descriptives": desc,
           "timing_subset": {f: round(float(np.mean([r[f] for r in timing])), 3) for f in
                             ("none_seconds", "none_fb_seconds", "active_fb_seconds", "none_fb_attempts",
                              "active_fb_attempts")} if timing else None,
           "timing_subset_not_reproducing": sum(not (r["none_reproduces_frozen"] and r["none_fb_reproduces_ext"]
                                                     and r["active_fb_reproduces_ext"]) for r in timing),
           "decoding_cost": {f: {k: m[k] for k in ("top_level_decode_calls", "cached", "reused", "model_passes",
                                                    "decode_seconds_recorded")} for f, m in man["files"].items()}}
    adir = OVN / "analysis"
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "results.json").write_text(json.dumps(res, indent=1))
    print("\nOVERNIGHT RESULTS (post-hoc; frozen estimators; 95% block-bootstrap CI; aggregates only)")
    print(f"not run / failed: {missing or 'none'}   status: {res['status']}\n")
    for name, c in res["contrasts"].items():
        o, x = c["original"], c["nonfinite_excluded"]
        print(f"  {name}\n      recall {o['recall']['estimate']} {o['recall']['ci95']}   unsupported/h "
              f"{o['unsupported_per_hour']['estimate']} {o['unsupported_per_hour']['ci95']}\n      non-finite excluded "
              f"({x['excluded_windows']}): recall {x['recall']['estimate']} {x['recall']['ci95']}   unsupported/h "
              f"{x['unsupported_per_hour']['estimate']} {x['unsupported_per_hour']['ci95']}")
    print("\nlevels (R):")
    for p, d in res["levels_R"].items():
        print(f"  {p:20s} recall {d['recall']['estimate']} {d['recall']['ci95']}   unsupported/h "
              f"{d['unsupported_per_hour']['estimate']} {d['unsupported_per_hour']['ci95']}   "
              + json.dumps(desc[p]))
    print("\nH7a non-finite avg log-prob windows (tier-1): " + ", ".join(
        f"{q} {desc[q]['nonfinite_logprob_windows']}" for q in (*SRC, *(f"fp32_{x}" for x in SRC),
                                                                 *(f"turbo_{x}" for x in SRC)) if q in desc))
    print(f"\ngates: {json.dumps(gates)}\nE8 selection frequency: {json.dumps(sel_freq)}")
    print(f"timing subset (fresh decodes, {len(timing)} windows): {json.dumps(res['timing_subset'])}; "
          f"not reproducing stored outputs: {res['timing_subset_not_reproducing']}")
    print(f"decoding cost: {json.dumps(res['decoding_cost'])}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("cmd", choices=["lock-turbo", "probe", "protocol-freeze", "run", "analyze"])
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    sys.exit({"lock-turbo": cmd_lock_turbo,
              "probe": lambda: cmd_probe(s3, cfg),
              "protocol-freeze": lambda: cmd_protocol_freeze(a.config, s3, cfg),
              "run": lambda: cmd_run(cfg, a.config, s3),
              "analyze": lambda: cmd_analyze(cfg, a.config, s3)}[a.cmd]())


if __name__ == "__main__":
    main()
