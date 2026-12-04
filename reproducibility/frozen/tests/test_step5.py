"""Step 5 estimators on hand-made score tables with known answers."""
import csv
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import step4score as sc, step5  # noqa: E402

POL = ["none", "active_only", "accumulate_60m", "recency_15m", "delayed_5m", "delayed_15m", "history_aware"]
F = ["policy", "broadcast", "window_index", "stratum", "in_zone", "pi_R_fallback", "N_full", "zone_size",
     "delay_sensitive", "alignment_sensitive", "eligible_s", "audio_s"] + \
    [p + f for p in ("", "strict_", "unc_absent_", "unc_present_", "uniq_") for f in ("ref", "matched", "unsupported")]


def table(tmp_path, wins, vals, name="window_policy.csv"):
    """wins: [(rec, k, stratum, in_zone, pi, zone_size, timing_ok)]; vals(policy, i) -> (ref, matched, unsupported)."""
    rows = []
    for p in POL:
        for i, (rec, k, st, z, pi, zs, tok) in enumerate(wins):
            ref, m, u = vals(p, i)
            r = {"policy": p, "broadcast": rec, "window_index": k, "stratum": st, "in_zone": z, "pi_R_fallback": pi,
                 "N_full": 0, "zone_size": zs, "delay_sensitive": not tok, "alignment_sensitive": False,
                 "eligible_s": 28.0, "audio_s": 30.0}
            for pre in ("", "strict_", "unc_absent_", "unc_present_", "uniq_"):
                r.update({pre + "ref": ref, pre + "matched": m, pre + "unsupported": u})
            rows.append(r)
    with open(tmp_path / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=F, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


WINS = [("A", 0, "R", False, 0.5, 2, True), ("A", 20, "R", True, 0.5, 2, True), ("A", 21, "E", True, 0.5, 2, False),
        ("B", 0, "R", False, 0.25, 4, True), ("B", 30, "E", True, 0.25, 4, True)]


def vals(p, i):
    u = {"history_aware": [2, 0, 1, 4, 3], "active_only": [1, 0, 0, 2, 1]}.get(p, [0, 0, 0, 0, 0])[i]
    m = {"history_aware": [1, 1, 1, 2, 1], "active_only": [1, 0, 1, 1, 1]}.get(p, [0, 0, 0, 0, 0])[i]
    return 2, m, u


def test_ht_and_zone_estimates_match_hand_calculation(tmp_path):
    table(tmp_path, WINS, vals)
    keys, info, by_p = step5.load_windows(tmp_path / "window_policy.csv")
    E = step5.Estimator(keys, info, by_p)
    one = np.ones(len(keys))
    # R windows: A0, A20 (w=2), B0 (w=4); hours = 28/3600 each
    h = 28 / 3600
    want = (2 * (2 + 0) + 4 * 4) / ((2 + 2 + 4) * h) - (2 * (1 + 0) + 4 * 2) / ((2 + 2 + 4) * h)
    assert E.rate("history_aware", one) - E.rate("active_only", one) == pytest.approx(want)
    want_rec = (2 * (1 + 1) + 4 * 2 - (2 * (1 + 0) + 4 * 1)) / ((2 + 2 + 4) * 2)
    assert E.recall("history_aware", one) - E.recall("active_only", one) == pytest.approx(want_rec)
    # zone: A has A20 (R in zone) + A21 (E), zone_size 2; B has B30, zone_size 4
    zh = (2 * (0 + 1) / 2 + 4 * 3) / ((2 + 4) * h)
    assert E.rate("history_aware", one, zone=True) == pytest.approx(zh)
    # timing domain: A21 is flagged. Recording A's zone sample is A20 + A21, so its unflagged zone population is
    # estimated as 2 x 1/2 = 1 window, not the whole zone of 2.
    timing = step5.Estimator(keys, info, by_p, subset="timing")
    zt = (2 * (0 / 2) + 4 * 3) / ((2 * (1 / 2) + 4 * 1) * h)
    assert timing.rate("history_aware", one, zone=True) == pytest.approx(zt)
    assert timing.rate("history_aware", one) == pytest.approx(E.rate("history_aware", one))  # no R window flagged


def test_bootstrap_is_paired_reproducible_and_brackets_estimate(tmp_path):
    table(tmp_path, WINS, vals)
    table(tmp_path, WINS, vals, "window_policy_anycase.csv")
    with open(tmp_path / "window_entity.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["policy", "broadcast", "window_index", "entity", "dont_care", "ref", "hyp",
                                          "matched"])
        w.writeheader()
        for p in POL:
            for rec, k, *_ in WINS:
                w.writerow({"policy": p, "broadcast": rec, "window_index": k, "entity": "text:x", "dont_care": False,
                            "ref": 2, "hyp": 1 if p == "none" else 2, "matched": 1 if p in ("none", "active_only")
                            else 2})
    r1 = step5.analyze(tmp_path, n_boot=300)
    r2 = step5.analyze(tmp_path, n_boot=300)
    assert r1 == r2
    p1 = r1["variants"]["primary"]["P1_history_minus_active"]["unsupported_per_hour"]
    assert p1["ci95"][0] <= p1["estimate"] <= p1["ci95"][1] and p1["boot_valid"] > 0
    s2 = r1["variants"]["primary"]["S2_unrecognized_by_none"]
    # per window-entity: ref 2, none recognized 1 -> 1 unrecognized; history matched 2 -> A: 1 of 1; active 1 -> A: 0
    assert s2["allocation_A"]["history_aware"]["estimate"] == 1.0
    assert s2["allocation_A"]["active_only"]["estimate"] == 0.0
    assert s2["allocation_B"]["active_only"]["estimate"] == 1.0                  # the other bound
    b = s2["history_minus_active_bounds"]
    assert b["lower_L_history_minus_U_active"]["estimate"] == 0.0               # L_hist 1 - U_active 1
    assert b["upper_U_history_minus_L_active"]["estimate"] == 1.0               # U_hist 1 - L_active 0
    assert "unique_entities" in r1["variants"]
    assert s2["window_entities_with_repeats"] == len(WINS)


def test_multiplicities_keep_recordings_and_blocks():
    keys = [("A", 0), ("A", 1), ("A", 25), ("B", 3)]
    info = {k: {"broadcast": k[0], "window_index": k[1]} for k in keys}
    M = step5.multiplicities(keys, info, n_boot=200, seed=1)
    assert (M[:, 0] == M[:, 1]).all()                                           # same 5-min block, drawn together
    assert (M[:, 3] == 1).all()                                                 # B has one block: always once
    assert all(M[b, 0] + M[b, 2] == 2 for b in range(200))                      # A: 2 blocks redrawn 2 times


def test_uncertain_reference_bounds():
    ref = [{"entity_key": "text:petal", "primary": "True", "dont_care": "True", "onset_win_s": 10.0},
           {"entity_key": "text:purvis", "primary": "True", "dont_care": "True", "onset_win_s": 12.0}]
    hyp = [{"key": "text:petal", "onset": 10.0}]
    dc = {r["entity"]: r for r in sc.score_window(ref, hyp)}
    ab = {r["entity"]: r for r in sc.score_window(ref, hyp, uncertain="absent")}
    pr = {r["entity"]: r for r in sc.score_window(ref, hyp, uncertain="present")}
    assert dc["text:petal"]["dont_care"] and dc["text:petal"]["unsupported"] == 0
    assert ab["text:petal"]["unsupported"] == 1 and "text:purvis" not in ab
    assert pr["text:petal"]["matched"] == 1 and pr["text:purvis"]["missed"] == 1
