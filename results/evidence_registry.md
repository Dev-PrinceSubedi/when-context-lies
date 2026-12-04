# Evidence registry (aggregates only)

Generated 2026-12-04T18:26:07Z. Integrity: all freezes verified; run files match manifests.

Recall differences are in percentage points (pp). 'Unsupported' = reference-relative unsupported mentions per hour of audio (a hypothesis mention with no matching reference occurrence; not necessarily a hallucination). 95% recording-stratified 5-min block-bootstrap CIs (10,000 replicates). Every analysis uses the same 120 tier-1 evaluation windows: recall and rates on the 80 representative (R) windows, stale-list contrasts on the 55 zone windows. Only the Step 4 outcomes below were pre-specified; all extensions are post-hoc and exploratory.

## Sources

- `step4`: Step 4 frozen pre-specified analysis (P1 primary exploratory, R0 manipulation check, S1 stale lists), original 0.4.3 decoder — `data/step4/analysis/results.json` sha256 `e452abd3f0e8a26d…`
- `ext`: extension (E1–E6, E2b, E4), mlx-whisper 0.4.3 rules — `data/step4/ext/analysis/results.json` sha256 `e9f33f0460da01f4…`
- `ovn`: overnight (E7 fp32, E8 compute baselines, E9 turbo), 0.4.3 rules — `data/step4/overnight/analysis/results.json` sha256 `1839a5c080729c73…`
- `e10`: E10 corrected timestamp rules (AB = OpenAI reference; B = fix B only) — `data/step4/e10/analysis/results.json` sha256 `04e8dafb86f9cc42…`
- `nan`: post-hoc non-finite sensitivity, frozen primaries — `data/step4/analysis_posthoc/nan_sensitivity.json` sha256 `3c015af0a27d0483…`
- `nanx`: post-hoc non-finite sensitivity, extension — `data/step4/analysis_posthoc/nan_sensitivity_ext.json` sha256 `e53d393a528c66fe…`
- `diag`: decoder diagnostic (structure only) — `data/step4/analysis_posthoc/diag_timestamp_rules.json` sha256 `16c2cb4bd2a8489f…`
- `final`: final round (E15 corrected turbo, E16 stale vs overload, E18 latency), corrected rules — `data/step4/final/analysis/results.json` sha256 `8511bccba9c594a1…`
- `e17`: E17 blind-first check (20 windows, descriptive) — `data/step4/evidence/e17_blind.json` sha256 `ada8944e472d259f…`
- `e17n1`: E17 post-hoc: A blind-pass provenance coverage; B N1 reference-independent typing (read-only, descriptive) — `data/step4/evidence/e17_blind_n1.json` sha256 `4422a13713c6e069…`
- `e13a`: E13a oracle ceiling for per-entity candidate selection (not deployable) — `data/step4/evidence/e13a/e13a.json` sha256 `f13863e9d582cc08…`
- `g2_by_outbreak`: corrected G2 vs corrected fallback, per outbreak (descriptive) — `data/step4/evidence/g2_by_outbreak.json` sha256 `f11b3830eb1fcdb2…`

## Pre-specified outcomes (Step 4, frozen before any extension; original 0.4.3 decoder, FP16)

| Outcome | Contrast | Domain | Recall (pp) | Unsupported/h |
|---|---|---|---|---|
| P1 (primary exploratory) | history_aware − active_only | R | -1.3 [-12.1, +9.2] | +161.3 [-70.3, +451.4] |
| R0 (manipulation check) | active_only − none | R | -16.7 [-30.9, -4.2] | +23.1 [-39.9, +132.0] |
| S1 | accumulate_60m − active_only | zone | -19.0 [-33.5, -6.9] | +24.6 [-12.0, +67.3] |
| S1 | delayed_5m − active_only | zone | -0.1 [-7.9, +8.8] | +9.7 [-10.1, +38.6] |
| S1 | delayed_15m − active_only | zone | +5.8 [-4.6, +18.6] | +0.8 [-4.5, +9.0] |

P1 sensitivity variants (pre-specified): strict_no_edge_rule: unsupported/h +196.3 [-65.2, +494.8], recall -1.6 [-11.4, +8.3]; no_capitalization_rule: unsupported/h +156.6 [-76.5, +447.2], recall -1.3 [-12.1, +9.2]; uncertain_as_absent: unsupported/h +161.3 [-70.3, +451.4], recall -1.3 [-12.1, +9.2]; uncertain_as_present: unsupported/h +161.3 [-70.3, +451.4], recall -1.3 [-12.0, +9.1]; timing_unflagged_windows: unsupported/h +281.9 [-32.6, +747.7], recall -0.1 [-16.5, +15.2]; unique_entities: unsupported/h -6.4 [-27.2, +14.3], recall -1.7 [-13.3, +9.4]

## Key numbers

