# Report tables (generated from evidence_registry.json; do not edit numbers by hand)

## Table 1. Pre-specified outcomes (Step 4; original 0.4.3 decoder, large-v3 FP16)

| Outcome | Contrast | Windows | Recall (pp) | Unmatched mentions/h |
|---|---|---|---|---|
| P1 (primary exploratory) | history_aware − active_only | R | -1.3 [-12.1, +9.2] | +161.3 [-70.3, +451.4] |
| R0 (manipulation check) | active_only − none | R | -16.7 [-30.9, -4.2] | +23.1 [-39.9, +132.0] |
| S1 | accumulate_60m − active_only | zone | -19.0 [-33.5, -6.9] | +24.6 [-12.0, +67.3] |
| S1 | delayed_5m − active_only | zone | -0.1 [-7.9, +8.8] | +9.7 [-10.1, +38.6] |
| S1 | delayed_15m − active_only | zone | +5.8 [-4.6, +18.6] | +0.8 [-4.5, +9.0] |

## Table 2. Key results (corrected decoder unless stated; 95% block-bootstrap CIs)

| Row | Recall | Unmatched mentions/h | Cost |
|---|---|---|---|
| Large-v3 · single pass (level, %) | 72.0 [62.6, 81.1] | 72.5 [47.5, 100.8] | 1.00 passes (R-weighted); median 12.2 s per window |
| Large-v3 · fallback (level, %) | 76.2 [69.3, 83.1] | 75.7 [49.4, 104.9] | 1.05 passes (R-weighted); median 11.8 s per window |
| Large-v3 · G2 (level, %) | 84.5 [79.4, 89.8] | 77.4 [49.9, 107.3] | 3.16 passes (R-weighted); median 26.9 s per window |
| Turbo · single pass (level, %) | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] | 1.00 passes (R-weighted); median 5.4 s per window |
| Turbo · fallback (level, %) | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] | 1.00 passes (R-weighted); median 5.4 s per window |
| Turbo · G2 (level, %) | 86.2 [80.3, 91.8] | 79.1 [49.2, 111.9] | 2.45 passes (R-weighted); median 11.6 s per window |
| G2 − fallback, large-v3 (pp) | +8.3 [+3.1, +13.5] | +1.7 [-16.2, +15.8] |  |
| G2 − longest of 4, large-v3 (pp) | +7.5 [+1.8, +13.7] | +4.8 [-9.7, +17.2] |  |
| G2 − fallback, turbo (pp) | +10.9 [+4.9, +16.8] | -4.9 [-20.0, +8.9] |  |
| Turbo G2 − large-v3 G2 (pp) | +1.7 [-2.7, +5.9] | +1.7 [-11.9, +16.2] |  |
| Current warnings − no context, large-v3 (pp) | -10.5 [-25.5, +2.8] | +50.6 [-21.9, +165.8] |  |
| Past-60-min list − current, large-v3, zone (pp) | -27.3 [-45.1, -11.0] | -56.7 [-269.4, +55.3] |  |
| Distractors added − current, large-v3, zone (pp) | -28.4 [-41.6, -14.9] | +28.2 [-57.8, +199.9] |  |
| Annotation check (20 audited windows, descriptive) | blind pass found 31/37 reference mentions | N1 re-scoring: 6/6 contrasts same sign |  |
