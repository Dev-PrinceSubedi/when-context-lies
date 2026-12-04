# Step 4 analysis plan (DRAFT for Claude–ChatGPT agreement; hashed and frozen before any Whisper run on broadcast audio)

Research question (unchanged): in live tornado captions, does selecting context from current NWS warnings plus
recently spoken place names change spoken-location accuracy and unspoken insertions, compared with warnings alone?

## 1. Engine (frozen at the probe)
- Whisper large-v3, `mlx-community/whisper-large-v3-mlx`, run locally on the M3.
- The model is PINNED: the probe resolves one Hugging Face revision once, downloads exactly that snapshot and records
  it with the sha256 of every file in `data/step4/engine_lock.json`. Every run loads that local snapshot and refuses
  if any file differs. The engine provenance (revision, file hashes, decode settings, prompt budget, python,
  mlx-whisper, mlx, mlx-metal, numpy, tiktoken, huggingface-hub) is hashed into every cache fingerprint.
- Decoding:
  - temperature 0.0 (no fallback retries), greedy;
  - English, transcribe;
  - condition_on_previous_text = False;
  - no_speech / log-prob / compression thresholds disabled, so no policy-dependent skipping or retries.
- Context enters only through `initial_prompt`. Prompts are names only, comma-separated. They are cut in order to
  <= 223 tokens with the model's own tokenizer, so the decoder never truncates (it would otherwise keep the tail and
  drop the active names that come first).
- **One decoding pass per window (revised 2026-12-01).** `mlx_whisper.transcribe()` (0.4.3, same logic as
  openai-whisper) drops an unfinished last segment and decodes the audio after the last timestamp AGAIN; with
  condition_on_previous_text = False that second pass gets NO prompt (`prompt_reset_since`). The last seconds of a
  window would then be decoded unprompted under every policy, diluting every contrast. We therefore call
  `model.decode()` once on the window's 30 s mel (what transcribe() does in its first pass), keep every segment
  including the unfinished last one, and take word times from the library's own `add_word_timestamps` on that same
  pass (`decoder: single_pass_v1`, part of the provenance). Word times never change the text.
- The probe has to show deterministic output (identical text and word times on repeated calls) on synthetic `say`
  audio, sane word times, and the single-pass decoder.

## 2. Inputs
- ASR audio: the exact 30 s window (no padding) at media time 30·k, cut from the .m4a at 16 kHz mono with the same
  ffmpeg seek as the Step 3 clips, and hashed at the first cut (a later cut with different bytes stops the run).
- Window time t = the Step 2 clock alignment at the window start; the run stops if the alignment no longer gives the
  utc_at_media0 recorded in the Step 3 sample.
- The 3 partial tail windows (< 19 s each) are not decoded at all (simpler, and identical for every policy);
  history_aware's rollout covers the full windows 0..N_full−1 of each recording.
- Every decoding result is checked: the timestamped words, joined and normalized, must equal the decoded text, and
  word times must lie inside the window with start ≤ end and non-decreasing starts. The scorer reads words, history
  reads text, so both must agree. Failures are listed in the run manifest and `score` refuses to run until they are
  resolved (a code problem, decided before any scoring).
- Each call is cached by sha256(audio, prompt, frozen settings); identical calls are never re-decoded.

## 3. Context policies (window-START time; delivery delay 1 min; built from the Step 2 replay at second level)
| policy | list (most important first); D = delivery delay (1 min) |
|---|---|
| none | — |
| active_only | names of warnings active at t, from products issued by t − D (newest-updated warning first) |
| accumulate_60m | active, then every name in every product ISSUED in [t − 60 min, t − D], newest first: a naive cache that keeps names later dropped, cancelled or expired (Step 2 `accumulate`) |
| recency_15m | active, then names of any warning active at a whole-minute sample t−1 … t−15 min. This includes ended warnings AND names removed by a partial cancellation or an update, not only expired warnings (Step 2 `recency_decay`) |
| history_aware | active, then the candidates (same rule as recency with a 60-min lookback, minus names active now; Step 2 `_history_candidates`) that the policy's OWN outputs contained in the previous 10 min (most recent first) |
| delayed_5m / delayed_15m (S1) | the active list computed from products known by t − D − 5 (15) min, with expiry still judged at t: delayed product AVAILABILITY, not a snapshot of the list as it stood 5 (15) min earlier |
| control_far (secondary, optional) | gazetteer places > 300 km from the station that appear in NO warning list of that outbreak day, with the same entity-type mix, matched to active_only's POST-truncation token count (greedy, seeded); every matching discrepancy (token and type) is logged |