| ID | Claim | Recall (pp) | Unsupported/h | Source |
|---|---|---|---|---|
| K1 | Active warnings vs no context, original 0.4.3 decoder (R0) | -16.7 [-30.9, -4.2] | +23.1 [-39.9, +132.0] | `ext`: REF frozen R0 active_only - none (R), recomputed |
| K2 | Active warnings vs no context, fix B only | -16.7 [-30.9, -4.4] | +44.2 [-28.3, +159.5] | `e10`: E10c P10c (fix B only) b_active_only - b_none (R) |
| K3 | Active warnings vs no context, corrected decoder (P10a, primary) | -10.5 [-25.5, +2.8] | +50.6 [-21.9, +165.8] | `e10`: E10 P10a [primary] ab_active_only - ab_none (R) |
| K4 | Decoder x prompt DiD (DiD10a, primary) | +6.2 [-0.5, +13.7] | +27.5 [+2.9, +76.3] | `e10`: E10 DiD10a [primary] (ab_active_only - ab_none) - (active_only - none) (R) |
| K5 | Stale list vs active list, original (S1, zone) | -19.0 [-33.5, -6.9] | +24.6 [-12.0, +67.3] | `ext`: REF frozen S1 accumulate_60m - active_only (zone), recomputed |
| K6 | Stale list vs active list, corrected (P10b, zone) | -27.3 [-45.1, -11.0] | -56.7 [-269.4, +55.3] | `e10`: E10 P10b ab_accumulate_60m - ab_active_only (zone) |
| K7 | G2 mitigation vs fallback baseline, original | +10.0 [+4.1, +16.1] | +4.9 [-11.8, +19.1] | `ext`: E4 gate_g2_fb - none_fb (R) |
| K8 | G2 mitigation vs fallback baseline, corrected (H10c, primary) | +8.3 [+3.1, +13.5] | +1.7 [-16.2, +15.8] | `e10`: E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R) |
| K9 | G2 vs 2-candidate unprompted baseline, original (E8) | +6.2 [+0.4, +11.6] | +4.9 [-11.8, +19.3] | `ovn`: E8 [primary] candidate-matched: gate_g2_fb - e8_L2 (R) |
| K10 | G2 vs 4-candidate unprompted baseline, original (E8) | +7.0 [-0.0, +14.3] | +3.2 [-12.4, +16.3] | `ovn`: E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R) |
| K11 | G2 vs 2-candidate unprompted baseline, corrected (E10d) | +8.3 [+3.2, +13.0] | -1.6 [-18.7, +11.8] | `e10`: E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R) |
| K12 | G2 vs 4-candidate unprompted baseline, corrected (E10d) | +7.5 [+1.8, +13.7] | +4.8 [-9.7, +17.2] | `e10`: E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R) |
| K13 | Decoder correction effect with active prompt (unsupported/h also rises) | +7.1 [+0.7, +14.4] | +27.5 [+2.9, +76.3] | `e10`: E10 decoder effect, active prompt: ab_active_only - active_only (R) |
| K14 | Decoder correction effect with stale list (unsupported/h also rises) | +7.9 [+2.6, +13.5] | +81.1 [+4.6, +231.5] | `e10`: E10 decoder effect, stale list: ab_accumulate_60m - accumulate_60m (R) |
| K15 | FP32 vs FP16 precision x prompt DiD (E7, 0.4.3) | +5.8 [+0.4, +13.4] | +9.7 [+0.0, +25.5] | `ovn`: E7 DiD7a [primary] precision x prompt: (fp32_active_only - fp32_none) - (active_only - none) (R) |
| K16 | Turbo: active vs no context (E9, 0.4.3) | -5.9 [-17.0, +5.3] | +105.2 [-28.9, +385.4] | `ovn`: E9 P9a [primary] turbo_active_only - turbo_none (R) |
| K17 | Turbo: G2 mitigation (E9, 0.4.3) | +10.4 [+4.4, +16.5] | -3.3 [-18.3, +10.5] | `ovn`: E9 mitigation replication: gate_g2_fb_turbo - turbo_none_fb (R) |
| K18 | Irrelevant matched names vs no context (E3, 0.4.3) | -25.6 [-40.4, -13.9] | +10.2 [-49.1, +106.4] | `ext`: E3 X2a irrelevant_d0 - none (R) |
| K19 | Turbo G2 mitigation, corrected decoder (E15, primary) | +10.9 [+4.9, +16.8] | -4.9 [-20.0, +8.9] | `final`: E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - turbo_ab_none_fb (R) |
| K20 | Turbo stale list vs active list, corrected decoder (E15, primary, zone) | -3.3 [-11.6, +4.0] | +489.7 [-119.8, +1289.0] | `final`: E15 [primary] turbo stale list, corrected: turbo_ab_accumulate_60m - turbo_ab_active_only (zone) |
| K21 | Stale names vs matched distractors, well-matched eligible zone windows (E16, primary) | +1.1 [-15.6, +15.5] | -85.8 [-363.4, +63.1] | `final`: E16 [primary] stale vs matched distractors, well-matched eligible zone windows: ab_accumulate_60m - ab_active_plus_distractors (zone) |

## Model passes per window (R windows, design-weighted 1/π, same weighting for every policy)

| Policy | Passes |
|---|---|
| ab_accumulate_60m | 1.0 |
| ab_active_only | 1.0 |
| ab_active_only_fb | 2.106 |
| ab_e8_C2 | 2.05 |
| ab_e8_C4 | 4.05 |
| ab_e8_L2 | 2.05 |
| ab_e8_L4 | 4.05 |
| ab_e8_Lt2 | 2.05 |
| ab_e8_Lt4 | 4.05 |
| ab_e8_P2 | 2.05 |
| ab_e8_P4 | 4.05 |
| ab_none | 1.0 |
| ab_none_fb | 1.05 |
| ab_u_s1 | 1.0 |
| ab_u_s2 | 1.0 |
| ab_u_s3 | 1.0 |
| accumulate_60m_fb | 3.132 |
| active_only_fb | 2.153 |
| b_accumulate_60m | 1.0 |
| b_active_only | 1.0 |
| b_none | 1.0 |
| dose10_d0 | 1.0 |
| dose20_d0 | 1.0 |
| dose5_d0 | 1.0 |
| gate_g2_fb | 3.191 |
| gate_g2_fb_ab | 3.156 |
| irrelevant_d0 | 1.0 |
| nl_d0 | 1.0 |
| none_fb | 1.038 |

## Corrected G2 vs corrected fallback baseline, per outbreak (descriptive domain estimates)

| Outbreak | R windows | Fallback recall (%) | G2 recall (%) | G2 − fallback (pp) | Unsupported/h diff |
|---|---|---|---|---|---|
| 2020-03-03 | 43 | 78.8 [70.2, 87.0] | 83.9 [75.5, 92.2] | +5.1 [-2.1, +11.8] | +6.0 [-17.4, +23.9] |
| 2020-04-19 | 37 | 73.6 [63.3, 84.4] | 85.1 [78.8, 91.8] | +11.6 [+4.3, +18.9] | -3.5 [-33.0, +16.5] |

