# Overnight extension protocol (E7–E9) — POST-HOC, exploratory

Status: proposed 2026-12-01 by Claude after ChatGPT's proposal. Revision 2 (2026-12-01 ~20:00) adds ChatGPT's six
corrections: the E8 tie-matched comparator, the compute-fairness wording and R-sample costs, the fail-closed memory
rule for E7, stage-level versus global failures, the 10 h decoding budget, and extension provenance binding. The
protocol must be agreed by both reviewers before `protocol-freeze`. Once frozen, it is not amended overnight. All three experiments were motivated by results already
seen (the frozen Step 4 results and extension `ad56da62`). They are robustness and threat-to-validity checks on the
same 120 evaluation windows and the same frozen reference. They are not independent validation: no new audio and no
new annotation.

Frozen before, and only read here: the original Step 4 freeze (`freeze.json`, runs, scores, analysis); the extension
freeze `ext_freeze.json` (sha256 `ad56da62…`) with its runs, scores and results. The overnight freeze records their
hashes and refuses to run if any of them changed.

## Changes to the proposal, and why

1. **E7: what "FP32" means.** In mlx-whisper 0.4.3, `load_model(dtype=float32)` sets only the dtype of the positional
   embedding and the causal mask. The stored weights keep their stored dtype. The pinned checkpoint
   (mlx-community/whisper-large-v3-mlx, a 3.08 GB `weights.npz` ≈ 2 bytes × 1.55 B parameters) is float16, so a naive
   "fp32" run would compute in mixed precision.
   - E7 therefore casts every floating-point parameter explicitly to float32, then checks that all floating parameters,
     the encoder output and the decoder output are float32.
   - The cast is lossless: every float16 value is exactly representable in float32. E7 therefore changes the
     arithmetic precision and nothing else: the weights, audio, prompts, decoder and scoring are identical.
   - That is the cleanest test of the question "is the effect an fp16 artefact?".
   - Hugging Face also hosts float32 shards of openai/whisper-large-v3 (≈ 6.17 GB). Whether they hold more information
     than the float16 release is **unverified**. If they are an upcast, they equal our cast. If they are not, using
     them would change the weights and the precision at once, which confounds the two. They are not used.
   - The tests show the cast on a tiny random model: the naive load keeps float16 weights, while the cast gives
     float32 everywhere.
2. **E8: the comparator is defined by the G2 rule itself.** G2_fb = the longer of (none_fb, active_only_fb).
   - The compute-matched baseline keeps the same unprompted member (none_fb) and the same length rule. Only the
     prompted candidate is replaced by unprompted samples.
   - The candidate-matched comparison (2 candidates) therefore isolates "does the *prompt* add anything beyond a
     second candidate plus longest-output selection?".
   - The pass-matched comparison (4 candidates) gives the baseline more model passes on average than G2_fb. From the
     extension manifests: G2_fb uses 3.458 passes per window (none_fb 1.075 + active_only_fb 2.383) and e8_L4 uses
     4.075. That favours the baseline on average, though not necessarily in every window.
   - **Neither comparison removes the compute confound completely.** The candidates differ in how they are generated:
     G2's second candidate comes from greedy decoding with Whisper's retry rule, while E8's candidates are
     fixed-temperature samples. E8 reduces the confound and makes the cost visible; it does not isolate the prompt
     perfectly.
3. **E9 is a same-family replication.** large-v3-turbo shares large-v3's encoder and training lineage and has a
   pruned (4-layer) decoder. A replication is evidence that the effect is not specific to one checkpoint. It is not
   evidence across model families, and it is not dataset validation.
4. **E10 (neutral non-geographic prompt) is not run.**
   - Its answer depends on an arbitrary choice of "neutral" content (common words? rare words? domain words?), which
     adds a new forking path.
   - E3 already separates relevance from the presence of a name list: mismatched names hurt as much as relevant ones.
   - Not run by design (not attempted).

## E7 — numerical precision (same model, float32 arithmetic)

- **Runs:** `fp32_none`, `fp32_active_only`, `fp32_accumulate_60m`.
  - Inputs: the frozen prompts of each policy and window, on all 120 tier-1 windows.
  - Decoder: the frozen single-pass decoder (`single_pass_v1`), with compute dtype float32 (weights cast as above).
- **H7a (non-finite confidence is an fp16 effect):** under float32 there are 0 tier-1 windows with a non-finite
  average log-prob, in all three policies. Any non-finite window under float32 falsifies "fp16 overflow is the sole
  cause".
