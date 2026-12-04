#!/usr/bin/env python3
"""Add ONLY the missing `captions_json3` lines to config.yaml (everything else is left byte-for-byte as it is).

  python3 tools/merge_captions.py            # dry run: shows what would change and how config.yaml differs from the example
  python3 tools/merge_captions.py --write    # backs up config.yaml, inserts the lines, re-checks
"""
import argparse
import re
import shutil
import sys
import time
from pathlib import Path

import yaml


def flat(d, pre=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(flat(v, f"{pre}{k}."))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            key = v.get("id", i) if isinstance(v, dict) else i
            out.update(flat(v, f"{pre}[{key}]."))
    else:
        out[pre.rstrip(".")] = d
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--example", default="config.example.yaml")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    cfg_p, ex_p = Path(a.config), Path(a.example)
    cfg, ex = yaml.safe_load(cfg_p.read_text()), yaml.safe_load(ex_p.read_text())
    want = {b["id"]: b["captions_json3"] for b in ex["broadcasts"] if b.get("captions_json3")}
    text = cfg_p.read_text().splitlines(keepends=True)
    out, added, cur = [], [], None
    have = {b["id"] for b in cfg["broadcasts"] if b.get("captions_json3")}
    for line in text:
        out.append(line)
        m = re.match(r"\s*-\s*id:\s*(\S+)", line)
        if m:
            cur = m.group(1).strip("'\"")
        m = re.match(r"(\s*)audio_path:", line)
        if m and cur in want and cur not in have:
            out.append(f"{m.group(1)}captions_json3: {want[cur]}   # added by tools/merge_captions.py\n")
            added.append(cur)
    missing = [b for b in want if b not in have and b not in added]
    print("captions to add:", added or "none", "| could not place:", missing or "none")
    for b, pth in want.items():
        print(f"  {b}: {pth} {'(file exists)' if Path(pth).exists() else '(FILE MISSING)'}")
    diffs = {k: (v, flat(ex).get(k, "<absent>")) for k, v in flat(cfg).items()
             if flat(ex).get(k, "<absent>") != v and not k.endswith("captions_json3")}
    diffs.update({k: ("<absent>", v) for k, v in flat(ex).items() if k not in flat(cfg) and not k.endswith("captions_json3")})
    print(f"other settings where config.yaml differs from the example: {len(diffs)}")
    for k, (mine, theirs) in sorted(diffs.items()):
        print(f"  {k}: yours={mine!r} example={theirs!r}")
    if not a.write or not added:
        return 0 if not missing else 1
    bak = cfg_p.with_name(f"config.backup.{int(time.time())}.yaml")
    shutil.copy(cfg_p, bak)
    cfg_p.write_text("".join(out))
    new = yaml.safe_load(cfg_p.read_text())
    ok = all(b.get("captions_json3") == want.get(b["id"]) for b in new["broadcasts"] if b["id"] in want) and \
        {k: v for k, v in flat(new).items() if not k.endswith("captions_json3")} == \
        {k: v for k, v in flat(cfg).items() if not k.endswith("captions_json3")}
    print(f"backup: {bak}; written; everything except captions_json3 unchanged: {ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