## E13a oracle ceiling for per-entity candidate selection (uses the reference; NOT a deployable method; not an upper bound for occurrence-level fusion)

- G2 corrected recall: 84.5 [79.4, 89.8] %
- Oracle (per-entity best of the two G2 candidates): 87.9 [82.8, 93.0] %
- Oracle − G2: +3.4 [+1.0, +6.3] pp
- R windows, unweighted counts: {"reference_mentions": 239, "g2_matched": 202, "oracle_matched": 210, "additional_recoverable": 8, "unrecoverable_by_either": 29}

## E16 matching (prompt construction; no outcomes)

```
{
 "primary_domain_windows": 54,
 "primary_domain_reference_occurrences": 190,
 "primary_support_sufficient": true,
 "primary_rule_if_insufficient": "fewer than 10 windows -> inconclusive (criteria not relaxed)",
 "eligible_windows": 120,
 "eligible_zone_windows": 55,
 "well_matched": 117,
 "token_deviation_mean": -0.1,
 "token_deviation_max_abs": 7,
 "retained_count_mismatches": 3,
 "not_eligible": {}
}
```

## E18 latency (warm per-window processing of prerecorded 30-s windows; not live streaming)

| Model / method | Trials | Median s | p90 s | Max s | Median RTF | Passes | Text reproduces | Words+timestamps reproduce |
|---|---|---|---|---|---|---|---|---|
| v3/single | 40 | 12.223 | 16.036 | 35.235 | 0.4074 | 1.0 | 40/40 | 40/40 |
| v3/fallback | 40 | 11.764 | 16.48 | 24.182 | 0.3921 | 1.0 | 40/40 | 40/40 |
| v3/g2 | 40 | 26.896 | 53.19 | 67.708 | 0.8965 | 3.35 | 40/40 | 40/40 |
| turbo/single | 40 | 5.41 | 11.553 | 17.109 | 0.1803 | 1.0 | 40/40 | 40/40 |
| turbo/fallback | 40 | 5.412 | 7.066 | 13.155 | 0.1804 | 1.0 | 40/40 | 40/40 |
| turbo/g2 | 40 | 11.646 | 16.489 | 30.66 | 0.3882 | 2.45 | 40/40 | 40/40 |

Model load (separate): {"note": "includes sha256 verification of every checkpoint file, weight loading and tokenizer setup; not part of per-window latency", "v3": 2.1, "turbo": 0.97}

## E17 blind-first check (20 windows; descriptive; weighted recall describes the audit subset only)

**NOT ESTIMABLE as run: the frozen blind pass assigned no types (all 'other'), so 0 blind occurrences were scorable; original output preserved unchanged; see e17n1**

| Contrast | Final reference (pp) | Blind reference (pp) | Same sign |
|---|---|---|---|
| current − none, original decoder | +19.0 | — | not estimable |
| current − none, corrected decoder | +21.6 | — | not estimable |
| stale − current, original decoder | -38.0 | — | not estimable |
| stale − current, corrected decoder | -27.3 | — | not estimable |
| G2 − fallback, original decoder | +13.6 | — | not estimable |
| G2 − fallback, corrected decoder | +13.6 | — | not estimable |

Reference agreement: {"scored_reference_occurrences": {"final": 37, "blind": 0}, "entity_window_pairs_only_in_blind": 0, "entity_window_pairs_only_in_final": 28, "blind_keys_not_in_vocabulary": 0}

## E17 post-hoc annotation quality (20 windows; read-only; descriptive)

**A — blind-pass provenance coverage (not independent annotation recall or accuracy):** 31/37 eligible final-reference occurrences (83.8%) list the blind pass among their sources; assisted only 6; unrecorded 0. By source: {"blind+parakeet+youtube": 27, "parakeet": 2, "blind+youtube": 1, "parakeet+youtube": 3, "youtube": 1, "blind+parakeet": 1, "blind": 2}.

**B — N1 reference-independent typing:** estimable descriptively (27 scorable N1 occurrences; n = 20 windows; no CIs).

| Step (blind rows) | n |
|---|---|
| 1 blind rows (frozen file) | 85 |
| 2 in the 20 audit clips | 85 |
| 3 typed primary by N1 (county) | 5 |
| 3 typed primary by N1 (place) | 23 |
| 3x no exact Census-2020 / NWS-name match (non-primary) | 57 |
| 5 primary, clear, inside the eligibility zone | 27 |
| 5x primary, clear, but at the window edge or boundary-cut | 1 |
| 6 scorable N1 occurrences | 27 |
| 6x removed by entity-level don't-care propagation | 0 |

| Contrast | Final reference (pp) | N1 blind reference (pp) | Same sign |
|---|---|---|---|
| current − none, original decoder | +19.0 | +7.5 | True |
| current − none, corrected decoder | +21.6 | +11.2 | True |
| stale − current, original decoder | -38.0 | -33.6 | True |
| stale − current, corrected decoder | -27.3 | -33.6 | True |
| G2 − fallback, original decoder | +13.6 | +14.8 | True |
| G2 − fallback, corrected decoder | +13.6 | +14.8 | True |

Reference disagreements (not N1 error rates; the final reference is not an independent gold standard): {"scored_reference_occurrences": {"final": 37, "blind_n1": 27}, "entity_window_pairs_only_in_blind_n1": 3, "entity_window_pairs_only_in_final": 9, "blind_n1_keys_not_in_vocabulary": 0, "entity_window_pairs_in_both": 19}

## All contrasts — extension (E1–E6, E2b, E4), mlx-whisper 0.4.3 rules

