# Evidence matrix — When Context Lies (IMLO Fall 2026)

Every experiment, including negative, inconclusive, discontinued and not-run ones. Numbers are copied from the
evidence registry (`data/step4/evidence/evidence_registry.json/.md`, built by `tools/build_evidence.py`) or, for
Step 4 and earlier diagnostics, from the frozen results and `EXPERIMENT_LOG.md`. If a number here disagrees with the
registry, the registry is right; `tools/check_matrix_numbers.py` checks every interval in this file against the
registry and the log.

**Conventions.** Recall = share of human-reference place-name mentions that the transcript also contains (mention-
level count matching per window and entity). Unmatched mentions/h = reference-relative "unsupported" place-name
mentions per scored audio hour (a name the transcript contains more often than the reference). Differences in
percentage points (pp) or per hour, with 95% recording-stratified 5-min block-bootstrap CIs (10,000 replicates,
seed fixed per protocol). **R** = 80 representative windows (design-weighted); **zone** = 55 windows starting 0–5 min
after a warning ended (stale-list analyses). Decoder: mlx-whisper 0.4.3 "original" rules unless marked **B** (fix B
only) or **AB** (corrected, = OpenAI reference rules). Model: Whisper large-v3 (MLX, fp16) unless marked turbo.
**Status:** PRE = pre-specified before any model output (Step 4 freeze); EXP = post-hoc/exploratory (each extension
frozen before its own inference); DISC = discontinued; NOT RUN = decided not to run.

---

## D. Data and reference (no model outcomes)

### D1 Broadcasts, alignment, warning replay (Steps 1–2)
- **What:** 3 public YouTube recordings of live tornado coverage: WHLT Hattiesburg 2020-04-19 (2 h 33 min), WKRN
  Nashville 2020-03-03 in two parts (1 h 08 min, 1 h 55 min). Media time mapped to clock time from on-screen clocks
  (fixed-rate fit, anchors within ±30 s). NWS tornado/severe warnings from IEM for 6 offices (JAN/LIX/MOB;
  OHX/MEG/PAH), replayed minute by minute with a 200 km station-scope rule (150/250 km sensitivity).
- **Checks:** YouTube tracks are automatic captions only (no broadcast closed captions); the transcripts supplied by
  Sherman-Morris & Ali match the auto-captions (similarity 0.998 WHLT). Spoken clock times rejected as anchors.
- **Limits:** two outbreak days, one station each; alignment at minute resolution; NWS delivery delay assumed (1 min).
- **Files:** `config.example.yaml`, `gate1/{replay,scope,align,nwsparse,iem}.py`, `data/alignment_audit/`,
  EXPERIMENT_LOG Steps 1–2. Audio and captions are local only.

### D2 Sample and reference v1 (Step 3) — PRE design
- **What:** 670 full 30-s windows; seeded sample (seed 20261128): tier 1 = 120 windows (R 80 + E 40), stale zone
  defined before any ASR. Reference built transcript-first and human-verified: the author listened to every clip
  while reviewing context-free machine drafts (Parakeet-TDT-0.6B-v2, YouTube auto-captions); **no Whisper output was
  used to build the reference**. 20 tier-1 R clips labelled blind first (seed 20261130). Policy-blind adjudication
  protocol pre-registered. Reference v1 frozen 2026-12-01: 120 clips, 582 mention rows (all types).
- **Limits:** one annotator; ASR-assisted (Parakeet/YouTube drafts could bias toward names those systems hear);
  intra-annotator consistency only.
- **Files:** `docs/ANNOTATION_RULES.md`, `docs/ADJUDICATION_PROTOCOL.md`, `gate1/{step3,assist,canon,studio}.py`,
  `gate1/studio.html` (Annotation Studio as used), `data/step3/private/sample_plan.csv`; reference hashes in
  EXPERIMENT_LOG "REFERENCE v1 FROZEN" (annotations themselves local).