- The lists are taken directly from the Step 2 replay (`replay.policy_lists`), i.e. the definitions the Step 3 sample and
  stale zone were built from; the code refuses replay settings other than 60 / 15 / 60 min. (Revised 2026-12-01: an
  earlier draft of the runner computed accumulate_60m as "active at any minute in the last 60 min"; corrected to the
  Step 2 definition before any broadcast output existed.)
- Active names are always first, so truncation drops the history or extra names first.
- history_aware is a sequential rollout over every window of a recording, in order, using only its own previous
  outputs. It resets at each recording boundary. (No rollouts with other delays or alignments are run; see the timing
  sensitivity in section 6.)
- The 10-minute speech-history window and the 60-minute candidate lookback are fixed here.

## 4. Scope and compute
- Priority 1: R tier-1 (80) + E tier-1 (40) windows for every non-sequential policy, plus history_aware on all windows.
- Tier 2 and control_far are NOT run (decided 2026-12-01 from time to the deadline, before any broadcast output
  exists). control_far stays a listed secondary analysis that was not carried out.
- Decodes: 6 static policies × 120 + history_aware on 670 full windows = 1,390 (fewer new decodes, because an
  identical audio+prompt is decoded once and cached; e.g. accumulate_60m = active_only when nothing recently ended).

## 5. Scoring (identical for every policy)
- **Shared scoring vocabulary (revised 2026-12-01; one vocabulary for all windows and policies):** Census 2020 counties
  and places of the six gazetteer states; every name in any warning product of the outbreak day (a superset of the
  names any policy prompts in any window, so the earlier "union of names prompted in that window" is covered); and
  the reference v1 spellings. County names from warnings and the reference also enter in bare form ("Pike County"
  → "Pike"). GNIS is left out (its ~31k community names include everyday words such as Center, Union, Service).
  Used for scoring only, never for history or prompts.
- Hypothesis mentions are found with one extractor and one normalization for all outputs: longest match first (up
  to 6 words), and the first word must be capitalized in Whisper's output (proper-noun rule, every policy alike).
  **Sensitivity:** the same scoring without the capitalization rule (`window_entity_anycase.csv`), because prompting
  can change capitalization as well as recognition.
- **Scoring entity:** the normalized spelling with a final "County"/"Parish" dropped on both sides. Reason: a county
  said as bare "Pike" has the reference spelling "Pike County", and Whisper may write either form for the same words.
  Consequence: a town and a county with the same name are one entity.
- **Edge rule (revised 2026-12-01 after the ChatGPT audit; fixed eligibility, policy-blind):** a reference occurrence
  is ELIGIBLE if its onset lies in [1 s, 29 s) of the window and it is not marked boundary-cut; a hypothesis
  occurrence is counted if its onset lies in the same zone. Primary counts use these only, so the reference
  denominator is identical for every policy and ref = matched + missed, hyp = matched + unsupported hold exactly.
  Occurrences outside the zone are reported (`ref_edge`, `hyp_edge`), not scored. **Strict sensitivity:** the same
  counts over all occurrences with no edge rule (`strict_*`), reported for P1 and S1.
- Per window and entity: matched = min(ref, hyp); missed = ref − matched; unsupported = hyp − matched; each row also
  records whether that entity was in the policy's prompt (`prompted`). A per-policy, per-window table keeps every
  reference window, including windows with no mentions, so they stay in every denominator (audio hours).
- **What "unsupported" means:** a reference-relative, lexicon-detected occurrence: a vocabulary name found in Whisper's
  words that reference v1 does not have in that window. It is not an independently verified hallucination. Ordinary
  words that are also place names (e.g. White, Union, Center, Service) are found when Whisper capitalizes them, and the
  bare county forms add some (e.g. White from White County). The no-capitalization sensitivity is reported NEXT TO
  every primary outcome, not only in an appendix.
  Primary class only (county/place). Uncertain or inaudible reference mentions are don't-care (neither credit nor
  insertion) for the whole entity in that window; sensitivity bounds count them both ways: `unc_absent` (rows
  dropped, so hypotheses of that name become unsupported) and `unc_present` (rows scored as ordinary reference).