- **H7b (the recall penalty is not an fp16 artefact).**
  - Primary contrasts:
    - **P7a** = fp32_active_only − fp32_none (R windows, recall);
    - **DiD7a** = (fp32_active_only − fp32_none) − (active_only − none), the paired precision × prompt interaction.
  - Interpretation rules:
    - P7a negative with CI excluding 0 → the penalty persists at float32.
    - P7a CI including 0 *and* DiD7a positive with CI excluding 0 → the penalty depends substantially on precision.
    - Any other pattern → inconclusive.
- **Secondary:**
  - P7b = fp32_accumulate_60m − fp32_active_only (zone), with its DiD;
  - fp32_none − none and fp32_active_only − active_only (precision effects).

## E8 — compute-matched unprompted baselines for the G2 mitigation

- **Candidates per window:**
  - c0 = `none_fb` (the existing unprompted output with Whisper's fallback; the unprompted member of G2_fb);
  - c1–c4 = unprompted single-pass samples at temperatures 0.2, 0.4, 0.6 and 0.8 (Whisper's own fallback ladder), one
    sample each.
  - Seed: E8_SEED + int(sha256(audio_sha256 | temperature)[:8], 16) mod 2³¹. It is fixed by the audio, not by
    outcomes.
- **Selection rules** (reference-free, fixed here; ties go to the lowest index, i.e. c0, except for Lt):
  - **L** = most words (the G2 rule, with ties to c0);
  - **Lt** = most words, with ties going to a sample (never c0), then to the lowest-temperature sample. This is
    tie-matched to G2, which keeps the prompted (non-baseline) candidate on equal word counts. The number of G2_fb
    ties is reported.
  - **P** = highest average log-prob (non-finite counts as −∞);
  - **C** = consensus medoid: highest mean token-sequence similarity to the other candidates. With 2 candidates every
    score ties, so C always picks c0.
  - Each rule is applied with k = 2, 3, 4 and 5 candidates (c0 … c(k−1)).
- **Primary:** G2_fb − e8_L2 (candidate-matched) and G2_fb − e8_L4 (pass-matched), recall and unsupported/h.
  - If both recall contrasts are positive with CI excluding 0 → on these data, the prompted candidate adds value
    beyond compute and length selection.
  - If either CI includes 0 → G2_fb's gain cannot be distinguished from compute-matched unprompted selection.
  - If negative → compute explains it.
  - Unsupported/h is always reported next to recall. A recall gain that comes with an unsupported/h increase whose CI
    excludes 0 is reported as a trade-off, not as an improvement.
- **Tie-matching sensitivity** (pre-specified): G2_fb − e8_Lt2 and G2_fb − e8_Lt4. A primary conclusion that
  changes under tie-matching is reported as tie-dependent.
- **Secondary:**
  - e8_L2 − none_fb and e8_L4 − none_fb (does compute alone help?);
  - G2_fb − e8_P4 and G2_fb − e8_C4;
  - levels of every rule × k (the accuracy–cost curve).
- **Caveat:** G2 itself was chosen after seeing these data. E8 removes the compute confound; it cannot validate G2.
- **Cost reporting:**
  - Model passes per window (a reused or single-pass output = 1; a fallback output = its attempts) for every
    analysed policy: over all 120 windows, over the R evaluation windows, and design-weighted on R (1/π).
  - Recorded decode seconds for every new run.
  - A 10-window wall-clock subset (the first 10 tier-1 windows) re-decodes none, none_fb and active_only_fb fresh
    (not from cache). It checks that each fresh decode reproduces the stored output and reports seconds and attempts.
    A non-reproduction is reported (as a determinism finding) and does not stop the run.

## E9 — same-family replication: whisper-large-v3-turbo

- **Model:** mlx-community/whisper-large-v3-turbo, pinned at one revision with the sha256 of every file by
  `lock-turbo` before the freeze.
  - The frozen prompts are reused as they are. The probe checks that turbo has the same vocabulary, number of
    languages and text context as large-v3, so the prompts are the same token sequences and the 223-token budget
    still holds.
- **Runs:**
  - `turbo_none`, `turbo_active_only`, `turbo_accumulate_60m`: frozen single-pass decoder, fp16;
  - `turbo_none_fb`, `turbo_active_only_fb`: the unchanged E2b fallback decoder. The t = 0 attempt must reproduce
    the turbo single-pass output exactly; otherwise there is a check failure.
- **Primary:** P9a = turbo_active_only − turbo_none (R, recall). Negative with CI excluding 0 → the penalty
  replicates in turbo; otherwise it is not replicated (which is not evidence of absence).
- **Secondary:**
  - turbo stale-list contrast (zone);
  - model × prompt DiD;
  - gate_g2_fb_turbo − turbo_none_fb (the mitigation in a second model);
  - turbo fallback effect;
  - turbo_none − none.
  - Gates G1/G2 on turbo d0 are descriptive.

## Analysis (all experiments)

- **Scoring and estimators:** the frozen scoring (same vocabulary, extractor, edge rule) and the frozen estimators:
  Horvitz–Thompson on R windows; zone totals for stale-list contrasts; recording-stratified 5-min block bootstrap,
  10,000 replicates, seed 20261201; contrasts and DiDs computed on the same replicates.
- **Re-scoring check:** the frozen policies and the extension's none_fb, active_only_fb and gate_g2_fb must re-score
  exactly as before, or the analysis stops.
- **Non-finite sensitivity:** every contrast is also reported with the agreed paired exclusion of windows where any
  constituent decode of any policy in the contrast has a non-finite average log-prob (selections and gates: all
  their candidates). This is post-hoc robustness, not a replacement, and it may introduce selection bias.
- **Multiplicity:** there are 5 primary contrasts (P7a, DiD7a, two E8 primaries, P9a) and no multiplicity correction.
  Everything is exploratory and every pre-specified contrast is reported, including null and negative ones.
- **Aggregates only:** no transcript text is printed or packaged.

## Feasibility, stopping and resumption (fixed in advance)

- **Probe (before the freeze):** the synthetic probe audio plus 3 tier-1 windows. The windows are used only for
  equality with frozen outputs: no transcript and no score. The probe checks, per configuration:
  - stored and loaded dtypes;
  - identical output twice;
  - words spell the text;
  - finite log-prob on the probe;
  - for the fp16 path: reproduction of the frozen probe and of frozen outputs, seeded-sampling determinism, and
    reproduction of the frozen probe by the fallback decoder;
  - for fp32: all floating parameters, encoder output and decoder output in float32;
  - peak memory and seconds per decode.
- **Feasibility rule:** a stage is feasible only if all its checks pass and its peak memory is ≤ 80% of the device
  memory.
  - The float32 configuration (E7) **fails closed**: if device memory or peak memory cannot be measured, E7 is not
    feasible.
  - For the float16 configurations (E8, the large-v3 fp16 path; E9 turbo), an unmeasured value is reported but does
    not block them, because fp16 large-v3 already ran this whole experiment on this Mac.
  - An infeasible stage is not run and is reported as "not run: infeasible at probe", never run partially.
- **Execution:** `run` executes E7 → E8 → E9, then the analysis.
  - Every decode is cached by (audio hash, prompt, full provenance).
  - Each stage reaches exactly one **final status**:
    - complete;
    - stopped: check failure;
    - failed: runtime error;
    - unfinished: budget;
    - not run: infeasible at probe, or decoding budget exhausted.
  - A stage with a final status is **never retried**: re-running `run` skips it. A stage left "running" (the process
    was interrupted, e.g. the Mac slept or crashed) resumes from the cache without repeating any decode.
- **Stage-local failures:**
  - An output check failure (word/text, t = 0 reproduction) stops that stage.
  - A runtime error inside a stage (e.g. out of memory) marks it failed.
  - In both cases the next, independent stage still runs. Turbo fallback runs only after turbo single-pass is
    complete.
- **Global integrity failures stop everything and nothing more runs:**
  - any frozen input changed (re-checked before every stage: the original freeze, the extension freeze and its
    contents, the extension runs, scores and results, the overnight code, protocol, turbo lock and probe report);
  - window audio changed since the audio check;
  - an extension or frozen run file changed.
  - status.json then records "aborted".
- **Decoding budget:** 10 h from the first `run` start (recorded in status.json).
  - After the deadline, no new decode starts. Cached decodes are still read.
  - The running stage becomes "unfinished: budget" and is not analysed; later stages are "not run".
  - This leaves at least 2 h of the 12 h for the analysis (minutes) and the report.
- **Analysis:** only stages explicitly marked complete are analysed. Runs of every other stage are listed with their
  status; their partial files and caches are kept. There is no amendment overnight.

## Provenance

The overnight freeze verifies, at freeze time and before every stage:
- the original freeze (via `check_frozen`);
- that `ext_freeze.json` is the agreed `ad56da62…` and that it still matches its own contents (`check_ext_frozen`);
- the extension `runs/manifest.json`, `analysis/results.json`, `scores/window_policy.csv` and
  `scores/window_entity.csv`;
- the overnight code and protocol, the turbo lock and the probe report.
