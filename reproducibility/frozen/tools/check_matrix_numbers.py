"""Check every 'estimate [low, high]' interval in docs/EVIDENCE_MATRIX.md against the evidence registry (.md) and the
experiment log. An interval passes if the same three numbers (to 0.05, in pp or per hour; log fractions are also
read ×100) appear in either source. Read-only.

  python3 tools/check_matrix_numbers.py [--registry data/step4/evidence/evidence_registry.md]
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUM = r"[+\-−]?\d+(?:\.\d+)?"
TRIPLE = re.compile(rf"({NUM})\s*(?:%|pp|/h)?\s*\[({NUM}),\s*({NUM})\]")


def f(x: str) -> float:
    return float(x.replace("−", "-").replace("+", ""))


def triples(text: str, also_x100=False) -> list[tuple[float, float, float]]:
    out = []
    for m in TRIPLE.finditer(text):
        t = tuple(f(g) for g in m.groups())
        out.append(t)
        if also_x100:
            out.append(tuple(v * 100 for v in t))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=str(ROOT / "data/step4/evidence/evidence_registry.md"))
    ap.add_argument("--matrix", default=str(ROOT / "docs/EVIDENCE_MATRIX.md"))
    ap.add_argument("--log", default=str(ROOT / "EXPERIMENT_LOG.md"))
    a = ap.parse_args(argv)
    src = triples(Path(a.registry).read_text()) + triples(Path(a.log).read_text(), also_x100=True)
    bad, n = [], 0
    for i, line in enumerate(Path(a.matrix).read_text().splitlines(), 1):
        for t in triples(line):
            n += 1
            if not any(all(abs(x - y) <= 0.051 for x, y in zip(t, s)) for s in src):
                bad.append((i, t))
    print(f"{n} intervals checked; {n - len(bad)} found in the registry or log")
    for i, t in bad:
        print(f"  NOT FOUND line {i}: {t}")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