- **Audio-hour denominator (fixed 2026-12-01):** primary rates use the 28 eligible seconds per window (the [1 s, 29 s)
  zone); the strict no-edge-rule version uses the full 30 s.
- Entities: `text:<normalized canonical spelling>` for reference and hypothesis alike (canonical_name, else heard_as;
  never merged across different names). Gazetteer IDs are metadata only. The hypothesis variant table contains
  gazetteer names and the reference canonical names only, not raw reference misspellings (so a misspelled
  hypothesis is not credited because the annotator once typed the same misspelling).
- **Recorded playback (fixed 2026-12-01).** The Studio logs which parts of each scored window were played; the
  reference stores this per window (`recorded_playback`). If every tier-1 window is >= 0.95 at the v1 freeze, nothing
  further is done (expected: the targeted review brought every tier-1 window to >= 0.95; the export verifies it).
  Otherwise every estimate is computed as specified (P1 from R windows, section 7; S1 from (R∩zone) ∪ E) and is
  repeated on the windows with recorded playback >= 0.95, keeping each contrast's own sampling rules and weights. The
  subset is fixed by the export, before any broadcast Whisper run.
- Annotation times include idle time; they are reported as logged and no annotation-efficiency claim is made.

## 6. Outcomes
- **P1 (primary exploratory contrast):** Δ unsupported location-name occurrences per scored audio hour (history_aware − active_only),
  co-reported with Δ spoken-mention recall.
- **R0 (manipulation check):** active_only − none.
- **S1:** stale lists (accumulate_60m, delayed_*) vs active_only, within the stale zone ((R∩zone) ∪ E, per recording,
  combined by zone size).
- **S2 (exploratory subgroup, defined before any run):** "recognized" means recognized by unprompted Whisper (the
  `none` policy). This is not an independent measure of acoustic difficulty. Occurrence rule for repeats: per window
  and entity with reference count r and `none` hypothesis count h0, the first min(r, h0) occurrences are
  "recognized" and the remaining r - min(r, h0) "unrecognized". A policy's matched count m = min(r, h) is credited
  to the recognized group first: m_rec = min(m, min(r, h0)), m_unrec = m - m_rec. This is an allocation
  CONVENTION, not occurrence-level identification (counts cannot tell which repeat was recognized). We therefore also
  report the opposite allocation (unrecognized first) as the other bound, plus how many window-entities have r > 1.