---

## S4. Pre-specified Step 4 analysis (freeze `b74e3907…`, 1,390 decodes, large-v3 fp16, original 0.4.3 rules)

Design: 7 context policies × 120 windows, single-pass decoder (one 30-s decode, prompt ≤ 223 tokens).

| ID | Question | Contrast (domain) | Recall (pp) | Unmatched/h | Status | Reading |
|---|---|---|---|---|---|---|
| P1 | Does adding recent history to current warnings change errors? | history_aware − active_only (R) | −1.3 [−12.1, 9.2] | +161.3 [−70.3, 451.4] | PRE (primary exploratory) | Inconclusive on both metrics |
| R0 | Manipulation check: do current warnings change output at all? | active_only − none (R) | −16.7 [−30.9, −4.2] | +23.1 [−39.9, 132.0] | PRE | Prompting with current warnings **lowered** recall |
| S1 | Does a stale (60-min accumulated) list hurt vs current? | accumulate_60m − active_only (zone) | −19.0 [−33.5, −6.9] | +24.6 [−12.0, 67.3] | PRE | Long accumulated list lowered recall |
| S1 | 5-min delayed list vs current | delayed_5m − active_only (zone) | −0.1 [−7.9, 8.8] | +9.7 [−10.1, 38.6] | PRE | No clear effect detected |
| S1 | 15-min delayed list vs current | delayed_15m − active_only (zone) | +5.8 [−4.6, 18.6] | +0.8 [−4.5, 9.0] | PRE | No clear effect detected |

- **P1 sensitivity variants (PRE):** unique entities −6.4 [−27.2, 14.3] unmatched/h; strict / no-capitalization /
  uncertain-row variants agree in direction; timing-unflagged +281.9 [−32.6, 747.7].
