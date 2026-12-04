"""Step 5 analysis (docs/STEP4_ANALYSIS_PLAN.md sections 6-7), written and frozen BEFORE any broadcast output exists.

Inputs: data/step4/scores/window_policy*.csv (one row per policy x reference window) and window_entity.csv.

Design (Step 3 sample): per recording, tier-1 R windows are a simple random sample of the N_full windows with
inclusion probability pi_R_fallback; tier-1 E windows are a simple random sample of the stale-zone windows outside R.
Every zone window has the same chance to be in the zone sample (R1 within the zone, plus E1), so within a recording
the zone sample is weighted equally.

Estimators
  rate(p)   unsupported occurrences per eligible audio hour (28 s per window; 30 s for the strict version)
  recall(p) matched / reference occurrences (the reference denominator is the same for every policy)
  R windows (P1, R0, S2, levels): Horvitz-Thompson ratio  sum(y/pi) / sum(t/pi)
  zone sample (S1): per recording, zone total = zone_size * mean over that recording's zone sample; recordings summed
Uncertainty: paired, recording-stratified block bootstrap. Blocks are 5-min runs of windows (window_index // 10);
in each replicate every recording's blocks are redrawn with replacement and every policy is evaluated on the same
draw. 10,000 replicates, seed fixed; 95% percentile intervals. Replicates in which an estimate is undefined (e.g. no
zone window of a recording drawn) are dropped and counted.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

SEED = 20261201
N_BOOT = 10_000
BLOCK_WINDOWS = 10                      # 5 min of 30 s windows
STALE = ("accumulate_60m", "delayed_5m", "delayed_15m")

# (name, file, field prefix, seconds field, extra window filter)
VARIANTS = {
    "primary": ("window_policy.csv", "", "eligible_s", None),
    "strict_no_edge_rule": ("window_policy.csv", "strict_", "audio_s", None),
    "no_capitalization_rule": ("window_policy_anycase.csv", "", "eligible_s", None),
    "uncertain_as_absent": ("window_policy.csv", "unc_absent_", "eligible_s", None),
    "uncertain_as_present": ("window_policy.csv", "unc_present_", "eligible_s", None),
    "timing_unflagged_windows": ("window_policy.csv", "", "eligible_s", "timing"),
    "unique_entities": ("window_policy.csv", "uniq_", "eligible_s", None),
}
# uncertain_as_absent / uncertain_as_present are sensitivity SCENARIOS (the uncertain rows treated as not said / as
# ordinary reference), not guaranteed mathematical bounds on the true value.


def _b(v) -> bool:
    return str(v) in ("True", "true", "1")


def load_windows(path: Path) -> tuple[list[tuple], dict, dict]:
    """-> (window keys in a fixed order, per-window design info, {policy: {key: row}})."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    by_p, info = {}, {}
    for r in rows:
        k = (r["broadcast"], int(r["window_index"]))
        by_p.setdefault(r["policy"], {})[k] = r
        info.setdefault(k, {"broadcast": r["broadcast"], "window_index": int(r["window_index"]),
                            "stratum": r["stratum"], "in_zone": _b(r["in_zone"]),
                            "pi": float(r["pi_R_fallback"]), "zone_size": float(r["zone_size"]),
                            "timing_ok": not (_b(r["delay_sensitive"]) or _b(r["alignment_sensitive"]))})
    keys = sorted(info)
    for p, d in by_p.items():
        if set(d) != set(keys):
            raise SystemExit(f"{path.name}: policy {p} does not cover exactly the same windows as the others")
    return keys, info, by_p


