# Final validation round protocol (E15, E16, E18; E17 read-only) — POST-HOC, exploratory

Status: approved in design by both reviewers (2026-12-02 ~15:30), with ChatGPT's safeguards. Revision 2 (~16:30)
applies ChatGPT's implementation review:
- E16 primary domain = well-matched eligible zone windows, with a support rule;
- the token-prefix check is enforced, and an E16 construction failure is a stage failure;
- E17 fails closed;
- E18 windows are recording-stratified, and text and timestamp reproduction are reported separately;
- E18 and cost records count only for completed stages;
- the evidence registry covers this round and E17. It must be confirmed
for the implementation before `protocol-freeze`; it is not amended after the freeze. This is the last experimental
round. There is no new method, no learned model, no recall target and no annotation. Everything frozen earlier
(Step 4, extension `ad56da62…`, overnight `621e22ed…`, E10 `43f87a0f…`) is only read.

The freeze checks the following, and re-checks them before every stage:
- the full freeze chain;
- that the E10 freeze equals the recorded `43f87a0f…`;
- every Step 4, extension, overnight and E10 run file against its manifest;
- the E10 results, scores, status and reproducibility files;
- the turbo lock;
- this code and protocol.

## Gate (in the run, before any stage; no outcomes)

The gate requires all of:
- the corrected v3 decoder (AB) reproduces 2 stored E10 `ab_active_only` outputs;
- turbo with the unpatched rules (A0B0) reproduces 3 frozen overnight `turbo_active_only` outputs;
- turbo AB gives identical output twice on the probe clip, its words spell the text, and its confidence is finite
  with more than 20 words.

If the gate fails, nothing runs.

## E15 — corrected turbo (same-family replication on the same 120 windows)

- **Model and decoder:** the pinned turbo checkpoint with the AB rules. Prompts, audio, the fallback decoder and the
  G2 rule are unchanged.
- **Runs:**
  - `turbo_ab_none`, `turbo_ab_active_only`, `turbo_ab_accumulate_60m`;
  - `turbo_ab_none_fb` and `turbo_ab_active_only_fb`, reusing outputs that pass Whisper's rule, with a t = 0
    reproduction check;
  - `turbo_ab_u_s1–3`: E8/E10d samples at T = 0.2 / 0.4 / 0.6 with the same audio-hash seeds.
- **Primaries:**
  - gate_g2_fb_turbo_ab − turbo_ab_none_fb (R): positive with the CI excluding 0 → "the mitigation replicates in
    corrected turbo";
  - turbo_ab_accumulate − turbo_ab_active (zone): negative with the CI excluding 0 → "stale-list harm replicates".
  - Otherwise: "not replicated", which is not evidence of absence.
