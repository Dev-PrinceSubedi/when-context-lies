# Extension protocol (POST-HOC) — written 2026-12-01 after the frozen Step 4 results were seen

Revision 2 (2026-12-01), after the ChatGPT audit of revision 1: E1 statistics relabelled and a literal list-copy
check and an independent-ASR coverage proxy added; E2 extended to accumulate_60m and split into E2a/E2b; E3
distractor lists matched on name count and token count; E5 (dosage) and E6 (format) added; safeguards added.
Revision 3 (2026-12-01), after the ChatGPT audit of revision 2: accumulate_60m added to E2b; paired
difference-in-differences contrasts added; E3 uniqueness and token budget enforced before decoding; Parakeet cache
provenance verified against the frozen clip hashes; std-probe now uses the frozen probe's budgeted prompt and
requires the fallback decoder's t = 0 path to reproduce the frozen probe output exactly.

Everything here is motivated by the frozen results and the post-hoc diagnostic. It is exploratory and is reported
as such, separately from the pre-registered analysis. The original freeze (freeze.json b74e3907…), reference v1,
runs (manifest c163f24f…), scores and analysis are only read, never changed. New outputs go to data/step4/ext/.
`run_ext.py protocol-freeze` hashes this file and run_ext.py once, before any new broadcast inference; every later
command refuses if either (or the original experiment) changed. The reference is not modified and no new manual
annotation is done.

## What we already know (frozen + diagnostic, 120 tier-1 windows)
- R0: active_only − none recall −0.167 [−0.309, −0.042] (R windows); the drop appears in all 3 recordings.
- Prompted outputs are SHORTER: words per window none 84.7, active_only 53.0, accumulate_60m 35.7 (median word ratio
  to none: active 0.95, accumulate 0.05). Average log-prob < −1.0 in 49/120 active_only windows, 0/120 for none.
- Insertions concentrate in a few windows (top 10% of windows hold 0.79 of active_only's and 0.95 of history_aware's
  unsupported occurrences).
- The frozen decoder has no temperature fallback, so a reviewer can ask whether the result is a decoder artifact.

## Questions
- Q1 (mechanism): is the recall loss deletion (speech left untranscribed) rather than looping or list copying?
- Q2 (robustness): does the recall loss persist under standard Whisper decoding, and under fallback alone?
- Q3 (relevance): is it the RELEVANT names that hurt, or any list of place names of the same size?
- Q4 (mitigation): can a reference-free rule decide when to drop the prompt, and does it beat never prompting?
- Q5 (dosage): does the harm grow with the number of names?
- Q6 (format): does a sentence-form prompt with the same names behave differently from a comma list?

## Key extension contrasts (everything else is secondary)
X1 (E2a: active_only_d2 − none_d2, recall, R), DiD-2a (does standard decoding change that penalty?) and X2b (E3:
active_only − irrelevant_d0, recall, R). No multiplicity
correction is applied anywhere; all intervals are descriptive of exploratory comparisons.

## E1 Mechanism — descriptive, no new inference (`mech`)
Per policy over the 120 tier-1 windows, all PROXIES (none verifies that particular words were deleted):
- words per window; median ratio of words to none's output in the same window;
- "stops early": last word ends ≥ 5 s before none's last word; "gap": a silence ≥ 5 s between words or at either end;
- consecutive_prompted_entities_ge3: ≥ 3 recognized entities in a row that were all in the prompt (other words may
  lie between them; this is NOT list copying);
- contiguous_list_copy_ge3: ≥ 3 consecutive prompt names, in prompt order, adjacent in the output token stream with
  only "," and "and" between them (literal list copying);
- independent-ASR coverage proxy: word onsets from the Step 3 Parakeet transcript (never Whisper; clip time − pad,
  kept in [0, 30)) with no Whisper word within ±0.5 s. A window is used only if its Parakeet cache records the same
  clip audio sha256 as the frozen data/step3/private/clip_audio_sha256.json; the model id, package version and the
  count of verified / missing / mismatched windows are reported. Parakeet makes its own errors, so this is a coverage
  proxy, never a count of verified word deletions;