def multiplicities(keys: list[tuple], info: dict, n_boot: int = N_BOOT, seed: int = SEED) -> np.ndarray:
    """(n_boot, n_windows) counts from a recording-stratified 5-min block bootstrap."""
    rng = np.random.default_rng(seed)
    M = np.zeros((n_boot, len(keys)))
    for rec in sorted({info[k]["broadcast"] for k in keys}):
        idx = [i for i, k in enumerate(keys) if info[k]["broadcast"] == rec]
        blocks = sorted({info[keys[i]]["window_index"] // BLOCK_WINDOWS for i in idx})
        bpos = {b: j for j, b in enumerate(blocks)}
        draws = rng.integers(0, len(blocks), size=(n_boot, len(blocks)))
        counts = np.stack([np.bincount(d, minlength=len(blocks)) for d in draws])
        for i in idx:
            M[:, i] = counts[:, bpos[info[keys[i]]["window_index"] // BLOCK_WINDOWS]]
    return M


class Estimator:
    """All estimates as functions of a window-weight vector m (1 for the observed sample, bootstrap counts else)."""

    def __init__(self, keys, info, by_p, prefix="", seconds="eligible_s", subset=None):
        self.keys, self.info = keys, info
        # domain indicator: the timing subset is a DOMAIN of the same population (windows whose active list does not
        # depend on the delay/alignment assumptions). The sample stays the full design sample; out-of-domain windows
        # contribute zero to numerator and denominator, so each recording's domain size is estimated from the
        # sample (zone_size x share of zone-sample windows in the domain) instead of assuming it is the whole zone.
        self.dom = np.array([subset is None or (subset == "timing" and info[k]["timing_ok"]) for k in keys], float)
        self.R = np.array([info[k]["stratum"] == "R" for k in keys], float)
        self.Z = np.array([info[k]["stratum"] == "E" or (info[k]["stratum"] == "R" and info[k]["in_zone"])
                           for k in keys], float)
        self.w = np.array([1.0 / info[k]["pi"] for k in keys])
        self.recs = sorted({info[k]["broadcast"] for k in keys})
        self.rec = {r: np.array([info[k]["broadcast"] == r for k in keys], float) for r in self.recs}
        self.zsize = {r: next(info[k]["zone_size"] for k in keys if info[k]["broadcast"] == r) for r in self.recs}
        any_p = next(iter(by_p.values()))
        self.hours = np.array([float(any_p[k][seconds]) / 3600 for k in keys])
        self.y = {p: {f: np.array([float(d[k][prefix + f]) for k in keys]) for f in ("ref", "matched", "unsupported")}
                  for p, d in by_p.items()}

    def _ht(self, num, den, m):
        a = (m * self.R * self.w * self.dom * num).sum(-1)
        b = (m * self.R * self.w * self.dom * den).sum(-1)
        return np.where(b > 0, a / np.where(b > 0, b, 1), np.nan)

    def _zone(self, num, den, m):
        tn, td = 0.0, 0.0
        for r in self.recs:
            sel = m * self.Z * self.rec[r]
            n = sel.sum(-1)
            ok = n > 0
            mean_num = np.where(ok, (sel * self.dom * num).sum(-1) / np.where(ok, n, 1), np.nan)
            mean_den = np.where(ok, (sel * self.dom * den).sum(-1) / np.where(ok, n, 1), np.nan)
            tn = tn + self.zsize[r] * mean_num
            td = td + self.zsize[r] * mean_den
        return np.where(td > 0, tn / np.where(td > 0, td, 1), np.nan)

    def rate(self, p, m, zone=False):
        return (self._zone if zone else self._ht)(self.y[p]["unsupported"], self.hours, m)

    def recall(self, p, m, zone=False):
        return (self._zone if zone else self._ht)(self.y[p]["matched"], self.y[p]["ref"], m)


def s2_arrays(entity_csv: Path, keys: list[tuple], policies: list[str], prefix: str = "") -> dict:
    """Per window: unrecognized reference occurrences (not recognized by `none`) and, per policy, matched occurrences
    allocated to them under convention A (recognized first) and B (unrecognized first); plus repeats count."""
    with open(entity_csv, newline="") as f:
        rows = [r for r in csv.DictReader(f) if not _b(r["dont_care"])]
    pos = {k: i for i, k in enumerate(keys)}
    by = {}
    for r in rows:
        by.setdefault((r["policy"], (r["broadcast"], int(r["window_index"])), r["entity"]), r)
    unrec = np.zeros(len(keys))
    mA = {p: np.zeros(len(keys)) for p in policies}
    mB = {p: np.zeros(len(keys)) for p in policies}
    repeats = 0
    for (p, k, e), r in by.items():
        if p != "none" or k not in pos:
            continue
        ref, h0 = int(r[prefix + "ref"]), int(r[prefix + "hyp"])
        if ref == 0:
            continue
        repeats += ref > 1
        rec = min(ref, h0)
        unrec[pos[k]] += ref - rec
        for q in policies:
            qr = by.get((q, k, e))
            m = int(qr[prefix + "matched"]) if qr else 0
            mA[q][pos[k]] += m - min(m, rec)
            mB[q][pos[k]] += min(m, ref - rec)
    return {"unrec": unrec, "A": mA, "B": mB, "window_entities_with_repeats": repeats}


def summarize(est: np.ndarray, boot: np.ndarray) -> dict:
    ok = np.isfinite(boot)
    lo, hi = (np.percentile(boot[ok], [2.5, 97.5]) if ok.sum() else (math.nan, math.nan))
    return {"estimate": None if not np.isfinite(est) else round(float(est), 4),
            "ci95": [round(float(lo), 4), round(float(hi), 4)], "boot_valid": int(ok.sum()), "boot_total": len(boot)}


def analyze(score_dir: Path, n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    keys, info, _ = load_windows(score_dir / "window_policy.csv")
    M = multiplicities(keys, info, n_boot, seed)
    one = np.ones(len(keys))
    out = {"design": {"windows": len(keys), "R_windows": sum(info[k]["stratum"] == "R" for k in keys),
                      "zone_sample_windows": sum(info[k]["stratum"] == "E" or
                                                 (info[k]["stratum"] == "R" and info[k]["in_zone"]) for k in keys),
                      "timing_unflagged_windows": sum(info[k]["timing_ok"] for k in keys),
                      "bootstrap": {"replicates": n_boot, "seed": seed, "block_windows": BLOCK_WINDOWS}},
           "variants": {}}

    def contrast(f, a, b):
        return summarize(f(a, one) - f(b, one), f(a, M) - f(b, M))

    for name, (fname, prefix, seconds, subset) in VARIANTS.items():
        k2, info2, by_p = load_windows(score_dir / fname)
        if k2 != keys:
            raise SystemExit(f"{fname} covers different windows")
        E = Estimator(keys, info, by_p, prefix, seconds, subset)
        v = {"P1_history_minus_active": {
                "unsupported_per_hour": contrast(E.rate, "history_aware", "active_only"),
                "recall": contrast(E.recall, "history_aware", "active_only")},
             "S1_stale_minus_active_in_zone": {
                p: {"unsupported_per_hour": summarize(E.rate(p, one, True) - E.rate("active_only", one, True),
                                                      E.rate(p, M, True) - E.rate("active_only", M, True)),
                    "recall": summarize(E.recall(p, one, True) - E.recall("active_only", one, True),
                                        E.recall(p, M, True) - E.recall("active_only", M, True))}
                for p in STALE}}
        if name == "primary":
            v["R0_active_minus_none"] = {"unsupported_per_hour": contrast(E.rate, "active_only", "none"),
                                         "recall": contrast(E.recall, "active_only", "none")}
            v["levels_R"] = {p: {"unsupported_per_hour": summarize(E.rate(p, one), E.rate(p, M)),
                                 "recall": summarize(E.recall(p, one), E.recall(p, M))} for p in sorted(by_p)}
            s2 = s2_arrays(score_dir / "window_entity.csv", keys, sorted(by_p), prefix)
            v["S2_unrecognized_by_none"] = {"window_entities_with_repeats": s2["window_entities_with_repeats"]}
            rec = {conv: {p: (lambda m, p=p, c=conv: E._ht(s2[c][p], s2["unrec"], m)) for p in by_p}
                   for conv in ("A", "B")}
            for conv in ("A", "B"):        # A = recognized-first (lower bound L), B = unrecognized-first (upper U)
                v["S2_unrecognized_by_none"][f"allocation_{conv}"] = {
                    **{p: summarize(rec[conv][p](one), rec[conv][p](M)) for p in ("active_only", "history_aware")},
                    "history_minus_active_same_allocation_scenario": summarize(
                        rec[conv]["history_aware"](one) - rec[conv]["active_only"](one),
                        rec[conv]["history_aware"](M) - rec[conv]["active_only"](M))}
            L, U = rec["A"], rec["B"]
            v["S2_unrecognized_by_none"]["history_minus_active_bounds"] = {
                "lower_L_history_minus_U_active": summarize(L["history_aware"](one) - U["active_only"](one),
                                                            L["history_aware"](M) - U["active_only"](M)),
                "upper_U_history_minus_L_active": summarize(U["history_aware"](one) - L["active_only"](one),
                                                            U["history_aware"](M) - L["active_only"](M))}
        out["variants"][name] = v
    return out


def write_report(res: dict, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "results.json").write_text(json.dumps(res, indent=1))
    lines = ["# Step 5 results (exploratory; reference-relative, lexicon-detected counts)", "",
             f"Windows {res['design']['windows']} (R {res['design']['R_windows']}, zone sample "
             f"{res['design']['zone_sample_windows']}); bootstrap {res['design']['bootstrap']}", "",
             "| variant | contrast | measure | estimate | 95% CI |", "|---|---|---|---|---|"]

    def row(v, c, m, s):
        lines.append(f"| {v} | {c} | {m} | {s['estimate']} | {s['ci95']} |")
    for vn, v in res["variants"].items():
        for m, s in v["P1_history_minus_active"].items():
            row(vn, "P1 history_aware − active_only (R)", m, s)
        for p, d in v["S1_stale_minus_active_in_zone"].items():
            for m, s in d.items():
                row(vn, f"S1 {p} − active_only (zone)", m, s)
        for m, s in v.get("R0_active_minus_none", {}).items():
            row(vn, "R0 active_only − none (R)", m, s)
    (dst / "results.md").write_text("\n".join(lines) + "\n")
