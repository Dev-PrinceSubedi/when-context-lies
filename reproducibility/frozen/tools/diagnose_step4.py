"""POST-HOC diagnostics of the Step 4 run (written 2026-12-01 AFTER the frozen results were seen; exploratory only).

Question: why does prompting lower recall (R0) and why do history_aware's extra insertions vanish when each name is
counted once per window? Candidate mechanism: degenerate Whisper outputs (repetition loops, prompt regurgitation)
that use up the ~223-token output budget, because the frozen decode has no temperature fallback.

Reads data/step4/runs/*.jsonl and data/step4/scores/*.csv. Prints AGGREGATE numbers only (no transcript text), so the
output can be shared. Changes nothing; it is not part of the frozen analysis.

  python3 tools/diagnose_step4.py
"""
from __future__ import annotations

import csv
import json
import sys
import zlib
from collections import defaultdict
from pathlib import Path

S4 = Path("data/step4")
POLICIES = ["none", "active_only", "accumulate_60m", "recency_15m", "delayed_5m", "delayed_15m", "history_aware"]
BUDGET = 220          # the decoder samples at most 223 tokens; >= 220 means the output was (almost) cut off
CR_MAX = 2.4          # Whisper's own compression-ratio threshold for "this output repeats itself"
LOGPROB_MIN = -1.0    # Whisper's own average-log-probability threshold


def compression_ratio(text: str) -> float:
    b = text.encode("utf-8")
    return len(b) / len(zlib.compress(b)) if b else 0.0


def degenerate(r: dict) -> bool:
    return r.get("n_tokens", 0) >= BUDGET or compression_ratio(r["text"]) > CR_MAX


def load_runs():
    return {p: [json.loads(x) for x in (S4 / "runs" / f"{p}.jsonl").read_text().splitlines()] for p in POLICIES}


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def main() -> int:
    runs = load_runs()
    win = {(r["policy"], r["broadcast"], int(r["window_index"])): r for r in rows(S4 / "scores/window_policy.csv")}
    win_any = {(r["policy"], r["broadcast"], int(r["window_index"])): r
               for r in rows(S4 / "scores/window_policy_anycase.csv")}
    ent = rows(S4 / "scores/window_entity.csv")
    loops = defaultdict(int)          # (policy, broadcast, window) -> entities written >= ref + 3 times
    for e in ent:
        if e["dont_care"] not in ("True", "true", "1") and int(e["hyp"]) >= int(e["ref"]) + 3:
            loops[(e["policy"], e["broadcast"], int(e["window_index"]))] += 1

    print("POST-HOC DIAGNOSTICS (exploratory; aggregates only; unweighted counts over the 120 tier-1 windows)\n")
    print("policy           words/win  tokens/win  budget_hit  CR>2.4  logprob<-1  name_loop  prompt_names")
    for p in POLICIES:
        rr = [r for r in runs[p] if r["tier1"]]
        n = len(rr)
        print(f"  {p:15s} {sum(len(r['words']) for r in rr) / n:9.1f} {sum(r.get('n_tokens', 0) for r in rr) / n:11.1f}"
              f" {sum(r.get('n_tokens', 0) >= BUDGET for r in rr):7d}/{n}"
              f" {sum(compression_ratio(r['text']) > CR_MAX for r in rr):5d}"
              f" {sum(r.get('avg_logprob', 0) < LOGPROB_MIN for r in rr):9d}"
              f" {sum(1 for r in rr if loops[(p, r['broadcast'], r['window_index'])]):10d}"
              f" {sum(len(r['names_used']) for r in rr) / n:12.1f}")
    h = runs["history_aware"]
    print(f"  history_aware, all {len(h)} rollout windows: budget_hit {sum(r.get('n_tokens', 0) >= BUDGET for r in h)}, "
          f"CR>2.4 {sum(compression_ratio(r['text']) > CR_MAX for r in h)}")

    print("\nrecall and unsupported (primary scoring), all windows vs windows where THIS policy's output was not "
          "degenerate (budget hit or CR>2.4); R and E pooled, unweighted")
    print("policy           all: ref matched unsup  recall | non-degenerate: n_win ref matched unsup recall | "
          "anycase: matched unsup")
    for p in POLICIES:
        keys = [(r["broadcast"], r["window_index"]) for r in runs[p] if r["tier1"]]
        bad = {(r["broadcast"], r["window_index"]) for r in runs[p] if r["tier1"] and degenerate(r)}

        def tot(ks, f, table=win):
            return sum(int(table[(p, b, k)][f]) for b, k in ks)
        good = [k for k in keys if k not in bad]
        ra, ma, ua = tot(keys, "ref"), tot(keys, "matched"), tot(keys, "unsupported")
        rg, mg, ug = tot(good, "ref"), tot(good, "matched"), tot(good, "unsupported")
        print(f"  {p:15s} {ra:8d} {ma:7d} {ua:5d} {ma / ra if ra else 0:7.3f} | {len(good):14d} {rg:3d} {mg:7d} "
              f"{ug:5d} {mg / rg if rg else 0:6.3f} | {tot(keys, 'matched', win_any):7d} {tot(keys, 'unsupported', win_any):5d}")

    # paired: windows where active_only lost a name that `none` got -- was active_only's output degenerate there?
    lost = [(b, k) for (p, b, k), r in win.items() if p == "none"
            and int(r["matched"]) > int(win[("active_only", b, k)]["matched"])]
    act = {(r["broadcast"], r["window_index"]): r for r in runs["active_only"] if r["tier1"]}
    print(f"\nwindows where active_only matched fewer names than none: {len(lost)}; of these, active_only output "
          f"degenerate in {sum(degenerate(act[k]) for k in lost)}, and shorter than none's output in "
          f"{sum(len(act[k]['words']) < len(next(r for r in runs['none'] if (r['broadcast'], r['window_index']) == k)['words']) for k in lost)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