- concentration: share of unsupported occurrences in the top 10% of windows;
- recall and unsupported counts by recording (unweighted).
No CIs; no claims beyond description. Replaces the optional E7 human audit: no new manual annotation is done.

## E2a Standard decoding, decoder robustness comparison (`standard`) — 360 top-level calls
none, active_only and accumulate_60m on the 120 tier-1 windows, same audio files, byte-identical prompts to the
frozen run, decoded with `mlx_whisper.transcribe()` as a practitioner calls it from Python (temperature fallback 0.0,
0.2, …, 1.0; compression ratio 2.4; log-prob −1.0; no-speech 0.6; condition_on_previous_text True; one sample per
temperature; word timestamps; language en; seed 20261201 per call). This changes BOTH fallback and segmentation, so
it is a decoder robustness comparison, not an isolated ablation. Checked first on the synthetic probe audio only
(`std-probe`: identical output on two runs, words == text; prompts are exactly the frozen probe's: none, and the 9
real probe names through the same 223-token builder).
- X1 (key): active_only_d2 − none_d2, R windows. X1s: accumulate_60m_d2 − active_only_d2, zone totals as S1.
- X1b, X1c: decoder effect within a policy (none_d2 − none; active_only_d2 − active_only).
- Reported: windows where any segment fell back to t > 0. The d2 `avg_logprob` used by gate G1 is the MINIMUM of
  the segment averages (transcribe() returns one per segment); this is disclosed with every d2 gate result.

## E2b Controlled fallback (`fallback`) — new decodes only where the frozen output fails Whisper's rule
The frozen single-pass decoder (one pass over the whole 30 s window, unfinished tail kept) with Whisper's own
temperature fallback added and nothing else changed: decode at t = 0; while compression ratio > 2.4 or log-prob
< −1.0 (unless no-speech prob > 0.6 with log-prob < −1.0), decode again at the next temperature (0.2, …, 1.0); keep
the last attempt; seed 20261201 + attempt. none, active_only and accumulate_60m. In std-probe, the fallback decoder
must reproduce the frozen probe output (text and word times) exactly in one attempt, on the real engine. The t = 0 attempt is the frozen decode, so windows
whose frozen output passes the rule reuse the frozen output (recorded, not decoded); for every decoded window the
t = 0 attempt must reproduce the frozen text exactly, or analyze stops.
- X1f: active_only_fb − none_fb; fallback effect active_only_fb − active_only (R windows).
- X1fs: accumulate_60m_fb − active_only_fb (zone totals as S1): does fallback alone remove the stale-list penalty?
- Reported: windows decoded, windows that fell back, internal attempts (separately from top-level calls).

## E3 Mismatched-geography names, size-matched (`irrelevant`) — ≤ 120 calls, frozen decoder
For each tier-1 window: as many UNIQUE names as active_only's used list, from the OTHER outbreak's warning names
(MS ↔ TN), one name per normalized key ("Dickson" and "Dickson County" are one key), minus any key in this outbreak's
warnings, in a window-seeded order; names are dropped from the end while the prompt exceeds the 223-token budget;
then names are swapped
one at a time with unused pool names while this brings the prompt's token count closer to active_only's without
exceeding the budget. Before anything is decoded, every window's distractor prompt is checked for key uniqueness, no
own-outbreak key and the budget; any failure stops the command. Name-count
and token-count deviations from active_only are reported (median, min, max). These are "geographically mismatched
proxies", not semantically irrelevant text: they are real place names, some may be plausible to the model, and a
name may coincidentally be spoken (counted and reported as prompted_names_in_reference). Windows where active_only
has no names get an empty prompt and reuse the frozen none output.
- X2a: irrelevant_d0 − none (does any place-name list hurt?). X2b (key): active_only − irrelevant_d0.

