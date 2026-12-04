# E10 pipeline protocol (E10a–d, E11, E12) — POST-HOC, exploratory, one automated overnight run

Status: proposed 2026-12-02 ~01:30 by Claude. Revision 2 (~01:30) adds ChatGPT's amendments:
- dependencies follow completed status, with failure-path tests;
- H10d wording and sampled-retry counts;
- earlier run files are validated against their manifests at the freeze and before every stage;
- B-only and AB-vs-B stale-list contrasts;
- E10d, which repeats E8 under the corrected decoder.

It must be agreed by both reviewers before `protocol-freeze`. Once
frozen, it is not amended. Everything frozen earlier (Step 4, extension `ad56da62…`, overnight `621e22ed…`) is only
read. The freeze binds the overnight freeze, results, scores, status and timing files, the diagnostic output, and this
code and protocol.

## Why (evidence already in hand, before this freeze)

- **Defects in the pinned decoder.** mlx-whisper 0.4.3 `ApplyTimestampRules.apply` differs from the openai-whisper
  reference (checked against openai-whisper 20250625):
  - **A:** the timestamp bound uses token positions instead of values (mlx-examples issue #1463);
  - **B:** the timestamp-vs-text decision uses unmasked logits, so a row can end up with every token masked (described
    in PR #1454).
  - We did not discover either defect. We measure their effect on our task.
- **Diagnostic** (tools/diag_timestamp_rules.py; structure only):
  - All 28 frozen fp16 non-finite (window, policy) pairs (none 7, active 8, accumulate 13) are reproduced exactly by
    the original rules.
  - In 28/28 the first failure is an all-masked logit row. In 0/28 were there NaN logits before the filter.
    18/28 failures follow a closed timestamp pair; the other 10 occur at the first sampled step.
  - Fix B alone gives 0/28 non-finite; fix A alone gives 27/28; A+B gives 0/28.
  - The 7 unprompted non-finite windows stop after 5 decoding steps under the original rules, against 6–224 steps
    (median 186) with fix B.
- **Timing subset:** greedy decoding reproduced 10/10 and none_fb 10/10. All 4 non-reproductions are in
  active_only_fb (the sampled fallback path), and 3 of the 4 stored outputs are non-finite. Hypothesis: sampling from
  an all-masked row is ill-defined. This is not yet tested.

## Decoders (identical weights, audio, prompts, scoring; fp16)

- **AB** = the OpenAI reference rules: fixes A and B, implemented in tools/ts_rules.py.
  - Tests: with no fixes it equals 0.4.3 exactly; with both fixes it equals a line-by-line NumPy port of the
    reference on 60 random cases.
- **B** = fix B only, which isolates the defect that produced every observed non-finite output.
- **Fallback** = the unchanged E2b fallback decoder (`run_ext.FallbackEngine`) running under the AB rules.
- **Non-finite-aware fallback** (E11) = the same, except that a non-finite average log-prob also triggers a retry.

## Stages, in order, with pre-specified proceed conditions

| Stage | Runs | Proceeds only if |
|---|---|---|
| Gate P | probe clip + 3 windows: the A0B0 patch reproduces the frozen probe and frozen outputs; AB and B are each identical twice, words spell the text, finite with > 20 words | — (it is the gate) |
| E10a | `ab_none`, `ab_active_only`, `ab_accumulate_60m` (120 windows each) | Gate P passed |
| E10b | `ab_none_fb`, `ab_active_only_fb` (reusing E10a outputs that pass Whisper's rule; t = 0 must reproduce E10a), plus a fresh re-decode of the first 10 tier-1 windows (greedy and fallback) for reproducibility and wall-clock | E10a complete |
| E11 | `ab_none_fbn`, `ab_active_only_fbn` | E10a and E10b complete **and** at least one non-finite average log-prob remains in their 5 runs; otherwise "not run: no non-finite output remains under the corrected decoder" |
| E10c | `b_none`, `b_active_only`, `b_accumulate_60m` | Gate P passed |
| E10d | `ab_u_s1`–`ab_u_s3`: E8's unprompted samples under the AB rules, at the same temperatures (0.2/0.4/0.6) and the same audio-hash seeds. The pools are ab_none_fb plus samples, giving L2 and L4 (and Lt, P, C) exactly as in E8. Runs regardless of the E10b result. | E10a and E10b complete |
| E12 | — | **Not run (deferred), by design.** whisper.cpp would need converted (ggml) weights, a native build and different timestamp and prompt code. Comparability with the MLX large-v3 runs cannot be verified before this freeze, so it is not attempted. |

- **Dependencies** are judged by the dependency's **status being "complete"**, never by run files existing. A stage
  whose dependency stopped, failed, was skipped or is unfinished becomes "not run: dependency not complete: …".
  Tests cover a stopped E10a and an E10b that crashed after writing its files.
- **Budget:** decoding has a budget of 7.5 h from the first `run` (8 h in total, the analysis takes minutes).
- **Stopping rules:** the same as the overnight protocol.
  - Final statuses are never retried, and a stage left "running" resumes from the cache.
  - A check failure stops that stage, a runtime error fails that stage, and budget exhaustion leaves it unfinished
    while later stages are "not run".
  - A global integrity failure (any bound file, freeze, audio or run file changed) aborts everything.
  - Only stages marked complete are analysed.
- **Expected cost** (from the overnight fp16 timings, ≈ 10 s per decode): E10a ≈ 1 h, E10b ≈ 0.5 h, E10c ≈ 1 h,
  E10d ≈ 1 h, E11 ≈ 0.5 h if it runs. About 3.5–4 h in total.
- **Freeze checks:** the freeze, and the check before every stage, also re-hash every overnight and extension run
  file against its manifest.

## Hypotheses and interpretation rules (fixed now)

- **H10a:** under AB there are 0 non-finite windows in all three single-pass policies. Any non-finite window falsifies
  "defect B is the only source of non-finite confidence".
- **H10b (primaries).** P10a = ab_active_only − ab_none, and DiD10a = (ab_active − ab_none) − (active − none), on R
  windows (recall):

  | P10a | DiD10a | Classification |
  |---|---|---|
  | CI includes 0 | > 0, CI excludes 0 | "the decoder defect contributes substantially to the apparent harm" |
  | < 0, CI excludes 0 | CI includes 0 | "the harm persists beyond the defect" |
  | < 0, CI excludes 0 | > 0, CI excludes 0 | "both the defect and prompting contribute" |
  | any other pattern | | "inconclusive" |

- **H10c (E10b primary):** gate_g2_fb_ab − ab_none_fb > 0 with CI excluding 0 → "the G2 mitigation still helps with a
  correct decoder"; otherwise "not shown".
- **H10d (reproducibility):**
  - Reported: the number of the 10 windows that actually needed a sampled retry (fresh or stored), and how many of
    those reproduce.
  - 10/10 under AB supports *improved reproducibility*. It does not establish the mechanism.
  - Windows without a sampled retry say nothing about stochastic reproducibility. If none of the 10 needed one,
    H10d is reported as "not testable on this subset".
- **E10d (key comparisons):** gate_g2_fb_ab − ab_e8_L2 and gate_g2_fb_ab − ab_e8_L4, read with E8's rule.
  - Both recall CIs exclude 0 and are positive → "the prompted candidate adds value beyond compute under the
    corrected decoder".
  - Either CI includes 0 → "not distinguishable".
  - Negative → "compute explains it".
  - Secondary: tie-matched Lt2/Lt4, P4, C4, and compute alone (L2/L4 − ab_none_fb).
- **Secondary:**
  - the stale-list contrast and DiD (zone);
  - the decoder effect per policy (ab − original);
  - the corrected fallback effects and the corrected-vs-original mitigation;
  - E11 against the plain corrected fallback (its matched comparator: identical except the retry trigger; passes per
    window reported);
  - E10c: B-only P10c and its stale-list contrast (b_accumulate − b_active, zone); the fix-A effects (ab − b) for
    none, active and stale; and the AB-vs-B stale-list DiD.
- **Not re-run under the corrected decoder** (scope): irrelevant names, dose, natural-language format, fp32, turbo.
  Their original results stand as results of mlx-whisper 0.4.3. The report must say so.

## Analysis and reporting

- **Methods:** the same scoring and frozen estimators (HT on R, zone totals, recording-stratified 5-min block
  bootstrap, 10,000 replicates, seed 20261201), paired contrasts and DiDs on shared replicates.
- **Checks:** the frozen and extension outputs must re-score identically. Every contrast is also reported with the
  agreed paired non-finite exclusion.
- **Primaries and multiplicity:** 3 primaries (P10a, DiD10a, H10c) plus 2 key E10d comparisons, with no
  multiplicity correction. Everything is
  exploratory and reported, including null, negative, failed and skipped stages.
- **Framing:**
  - The earlier results stay as recorded: they are results of the pinned mlx-whisper 0.4.3.
  - E10 shows how much of them depends on the decoder defect. If E10 changes a conclusion, the report says so
    plainly.
  - Same 120 windows; this is not independent dataset validation. Aggregates only.
