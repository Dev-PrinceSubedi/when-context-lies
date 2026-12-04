"""Run Whisper on sampled clips under each context policy.

Conditions per clip (lists are the ones known at the clip's START time):
  none, active_only, accumulate, recency_decay, delayed_<D>, history_aware
history_aware = active_only + recently ended names that appear in the system's
own no-context transcript of the preceding history window (past audio only).

Every list is cut, in its given (recency) order, to a fixed maximum prompt
budget in Whisper tokens. Short lists are never padded. The token count actually
used is saved for every call so prompt length can be checked as a confounder.

Backends: faster-whisper (default; CUDA or CPU) or openai-whisper.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .nwsparse import normalize_name

PROMPT_PREFIX = ""  # names only; a fixed prefix would itself bias decoding
WHISPER_PROMPT_MAX_TOKENS = 223  # openai-whisper keeps at most n_text_ctx // 2 - 1 prompt tokens
# Honest label (ChatGPT audit): this is NOT a sequential rollout of the history-aware system.
# The 'past output' is an independent no-context transcript of the preceding window. A live
# system would condition on its own earlier context-biased output; the main study must run
# that sequential, causal rollout over whole broadcasts.
HISTORY_MODE = "no-context proxy over the preceding history window (not a sequential rollout)"


class TokenCounter:
    def __init__(self, hf_tokenizer=None):
        self._hf = hf_tokenizer
        self._ow = None
        if self._hf is None:
            try:
                from whisper.tokenizer import get_tokenizer  # openai-whisper
                self._ow = get_tokenizer(multilingual=True)
            except Exception:  # noqa: BLE001
                self._ow = None
        self.exact = self._hf is not None or self._ow is not None

    def count(self, text: str) -> int:
        if self._hf is not None:
            return len(self._hf.encode(" " + text, add_special_tokens=False).ids)
        if self._ow is not None:
            return len(self._ow.encode(" " + text))
        return int(len(text.split()) * 1.6) + 1  # rough fallback, flagged in output


def build_prompt(names: list[str], budget: int, counter: TokenCounter) -> tuple[str, int, int]:
    """Greedy, order-preserving cut to the token budget. Returns (prompt, tokens, names_used)."""
    kept: list[str] = []
    for n in names:
        cand = PROMPT_PREFIX + ", ".join(kept + [n])
        if counter.count(cand) > budget:
            break
        kept.append(n)
    prompt = PROMPT_PREFIX + ", ".join(kept)
    return prompt, (counter.count(prompt) if kept else 0), len(kept)


class Transcriber:
    def __init__(self, backend: str = "faster-whisper", model: str = "large-v3", device: str = "auto",
                 compute_type: str = "auto", language: str = "en", beam_size: int = 5):
        self.backend, self.language, self.beam_size = backend, language, beam_size
        if backend == "faster-whisper":
            from faster_whisper import WhisperModel
            self.model = WhisperModel(model, device=device, compute_type=compute_type)
            self.counter = TokenCounter(getattr(self.model, "hf_tokenizer", None))
        elif backend == "openai-whisper":
            import whisper
            self.model = whisper.load_model(model, device=None if device == "auto" else device)
            self.counter = TokenCounter()
        else:
            raise ValueError(f"unknown backend {backend}")

    def transcribe(self, wav: str | Path, prompt: str | None) -> str:
        if self.backend == "faster-whisper":
            segs, _ = self.model.transcribe(
                str(wav), language=self.language, beam_size=self.beam_size, temperature=0.0,
                initial_prompt=prompt or None, condition_on_previous_text=False, vad_filter=False)
            return " ".join(s.text.strip() for s in segs).strip()
        res = self.model.transcribe(
            str(wav), language=self.language, beam_size=self.beam_size, temperature=0.0,
            initial_prompt=prompt or None, condition_on_previous_text=False, fp16=False)
        return res["text"].strip()


def history_aware_list(active: list[str], candidates: list[str], past_text: str) -> list[str]:
    """Keep a recently ended name only if the system itself said it in the past window."""
    past = f" {normalize_name(past_text)} "
    hist = [c for c in candidates if f" {normalize_name(c)} " in past]
    seen, out = set(), []
    for n in active + hist:
        k = normalize_name(n)
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


def clip_fingerprint(clip: dict, asr_cfg: dict, budget: int) -> str:
    """Hash of everything an ASR result depends on: audio bytes, history audio bytes, timing,
    policy lists, and model settings. Clip ids alone are not enough (ChatGPT round-2 finding 3)."""
    h = hashlib.sha256()
    for key in ("wav", "history_wav"):
        path = clip.get(key)
        h.update(key.encode())
        if path and Path(path).exists():
            h.update(Path(path).read_bytes())
        else:
            h.update(b"<none>")
    meta = {k: clip.get(k) for k in ("media_start", "media_end", "utc_start", "lists", "history_candidates")}
    settings = {k: asr_cfg.get(k) for k in ("backend", "model", "language", "beam_size", "compute_type")}
    h.update(json.dumps([meta, settings, budget, HISTORY_MODE, PROMPT_PREFIX], sort_keys=True, default=str).encode())
    return h.hexdigest()


def run_clip(tr: Transcriber, clip: dict, budget: int, past_text: str | None) -> list[dict]:
    rows = []
    lists = dict(clip["lists"])
    if past_text is not None:
        lists["history_aware"] = history_aware_list(lists["active_only"], clip["history_candidates"], past_text)
    rows.append({"clip_id": clip["clip_id"], "condition": "none", "prompt": "", "prompt_tokens": 0,
                 "names_offered": 0, "names_used": 0, "text": tr.transcribe(clip["wav"], None),
                 "exact_token_count": tr.counter.exact})
    for cond, names in lists.items():
        prompt, ntok, used = build_prompt(names, budget, tr.counter)
        text = tr.transcribe(clip["wav"], prompt) if used else rows[0]["text"]
        rows.append({"clip_id": clip["clip_id"], "condition": cond, "prompt": prompt, "prompt_tokens": ntok,
                     "names_offered": len(names), "names_used": used, "text": text,
                     "exact_token_count": tr.counter.exact,
                     "history_mode": HISTORY_MODE if cond == "history_aware" else None})
    return rows


def append_jsonl(rows: list[dict], path: str | Path) -> None:
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def read_jsonl(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