| Contrast | Recall (pp) | Unsupported/h | Non-finite excluded: recall (pp) |
|---|---|---|---|
| REF frozen R0 active_only - none (R), recomputed | -16.7 [-30.9, -4.2] | +23.1 [-39.9, +132.0] | — |
| REF frozen S1 accumulate_60m - active_only (zone), recomputed | -19.0 [-33.5, -6.9] | +24.6 [-12.0, +67.3] | — |
| E2b X1f active_only_fb - none_fb (R) | -4.2 [-15.2, +5.8] | +1.6 [-17.5, +18.7] | — |
| E2b fallback effect: active_only_fb - active_only (R) | +15.0 [+3.8, +27.4] | -18.2 [-127.1, +42.2] | — |
| E2b X1fs accumulate_60m_fb - active_only_fb (zone, S1 under fallback) | -24.3 [-41.6, -5.8] | +38.3 [-10.5, +87.0] | — |
| DiD E2b prompting penalty change: (active_only_fb - none_fb) - (active_only - none) (R) | +12.5 [+2.0, +24.7] | -21.5 [-130.7, +39.4] | — |
| DiD E2b stale-list penalty change: (accumulate_60m_fb - active_only_fb) - (accumulate_60m - active_only) (zone) | -5.3 [-25.3, +17.2] | +13.7 [-6.3, +32.1] | — |
| E3 X2a irrelevant_d0 - none (R) | -25.6 [-40.4, -13.9] | +10.2 [-49.1, +106.4] | — |
| E3 X2b active_only - irrelevant_d0 (R) | +8.8 [-1.9, +19.9] | +12.9 [-7.6, +35.7] | — |
| E5 dose5_d0 - none (R) | -20.9 [-35.5, -7.3] | +39.6 [-33.6, +157.7] | — |
| E5 dose10_d0 - none (R) | -18.8 [-33.8, -5.2] | +18.3 [-48.8, +119.6] | — |
| E5 dose20_d0 - none (R) | -18.4 [-31.6, -6.8] | -27.5 [-51.9, -5.9] | — |
| E5 active_only(full) - dose5_d0 (R) | +4.2 [-10.2, +19.1] | -16.5 [-154.6, +125.2] | — |
| E5 active_only(full) - dose10_d0 (R) | +2.1 [-8.1, +13.4] | +4.8 [-124.4, +140.0] | — |
| E5 active_only(full) - dose20_d0 (R) | +1.7 [-0.9, +4.9] | +50.5 [-4.2, +158.8] | — |
| E6 nl_d0 - active_only (R) | +6.7 [-8.2, +23.9] | +307.3 [+4.8, +691.1] | — |
| E6 nl_d0 - none (R) | -10.1 [-22.1, +1.9] | +330.4 [+51.6, +705.3] | — |
| E4 gate_g1_d0 - none (R) | +3.4 [-4.9, +11.0] | -1.5 [-20.1, +15.5] | — |
| E4 gate_g2_d0 - none (R) | +3.7 [-5.8, +11.6] | +42.4 [-19.0, +150.8] | — |
| E4 gate_g1_fb - none_fb (R) | +1.3 [-7.6, +10.2] | +1.6 [-15.9, +17.1] | — |
| E4 gate_g2_fb - none_fb (R) | +10.0 [+4.1, +16.1] | +4.9 [-11.8, +19.1] | — |
| E4 gate_g1_d0 - active_only (R) | +20.1 [+10.1, +32.8] | -24.6 [-132.0, +34.1] | — |
| E4 gate_g2_d0 - active_only (R) | +20.4 [+11.1, +30.7] | +19.3 [+6.4, +34.4] | — |
| E4 gate_g1_fb - active_only_fb (R) | +5.5 [+0.7, +12.9] | -0.0 [-7.1, +8.8] | — |
| E4 gate_g2_fb - active_only_fb (R) | +14.2 [+8.2, +21.6] | +3.3 [-9.4, +17.9] | — |

### Levels (R windows) — ext

| Policy | Recall (%) | Unsupported/h |
|---|---|---|
| accumulate_60m | 24.6 [14.2, 35.8] | 189.4 [11.7, 438.5] |
| accumulate_60m_fb | 46.3 [35.6, 57.9] | 69.2 [40.6, 101.2] |
| active_only | 54.4 [41.0, 67.4] | 95.5 [34.9, 203.8] |
| active_only_fb | 69.4 [60.9, 77.9] | 77.3 [50.0, 107.0] |
| dose10_d0 | 52.4 [38.8, 65.7] | 90.7 [31.5, 187.8] |
| dose20_d0 | 52.7 [40.0, 65.1] | 45.0 [27.6, 64.1] |
| dose5_d0 | 50.2 [40.8, 59.0] | 112.0 [41.2, 225.7] |
| gate_g1_d0 | 74.5 [64.8, 84.5] | 70.9 [45.6, 99.1] |
| gate_g1_fb | 74.9 [67.1, 83.6] | 77.3 [49.9, 107.7] |
| gate_g2_d0 | 74.8 [66.0, 82.7] | 114.9 [50.4, 223.8] |
| gate_g2_fb | 83.7 [78.4, 89.1] | 80.6 [51.6, 112.1] |
| irrelevant_d0 | 45.6 [32.4, 57.8] | 82.6 [31.3, 176.6] |
| nl_d0 | 61.1 [48.6, 74.3] | 402.8 [120.4, 787.1] |
| none | 71.1 [61.7, 80.2] | 72.5 [47.5, 100.8] |
| none_fb | 73.6 [66.1, 81.2] | 75.7 [49.4, 104.9] |

## All contrasts — overnight (E7 fp32, E8 compute baselines, E9 turbo), 0.4.3 rules

