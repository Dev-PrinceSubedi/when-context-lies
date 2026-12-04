"""Build the shareable research archive (READ-ONLY on the project; writes only the ZIP and its report).

Walks the project, sorts every file into INCLUDED or LOCAL-ONLY by fixed rules, scans included data files for
transcript-like fields, re-checks every freeze record's code hashes against the archived code, and writes a ZIP with
a manifest (path, bytes, sha256, category), SHA256SUMS, the list of local-only files and an environment record.

  python3 tools/make_archive.py --dry-run                 # print what would be included/excluded; write nothing
  python3 tools/make_archive.py --out ~/Downloads         # build the ZIP

Never included: broadcast audio/video, captions, read-alongs, machine transcripts (all decode run outputs),
annotation working files, the human reference annotations (unless --include-reference), local_only material,
model weights, virtual environments, caches, credentials/secrets, other ZIPs, files over --max-mb.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import platform
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".venv", "venv", ".git", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", ".cache",
             "huggingface", "mlx_models", ".ipynb_checkpoints"}
MEDIA = {".wav", ".mp3", ".m4a", ".mp4", ".flac", ".ogg", ".opus", ".webm", ".aac", ".mov", ".mkv", ".avi"}
CAPTION = {".vtt", ".srt", ".ass", ".ttml", ".sbv", ".json3", ".docx"}
WEIGHTS = {".safetensors", ".npz", ".bin", ".pt", ".pth", ".gguf", ".ckpt", ".onnx", ".h5"}
SECRET_NAMES = re.compile(r"(^\.env|credential|secret|token|\.pem$|\.key$|id_rsa|\.p12$|cookies?\.txt$)", re.I)
SECRET_KEYS = re.compile(r"^\s*[\w.-]*(api[_-]?key|token|secret|password|passwd|cookie|authorization)\s*[:=]",
                         re.I | re.M)                     # the key NAME ends in one of these (not prompt_token_budget)
# local-only directories (any path segment, or a path prefix)
LOCAL_SEGMENTS = {"runs": "decode run outputs (machine transcripts of broadcast audio)",
                  "superseded_A1": "superseded E2a decode outputs (machine transcripts)",
                  "superseded_A2_runs": "superseded E2a decode outputs (machine transcripts)",
                  "local_only": "local-only examples (transcript excerpts)",
                  "audio": "broadcast audio clips", "audio_check": "broadcast audio checks",
                  "cache": "decode cache (machine transcripts)",
                  "repro_subset": "reproducibility re-decodes (machine transcripts)",
                  "timing_subset": "timing re-decodes (may hold transcripts)"}
LOCAL_PREFIXES = {"data/step3/local": "annotation working files (read-alongs, machine transcripts, label sheets)",
                  "data/audio": "broadcast audio", "data/captions": "YouTube captions",
                  "data/transcripts": "transcripts"}
# any directory with one of these names holds annotation working material or transcripts
WORKING_SEGMENTS = {"readalong": "read-along transcripts", "readalongs": "read-along transcripts",
                    "read_along": "read-along transcripts", ".backups": "annotation sheet backups",
                    "backups": "backups of working files", "blind_records": "blind-pass records",
                    "transcripts": "transcripts", "captions": "captions", "subtitles": "captions"}
TEXT_OK_DIRS = ("docs/", "tests/", "reproducibility/")
TEXT_OK_NAMES = re.compile(r"(checksum|sha256|status|manifest|requirements|test_output)", re.I)
PUBLIC_TEXT_DIRS = ("data/raw_products/",)               # NWS text products: US government, public domain
# must be present and included, or the build fails (everything needed to audit the numbers and redraw the figures)
REQUIRED = ["data/step4/evidence/evidence_registry.json", "data/step4/evidence/evidence_registry.md",
            "data/step4/analysis/results.json", "data/step4/ext/analysis/results.json",
            "data/step4/overnight/analysis/results.json", "data/step4/e10/analysis/results.json",
            "data/step4/final/analysis/results.json", "data/step4/scores/window_policy.csv",
            "data/step4/freeze.json", "data/step4/ext/ext_freeze.json", "data/step4/overnight/overnight_freeze.json",
            "data/step4/e10/e10_freeze.json", "data/step4/final/final_freeze.json",
            "tools/build_evidence.py", "tools/make_figures.py", "tools/make_pub_figures.py", "run_step4.py",
            "EXPERIMENT_LOG.md", "docs/RESEARCH_HANDOFF.md", "docs/EVIDENCE_MATRIX.md",
            "gate1/studio.py", "gate1/studio.html"]
REFERENCE_PREFIX = "data/step3/reference_v1"
REFERENCE_LIKE = ("window_entity",)                     # per-entity score rows name the places heard
JSON_TEXT_KEYS = re.compile(r'"(words|text|segments|transcript|heard_as|caption|tokens|token_text|'
                            r'decoded|hypothesis|hyp)"\s*:')
PROSE = re.compile(r"(?:\b[a-z]{2,}\b[ ,.]+){14,}")          # 14+ lowercase words in a row: looks like speech
LOG_NAME = re.compile(r"(^|_)(run_)?(probe_|closeout_)?log(_[\w-]+)?\.txt$|_log\.txt$", re.I)
NUMERIC = re.compile(r"^(-?\d+(\.\d+)?([eE][-+]?\d+)?|nan|true|false|)$", re.I)
CSV_TEXT_COLS = {"heard_as", "text", "words", "transcript", "caption", "notes", "hypothesis", "prompt",
                 "canonical_name", "alternatives", "suggested"}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def classify(rel: str, p: Path, max_bytes: int, include_reference: bool) -> tuple[bool, str]:
    """(included?, category or reason)."""
    parts = rel.split("/")
    suf = p.suffix.lower()
    if suf == ".zip":
        return False, "other ZIP archives"
    if p.name in (".DS_Store", "Thumbs.db"):
        return False, "OS metadata"
    if SECRET_NAMES.search(p.name) and suf not in (".py", ".md"):
        return False, "possible credentials (by file name)"
    if suf in MEDIA:
        return False, "broadcast audio/video"
    if suf in CAPTION:
        return False, "captions / supplied transcript documents"
    if suf in WEIGHTS:
        return False, "model weights / binary tensors"
    if parts[0] == "annotation" and suf != ".md":
        return False, "annotation working files (label sheets, read-alongs, backups)"
    for seg in parts[:-1]:
        if seg in WORKING_SEGMENTS:
            return False, WORKING_SEGMENTS[seg]
        if seg.startswith("cache"):
            return False, "decode cache (machine transcripts)"
    if suf in (".txt", ".log") and "/" in rel and not rel.startswith(TEXT_OK_DIRS + PUBLIC_TEXT_DIRS) \
            and not TEXT_OK_NAMES.search(p.name):
        if not LOG_NAME.search(p.name):
            return False, "free-text file outside docs/tests (could be a transcript)"
        if PROSE.search(p.read_text(errors="ignore")):
            return False, "log with prose-like lines (could quote a transcript; review manually)"
    for pre, why in LOCAL_PREFIXES.items():
        if rel == pre or rel.startswith(pre + "/"):
            return False, why
    if rel.startswith(REFERENCE_PREFIX + "/") and not include_reference:
        return False, "human reference annotations (place names heard; kept local unless --include-reference)"
    if any(x in p.name for x in REFERENCE_LIKE) and not include_reference:
        return False, "per-entity score rows (place names heard; kept local unless --include-reference)"
    is_manifest = p.name.startswith("manifest") and suf == ".json"     # run manifests hold hashes only
    for seg in parts[:-1]:
        if seg in LOCAL_SEGMENTS and not is_manifest:
            return False, LOCAL_SEGMENTS[seg]
    if p.stat().st_size > max_bytes:
        return False, f"larger than {max_bytes // 2**20} MB"
    if p.name in ("config.yaml", "config.yml") or suf in (".yaml", ".yml", ".toml", ".ini", ".cfg", ".txt", ".json"):
        try:
            head = p.read_text(errors="ignore")[:2_000_000]
        except OSError:
            head = ""
        m = SECRET_KEYS.search(head)
        if p.name.lower().startswith("requirements"):           # package pins: only URLs with credentials count
            m = re.search(r"://[^/\s:@]+:[^@\s]+@", head)
        if m:
            key = m.group(0).split("=")[0].split(":")[0].strip()[:40] if not p.name.lower().startswith(
                "requirements") else "URL with credentials"
            return False, f"possible secret (field '{key}')"
    scan = parts[0] != "tests"
    if scan and suf in (".json", ".jsonl"):
        txt = p.read_text(errors="ignore")
        if JSON_TEXT_KEYS.search(txt):
            return False, "data file with transcript-like fields (review manually before sharing)"
    if scan and suf in (".csv", ".tsv"):
        first = p.read_text(errors="ignore").splitlines()[:1]
        cols = {c.strip().strip('"').lower() for c in (first[0].split("," if suf == ".csv" else "\t") if first else [])}
        hit = cols & CSV_TEXT_COLS
        if hit and not include_reference:                     # a column named "words" may only be a word COUNT
            rows = list(csv.DictReader(io.StringIO(p.read_text(errors="ignore"))))[:500]
            texty = sorted(c for c in hit
                           if any(not NUMERIC.match(str(r.get(k) or "").strip())
                                  for r in rows for k in r if k and k.strip().lower() == c))
            if texty:
                return False, "data table with text columns (" + ", ".join(texty) + ")"
    cat = ("test" if parts[0] == "tests" else
           "code" if suf in (".py", ".html", ".js", ".css") else
           "protocol/docs" if parts[0] == "docs" or suf == ".md" else
           "figure" if suf in (".png", ".pdf", ".svg") else
           "dataset construction (warning replay, public NWS data)" if parts[0] == "outputs" or
           rel.startswith(PUBLIC_TEXT_DIRS) else
           "manifest/freeze" if re.search(r"(manifest|freeze|lock|sha256|checksums)", p.name, re.I) else
           "results/data" if parts[0] == "data" else "config/other")
    return True, cat


def walk(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_dir() or any(s in SKIP_DIRS for s in p.relative_to(root).parts[:-1]) or p.is_symlink():
            continue
        yield p.relative_to(root).as_posix(), p


def freeze_code_check(root: Path, included: dict) -> list[dict]:
    """Every freeze JSON: re-hash the code files it lists ("code/<path>" keys) in the archived tree."""
    out = []
    for rel in sorted(included):
        if not re.search(r"freeze[^/]*\.json$", rel):
            continue
        try:
            d = json.loads((root / rel).read_text())
        except (OSError, json.JSONDecodeError):
            continue
        hashes = {}

        def grab(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if isinstance(k, str) and k.startswith("code/") and isinstance(v, str):
                        hashes[k[5:]] = v
                    else:
                        grab(v)
        grab(d)
        for path, want in sorted(hashes.items()):
            f = root / path
            now = sha256(f) if f.is_file() else None
            out.append({"freeze": rel, "code": path, "match": now == want,
                        "status": "match" if now == want else ("missing" if now is None else "CHANGED since freeze")})
    return out


def environment() -> str:
    lines = [f"generated_utc: {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}",
             f"python: {sys.version.split()[0]}", f"platform: {platform.platform()}", f"machine: {platform.machine()}"]
    try:
        free = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, timeout=120)
        lines += ["", "pip freeze:", free.stdout.strip()]
    except (OSError, subprocess.SubprocessError) as e:
        lines += [f"pip freeze failed: {e}"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path.home() / "Downloads"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--include-reference", action="store_true",
                    help="also include the frozen reference annotations and per-entity score rows")
    ap.add_argument("--max-mb", type=int, default=50)
    ap.add_argument("--strict", action="store_true", help="fail if any freeze-recorded code hash does not match")
    a = ap.parse_args(argv)
    inc, exc = {}, []
    for rel, p in walk(ROOT):
        ok, cat = classify(rel, p, a.max_mb * 2**20, a.include_reference)
        if ok:
            inc[rel] = cat
        else:
            exc.append((rel, cat, p.stat().st_size))
    by = {}
    for rel, cat in inc.items():
        by.setdefault(cat, []).append(rel)
    exby = {}
    for rel, cat, n in exc:
        exby.setdefault(cat, [0, 0])
        exby[cat][0] += 1
        exby[cat][1] += n
    print(f"INCLUDED {len(inc)} files:", json.dumps({k: len(v) for k, v in sorted(by.items())}))
    print(f"LOCAL-ONLY {len(exc)} files:")
    for cat, (n, b) in sorted(exby.items()):
        print(f"  {n:5d}  {b / 2**20:9.1f} MB  {cat}")
    why = {rel: cat for rel, cat, _ in exc}
    missing = [(r, "not in the project" if r not in why else f"excluded: {why[r]}") for r in REQUIRED if r not in inc]
    if missing:
        print("REQUIRED FILES MISSING OR EXCLUDED (build stops):")
        for r, m in missing:
            print(f"  {r}: {m}")
    else:
        print(f"required files: {len(REQUIRED)}/{len(REQUIRED)} included")
    fc = freeze_code_check(ROOT, inc)
    bad = [x for x in fc if not x["match"]]
    print(f"freeze code check: {len(fc)} code hashes in freeze records; {len(fc) - len(bad)} match the archived code")
    for x in bad:
        print(f"  FREEZE CODE MISMATCH: {x['code']} ({x['status']}) recorded in {x['freeze']}")
    if a.dry_run:
        print("dry run: nothing written")
        return
    if missing:
        raise SystemExit("required files missing or excluded — nothing written")
    if bad and a.strict:
        raise SystemExit("freeze code mismatches with --strict — nothing written")
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    name = f"WhenContextLies_research_archive_{stamp}"
    dst = Path(a.out).expanduser() / f"{name}.zip"
    dst.parent.mkdir(parents=True, exist_ok=True)
    man = io.StringIO()
    w = csv.writer(man)
    w.writerow(["path", "bytes", "sha256", "category"])
    sums = []
    rows = []
    for rel in sorted(inc):
        p = ROOT / rel
        h = sha256(p)
        rows.append((rel, p.stat().st_size, h, inc[rel]))
        sums.append(f"{h}  {rel}")
    w.writerows(rows)
    exm = io.StringIO()
    ew = csv.writer(exm)
    ew.writerow(["path", "bytes", "reason"])
    ew.writerows(sorted((r, n, c) for r, c, n in exc))
    excl_md = ["# Files kept local (not in this archive)", "",
               "Needed for full re-execution (decoding) but not shareable. Aggregate results, manifests and freeze "
               "records in this archive hash them, so any copy can be verified against the originals.", "",
               "| Category | Files | MB |", "|---|---|---|"]
    excl_md += [f"| {cat} | {n} | {b / 2**20:.1f} |" for cat, (n, b) in sorted(exby.items())]
    excl_md += ["", "## How to re-acquire", "",
                "- Broadcast audio: the three public YouTube recordings listed in EXPERIMENT_LOG.md (Step 1), "
                "re-downloaded with yt-dlp and verified against the SHA-256 values recorded in the Step 4 freeze "
                "(audio/<broadcast> keys) and data/audio_checksums.txt. Not redistributed (copyright).",
                "- NWS warning products: re-downloadable from the Iowa Environmental Mesonet (IEM) for the offices "
                "and dates in config.example.yaml; replay is deterministic (tests).",
                "- Decode outputs (machine transcripts): regenerated by the frozen runners from the audio; their "
                "manifests (runs/manifest.json etc. are inside the local-only run folders; their SHA-256 values are "
                "recorded in the freeze records and EXPERIMENT_LOG.md).",
                "- Human reference annotations (reference_v1): held by the author; hashes in EXPERIMENT_LOG.md "
                "(REFERENCE v1 FROZEN). Shared only with --include-reference, by the author's decision.",
                "- Files flagged as 'transcript-like fields' or 'text columns' were excluded automatically; review "
                "them manually if one is needed.", "",
                "Full list: EXCLUDED_LOCAL.csv."]
    fcm = io.StringIO()
    fw = csv.writer(fcm)
    fw.writerow(["freeze_record", "code_file", "status"])
    fw.writerows([(x["freeze"], x["code"], x["status"]) for x in fc])
    readme = [f"# {name}", "",
              "Shareable research archive for 'When Context Lies' (IMLO Fall 2026). Built by tools/make_archive.py "
              "from the author's project folder; nothing in the project was modified.", "",
              "- Start with docs/RESEARCH_HANDOFF.md (chronology, decisions, conclusions) and docs/EVIDENCE_MATRIX.md "
              "(every experiment with its numbers and files).",
              "- Authoritative numbers: data/step4/evidence/evidence_registry.json (+ .md), built by "
              "tools/build_evidence.py, which re-hashes every run file against its manifest and recomputes the key "
              "contrasts.",
              "- ARCHIVE_MANIFEST.csv / SHA256SUMS.txt: every file with its SHA-256 (verify with "
              "`shasum -a 256 -c SHA256SUMS.txt` inside the extracted folder).",
              "- FREEZE_CODE_CHECK.csv: code hashes recorded in each freeze record vs the archived code.",
              "- EXCLUDED_LOCAL.md / .csv: what was kept local and why.",
              "- reproducibility/environment.txt: Python, platform and pip freeze at archive time.", "",
              f"Included files: {len(inc)}. Local-only files: {len(exc)}. "
              f"Freeze code hashes matching: {len(fc) - len(bad)}/{len(fc)}."]
    if bad:
        readme += ["", "## FREEZE CODE MISMATCHES", "",
                   "These code files differ from the hash recorded in a freeze record (see FREEZE_CODE_CHECK.csv):", ""]
        readme += [f"- {x['code']} — {x['status']} (recorded in {x['freeze']})" for x in bad]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in sorted(inc):
            z.write(ROOT / rel, f"{name}/{rel}")
        z.writestr(f"{name}/ARCHIVE_README.md", "\n".join(readme) + "\n")
        z.writestr(f"{name}/ARCHIVE_MANIFEST.csv", man.getvalue())
        z.writestr(f"{name}/SHA256SUMS.txt", "\n".join(sums) + "\n")
        z.writestr(f"{name}/EXCLUDED_LOCAL.md", "\n".join(excl_md) + "\n")
        z.writestr(f"{name}/EXCLUDED_LOCAL.csv", exm.getvalue())
        z.writestr(f"{name}/FREEZE_CODE_CHECK.csv", fcm.getvalue())
        z.writestr(f"{name}/reproducibility/environment.txt", environment())
    with zipfile.ZipFile(dst) as z:                      # verify what was written
        bad_zip = [rel for rel, _, h, _ in rows
                   if hashlib.sha256(z.read(f"{name}/{rel}")).hexdigest() != h]
        names = z.namelist()
    if bad_zip:
        raise SystemExit(f"archive verification failed for {bad_zip[:5]}")
    leaked = [n for n in names if Path(n).suffix.lower() in MEDIA | CAPTION | WEIGHTS]
    if leaked:
        raise SystemExit(f"archive contains excluded file types: {leaked[:5]}")
    print(f"-> {dst}  ({dst.stat().st_size / 2**20:.1f} MB, {len(names)} entries; every member re-hashed OK)")
    print(f"   zip sha256 {sha256(dst)}")


if __name__ == "__main__":
    main()