- **Secondary:**
  - turbo active − none;
  - G2 against turbo L2, L4, Lt2 and Lt4 (E8's rule) and compute alone;
  - turbo G2 against v3 G2.
  - Passes are design-weighted; decode seconds are recorded.
- Both the v3 and turbo results are reported, whichever is higher. The main result is not replaced.

## E16 — stale context vs generic overload (corrected v3 decoder)

- **Construction** is fixed and uses no reference labels:
  - H = the names in the frozen accumulate prompt that are not active-list names.
  - A window is eligible if H is non-empty and the accumulate prompt keeps the whole active list as its prefix.
  - Distractors are other-outbreak names with this outbreak's names removed, chosen with
    `run_ext.matched_distractors`, unchanged: n = |H|, token target = tokens of H.
  - Prompt = `build_prompt(active names + distractors)`.
  - Non-eligible windows get the active_only prompt and reuse the E10 output.
- **Checks** on the prompts the decoder actually receives (`encode(" " + prompt)[-223:]`):
  - the active names are kept as the prefix, and the active token sequence is an exact token-level prefix (the
    tokenizer pre-splits at ", ", so name boundaries are token boundaries; tested with the real Whisper tokenizer);
  - distractors are unique and do not overlap the active or historical names;
  - the prompt is not truncated by the decoder: the delivered tokens equal the full encoding, ≤ 223.
  - Builder truncation (`build_prompt` dropping names to stay in budget) is a separate field, `builder_truncated`. It
    is reported, and it shows up in the retained-count matching.
  - Any check failure is an **E16 stage failure** ("stopped: check failure"), raised before any E16 decode. Other
    stages continue.
- **Matching quality**, frozen: "well matched" means the same retained name count and |Δ delivered tokens| ≤ max(3,
  5% of the accumulate prompt's delivered tokens). Mismatches and the reasons windows are not eligible are reported.
- **Primary domain:** the **well-matched eligible zone windows**, using the design-weighted zone estimator restricted
  to that domain. The number of windows and reference occurrences in the domain are reported.
  - **Support rule:** if fewer than 10 such windows exist, the primary result is "inconclusive: insufficient matched
    support". The matching criteria are never relaxed.
- **Primary:** ab_accumulate − ab_active_plus_distractors on that domain.
  - Negative with the CI excluding 0 → "the historical names harm beyond a matched generic overload".
  - CI including 0 and (plus_distractors − active) negative with the CI excluding 0 → "consistent with generic
    overload, but a stale-specific effect cannot be excluded".
  - Anything else → "inconclusive".
  - A CI including 0 is never read as equivalence.
- **Secondary:**
  - the overload contrast (plus_distractors − active) on the primary domain;
  - both contrasts on all eligible zone windows;
  - both contrasts on the whole zone. Those include the non-eligible windows, where the distractor policy is the
    active-only policy.
- **Confound, always stated:** historical names are local and geographically plausible, while distractors are
  out-of-state. "Stale" therefore also means "plausible and nearby"; this design cannot separate the two.

## E18 — latency (deployment feasibility)

- **Windows:** fixed rule, independent of outcomes. 20 tier-1 R windows are allocated across recordings in proportion
  to their tier-1 R counts (largest remainder; expected WHLT 9, WKRN p1 4, WKRN p2 7), drawn within each recording with
  `random.Random(20261203)`. The tool checks there are exactly 20 distinct windows.
- **Methods:** for v3 and turbo, each with AB rules: single pass, fallback, and G2 (two fallback decodes plus the
  unchanged selection).
- **Setup:**
  - each model's load is timed separately;
  - each model gets 3 warm-up decodes plus 1 fallback decode on the probe clip;
  - there is no decode cache and no reuse of candidates across methods.
- **Ordering:** method order cycles through all 6 permutations by window and repetition; model order alternates.
  There are 2 repetitions.
- **Timing boundary:** wav path → selected transcript with word timestamps (audio decode, mel, decoding, timestamps,
  selection). MLX is synchronized before the clock starts and before it stops.
- **Reported:**
  - every trial;
  - per model and method: median, p90 and max seconds; median real-time factor (time ÷ actual audio duration);
    passes;
  - **text** reproduction and **full word-and-timestamp** reproduction of the stored output, separately;
  - the environment (platform, MLX, device, power).
  - Model load time is labelled as including sha256 verification of every checkpoint file, weight loading and
    tokenizer setup.
- E18 results are reported only if E18 is marked complete.
- **Limits:** this is warm processing of prerecorded 30-s windows, not live-streaming latency. Background load is not
  controlled.

## E17 — blind-first robustness (read-only; `tools/e17_blind.py`; no decoding)

- **Windows:** the 20 blind-audit clips, drawn before assisted annotation. The tool fails closed:
  - blind_meta.json with the recorded hash must exist and must match blind_audit.csv;
  - there must be exactly 20 distinct windows, all tier-1 R evaluation windows;
  - every final-reference comparison with the saved E10 scores must exist and be equal.
- **Scoring:** the same scorer, vocabulary and eligibility rules for both references.
  - Blind rows are converted exactly as the final export converts its rows: primary types; don't-care; entity key
    from canonical_name else heard_as; onset from clip_start.
  - The route via the final reference must reproduce E10's saved scores for those windows exactly.
- **Reported:** pooled matched and reference counts; unweighted recall and 1/π-weighted recall (the weighted value is
  labelled as describing the audit subset only); whether each key contrast has the same sign against both references;
  agreement counts between the two references.
- **Limits:** no CIs (n = 20); unsupported mentions against the blind rows are not interpreted; one annotator.

## Stopping, budget and reporting

- **Decoding budget:** 6 h from the first `run`.
- **Order and dependency:** E15 → E16 → E18. E18 depends on E15 being complete (it compares against E15's stored
  outputs).
- **Statuses:**
  - a final status (complete, stopped, failed, unfinished, not run) is never retried, and a stage left "running"
    resumes from the cache;
  - a check failure stops that stage, a runtime error fails that stage, and budget exhaustion leaves it unfinished;
  - a global integrity failure aborts the run.
- **Analysis:**
  - only completed stages are analysed. Decoding-cost records of incomplete stages are listed separately, as records
    rather than results;
  - everything E10 already scored must re-score identically;
  - every contrast also gets the agreed non-finite-exclusion sensitivity;
  - 3 primaries (two for E15, one for E16), no multiplicity correction, everything reported.
- **Framing:** same dataset; exploratory; not independent validation.

## Narrative constraint (agreed)

- The decoder defect caused the observed non-finite failures.
- Correcting it attenuated the point estimate of current-context harm, but the primary decoder × context interaction
  was inconclusive.
- Stale-context harm persists after the correction.
- We do not claim that the defect conclusively exaggerated contextual harm in general.

## Evidence registry

`tools/build_evidence.py` also verifies this round when its freeze exists: `check_frozen`, and the final run files
against their manifest. It then adds:
- this round's contrasts and levels;
- E16 matching;
- E18 latency;
- E17;
- key numbers K19–K21, recomputed independently from the final scores. K21 uses the E16 primary domain rebuilt from
  the saved prompt report.

Key numbers whose analysis has not run are listed as pending. Those reported as not estimable by their own analysis
are listed as such.
