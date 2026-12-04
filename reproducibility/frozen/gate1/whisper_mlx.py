"""Step 4 engine: Whisper large-v3 through mlx-whisper on the Mac, with frozen decoding settings.

Context reaches the model ONLY through `initial_prompt`. Settings chosen so that nothing but the prompt can make
two policies decode differently: one temperature (0.0, no fallback retries), no silence skipping, no
compression/log-prob thresholds, no conditioning on previous text, English, transcribe.

mlx-whisper encodes the prompt as tokenizer.encode(" " + prompt.strip()); the decoder keeps only the LAST
n_text_ctx//2 - 1 = 223 prompt tokens, which would silently drop the FIRST (most important, active) names.
We therefore cut every list ourselves, in order, to <= 223 tokens with the same tokenizer, so the decoder
never truncates.

ONE decoding pass per 30 s window (single_pass). mlx_whisper.transcribe() (0.4.3, like openai-whisper) re-decodes
the audio after the last timestamp in a second pass, and with condition_on_previous_text=False that second pass
gets NO prompt (prompt_reset_since): the last seconds of a window would be transcribed unprompted under every
policy. single_pass() runs model.decode() once on the 30 s mel (exactly what transcribe() does for its first pass),
keeps every segment including the last unfinished one, and adds word times with the library's own
add_word_timestamps on that same pass. Word times never feed back into the text.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

MODEL_REPO = "mlx-community/whisper-large-v3-mlx"
PROMPT_TOKEN_BUDGET = 223
DECODE = {"language": "en", "task": "transcribe", "temperature": 0.0, "condition_on_previous_text": False,
          "compression_ratio_threshold": None, "logprob_threshold": None, "no_speech_threshold": None,
          "word_timestamps": True, "fp16": True}
# word_timestamps: word start times (cross-attention alignment, deterministic) are needed for the scoring edge rule
# (docs/STEP4_ANALYSIS_PLAN.md section 5); they do not feed back into decoding of the text.


def prompt_tokens(tokenizer, prompt: str) -> int:
    return len(tokenizer.encode(" " + prompt.strip())) if prompt.strip() else 0


def build_prompt(names: list[str], tokenizer, budget: int = PROMPT_TOKEN_BUDGET) -> dict:
    """Order-preserving greedy cut: names are kept from the front (active names first) until the next one would
    exceed the budget. Duplicates (case-insensitive) are dropped. Never padded."""
    kept, seen = [], set()
    for n in names:
        k = " ".join(n.casefold().split())
        if not k or k in seen:
            continue
        if prompt_tokens(tokenizer, ", ".join(kept + [n])) > budget:
            break
        kept.append(n)
        seen.add(k)
    p = ", ".join(kept)
    return {"prompt": p, "tokens": prompt_tokens(tokenizer, p), "names_offered": len(names),
            "names_used": len(kept), "kept": kept, "truncated": len(kept) < len({" ".join(x.casefold().split()) for x in names if x.strip()})}


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_files(path: str | Path) -> dict:
    return {f.name: _sha256(f) for f in sorted(Path(path).iterdir()) if f.is_file()}


def create_lock(lock_path: Path, repo: str = MODEL_REPO, revision: str | None = None) -> dict:
    """Resolve ONE revision, download exactly that snapshot, and record it with the sha256 of every file."""
    from huggingface_hub import HfApi, snapshot_download
    rev = revision or HfApi().model_info(repo).sha
    path = snapshot_download(repo, revision=rev)
    lock = {"repo": repo, "revision": rev, "files": snapshot_files(path)}
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock, indent=1, sort_keys=True))
    return lock


def verified_snapshot(lock: dict) -> str:
    """Local path of the pinned snapshot; refuses if any file differs from the lock."""
    from huggingface_hub import snapshot_download
    path = snapshot_download(lock["repo"], revision=lock["revision"])
    got = snapshot_files(path)
    if got != lock["files"]:
        raise RuntimeError(f"model snapshot does not match engine_lock.json ({lock['repo']}@{lock['revision']})")
    return path


def segments_from_tokens(tokens: list[int], timestamp_begin: int, eot: int, duration: float,
                         time_precision: float = 0.02) -> list[dict]:
    """Split one decoding pass into timestamped segments like transcribe() does, but KEEP the last unfinished
    segment (transcribe() would drop it and re-decode that audio without the prompt)."""
    is_ts = [t >= timestamp_begin for t in tokens]
    cuts = [i + 1 for i in range(len(tokens) - 1) if is_ts[i] and is_ts[i + 1]]
    segs, last = [], 0
    bounds = cuts + ([len(tokens)] if (not cuts or cuts[-1] < len(tokens)) else [])
    for c in bounds:
        part = tokens[last:c]
        last = c
        text = [t for t in part if t < eot]
        if not text:
            continue
        ts = [t - timestamp_begin for t in part if t >= timestamp_begin]
        start = ts[0] * time_precision if ts and part[0] >= timestamp_begin else (segs[-1]["end"] if segs else 0.0)
        end = ts[-1] * time_precision if ts and part[-1] >= timestamp_begin and len(ts) > (1 if part[0] >= timestamp_begin else 0) else duration
        segs.append({"seek": 0, "start": start, "end": max(end, start), "tokens": part})
    return segs


class Engine:
    """Loads the model from the pinned, hash-verified local snapshot (never 'latest')."""

    def __init__(self, lock: dict):
        import mlx.core as mx
        from mlx_whisper.load_models import load_model
        from mlx_whisper.tokenizer import get_tokenizer
        self.lock = lock
        self.path = verified_snapshot(lock)
        self.model = load_model(self.path, dtype=mx.float16 if DECODE["fp16"] else mx.float32)
        self.tokenizer = get_tokenizer(self.model.is_multilingual, num_languages=self.model.num_languages,
                                       language="en", task="transcribe")

    def transcribe_full(self, wav: str | Path, prompt: str) -> dict:
        """One decoding pass over a <= 30 s file with the prompt; text plus word start/end times."""
        import mlx.core as mx
        from mlx_whisper.audio import N_FRAMES, N_SAMPLES, HOP_LENGTH, SAMPLE_RATE, load_audio, \
            log_mel_spectrogram, pad_or_trim
        from mlx_whisper.decoding import DecodingOptions
        from mlx_whisper.timing import add_word_timestamps
        tok = self.tokenizer
        audio = load_audio(str(wav))
        mel = log_mel_spectrogram(audio, n_mels=self.model.dims.n_mels, padding=N_SAMPLES)
        content_frames = mel.shape[-2] - N_FRAMES
        if content_frames > N_FRAMES + 2:
            raise ValueError(f"{wav}: longer than one 30 s window; single_pass needs <= 30 s audio")
        n = min(N_FRAMES, content_frames)
        seg = pad_or_trim(mel[:n], N_FRAMES, axis=-2).astype(mx.float16 if DECODE["fp16"] else mx.float32)
        opts = DecodingOptions(task=DECODE["task"], language=DECODE["language"], temperature=DECODE["temperature"],
                               prompt=prompt if prompt.strip() else None, fp16=DECODE["fp16"],
                               without_timestamps=False)
        res = self.model.decode(seg, opts)
        tokens = [int(t) for t in res.tokens]
        text = tok.decode([t for t in tokens if t < tok.eot]).strip()
        segs = segments_from_tokens(tokens, tok.timestamp_begin, tok.eot, n * HOP_LENGTH / SAMPLE_RATE)
        if DECODE["word_timestamps"] and segs:
            add_word_timestamps(segments=segs, model=self.model, tokenizer=tok, mel=seg, num_frames=n,
                                last_speech_timestamp=0.0)
        words = [{"word": w["word"], "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
                 for s_ in segs for w in s_.get("words", [])]
        return {"text": text, "words": words, "n_segments": len(segs), "n_tokens": len(tokens),
                "avg_logprob": round(float(res.avg_logprob), 4), "no_speech_prob": round(float(res.no_speech_prob), 4)}

    def transcribe(self, wav: str | Path, prompt: str) -> str:
        return self.transcribe_full(wav, prompt)["text"]

    def provenance(self) -> dict:
        return engine_provenance(self.lock)


def engine_provenance(lock: dict) -> dict:
    import platform
    from importlib.metadata import version
    out = {"repo": lock["repo"], "revision": lock["revision"], "files": lock["files"], "decode": DECODE,
           "decoder": "single_pass_v1", "prompt_budget": PROMPT_TOKEN_BUDGET, "python": platform.python_version()}
    for pkg in ("mlx-whisper", "mlx", "mlx-metal", "numpy", "tiktoken", "huggingface-hub"):
        try:
            out[pkg] = version(pkg)
        except Exception:  # noqa: BLE001
            out[pkg] = None
    return out


def call_fingerprint(wav_sha256: str, prompt: str, provenance: dict) -> str:
    """Identical (audio, prompt, COMPLETE frozen engine provenance) -> identical deterministic output."""
    blob = json.dumps([wav_sha256, prompt, provenance], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()
