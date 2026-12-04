"""Verify the unchanged files carried forward from the research archive."""
from pathlib import Path
import csv
import hashlib

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "reproducibility/source_manifest.csv"


def main():
    with MANIFEST.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    failures = []
    for row in rows:
        path = ROOT / row["path"]
        if not path.is_file() or path.stat().st_size != int(row["bytes"]):
            failures.append(row["path"])
        elif hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            failures.append(row["path"])
    if failures:
        raise SystemExit("Source snapshot differs: " + ", ".join(failures))
    print(f"Verified {len(rows)}/{len(rows)} preserved source files.")


if __name__ == "__main__":
    main()