## E4 Reliability-gated prompting — no new inference (`analyze`)
Two rules, fixed here, using no reference information:
- G1: keep the prompted output unless its log-prob < −1.0 or its compression ratio > 2.4 (Whisper's defaults, not
  tuned); then use the unprompted output. Cost: 1 decode + 1 per window that falls back.
- G2: keep whichever of prompted and unprompted has more words (ties: prompted). Cost: 2 decodes.
Applied with the frozen decoder (d0), standard decoding (d2) and controlled fallback (fb).
- X3: each gate − always-unprompted and each gate − always-prompted (same decoder).
- Reported: windows using the unprompted output; decodes per window; top-level calls and internal attempts.
The gates were chosen after seeing that prompted outputs have low log-prob (G1) and are shorter (G2); there is no
independent validation set, so these are hypotheses for future data, not validated mitigations.

## E5 Dosage (`dosage`) — ≤ 360 calls, frozen decoder
The first 5, 10 and 20 names of active_only's frozen names_used (its active-first order), comma list, same budget.
Where the prompt is byte-identical to the frozen active_only prompt (the window has ≤ k names) or empty, the frozen
output is reused (deterministic t = 0 decode of the same audio and prompt); identical prompts across doses hit the
cache. Contrasts: dose_k − none and active_only(full) − dose_k (R windows); words and low-log-prob windows per dose.

## E6 Format (`format`) — ≤ 120 calls, frozen decoder
The same names as active_only in one fixed sentence: "Live tornado coverage. Tornado warnings are in effect for
{names}." (empty list → empty prompt, frozen none reused). Must fit the 223-token budget or the command stops.
Token deviations from the comma prompt are reported. Contrasts: nl_d0 − active_only; nl_d0 − none (R windows).

## Difference-in-differences (does the decoder change the penalty itself?)
Comparing which intervals exclude zero across decoders is not a test of a difference. Paired DiD contrasts on the same
bootstrap replicates:
- DiD-2a: (active_only_d2 − none_d2) − (active_only − none), R windows.
- DiD-2b: (active_only_fb − none_fb) − (active_only − none), R windows.
- DiD-2a-stale: (accumulate_60m_d2 − active_only_d2) − (accumulate_60m − active_only), zone totals.
- DiD-2b-stale: (accumulate_60m_fb − active_only_fb) − (accumulate_60m − active_only), zone totals.
The frozen R0 and S1 contrasts are recomputed inside the extension (REF rows) and must equal the frozen results.
An interval for a DiD that includes 0 means the data do not show a change in the penalty, not that it is unchanged.