| Contrast | Recall (pp) | Unsupported/h | Non-finite excluded: recall (pp) |
|---|---|---|---|
| E7 P7a [primary] fp32_active_only - fp32_none (R) | -10.9 [-23.9, +0.0] | +32.7 [-26.7, +142.1] | -13.0 [-27.5, -1.1] (12/80) |
| E7 DiD7a [primary] precision x prompt: (fp32_active_only - fp32_none) - (active_only - none) (R) | +5.8 [+0.4, +13.4] | +9.7 [+0.0, +25.5] | +2.4 [+0.0, +5.8] (12/80) |
| E7 P7b fp32_accumulate_60m - fp32_active_only (zone) | -19.5 [-34.0, -7.3] | +16.9 [-12.0, +49.3] | -17.0 [-31.4, -5.1] (5/55) |
| E7 DiD7b (fp32_accumulate_60m - fp32_active_only) - (accumulate_60m - active_only) (zone) | -0.4 [-1.0, +0.0] | -7.7 [-17.9, +0.0] | -0.5 [-1.2, +0.0] (5/55) |
| E7 precision effect without prompt: fp32_none - none (R) | -5.0 [-11.7, +0.0] | -3.2 [-10.4, +0.0] | -1.8 [-4.7, +0.0] (5/80) |
| E7 precision effect with active prompt: fp32_active_only - active_only (R) | +0.8 [+0.0, +2.1] | +6.5 [+0.0, +21.0] | +0.9 [+0.0, +2.4] (7/80) |
| E8 [primary] candidate-matched: gate_g2_fb - e8_L2 (R) | +6.2 [+0.4, +11.6] | +4.9 [-11.8, +19.3] | +7.8 [+1.9, +13.1] (23/80) |
| E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R) | +7.0 [-0.0, +14.3] | +3.2 [-12.4, +16.3] | +9.3 [+1.9, +17.1] (23/80) |
| E8 tie-matched sensitivity: gate_g2_fb - e8_Lt2 (R) | +7.1 [+0.8, +12.8] | +8.1 [-10.1, +25.5] | +8.8 [+2.4, +14.7] (23/80) |
| E8 tie-matched sensitivity: gate_g2_fb - e8_Lt4 (R) | +7.0 [-0.0, +14.3] | +1.6 [-14.3, +15.1] | +9.3 [+1.9, +17.1] (23/80) |
| E8 compute alone: e8_L2 - none_fb (R) | +3.8 [+0.4, +8.6] | -0.0 [-4.4, +4.2] | +0.9 [+0.0, +2.2] (4/80) |
| E8 compute alone: e8_L4 - none_fb (R) | +3.0 [-2.0, +8.6] | +1.7 [-7.8, +10.7] | +0.0 [-4.0, +3.7] (4/80) |
| E8 other rules: gate_g2_fb - e8_P4 (R) | +10.0 [+3.2, +17.3] | +4.8 [-9.4, +17.1] | +7.3 [+0.6, +13.9] (23/80) |
| E8 other rules: gate_g2_fb - e8_C4 (R) | +7.9 [+2.5, +13.2] | +0.0 [-17.2, +15.1] | +8.8 [+2.8, +14.5] (23/80) |
| E9 P9a [primary] turbo_active_only - turbo_none (R) | -5.9 [-17.0, +5.3] | +105.2 [-28.9, +385.4] | -5.5 [-16.7, +5.8] (2/80) |
| E9 P9b turbo_accumulate_60m - turbo_active_only (zone) | -3.8 [-12.0, +3.5] | +489.7 [-119.8, +1289.0] | -3.4 [-11.8, +4.1] (2/55) |
| E9 DiD model x prompt: (turbo_active_only - turbo_none) - (active_only - none) (R) | +10.8 [-3.4, +28.6] | +82.1 [-108.5, +370.0] | +9.7 [-5.0, +28.1] (12/80) |
| E9 mitigation replication: gate_g2_fb_turbo - turbo_none_fb (R) | +10.4 [+4.4, +16.5] | -3.3 [-18.3, +10.5] | +10.8 [+4.5, +17.2] (2/80) |
| E9 fallback effect: turbo_active_only_fb - turbo_active_only (R) | +11.2 [+1.5, +21.6] | -106.9 [-385.3, +22.0] | +10.3 [+0.9, +21.1] (3/80) |
| E9 model effect without prompt: turbo_none - none (R) | +4.2 [-0.5, +8.6] | +11.6 [-10.9, +33.9] | +3.1 [-1.9, +7.3] (4/80) |

### Levels (R windows) — ovn