- **Limits:** the surprise is R0 — the hypothesis assumed correct context helps. Single-pass decoder (not the
  library's default transcribe). Later found: decoder defects affect these runs (see X3, E10).
- **Files:** `docs/STEP4_ANALYSIS_PLAN.md`, `run_step4.py`, `gate1/{step4score,step5,policies}.py`,
  `data/step4/analysis/results.json`, `data/step4/scores/window_policy.csv`, `data/step4/freeze.json`.

---

## X. Post-hoc mechanism and decoder investigation

### X1 Output-length diagnostic — EXP (after seeing Step 4)
- **Question:** why did prompting lower recall? (loops vs deletion)
- **Result (aggregates, 120 windows):** words/window none 84.7, active_only 53.0, accumulate 35.7, recency 40.2,
  delayed_5m 50.7, delayed_15m 52.0, history 49.4. Avg log-prob < −1: none 0/120, active 49, accumulate 64. Of 43
  windows where active_only matched fewer names than none, 38 had a shorter output, 5 a degenerate one.
- **Reading:** prompted Whisper writes **less**, not mainly repetition loops — consistent with dropped speech, but
  individual deletions were not verified.
- **Files:** `tools/diagnose_step4.py`; EXPERIMENT_LOG 2026-12-01 ~14:00.

### X2 E1 mechanism — EXP (extension freeze `ad56da62…`)
- **Result:** median word ratio to none: active 0.95, accumulate 0.05, recency 0.07; gaps ≥ 5 s: none 28, active 58,
  accumulate 90 (rev. 2). Literal list copying ≥ 3 names: active 0, accumulate 3. Independent-ASR coverage proxy
  (Parakeet onsets with no Whisper word within 0.5 s): none 0.139, active 0.437, accumulate 0.636.
- **Reading:** reduced coverage of the speech, not copying the prompt. Proxy only: deletions not verified one by one;
  a contributing factor, not a complete causal account.
- **Files:** `run_ext.py` (mech), EXPERIMENT_LOG 2026-12-01 ~16:00 / ~14:15.

### X3 Decoder defect diagnosis — EXP (read-only)
- **Finding:** mlx-whisper 0.4.3 `ApplyTimestampRules` has two defects vs the OpenAI reference (also reported
  upstream: ml-explore/mlx-examples issue #1463, PR #1454): **A** the "timestamps must not decrease" bound uses token
  positions, not values (never applied); **B** the timestamp-vs-text decision uses unmasked logits, so after a closed
  timestamp pair every token can be masked (NaN log-softmax, token 0 "!").
- **Result:** the 28 fp16 (window, policy) pairs with non-finite confidence (none 7, active 8, accumulate 13): original
  rules reproduce 28/28; first failure is an all-masked row in 28/28 (after a closed pair in 18/28); NaN logits before
  the filter 0/28. Still non-finite with fix A only 27/28, fix B only 0/28, A + B 0/28.
- **Limits:** the instrumented re-decode covers only these 28 pairs; FP32 failures (E7) were not instrumented.
- **Files:** `tools/ts_rules.py` (variants; tests check orig = 0.4.3 and AB = OpenAI port), `tools/diag_timestamp_rules.py`,
  `tests/test_ts_rules.py`, evidence registry `diag` source.

---

## E. Extension experiments (0.4.3 rules unless stated)

### E2a Standard `transcribe()` with fallbacks — **DISC**
- **Question:** does the library's default multi-pass transcribe change R0/S1?
- **What happened:** attempt 1 stopped on 2 integrity-check failures (segments beyond the audio at T = 1.0);
  Amendment 1/2 written before any outcome; attempt 2 stopped on 3 failures in t = 0 segments (NaN log-prob, "!").
  Both reviewers: discontinued, no Amendment 3 (forking paths). No E2a outcome was ever scored.
- **Files:** `docs/EXTENSION_DECISION_E2a.md`, `docs/EXTENSION_PROTOCOL.md` (Amendments 1–2).

### E2b Single pass + Whisper temperature fallback — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| active_only_fb − none_fb (R) | −4.2 [−15.2, 5.8] | +1.6 [−17.5, 18.7] |
| fallback effect: active_only_fb − active_only (R) | +15.0 [3.8, 27.4] | −18.2 [−127.1, 42.2] |
| accumulate_60m_fb − active_only_fb (zone) | −24.3 [−41.6, −5.8] | +38.3 [−10.5, 87.0] |
| DiD prompting penalty (fb − single) (R) | +12.5 [2.0, 24.7] | −21.5 [−130.7, 39.4] |
- **Reading:** fallback recovers much of the prompting loss; the stale-list harm persists under fallback.
- **Limits:** under paired non-finite exclusion the fallback effect falls to +10.3 [−1.5, 23.6] and the DiD to
  +7.4 [−3.2, 20.4] (registry `nanx`); non-finite outputs are *more* frequent under fallback (a NaN log-prob never triggers a retry).

### E3 Irrelevant (geographically mismatched) names — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| irrelevant_d0 − none (R) | −25.6 [−40.4, −13.9] | +10.2 [−49.1, 106.4] |
| active_only − irrelevant_d0 (R) | +8.8 [−1.9, 19.9] | +12.9 [−7.6, 35.7] |
- **Reading:** a list of names unrelated to the broadcast lowers recall about as much as the real warnings; relevance
  of the list adds at most a little (CI includes 0). Original decoder only (not repeated under AB).

### E4 Selection gates G1 / G2 (no new inference) — EXP, **designed after seeing the outputs**
- G1: keep the prompted output unless Whisper's own thresholds flag it (log-prob < −1 or compression ratio > 2.4).
  G2: keep whichever of prompted/unprompted has more timestamped words (ties → prompted).
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| gate_g1_fb − none_fb (R) | +1.3 [−7.6, 10.2] | +1.6 [−15.9, 17.1] |
| gate_g2_fb − none_fb (R) | +10.0 [4.1, 16.1] | +4.9 [−11.8, 19.1] |
| gate_g2_d0 − none (R) | +3.7 [−5.8, 11.6] | +42.4 [−19.0, 150.8] |
- **Reading:** G2 with fallback candidates helps; G1 does not. **Limit:** G2 was chosen on the same 120 windows after
  seeing that prompted outputs are shorter — no held-out data. E8–E10–E15 test it against stronger baselines, a
  corrected decoder and a second model, but on the same windows.

### E5 Dosage (5 / 10 / 20 names) — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| dose5_d0 − none (R) | −20.9 [−35.5, −7.3] | +39.6 [−33.6, 157.7] |
| dose10_d0 − none (R) | −18.8 [−33.8, −5.2] | +18.3 [−48.8, 119.6] |
| dose20_d0 − none (R) | −18.4 [−31.6, −6.8] | −27.5 [−51.9, −5.9] |
- **Reading:** even 5 names cost about as much recall as 20; no dose–response in recall.

### E6 Prompt format (natural-language sentence) — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| nl_d0 − active_only (R) | +6.7 [−8.2, 23.9] | +307.3 [4.8, 691.1] |
| nl_d0 − none (R) | −10.1 [−22.1, 1.9] | +330.4 [51.6, 705.3] |
- **Reading:** a sentence-style prompt sharply raises unmatched mentions. Not a fix.

### NaN sensitivity (Step 4 and extensions) — EXP, read-only
- Originals reproduce the frozen results exactly. R0 recall robust (−0.167 → −0.153 paired); R0 unmatched/h reverses
  sign under exclusion (+23.1 → −26.1 [−52.5, −1.9]). G2_fb − none_fb robust (+0.088 [0.028, 0.145]).
- **Limit:** excluding by decoder behaviour can bias; reported as robustness, never as replacement.
- **Files:** `tools/nan_sensitivity.py`, `tools/nan_sensitivity_ext.py`.

---

## O. Overnight round (freeze `621e22ed…`; 0.4.3 rules)

### E7 FP32 weights — EXP
- **Question (H7a):** is the non-finite confidence an fp16 overflow? **Falsified:** fp32 non-finite windows none 8,
  active 8, accumulate 14 (fp16: 7, 8, 13).
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| P7a fp32_active_only − fp32_none (R) | −10.9 [−23.9, 0.0] | +32.7 [−26.7, 142.1] |
| DiD7a precision × prompt (R) | +5.8 [0.4, 13.4] | +9.7 [0.0, 25.5] |
| P7b fp32 stale list (zone) | −19.5 [−34.0, −7.3] | +16.9 [−12.0, 49.3] |
- **Reading:** precision is not the cause; stale-list harm unchanged.

### E8 Compute-matched unprompted baselines — EXP
- **Question:** is G2's gain just "more decodes"? Baselines keep G2's unprompted member and replace the prompted
  candidate with seeded unprompted samples (k = 2 candidate-matched, k = 4 pass-matched; rules L, Lt, P, C).
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| gate_g2_fb − e8_L2 (R) | +6.2 [0.4, 11.6] | +4.9 [−11.8, 19.3] |
| gate_g2_fb − e8_L4 (R) | +7.0 [−0.0, 14.3] | +3.2 [−12.4, 16.3] |
| compute alone: e8_L2 − none_fb (R) | +3.8 [0.4, 8.6] | −0.0 [−4.4, 4.2] |
- **Reading (original decoder):** candidate-matched gain clear; pass-matched borderline ("not distinguishable" by the
  pre-set rule). Resolved under the corrected decoder (E10d).

### E9 Second model, large-v3-turbo (0.4.3) — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| P9a turbo_active_only − turbo_none (R) | −5.9 [−17.0, 5.3] | +105.2 [−28.9, 385.4] |
| turbo stale list (zone) | −3.8 [−12.0, 3.5] | +489.7 [−119.8, 1289.0] |
| turbo G2: gate_g2_fb_turbo − turbo_none_fb (R) | +10.4 [4.4, 16.5] | −3.3 [−18.3, 10.5] |
- **Reading:** the prompting harm does not clearly replicate on turbo; G2's gain does.

---

## C. Corrected-decoder round E10 (freeze `43f87a0f…`)

### E10a–c Corrected (AB) and fix-B-only decoders — EXP
- **H10a supported:** 0 non-finite windows in every AB and B run (original 7/8/13).
| ID | Contrast | Recall (pp) | Unmatched/h |
|---|---|---|---|
| P10a | ab_active_only − ab_none (R) | −10.5 [−25.5, 2.8] | +50.6 [−21.9, 165.8] |
| DiD10a | decoder × prompt (R) | +6.2 [−0.5, 13.7] | +27.5 [2.9, 76.3] |
| P10c | b_active_only − b_none (R) | −16.7 [−30.9, −4.4] | +44.2 [−28.3, 159.5] |
| P10b | ab_accumulate_60m − ab_active_only (zone) | −27.3 [−45.1, −11.0] | −56.7 [−269.4, 55.3] |
| — | decoder effect, active prompt: ab − original (R) | +7.1 [0.7, 14.4] | +27.5 [2.9, 76.3] |
| — | decoder effect, stale list: ab − original (R) | +7.9 [2.6, 13.5] | +81.1 [4.6, 231.5] |
- **Reading:** with the corrected decoder the current-warnings harm shrinks and is inconclusive; fix B alone leaves
  it unchanged, so fix A drives the shift. The stale-list harm persists. Correcting the decoder raises recall *and*
  unmatched mentions for prompted policies.
- E11 (non-finite-aware retry): NOT RUN — pre-specified condition (non-finite remaining) not met. E12: NOT RUN by
  design.

### E10b–d G2 under the corrected decoder — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| H10c gate_g2_fb_ab − ab_none_fb (R) | +8.3 [3.1, 13.5] | +1.7 [−16.2, 15.8] |
| E10d gate_g2_fb_ab − ab_e8_L2 (R) | +8.3 [3.2, 13.0] | −1.6 [−18.7, 11.8] |
| E10d gate_g2_fb_ab − ab_e8_L4 (R) | +7.5 [1.8, 13.7] | +4.8 [−9.7, 17.2] |
- Levels (R): ab_none 72.0 [62.6, 81.1] %, ab_none_fb 76.2 [69.3, 83.1] %, G2 84.5 [79.4, 89.8] %; passes/window
  1.00 / 1.05 / 3.16 (R-weighted). Reproducibility (H10d): 10/10 greedy and 10/10 fallback re-decodes identical.
- **Reading:** G2 beats both candidate- and pass-matched unprompted baselines, with no clear change in unmatched
  mentions.

### E13a Oracle headroom for per-entity selection — EXP (read-only; uses the reference)
- Oracle (best of the two G2 candidates per entity) 87.9 [82.8, 93.0] % vs G2 84.5 %; +3.4 [1.0, 6.3] pp; 8 more of
  239 reference mentions recoverable; 29 missed by both. **Not a deployable method.**
- E13b–d (transcript fusion) and E14 (learned context-reliability prediction): **NOT RUN** — would need new
  outbreaks and annotation; recorded as future work.

### G2 by outbreak — EXP (descriptive domain estimates)
| Outbreak | R windows | Fallback | G2 | G2 − fallback (pp) |
|---|---|---|---|---|
| 2020-03-03 (WKRN) | 43 | 78.8 % | 83.9 % | +5.1 [−2.1, 11.8] |
| 2020-04-19 (WHLT) | 37 | 73.6 % | 85.1 % | +11.6 [4.3, 18.9] |
- **Reading:** positive point estimates in both; clearly above zero only for 2020-04-19.

---

## F. Final round (freeze `def62351…`; corrected rules)

### E15 Turbo with the corrected decoder — EXP
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| turbo G2 − turbo_ab_none_fb (R) | +10.9 [4.9, 16.8] | −4.9 [−20.0, 8.9] |
| turbo stale list (zone) | −3.3 [−11.6, 4.0] | +489.7 [−119.8, 1289.0] |
| turbo G2 − large-v3 G2 (R) | +1.7 [−2.7, 5.9] | +1.7 [−11.9, 16.2] |
- Levels: turbo G2 86.2 [80.3, 91.8] %, turbo fallback 75.3 [67.6, 83.1] %; 2.45 passes/window.
- **Reading:** G2 replicates on a second model; the stale-list harm does not; turbo G2 is not shown to beat v3 G2.

### E16 Stale names vs matched distractors — EXP
- 120 eligible, 117 well matched (token deviation mean −0.10, max 7); primary domain 54 zone windows, 190 reference
  mentions.
| Contrast | Recall (pp) | Unmatched/h |
|---|---|---|
| stale list − (current + matched distractors) (zone, primary) | +1.1 [−15.6, 15.5] | −85.8 [−363.4, 63.1] |
| current + distractors − current (zone) | −28.4 [−41.6, −14.9] | +28.2 [−57.8, 199.9] |
- **Reading:** adding the same number of irrelevant names hurts as much as the stale names → consistent with generic
  list overload; a stale-specific effect cannot be excluded (no equivalence claim).

### E17 Blind-first annotation check — EXP (read-only)
- As run: **NOT ESTIMABLE** — the blind pass assigned no types (all "other"), so 0 blind occurrences were scorable.
  Original output preserved.
- Post-hoc A (blind-pass provenance coverage): 31/37 eligible reference mentions (83.8 %) had been found in the blind
  pass; 6 only via assisted sources. Not independent accuracy.
- Post-hoc B (N1 reference-independent typing; 27 scorable occurrences; no CIs): all 6 contrasts have the same sign
  as with the final reference; current − none is positive on this 20-window subset under both references (+19.0 /
  +7.5 pp original), unlike the full sample → the subset is not representative for that contrast.
- **Files:** `tools/e17_blind.py`, `tools/e17_diag.py`, `tools/e17_n1.py`, `docs/E17_N1_PROTOCOL.md`.

### E18 Processing time (MacBook Air M3, 16 GB; warm; 20 stratified windows × 2 trials) — EXP
| Method | Median s | p90 s | Max s | Median RTF | Passes |
|---|---|---|---|---|---|
| v3 single | 12.2 | 16.0 | 35.2 | 0.41 | 1.0 |
| v3 fallback | 11.8 | 16.5 | 24.2 | 0.39 | 1.0 |
| v3 G2 | 26.9 | 53.2 | 67.7 | 0.90 | 3.35 |
| turbo single | 5.4 | 11.6 | 17.1 | 0.18 | 1.0 |
| turbo fallback | 5.4 | 7.1 | 13.2 | 0.18 | 1.0 |
| turbo G2 | 11.6 | 16.5 | 30.7 | 0.39 | 2.45 |
- 240/240 trials reproduce stored text and word timestamps. Model load (incl. checksum): v3 2.1 s, turbo 0.97 s.
- **Limits:** prerecorded windows, not live streaming; no warning retrieval, buffering or network delay; one laptop.

---

## Errors and corrections recorded along the way (for the story)
- Library `transcribe()` decoded window ends unprompted → replaced by a single-pass decoder before any broadcast run.
- std-probe rev. 2 built its prompt wrongly (Claude's error; probe only, broadcast runs unaffected) → fixed in rev. 3.
- Blind-pass completion bug and review-sheet gaps found in Step 3 → recovery and pass 2 before the reference freeze.
- E17 conversion assumed typed blind rows → diagnosed, reported as not estimable, then A/B post-hoc.
