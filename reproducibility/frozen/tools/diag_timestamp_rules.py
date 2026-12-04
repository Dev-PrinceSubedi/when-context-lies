"""POST-HOC DIAGNOSTIC (structure only; no transcript text, no score, no recall). Nothing frozen is changed.

1. Timing subset: which of the 4 non-reproductions are greedy vs fallback (read-only, from stored files).
2. For every (window, policy) whose FROZEN fp16 single-pass output had a non-finite average log-prob
   (none / active_only / accumulate_60m), re-decode with an instrumented timestamp-rule filter under four variants:
     orig (mlx-whisper 0.4.3 as frozen), A (reference timestamp bound), B (reference timestamp-vs-text decision on
     masked logits), AB (both). Recorded per decode: whether the output's avg log-prob is finite; the first decoding
     step at which the filtered logit row is entirely -inf or contains NaN; whether the logits had NaN BEFORE the
     filter (a numerical failure upstream); whether the step followed a closed timestamp pair.
   `orig` must reproduce the frozen non-finite outputs (text equality, checked, not printed).

  python3 tools/diag_timestamp_rules.py --config config.yaml
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_ext as rx  # noqa: E402
import run_overnight as ov  # noqa: E402
import run_step4 as r4  # noqa: E402
import ts_rules  # noqa: E402

VARIANTS = {"orig": (False, False), "A": (True, False), "B": (False, True), "AB": (True, True)}
POLICIES = ("none", rx.PROMPTED, rx.ACCUM)


def timing_check():
    t = json.loads((ov.OVN / "timing_subset.json").read_text())
    ext = {}
    for p in ("none_fb", f"{rx.PROMPTED}_fb"):
        for x in (rx.EXT / "runs" / f"{p}.jsonl").read_text().splitlines():
            r = json.loads(x)
            ext[(p, f"{r['broadcast']}/{r['window_index']}")] = r
    print("1. timing subset (fresh decode vs stored):")
    for w in t:
        a = ext[(f"{rx.PROMPTED}_fb", w["window"])]
        print(f"   {w['window']}: greedy none reproduces frozen {w['none_reproduces_frozen']}; none_fb {w['none_fb_reproduces_ext']}; "
              f"active_fb {w['active_fb_reproduces_ext']} | active_fb attempts fresh {w['active_fb_attempts']} stored "
              f"{a.get('attempts')} (0 = reused t=0) final_T {a.get('final_temperature')} stored finite "
              f"{math.isfinite(float(a['avg_logprob']))}")


def instrumented(base):
    import mlx.core as mx

    class Instr(base):
        events: list = []

        def apply(self, logits, tokens):
            pre_nan = bool(mx.any(mx.isnan(logits)).item())
            out = super().apply(logits, tokens)
            row = out[0]
            all_masked = bool(mx.all(mx.isinf(row) & (row < 0)).item())
            nan_after = bool(mx.any(mx.isnan(row)).item())
            seq = tokens.tolist()[0][self.sample_begin:]
            tb = self.tokenizer.timestamp_begin
            Instr.events.append({"step": len(seq), "pre_nan": pre_nan, "all_masked": all_masked,
                                 "nan_after": nan_after,
                                 "closed_pair": len(seq) >= 2 and seq[-1] >= tb and seq[-2] >= tb})
            return out
    return Instr


def main(argv=None):
    import mlx_whisper.decoding as D
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    s3 = cfg.get("step3") or {}
    timing_check()
    runs = rx.frozen_runs(s3)
    t1 = rx.tier1_keys(runs)
    pairs = [(k, p) for p in POLICIES for k in t1
             if runs[p][k].get("avg_logprob") is not None and not math.isfinite(float(runs[p][k]["avg_logprob"]))]
    print(f"\n2. frozen fp16 non-finite (window, policy) pairs: {len(pairs)} "
          f"({dict(Counter(p for _, p in pairs))})")
    hashes = json.loads(r4.HASHES.read_text())
    model, tok, _ = ov.load(rx._lock(s3), "float16")
    original = D.ApplyTimestampRules
    summary = {}
    try:
        for name, (fa, fb) in VARIANTS.items():
            cls = instrumented(ts_rules.make(fa, fb))
            D.ApplyTimestampRules = cls
            rows = []
            for k, p in pairs:
                cls.events = []
                wav, _ = rx.window_wav(k, hashes)
                fr = runs[p][k]
                out = ov.single_pass(model, tok, wav, fr["prompt"], "float16")
                ev = cls.events
                bad = [e for e in ev if e["all_masked"] or e["nan_after"]]
                first = bad[0] if bad else None
                rows.append({"window": f"{k[0]}/{k[1]}", "policy": p, "finite": math.isfinite(out["avg_logprob"]),
                             "steps": len(ev), "bad_steps": len(bad),
                             "first_bad_step": first["step"] if first else None,
                             "first_bad_all_masked": first["all_masked"] if first else None,
                             "first_bad_after_closed_pair": first["closed_pair"] if first else None,
                             "prefilter_nan_any": any(e["pre_nan"] for e in ev),
                             "prefilter_nan_at_or_before_first_bad": any(
                                 e["pre_nan"] for e in ev if first and e["step"] <= first["step"]),
                             "reproduces_frozen_text": out["text"] == fr["text"] if name == "orig" else None})
            n = len(rows)
            summary[name] = {
                "decodes": n, "nonfinite": sum(not r["finite"] for r in rows),
                "with_all_masked_or_nan_step": sum(r["bad_steps"] > 0 for r in rows),
                "first_bad_is_all_masked": sum(bool(r["first_bad_all_masked"]) for r in rows),
                "first_bad_after_closed_pair": sum(bool(r["first_bad_after_closed_pair"]) for r in rows),
                "prefilter_nan_any": sum(r["prefilter_nan_any"] for r in rows),
                "prefilter_nan_at_or_before_first_bad": sum(r["prefilter_nan_at_or_before_first_bad"] for r in rows)}
            if name == "orig":
                summary[name]["reproduces_frozen_text"] = sum(bool(r["reproduces_frozen_text"]) for r in rows)
            print(f"\n[{name}] fix_a={fa} fix_b={fb}: " + json.dumps(summary[name]))
            for r in rows:
                print("   " + json.dumps(r))
            ov.free_memory()
    finally:
        D.ApplyTimestampRules = original
    out = ov.OVN.parent / "analysis_posthoc" / "diag_timestamp_rules.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"pairs": len(pairs), "summary": summary}, indent=1))
    print(f"\n-> {out}")


if __name__ == "__main__":
    main()