| Policy | Recall (%) | Unsupported/h |
|---|---|---|
| accumulate_60m | 24.6 [14.2, 35.8] | 189.4 [11.7, 438.5] |
| active_only | 54.4 [41.0, 67.4] | 95.5 [34.9, 203.8] |
| active_only_fb | 69.4 [60.9, 77.9] | 77.3 [50.0, 107.0] |
| e8_C2 | 73.6 [66.1, 81.2] | 75.7 [49.4, 104.9] |
| e8_C3 | 74.1 [66.6, 81.6] | 75.7 [49.4, 104.9] |
| e8_C4 | 75.8 [68.8, 82.7] | 80.6 [54.4, 109.8] |
| e8_C5 | 76.6 [69.9, 83.2] | 80.6 [54.4, 109.8] |
| e8_L2 | 77.4 [70.8, 84.3] | 75.7 [48.4, 105.6] |
| e8_L3 | 77.0 [70.5, 83.9] | 78.9 [49.4, 111.1] |
| e8_L4 | 76.6 [70.0, 83.6] | 77.4 [48.2, 109.8] |
| e8_L5 | 70.7 [62.4, 78.9] | 74.3 [48.6, 103.9] |
| e8_Lt2 | 76.6 [69.8, 83.6] | 72.4 [46.2, 101.4] |
| e8_Lt3 | 77.0 [70.5, 83.9] | 78.9 [49.4, 111.1] |
| e8_Lt4 | 76.6 [70.0, 83.6] | 79.0 [49.9, 111.7] |
| e8_Lt5 | 70.7 [62.4, 78.9] | 74.3 [48.6, 103.9] |
| e8_P2 | 73.2 [65.7, 80.6] | 74.0 [48.8, 102.1] |
| e8_P3 | 72.8 [65.0, 80.5] | 70.9 [46.6, 97.6] |
| e8_P4 | 73.7 [65.8, 81.3] | 75.8 [50.5, 103.6] |
| e8_P5 | 74.1 [66.3, 81.5] | 77.4 [52.7, 104.5] |
| fp32_accumulate_60m | 22.2 [13.6, 32.1] | 179.7 [6.6, 424.6] |
| fp32_active_only | 55.3 [41.9, 68.2] | 102.0 [38.7, 212.6] |
| fp32_none | 66.2 [57.1, 76.3] | 69.3 [46.3, 94.4] |
| gate_g1_d0_turbo | 82.4 [75.6, 89.1] | 82.3 [53.0, 114.9] |
| gate_g2_d0_turbo | 74.5 [64.2, 84.9] | 189.2 [51.1, 462.9] |
| gate_g2_fb | 83.7 [78.4, 89.1] | 80.6 [51.6, 112.1] |
| gate_g2_fb_turbo | 85.8 [79.8, 91.4] | 80.8 [51.0, 113.9] |
| none | 71.1 [61.7, 80.2] | 72.5 [47.5, 100.8] |
| none_fb | 73.6 [66.1, 81.2] | 75.7 [49.4, 104.9] |
| turbo_accumulate_60m | 71.1 [62.5, 80.9] | 394.4 [80.6, 794.2] |
| turbo_active_only | 69.5 [59.5, 80.9] | 189.2 [52.3, 463.7] |
| turbo_active_only_fb | 80.7 [72.0, 89.4] | 82.3 [51.7, 116.7] |
| turbo_none | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] |
| turbo_none_fb | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] |
| u_s1 | 73.3 [65.0, 82.2] | 72.4 [46.2, 101.4] |
| u_s2 | 65.8 [54.8, 76.9] | 70.8 [44.4, 99.8] |
| u_s3 | 68.7 [59.1, 79.1] | 75.8 [49.0, 106.4] |
| u_s4 | 57.0 [43.9, 69.3] | 59.7 [36.6, 86.6] |

## All contrasts — E10 corrected timestamp rules (AB = OpenAI reference; B = fix B only)

| Contrast | Recall (pp) | Unsupported/h | Non-finite excluded: recall (pp) |
|---|---|---|---|
| E10 P10a [primary] ab_active_only - ab_none (R) | -10.5 [-25.5, +2.8] | +50.6 [-21.9, +165.8] | -10.5 [-25.5, +2.8] (0/80) |
| E10 DiD10a [primary] (ab_active_only - ab_none) - (active_only - none) (R) | +6.2 [-0.5, +13.7] | +27.5 [+2.9, +76.3] | +7.3 [+1.5, +14.4] (11/80) |
| E10 P10b ab_accumulate_60m - ab_active_only (zone) | -27.3 [-45.1, -11.0] | -56.7 [-269.4, +55.3] | -27.3 [-45.1, -11.0] (0/55) |
| E10 DiD10b (ab_accumulate_60m - ab_active_only) - (accumulate_60m - active_only) (zone) | -8.3 [-22.2, +2.1] | -81.3 [-289.5, +6.7] | -9.4 [-24.7, +2.4] (5/55) |
| E10 decoder effect, no prompt: ab_none - none (R) | +0.9 [+0.0, +3.0] | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] (4/80) |
| E10 decoder effect, active prompt: ab_active_only - active_only (R) | +7.1 [+0.7, +14.4] | +27.5 [+2.9, +76.3] | +8.4 [+2.2, +15.5] (7/80) |
| E10 decoder effect, stale list: ab_accumulate_60m - accumulate_60m (R) | +7.9 [+2.6, +13.5] | +81.1 [+4.6, +231.5] | +10.8 [+3.1, +20.0] (9/80) |
| E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R) | +8.3 [+3.1, +13.5] | +1.7 [-16.2, +15.8] | +8.3 [+3.1, +13.5] (0/80) |
| E10b X1f corrected: ab_active_only_fb - ab_none_fb (R) | -3.8 [-14.0, +5.1] | +16.2 [-12.8, +51.2] | -3.8 [-14.0, +5.1] (0/80) |
| E10b fallback effect corrected: ab_active_only_fb - ab_active_only (R) | +10.9 [+1.0, +23.1] | -31.1 [-148.5, +44.9] | +10.9 [+1.0, +23.1] (0/80) |
| E10b fallback effect corrected, no prompt: ab_none_fb - ab_none (R) | +4.2 [+0.0, +9.2] | +3.3 [+0.0, +10.5] | +4.2 [+0.0, +9.2] (0/80) |
| E10b corrected vs original mitigation: gate_g2_fb_ab - gate_g2_fb (R) | +0.9 [-0.9, +3.3] | -3.2 [-7.9, +0.0] | +0.0 [+0.0, +0.0] (23/80) |
| E10c P10c (fix B only) b_active_only - b_none (R) | -16.7 [-30.9, -4.4] | +44.2 [-28.3, +159.5] | -16.7 [-30.9, -4.4] (0/80) |
| E10c fix A effect, active prompt: ab_active_only - b_active_only (R) | +6.2 [-1.2, +14.1] | +6.4 [+0.0, +14.8] | +6.2 [-1.2, +14.1] (0/80) |
| E10c fix A effect, no prompt: ab_none - b_none (R) | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] | +0.0 [+0.0, +0.0] (0/80) |
| E10c P10c-stale (fix B only) b_accumulate_60m - b_active_only (zone) | -19.0 [-33.5, -6.9] | +27.1 [-11.3, +70.3] | -19.0 [-33.5, -6.9] (0/55) |
| E10c fix A effect, stale list: ab_accumulate_60m - b_accumulate_60m (R) | +10.0 [+3.2, +16.9] | +9.6 [+1.6, +20.2] | +10.0 [+3.2, +16.9] (0/80) |
| E10c fix A x stale list: (ab_accumulate_60m - ab_active_only) - (b_accumulate_60m - b_active_only) (zone) | -8.3 [-22.2, +2.1] | -83.8 [-290.9, +2.9] | -8.3 [-22.2, +2.1] (0/55) |
| E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R) | +8.3 [+3.2, +13.0] | -1.6 [-18.7, +11.8] | +8.3 [+3.2, +13.0] (0/80) |
| E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R) | +7.5 [+1.8, +13.7] | +4.8 [-9.7, +17.2] | +7.5 [+1.8, +13.7] (0/80) |
| E10d tie-matched, corrected: gate_g2_fb_ab - ab_e8_Lt2 (R) | +6.6 [+1.1, +12.1] | -1.6 [-18.7, +11.8] | +6.6 [+1.1, +12.1] (0/80) |
| E10d tie-matched, corrected: gate_g2_fb_ab - ab_e8_Lt4 (R) | +6.6 [+0.4, +13.3] | +4.8 [-9.7, +17.2] | +6.6 [+0.4, +13.3] (0/80) |
| E10d other rules, corrected: gate_g2_fb_ab - ab_e8_P4 (R) | +8.3 [+1.9, +14.5] | -0.0 [-13.5, +10.8] | +8.3 [+1.9, +14.5] (0/80) |
| E10d other rules, corrected: gate_g2_fb_ab - ab_e8_C4 (R) | +8.7 [+3.2, +14.1] | +6.5 [-8.3, +18.6] | +8.7 [+3.2, +14.1] (0/80) |
| E10d compute alone, corrected: ab_e8_L2 - ab_none_fb (R) | -0.0 [-2.0, +1.9] | +3.2 [+0.0, +8.1] | -0.0 [-2.0, +1.9] (0/80) |
| E10d compute alone, corrected: ab_e8_L4 - ab_none_fb (R) | +0.8 [-3.7, +5.2] | -3.1 [-16.3, +8.8] | +0.8 [-3.7, +5.2] (0/80) |

