# Research handoff — When Context Lies (IMLO Fall 2026)

Author: Prince Subedi (USM). Assistants: Claude (implementation, analysis code, checks) and ChatGPT (independent
audit), with the author relaying between them; every step needed both reviewers' agreement before any decoding.
Experimentation closed on 2026-12-02. This file explains the investigation in order, why it changed direction, and
which evidence supports each conclusion. Exact numbers: `docs/EVIDENCE_MATRIX.md` and the evidence registry
(`data/step4/evidence/evidence_registry.json`, authoritative). Day-by-day record: `EXPERIMENT_LOG.md`.

## 1. The question we started with

During live tornado coverage, TV meteorologists read out county and town names quickly. Automatic captions often get
these names wrong. National Weather Service warnings list exactly the places under threat, so an obvious idea is to
feed the current warning list to the speech recognizer as context (Whisper's prompt). But warnings change minute by
minute: a list can be out of date (stale), too long, or partly irrelevant. **Original question (pre-specified, P1):**
does time-varying warning context help or hurt place-name transcription, and does stale context make things worse?

## 2. What we built before any model was run (Steps 1–3)

1. **Data (Steps 1–2).** Three public YouTube recordings of live coverage (WHLT Hattiesburg, 2020-04-19; WKRN
   Nashville, 2020-03-03, two parts; about 5 h 35 min). Media time mapped to clock time from on-screen clocks. NWS
   warnings from the Iowa Environmental Mesonet replayed minute by minute, with a station-scope rule. Audio and
   captions are kept local (copyright).
2. **Sample and reference (Step 3).** 670 thirty-second windows; a seeded sample of 120 (80 representative "R" +
   40 extra "E"); a "stale zone" (0–5 min after a warning ended) defined before any recognition run. The author
   listened to every clip and verified place-name mentions using **context-free** machine drafts (Parakeet, YouTube
   auto-captions) in the Annotation Studio (`gate1/studio.py`, `gate1/studio.html`). Whisper was never used to build
   the reference. 20 clips were labelled blind first. Reference v1 was frozen (hashes in the log) before Step 4.
3. **Pre-specification (Step 4 plan).** Contrasts, metrics (mention-level recall; unmatched mentions per hour),
   design weights and the block bootstrap were frozen in `docs/STEP4_ANALYSIS_PLAN.md` before inference.

Problems caught on the way (all recorded): the library's `transcribe()` decoded the end of each window without the
prompt, so a single-pass decoder was written before any broadcast run; a blind-pass completion bug and review-sheet
gaps were fixed before the reference freeze; Claude's probe prompt error (probe only) was fixed.

## 3. The surprise (Step 4, pre-specified)

- **P1 (history vs current list): inconclusive** — recall −1.3 pp [−12.1, 9.2]; unmatched +161.3/h [−70.3, 451.4].
- **R0 (current warnings vs no context):** recall **fell**: −16.7 pp [−30.9, −4.2]. The manipulation check, meant
  only to confirm that context does something, showed that correct context *hurt*.
- **S1 (stale lists):** the 60-min accumulated list fell further: −19.0 pp [−33.5, −6.9] vs current; 5- and 15-min
  delayed lists showed no clear effect.

So the expected story ("correct context helps, stale context hurts") did not hold. We changed direction to explain
why context hurt, while keeping the pre-specified results as they are.

## 4. Explaining it (post-hoc, each round frozen before its own inference)

1. **Less speech covered, not list copying.** Prompted Whisper wrote less: 84.7 words/window without context vs 53.0 with
   current warnings and 35.7 with the 60-min list. It rarely copied the list into the transcript. An independent-ASR
   coverage proxy (speech with no Whisper word nearby) rose from 0.14 (no context) to 0.44 and 0.64. This is evidence of
   reduced coverage; individual deletions were not verified word by word, and it does not establish the full cause
   of every context effect.
2. **It is the list, not its truth.** Irrelevant, geographically mismatched names lowered recall by 25.6 pp — as much
   as the real warnings; even 5 names cost about as much as 20 (E3, E5). A sentence-style prompt raised unmatched
   mentions sharply (E6). The library's standard multi-pass transcribe was attempted (E2a) and **discontinued** after
   integrity-check failures — no outcome was scored, and we did not keep amending it.
3. **A simple safeguard (G2).** Because prompted outputs were shorter, we tested keeping the longer of two
   transcripts (prompted with fallback vs unprompted with fallback). G2 raised recall by 10.0 pp [4.1, 16.1] over
   the unprompted fallback baseline. **Caveat that stays with G2 everywhere:** it was designed after seeing these
   120 windows; there is no held-out set.
4. **Is it just more compute? (E8)** Unprompted best-of-2 and best-of-4 baselines: G2 still ahead (borderline at
   k = 4 under the original decoder; clear under the corrected one, E10d).
5. **Numerical failures and two decoder defects.** Some windows had non-finite confidence ("!" outputs). FP32 did not
   remove them (E7, hypothesis falsified). Code inspection (prompted by an upstream issue ChatGPT found) showed two
   defects in mlx-whisper 0.4.3's timestamp rules. Instrumented re-decoding of the 28 failing fp16 (window, policy)
   pairs: 28/28 start at an all-masked step; fix B alone removes all 28; fix A alone leaves 27.
6. **Corrected decoder (E10).** With both fixes (= OpenAI reference rules): no non-finite outputs; the
   current-warnings harm shrinks to −10.5 pp [−25.5, 2.8] (inconclusive) — fix A drives the change, fix B alone
   leaves it at −16.7; the 60-min list still hurts (−27.3 pp [−45.1, −11.0]); prompted policies gain recall *and*
   unmatched mentions. G2 still helps: +8.3 pp [3.1, 13.5] vs fallback, +7.5 pp [1.8, 13.7] vs best-of-4, no clear
   change in unmatched mentions (+1.7/h [−16.2, 15.8]).
7. **Second model (E9, E15).** On Whisper large-v3-turbo the prompting harm and the stale-list harm do not clearly
   replicate; G2 does (+10.9 pp [4.9, 16.8], corrected decoder). Turbo + G2 reaches 86.2 % recall, not shown to beat
   large-v3 + G2 (84.5 %; difference +1.7 pp [−2.7, 5.9]).
8. **Staleness vs overload (E16).** Adding the same number of irrelevant names to the current list hurt as much as
   the stale names did (−28.4 pp); stale minus matched distractors +1.1 pp [−15.6, 15.5]. Consistent with generic
   list overload; a stale-specific effect cannot be excluded.
9. **Annotation robustness (E17).** The planned blind-first check was not estimable (the blind pass had no type
   labels). Post-hoc: 31/37 eligible reference mentions (84 %) had been found in the blind pass; with reference-
   independent typing all six contrast signs agree (20 windows, descriptive). On these 20 windows current context
   *helped*, unlike the full sample — so this subset cannot confirm the main current-context result.
10. **Cost (E18).** On a MacBook Air M3, per 30-s window: large-v3 + G2 26.9 s median (p90 53.2 s); turbo + G2
    11.6 s median (p90 16.5 s, max 30.7 s). Prerecorded windows only; live streaming not tested.

New methods stopped here by joint decision (E13 fusion and E14 learned context prediction are future work; E13a
only measured headroom: +3.4 pp with an oracle that uses the reference).

## 5. What we can claim, and what we cannot

| Claim | Strength | Main evidence |
|---|---|---|
| With mlx-whisper 0.4.3, prompting large-v3 with current warnings lowered place-name recall | Pre-specified, CI excludes 0 | R0 |
| Prompted Whisper covers less of the speech (shorter output, more uncovered speech) rather than copying the list | Post-hoc, consistent proxies; deletions not verified one by one; not a complete causal account | X1, E1 |
| Long or cluttered lists hurt even with the corrected decoder (large-v3) | Post-hoc, CI excludes 0 | P10b, E16 |
| Two timestamp-rule defects explain the non-finite outputs; fix B removes them | Post-hoc, mechanistic, 28/28 | X3, E10a |
| The current-warnings harm is largely defect-amplified; corrected: inconclusive | Post-hoc | P10a, P10c |
| G2 recovers recall across two decoders and two models, beyond matched-compute baselines | Post-hoc, CIs exclude 0, same 120 windows | E4, E8, E10, E9, E15 |
| Turbo + G2 processes a 30-s window in ~12 s median on a laptop | Measured, 20 windows | E18 |
| Stale context is specifically harmful | **Not shown** (P1 inconclusive; delayed lists no clear effect; E16; turbo) | — |
| G2 generalises to new broadcasts / is live-ready / improves safety outcomes | **Not tested** | — |

Limitations to state in the report: two outbreaks, three recordings; one annotator, ASR-assisted reference; G2
selected on the evaluation windows; recall is relative to our own reference; Whisper family only; prompts limited to
name lists; latency on prerecorded audio on one laptop.

## 6. Manuscript strategy (for discussion)

**Rubric:** research story 35, real-world feasibility 30, technical soundness 25, clarity 10. The report is at most
10 double-spaced pages including figures, tables and the AI-use note (Works Cited excluded); judges read only the PDF.

**Candidate central narratives**

| Narrative | Story (35) | Feasibility (30) | Soundness (25) | Verdict |
|---|---|---|---|---|
| A. "Stale context lies" (the original hypothesis) | weak: the main test is inconclusive | weak | honest but thin | Do not lead with it |
| B. "We found two decoder bugs" | strong for engineers, narrow | weak | strong | Supporting chapter |
| C. "Warning lists reduced how much speech Whisper transcribed; we traced contributing causes, tested a training-free safeguard, and measured its cost" | strong: hypothesis → surprise → mechanism → controls → fix | strong: users, latency, failure modes | strong if limits are explicit | **Recommended** |

**Recommended arc (C):** (1) the captioning problem and the obvious idea; (2) pre-specified test — the surprise;
(3) what we found about why: reduced coverage (shorter outputs), list-not-truth, decoder defects — contributing
factors, not a complete causal account; (4) what remains after fixing the decoder (long lists still hurt;
current-list harm inconclusive; staleness not specifically shown); (5) G2 and its controls; (6) can a station use
it: users, latency, cost, failure modes, safeguards; (7) limits and what would test G2 properly (new outbreaks,
held-out data, independent annotators).

**Title options (keep the project name, make the finding precise):**
1. *When Context Lies: Warning-List Prompts Reduce What Whisper Transcribes in Live Tornado Coverage, and a Training-Free Safeguard*
2. *When Context Lies: Stress-Testing Time-Varying Warning Context in Speech Recognition for Tornado Broadcasts*
3. *When Helpful Context Backfires: Place-Name Recognition in Live Tornado Coverage*

**Figures and tables (agreed):** Fig 1 framework + G2 rule; Fig 2 harms and G2 gains (original/corrected/turbo);
Fig 3 decoder failure (schematic + counts); Fig 4 deployment (recall + measured time); Table 1 pre-specified
outcomes; Table 2 key results. Generated by `tools/make_pub_figures.py` from the registry.

**Page budget (provisional):** introduction 1; related work 0.75; data and method 2; findings, decoder and G2 3.5;
deployment and feasibility 1.5; limitations and conclusion 0.75; AI-use note and buffer 0.5.

## 7. AI-use status

The public IMLO AI policy (imlo.org/ai-policy, checked 2026-12-04) allows AI for coding, research, proofreading and
editing, requires an AI-use note, and lists "a report written by AI" as not allowed. On 2026-12-04 the author
reported a direct organizer authorization (by email) allowing AI-written manuscripts; the assistants have not seen
the email. Plan: proceed on the author's authorization; the author keeps the email, quotes or cites it in the AI-use
note, and the note describes every AI use accurately (design discussion, code, analysis, figures, drafting, editing,
auditing). The author must be able to explain every part of the work.

## 8. Files kept local and how to re-acquire them

See `EXCLUDED_LOCAL.md` in the archive (generated). In short: broadcast audio (re-download from YouTube; verify
against recorded SHA-256), NWS products (re-download from IEM), decode outputs (machine transcripts; regenerated by
the frozen runners; manifests and hashes in the archive), the human reference annotations (author-held; hashes in
the log), annotation working files and local-only examples.

## 9. How to check this archive

1. `shasum -a 256 -c SHA256SUMS.txt` in the extracted folder.
2. `FREEZE_CODE_CHECK.csv`: code hashes recorded in each freeze record vs the archived code.
3. `python3 tools/check_matrix_numbers.py` — every interval in the evidence matrix against the registry and log.
4. `python3 -m pytest -q tests/` — the test suite (MLX tests skip without Apple silicon).
5. The evidence registry's own integrity section (run-file re-hashing needs the local run folders).
