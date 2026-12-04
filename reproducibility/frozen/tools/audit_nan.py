"""POST-HOC audit, read-only, no decoding: how often did decoding produce a NaN average log-prob, and how often does
the output contain a stand-alone '!' token (token id 0 in Whisper's vocabulary — the usual result of an argmax over
NaN logits)? Counts only; never prints transcript text. Not part of any freeze.

  python3 tools/audit_nan.py
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_step4 as r4  # noqa: E402

BANG = re.compile(r"(^|\s)!+(?=\s|$)")


def audit(path: Path) -> dict:
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    t1 = [r for r in rows if r.get("tier1", True)]

    def nan(r):
        v = r.get("avg_logprob")
        return isinstance(v, float) and math.isnan(v)
    segs_nan = sum(int(r.get("nan_logprob_segments", 0)) > 0 for r in t1)
    return {"rows": len(rows), "tier1_rows": len(t1),
            "tier1_nan_avg_logprob": sum(nan(r) for r in t1),
            "tier1_any_nan_segment(d2 only)": segs_nan if any("nan_logprob_segments" in r for r in t1) else None,
            "tier1_with_standalone_bang": sum(bool(BANG.search(r.get("text", ""))) for r in t1),
            "tier1_bang_tokens": sum(len(BANG.findall(r.get("text", ""))) for r in t1),
            "tier1_text_starts_with_bang": sum(r.get("text", "").lstrip().startswith("!") for r in t1)}


def main():
    print("POST-HOC NaN / '!' audit (read-only; counts only)\n")
    for label, d in (("FROZEN Step 4 runs", r4.S4 / "runs"), ("extension runs", r4.S4 / "ext" / "runs"),
                     ("superseded A1 runs", r4.S4 / "ext" / "superseded_A1" / "runs")):
        if not d.exists():
            continue
        print(label)
        for f in sorted(d.glob("*.jsonl")):
            print(f"  {f.stem:22s} {json.dumps(audit(f))}")
        print()


if __name__ == "__main__":
    main()