### Levels (R windows) — e10

| Policy | Recall (%) | Unsupported/h |
|---|---|---|
| ab_accumulate_60m | 32.5 [21.7, 43.1] | 270.5 [33.4, 546.2] |
| ab_active_only | 61.5 [50.4, 72.3] | 123.1 [50.3, 238.1] |
| ab_active_only_fb | 72.4 [63.6, 81.3] | 91.9 [60.8, 126.0] |
| ab_e8_C2 | 76.2 [69.3, 83.1] | 75.7 [49.4, 104.9] |
| ab_e8_C4 | 75.8 [68.9, 82.7] | 70.9 [47.2, 96.5] |
| ab_e8_L2 | 76.2 [69.8, 82.6] | 79.0 [50.6, 110.4] |
| ab_e8_L4 | 77.0 [71.0, 82.9] | 72.6 [45.7, 102.9] |
| ab_e8_Lt2 | 77.9 [71.3, 84.4] | 79.0 [50.6, 110.4] |
| ab_e8_Lt4 | 77.9 [71.3, 84.1] | 72.6 [45.7, 102.9] |
| ab_e8_P2 | 75.4 [68.3, 82.5] | 72.6 [47.3, 100.3] |
| ab_e8_P4 | 76.2 [69.3, 83.0] | 77.4 [50.5, 106.2] |
| ab_none | 72.0 [62.6, 81.1] | 72.5 [47.5, 100.8] |
| ab_none_fb | 76.2 [69.3, 83.1] | 75.7 [49.4, 104.9] |
| ab_u_s1 | 70.0 [60.3, 79.8] | 75.7 [49.6, 104.8] |
| ab_u_s2 | 74.9 [67.7, 81.4] | 64.5 [41.0, 89.9] |
| ab_u_s3 | 68.3 [60.1, 77.6] | 77.5 [50.4, 107.3] |
| accumulate_60m | 24.6 [14.2, 35.8] | 189.4 [11.7, 438.5] |
| active_only | 54.4 [41.0, 67.4] | 95.5 [34.9, 203.8] |
| active_only_fb | 69.4 [60.9, 77.9] | 77.3 [50.0, 107.0] |
| b_accumulate_60m | 22.6 [12.0, 34.4] | 260.8 [22.7, 537.5] |
| b_active_only | 55.2 [41.7, 68.0] | 116.7 [44.5, 231.7] |
| b_none | 72.0 [62.6, 81.1] | 72.5 [47.5, 100.8] |
| gate_g2_d0_ab | 76.5 [69.4, 82.9] | 72.5 [46.9, 100.3] |
| gate_g2_fb | 83.7 [78.4, 89.1] | 80.6 [51.6, 112.1] |
| gate_g2_fb_ab | 84.5 [79.4, 89.8] | 77.4 [49.9, 107.3] |
| none | 71.1 [61.7, 80.2] | 72.5 [47.5, 100.8] |
| none_fb | 73.6 [66.1, 81.2] | 75.7 [49.4, 104.9] |

## All contrasts — final round (E15 corrected turbo, E16 stale vs overload, E18 latency), corrected rules

