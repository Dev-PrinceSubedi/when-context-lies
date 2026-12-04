"""Timestamp-rule variants for mlx-whisper 0.4.3 (diagnostic; nothing frozen imports this).

mlx-whisper 0.4.3 `ApplyTimestampRules.apply` differs from OpenAI's reference implementation in two ways:
  A. "timestamps shouldn't decrease": it collects token POSITIONS (`i for i, v in enumerate(seq) if v > tb`) and uses
     the last position as the upper bound of a vocabulary slice that starts at tb (~50 k). The slice is empty, so
     decreasing timestamps and zero-length segments are never forbidden; `>` also skips <|0.00|>. (mlx-examples
     issue #1463.)
  B. "timestamp vs text": it compares the timestamp and text probability mass on the UNMASKED logits. After a closed
     timestamp pair, the reference masks every timestamp first, so timestamps can no longer win. 0.4.3 can decide
     "timestamp" anyway and then also mask all text, so every token is -inf: log-softmax is NaN and the greedy argmax
     returns token 0 ("!"). (PR #1454 describes the same condition.)

`make(fix_a, fix_b)` returns a subclass with either or both reference behaviours. With neither fix it is the
original code path (super().apply)."""
from __future__ import annotations

import numpy as np


def make(fix_a: bool, fix_b: bool):
    import mlx.core as mx
    from mlx_whisper.decoding import ApplyTimestampRules

    class Rules(ApplyTimestampRules):
        FIX = (fix_a, fix_b)

        def apply(self, logits, tokens):
            if not (fix_a or fix_b):
                return super().apply(logits, tokens)
            tb, eot = self.tokenizer.timestamp_begin, self.tokenizer.eot
            mask = np.zeros(logits.shape, np.float32)
            if self.tokenizer.no_timestamps is not None:
                mask[:, self.tokenizer.no_timestamps] = -np.inf
            tok = tokens.tolist()
            for k in range(len(tok)):
                seq = tok[k][self.sample_begin:]
                last_ts = len(seq) >= 1 and seq[-1] >= tb
                pen_ts = len(seq) < 2 or seq[-2] >= tb
                if last_ts:
                    if pen_ts:
                        mask[k, tb:] = -np.inf
                    else:
                        mask[k, :eot] = -np.inf
                if fix_a:                                   # reference: values, >=, +1 unless an open pair
                    ts = [v for v in seq if v >= tb]
                    if ts:
                        bound = ts[-1] if (last_ts and not pen_ts) else ts[-1] + 1
                        mask[k, tb:bound] = -np.inf
                else:                                       # 0.4.3 behaviour, unchanged
                    ts = [i for i, v in enumerate(seq) if v > tb]
                    if ts:
                        bound = ts[-1]
                        if not bound or pen_ts:
                            bound += 1
                        mask[k, tb:bound] = -np.inf
            if len(tok[0]) == self.sample_begin:
                mask[:, :tb] = -np.inf
                if self.max_initial_timestamp_index is not None:
                    mask[:, tb + self.max_initial_timestamp_index + 1:] = -np.inf
            mask = mx.array(mask)
            basis = logits + mask if fix_b else logits      # reference decides on the masked logits
            logprobs = basis - mx.logsumexp(basis, axis=-1, keepdims=True)
            ts_lp = logprobs[:, tb:].logsumexp(axis=-1, keepdims=True)
            text_max = logprobs[:, :tb].max(axis=-1, keepdims=True)
            mask[:, :tb] = mx.where(ts_lp > text_max, -mx.inf, mask[:, :tb])
            return logits + mask

    Rules.__name__ = f"ApplyTimestampRules_A{int(fix_a)}B{int(fix_b)}"
    return Rules
