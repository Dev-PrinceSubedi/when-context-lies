"""Run an original experiment in a separate, fully provisioned working copy."""
import argparse
from pathlib import Path
import subprocess
import sys

STAGES = {
    "warning-replay": "run_gate1.py",
    "reference-annotation": "run_step3.py",
    "context-policies": "run_step4.py",
    "context-interference": "run_ext.py",
    "precision-compute-models": "run_overnight.py",
    "decoder-correction": "run_e10.py",
    "turbo-distractors-latency": "run_final.py",
}
ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if workspace == ROOT or ROOT in workspace.parents:
        parser.error("Use a separate workspace outside this repository.")
    entry = workspace / STAGES[args.stage]
    if not entry.is_file():
        parser.error(f"Missing original entry point: {entry}")
    raise SystemExit(subprocess.call([sys.executable, str(entry), *args.arguments], cwd=workspace))


if __name__ == "__main__":
    main()