| Contrast | Recall (pp) | Unsupported/h | Non-finite excluded: recall (pp) |
|---|---|---|---|
| E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - turbo_ab_none_fb (R) | +10.9 [+4.9, +16.8] | -4.9 [-20.0, +8.9] | +10.9 [+4.9, +16.8] (0/80) |
| E15 [primary] turbo stale list, corrected: turbo_ab_accumulate_60m - turbo_ab_active_only (zone) | -3.3 [-11.6, +4.0] | +489.7 [-119.8, +1289.0] | -3.3 [-11.6, +4.0] (0/55) |
| E15 turbo active vs none, corrected: turbo_ab_active_only - turbo_ab_none (R) | -6.3 [-17.5, +5.0] | +105.2 [-28.9, +385.4] | -6.3 [-17.5, +5.0] (0/80) |
| E15 turbo candidate-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L2 (R) | +11.3 [+5.1, +17.5] | -4.9 [-20.0, +8.9] | +11.3 [+5.1, +17.5] (0/80) |
| E15 turbo pass-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L4 (R) | +7.9 [+2.8, +12.8] | +1.6 [-16.5, +18.9] | +7.9 [+2.8, +12.8] (0/80) |
| E15 turbo tie-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_Lt2 (R) | +10.0 [+3.9, +16.2] | -4.9 [-20.0, +8.9] | +10.0 [+3.9, +16.2] (0/80) |
| E15 turbo tie-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_Lt4 (R) | +7.1 [+1.6, +12.1] | -0.0 [-18.7, +17.6] | +7.1 [+1.6, +12.1] (0/80) |
| E15 turbo compute alone: turbo_ab_e8_L4 - turbo_ab_none_fb (R) | +2.9 [+0.6, +6.1] | -6.5 [-17.1, +0.0] | +2.9 [+0.6, +6.1] (0/80) |
| E15 turbo vs v3 G2 (both corrected): gate_g2_fb_turbo_ab - gate_g2_fb_ab (R) | +1.7 [-2.7, +5.9] | +1.7 [-11.9, +16.2] | +1.7 [-2.7, +5.9] (0/80) |
| E16 [primary] stale vs matched distractors, well-matched eligible zone windows: ab_accumulate_60m - ab_active_plus_distractors (zone) | +1.1 [-15.6, +15.5] | -85.8 [-363.4, +63.1] | +1.1 [-15.6, +15.5] (0/54) |
| E16 overload, well-matched eligible zone windows: ab_active_plus_distractors - ab_active_only (zone) | -28.4 [-41.6, -14.9] | +28.2 [-57.8, +199.9] | -28.4 [-41.6, -14.9] (0/54) |
| E16 secondary, all eligible zone windows: ab_accumulate_60m - ab_active_plus_distractors (zone) | +1.1 [-15.6, +15.5] | -84.5 [-350.6, +62.3] | +1.1 [-15.6, +15.5] (0/55) |
| E16 secondary, all eligible zone windows: ab_active_plus_distractors - ab_active_only (zone) | -28.4 [-41.6, -14.9] | +27.8 [-56.6, +195.1] | -28.4 [-41.6, -14.9] (0/55) |
| E16 secondary, whole zone: ab_accumulate_60m - ab_active_plus_distractors (zone) | +1.1 [-15.6, +15.5] | -84.5 [-350.6, +62.3] | +1.1 [-15.6, +15.5] (0/55) |
| E16 secondary, whole zone: ab_active_plus_distractors - ab_active_only (zone) | -28.4 [-41.6, -14.9] | +27.8 [-56.6, +195.1] | -28.4 [-41.6, -14.9] (0/55) |

### Levels (R windows) — final

| Policy | Recall (%) | Unsupported/h |
|---|---|---|
| ab_accumulate_60m | 32.5 [21.7, 43.1] | 270.5 [33.4, 546.2] |
| ab_active_only | 61.5 [50.4, 72.3] | 123.1 [50.3, 238.1] |
| ab_active_only_fb | 72.4 [63.6, 81.3] | 91.9 [60.8, 126.0] |
| ab_active_only_plus_distractors | 41.3 [27.5, 54.2] | 188.4 [43.8, 407.3] |
| ab_none | 72.0 [62.6, 81.1] | 72.5 [47.5, 100.8] |
| ab_none_fb | 76.2 [69.3, 83.1] | 75.7 [49.4, 104.9] |
| accumulate_60m | 24.6 [14.2, 35.8] | 189.4 [11.7, 438.5] |
| active_only | 54.4 [41.0, 67.4] | 95.5 [34.9, 203.8] |
| gate_g2_fb_ab | 84.5 [79.4, 89.8] | 77.4 [49.9, 107.3] |
| gate_g2_fb_turbo_ab | 86.2 [80.3, 91.8] | 79.1 [49.2, 111.9] |
| none | 71.1 [61.7, 80.2] | 72.5 [47.5, 100.8] |
| turbo_ab_accumulate_60m | 71.1 [62.5, 80.9] | 394.4 [80.6, 794.2] |
| turbo_ab_active_only | 69.0 [59.1, 80.4] | 189.2 [52.3, 463.7] |
| turbo_ab_active_only_fb | 78.6 [69.3, 88.4] | 74.2 [43.4, 108.5] |
| turbo_ab_e8_C2 | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] |
| turbo_ab_e8_C4 | 74.9 [67.7, 82.2] | 84.0 [55.2, 115.3] |
| turbo_ab_e8_L2 | 74.9 [66.8, 83.0] | 84.0 [54.2, 116.3] |
| turbo_ab_e8_L4 | 78.3 [71.7, 85.1] | 77.5 [49.8, 108.4] |
| turbo_ab_e8_Lt2 | 76.2 [68.2, 83.9] | 84.0 [54.2, 116.3] |
| turbo_ab_e8_Lt4 | 79.1 [72.9, 85.6] | 79.2 [51.5, 110.0] |
| turbo_ab_e8_P2 | 75.3 [67.3, 83.4] | 82.4 [53.4, 113.7] |
| turbo_ab_e8_P4 | 76.2 [69.4, 83.2] | 80.8 [52.2, 112.2] |
| turbo_ab_none | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] |
| turbo_ab_none_fb | 75.3 [67.6, 83.1] | 84.0 [54.2, 116.3] |
| turbo_ab_u_s1 | 72.8 [64.3, 81.8] | 79.1 [52.6, 108.0] |
| turbo_ab_u_s2 | 75.8 [69.2, 83.5] | 82.3 [56.0, 112.1] |
| turbo_ab_u_s3 | 71.5 [63.5, 80.0] | 90.5 [59.5, 124.9] |
