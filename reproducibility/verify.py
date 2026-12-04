"""Verify the frozen snapshot and all byte-identical publication copies."""
import csv
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FROZEN = ROOT / "reproducibility/frozen"


def main():
    subprocess.run([sys.executable, str(FROZEN / "reproducibility/verify_source.py")], check=True)
    with (ROOT / "reproducibility/publication_manifest.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        for path in (ROOT / row["publication_path"], FROZEN / row["frozen_path"]):
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise SystemExit(f"Checksum mismatch: {path}")
    print(f"Verified {len(rows)}/{len(rows)} publication copies.")


if __name__ == "__main__":
    main()