## Statistics
Frozen Step 5 machinery: R windows, Horvitz–Thompson ratios with 1/pi_R_fallback, paired recording-stratified 5-min
block bootstrap, 10,000 replicates, seed 20261201, 95% percentile intervals; S1-style zone totals for X1s. Primary
scoring only (28 s eligible zone, capitalization rule, uncertain = don't-care). Re-scoring the frozen none,
active_only and accumulate_60m outputs inside the extension must reproduce the frozen scores exactly, or analyze
stops.

## Safeguards
- protocol-freeze re-runs the original check_frozen, verifies the actual frozen score-file hashes against
  score_meta.json and the runs manifest, and hashes this file and run_ext.py.
- Every extension run must contain exactly the 120 tier-1 windows once each; duplicates or gaps stop analyze.
- Any run with word/text check failures stops analyze.
- An experiment that has not been run is listed under NOT RUN, and its contrasts under contrasts_not_available; it is
  never omitted silently.
- Decodes are cached by (audio hash, prompt, decoder provenance), so an interrupted run resumes without re-decoding.
- Only aggregates are printed; audio, transcripts and run files stay local.

## Not done (scope)
Second ASR model, other outbreaks, human audit (E7), tuning of any threshold.

## Amendment 1 (2026-12-01, ~15:20 CT) — written before any E2a outcome was computed or seen
Trigger: the first E2a block (none_d2, 120 windows) reported 2 word/text check failures and was stopped; nothing was
scored or analysed. Superseded freeze: ext_freeze.json sha256 202f45eb5d867a6afcae353956d8e555d671918fea2e9f18ea7a84f10544e39e
(moved with the superseded run files to data/step4/ext/superseded_A1/; the new freeze hash is recorded in
EXPERIMENT_LOG). The two failing windows were diagnosed with tools/diagnose_ext_checks.py (structure only, plus one
identical deterministic re-decode of the 2 windows):
- WHLT_2020-04-19/181: the t = 0 segments end at 29.72 s; transcribe() then kept decoding at temperature 1.0,
  producing repeated zero-length segments at 29.72–29.98 s (NaN average log-prob) and 6 segments that START at
  58.0–59.3 s, i.e. beyond the 30 s audio, carrying text but no word timestamps. Their text is in the returned text but
  not in the words.
- WKRN_2020-03-03_p2/114: segments 19–24 (28.68–29.98 s) were decoded at temperature 1.0 (average log-prob −3.48);
  one text token had no matching word (relative position 0.92 in the text).
- In both windows word times were valid (no word ends after 30.02 s, no backward starts). The frozen single-pass
  decoder never produced either pattern. Cause: transcribe()'s seek/fallback loop at the end of the audio.
Rule changes (apply identically to all three E2a policies; E2b, E3, E5, E6 are unchanged):
1. Segments that start at or after 30 s (beyond the audio) are excluded from text, words and segment statistics, and
   reported per window (segments_beyond_audio, beyond_audio_text_tokens). They have no word timestamps, so the
   word-based scoring is unchanged by this exclusion.
2. The word/text check for transcribe() outputs is per segment: each kept segment's words must spell that segment's
   text. Word-time checks are unchanged. Any remaining failure stops the run.
3. A NaN segment average log-prob (no scored tokens) is recorded as −99 (counts as < −1.0 in gate G1), never ignored;
   windows with such segments are reported.
4. Every extension run now stops the chain immediately on any word/text check failure.
Decoder provenance becomes mlx_transcribe_defaults_v2_amendment1, so all E2a windows are decoded again with the
same seed and arguments; superseded raw outputs are kept (superseded_A1/, cache_d2/), never overwritten.

## Amendment 2 (2026-12-01, ~15:35 CT) — still before any E2a outcome was computed or seen
Trigger: Amendment 1 was tested on ONLY the two failing windows (identical deterministic re-decode, structure-only
output); both still failed the per-segment check. Every failing segment was decoded at temperature 1.0 at the end of
the audio (WHLT/181: kept segments 10, 12, 13, 14 at 29.80–29.98 s, 42 NaN-log-prob segments, 6 segments beyond the
audio; WKRN_p2/114: segments 23, 24 at 29.54–29.98 s). Token shapes show the words of each failing segment are those
of the NEIGHBOURING segment's text (an off-by-one shift after a zero-length segment; 114 loses exactly one word, the
first of segment 23), i.e. transcribe() misassigns word timings to segments after zero-length fallback segments. No
temperature-0 segment failed.
Rule (applies to all E2a policies; nothing is invented, repaired or silently dropped):
1. A kept segment decoded at temperature 0 whose words do not spell its own text still fails and stops the run.
2. Disagreement inside segments decoded at temperature > 0 (Whisper's own fallback) is tolerated and reported per
   window: inconsistent_fallback_segments, untimed_text_tokens, words_not_in_text.
3. Primary E2a scoring uses the words exactly as transcribe() returned them (the frozen word-based convention).
4. Sensitivity (pre-specified here): the same E2a contrasts (X1, X1s, DiD-2a) with the words of the inconsistent
   fallback segments removed ("_cons"). If primary and sensitivity disagree in sign, E2a is reported as inconclusive.
Decoder provenance becomes mlx_transcribe_defaults_v3_amendment2; superseded outputs are kept.