- **Secondary:** unique-entity versions (implemented in Step 5; control_far was not run, see section 4).
- **Timing sensitivity (decided 2026-12-01, before any broadcast output; replaces separate delay/alignment
  rollouts, which are not run for time):** each window carries two flags computed from warning data only:
  `delay_sensitive` (the active list differs with a delivery delay of 0 or 2 min instead of 1) and
  `alignment_sensitive` (it differs with the clock shifted by ± the recording's alignment uncertainty). P1 and S1
  are repeated on the windows with neither flag. No extra decoding.

## 7. Statistics (implemented in gate1/step5.py and frozen with the code before any broadcast output)
- Design: per recording, tier-1 R windows are a simple random sample of the N_full windows (inclusion probability
  `pi_R_fallback`); tier-1 E windows are a simple random sample of the zone windows outside R. Every zone window has
  the same chance to be in the zone sample (R1 ∩ zone, plus E1), so it is weighted equally within a recording.
- P1, R0, S2 and per-policy levels use R windows only, Horvitz–Thompson ratio estimators: rate = Σ(y/π) / Σ(hours/π),
  recall = Σ(matched/π) / Σ(ref/π). S1 uses the zone sample: per recording, zone total = zone_size × sample mean;
  recordings summed (this is "combined by zone size").
- 95% CIs: paired, recording-stratified block bootstrap; blocks are 5-minute runs (window_index // 10); each
  replicate redraws every recording's blocks with replacement and evaluates all policies on the same draw;
  10,000 replicates, seed 20261201, percentile intervals. Replicates where an estimate is undefined are dropped and
  their number reported.
- Variants reported for P1 and S1: primary; strict (no edge rule, 30 s); no capitalization rule; uncertain as
  absent; uncertain as present (sensitivity SCENARIOS, not guaranteed bounds); timing-unflagged windows; unique
  entities (per window, an entity counts once: distinct names matched / missed / unsupported).
- Timing-unflagged windows are a DOMAIN estimate: the design sample is kept and windows with a timing flag contribute
  zero to numerator and denominator, so each recording's unflagged population is estimated from the sample
  (HT for R windows; zone_size × in-domain share for the zone). It is a robustness check, not a substitute for
  rerunning policies under other timing assumptions.
- S2 is reported under both allocations (recognized-first = lower L, unrecognized-first = upper U) per policy; the
  history_aware − active_only contrast is bounded by [L_history − U_active, U_history − L_active]; the same-allocation
  differences are reported only as labelled allocation scenarios. The number of window-entities with repeated
  mentions is reported.
- Treated as exploratory conditional uncertainty for two outbreak days; no population-level claims.
- No confirmatory claims: thresholds.yaml requires at least 6 outbreaks for confirmatory analysis and we have 2
  outbreak days. P1 is the PRIMARY EXPLORATORY contrast; every other contrast is secondary exploratory. No p-value
  is presented as a test of the hypothesis.

## 8. Reference (revised 2026-12-01, before any Whisper run on broadcast audio)
- **v1** = the frozen human-reviewed, ASR-assisted key after the logged computational clean-up and pass 2
  (docs/ANNOTATION_RULES.md). It is the only reference for every estimate.
- The post-ASR adjudication (docs/ADJUDICATION_PROTOCOL.md, v2) is withdrawn: no further human listening is
  available. In its place, a descriptive **disagreement report**: per policy, the unsupported and missed items
  against v1, counted by type. It changes no labels and is never described as human verification.
- Limitation stated in the report: v1 has one annotator, assisted by Parakeet and YouTube captions, and was not
  independently verified. Its errors need not affect policies equally: a name missed by the annotator but recognized
  by a prompted policy is scored as an insertion (penalizing policies that prompt that name), and names the assisting
  ASR systems did not surface may be missed more often. We cannot measure this without an independent second
  annotator; the disagreement report shows where policies and v1 disagree, by policy.

## 9. Freeze before broadcast runs
Hashes recorded in EXPERIMENT_LOG: this plan, reference v1, the sample plan, the config, the engine provenance, the
extraction rules and the code version. `run_step4.py freeze` writes them once to data/step4/freeze.json (read-only):
plan, config, engine lock, sample plan, gazetteer, every reference v1 file, the Step 4 code and the code it imports,
each recording's warning updates and source audio, the probe result (all checks passed, including the word/text
check on the real decoding results) and requirements-step4-lock.txt, and the audio check with the hashes of all
670 window files. **Audio check (`audio-check`, before the freeze):** every window is cut once (16 kHz, mono,
16-bit, exactly 480,000 samples, else stop), its hash written immediately; each tier-1 window must match the
scored 30 s of the Step 3 clip that was annotated (normalized correlation ≥ 0.99 within ±1 ms; the window must be
exactly 480,000 samples and the clip segment within 16 samples of that, else no match), and the clip must still have
the hash recorded in Step 3 (clip_audio_sha256.json). The audio check records the source-audio hashes it cut from;
`freeze` refuses if the source audio or the clip-hash record differ from them. Frozen code
includes gate1/step3.py and gate1/step5.py; the delivery delay is enforced at 1 min; the gazetteer must match the
hash recorded in the reference v1 export. Before writing, `freeze` checks that: every reference v1 file exists and matches the
hash recorded at its export; the reference was exported from this sample plan and covers exactly the plan's tier-1
windows; the source audio of every sampled recording is present; the clock alignment still gives the Step 3
utc_at_media0; the engine provenance equals the one the probe passed with; and every package pinned in the lock file
is installed at that version. `run` and `score` recompute all of this and refuse on any difference; `score` also
requires that the runs were made under the current freeze and that every policy has exactly one result per window
(tier-1 windows for static policies, every full window for history_aware). Whisper outputs are hashed and frozen before the disagreement report. Nothing is tuned
after outcomes have been seen.
