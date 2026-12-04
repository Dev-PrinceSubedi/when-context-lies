"""Timestamp-rule variants (tools/ts_rules.py) against mlx-whisper 0.4.3 and an independent NumPy port of OpenAI's
reference ApplyTimestampRules. Real MLX; skipped without it. No checkpoint, no audio."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

mx = pytest.importorskip("mlx.core")
pytest.importorskip("mlx_whisper")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ts_rules  # noqa: E402
from mlx_whisper.decoding import ApplyTimestampRules  # noqa: E402
from mlx_whisper.tokenizer import get_tokenizer  # noqa: E402

TOK = get_tokenizer(True, num_languages=100, language="en", task="transcribe")
TB, EOT, V, SB = TOK.timestamp_begin, TOK.eot, 51866, 4


def reference(logits, seq_full, sample_begin=SB, max_init=50):
    """openai-whisper decoding.ApplyTimestampRules.apply, ported line by line to NumPy (one row)."""
    x = logits.copy()
    if TOK.no_timestamps is not None:
        x[TOK.no_timestamps] = -np.inf
    seq = seq_full[sample_begin:]
    last = len(seq) >= 1 and seq[-1] >= TB
    pen = len(seq) < 2 or seq[-2] >= TB
    if last:
        if pen:
            x[TB:] = -np.inf
        else:
            x[:EOT] = -np.inf
    ts = [t for t in seq if t >= TB]
    if ts:
        bound = ts[-1] if (last and not pen) else ts[-1] + 1
        x[TB:bound] = -np.inf
    if len(seq_full) == sample_begin:
        x[:TB] = -np.inf
        x[TB + max_init + 1:] = -np.inf
    with np.errstate(invalid="ignore"):
        lp = x - np.logaddexp.reduce(x)
        if np.logaddexp.reduce(lp[TB:]) > lp[:TB].max():
            x[:TB] = -np.inf
    return x


def cases(n=60, seed=0):
    rng = np.random.default_rng(seed)
    hello = TOK.encode(" hello")[0]
    out = []
    for i in range(n):
        lg = rng.normal(0, 2, V).astype(np.float32)
        if i % 2:
            lg[TB:] += 3.0                                   # timestamps favoured
        body = []
        for _ in range(rng.integers(0, 6)):
            body += [TB + int(rng.integers(0, 1500))] if rng.random() < 0.5 else [hello]
        if i % 3 == 0:
            body += [TB + 40, TB + 40]                       # closed pair at the end
        out.append((lg, [TOK.sot, 1, 2, 3] + body))
    return out


def run(cls, lg, seq):
    return np.array(cls(TOK, SB, 50).apply(mx.array(lg[None]), mx.array([seq])))[0]


def test_no_fix_variant_is_exactly_043():
    for lg, seq in cases():
        np.testing.assert_array_equal(run(ts_rules.make(False, False), lg, seq), run(ApplyTimestampRules, lg, seq))


def test_both_fixes_equal_the_openai_reference():
    for lg, seq in cases(seed=1):
        np.testing.assert_allclose(run(ts_rules.make(True, True), lg, seq), reference(lg, seq), rtol=1e-6, atol=1e-6)


def test_043_masks_every_token_after_a_closed_pair_and_reference_does_not():
    lg = np.full(V, -5.0, np.float32)
    lg[TOK.encode(" hello")[0]] = 2.0
    lg[TB:] = 4.0
    seq = [TOK.sot, 1, 2, 3, TOK.encode(" hello")[0], TB + 10, TB + 10]
    assert np.all(np.isneginf(run(ApplyTimestampRules, lg, seq)))              # defect B: NaN log-softmax, "!"
    assert np.all(np.isneginf(run(ts_rules.make(True, False), lg, seq)))       # fix A alone does not cure it
    assert np.isfinite(run(ts_rules.make(False, True), lg, seq)).any()
    assert np.isfinite(run(ts_rules.make(True, True), lg, seq)).any()


def test_043_allows_decreasing_timestamps_and_fix_a_forbids_them():
    lg = np.zeros(V, np.float32)
    seq = [TOK.sot, 1, 2, 3, TB + 100, TOK.encode(" hello")[0]]
    assert np.isfinite(run(ApplyTimestampRules, lg, seq)[TB + 50])             # defect A
    out = run(ts_rules.make(True, False), lg, seq)
    assert np.all(np.isneginf(out[TB:TB + 101])) and np.isfinite(out[TB + 101])


def test_instrumented_original_rules_do_not_change_decoding(tmp_path, monkeypatch):
    import mlx_whisper.decoding as D
    import run_overnight as ov
    import diag_timestamp_rules as dg
    from tests.test_overnight import _tiny
    from gate1 import whisper_mlx as wm
    _, d, wav = _tiny(tmp_path)
    monkeypatch.setattr(wm, "verified_snapshot", lambda lock: str(d))
    model, tok, _ = ov.load({"repo": "tiny", "revision": "0", "files": {}}, "float16")
    plain = ov.single_pass(model, tok, wav, "Purvis, Petal")
    cls = dg.instrumented(ts_rules.make(False, False))
    monkeypatch.setattr(D, "ApplyTimestampRules", cls)
    cls.events = []
    inst = ov.single_pass(model, tok, wav, "Purvis, Petal")
    strip = lambda o: json.dumps({k: v for k, v in o.items() if k != "seconds"}, sort_keys=True)  # noqa: E731
    assert strip(inst) == strip(plain) and len(cls.events) > 0
    assert {"step", "pre_nan", "all_masked", "nan_after", "closed_pair"} <= set(cls.events[0])
