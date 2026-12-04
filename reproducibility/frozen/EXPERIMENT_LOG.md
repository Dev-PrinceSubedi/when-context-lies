# Experiment log

One entry per decision or run. Write the entry *before* looking at results where possible.
IMLO's "story behind the work" score (35 points) is built from this log: what you changed, why, and what happened.

| Date (UTC) | What I did / changed | Why | What happened | What I decided next |
| --- | --- | --- | --- | --- |
| 2026-11-23 | Froze Gate 1 thresholds (`run_gate1.py preregister`) | Avoid choosing thresholds after seeing counts | | |
| | | | | |

## Data inventory

| Broadcast | Station | Outbreak day | Source link | Permission (date, reply) | Anchors | Alignment ± s |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |

## Warning-replay issues (check 1)

| Outbreak | Event / ETN | Issue (missing NEW, ETN gap, odd format) | Checked in IEM VTEC browser? | Resolution |
| --- | --- | --- | --- | --- |
| | | | | |

## 2026-11-26 — Step 1 closed (design agreed by Claude and ChatGPT; practical checks done)
- Audio: 3 YouTube recordings downloaded (best available audio stream), kept locally only; SHA-256 in data/audio_checksums.txt.
  WHLT coGzBFLlmpI 2:33:18.6 · WKRN Part 1 i7Xh4YBM1SA 1:07:46.9 · WKRN Part 2 hTTZgawBskw 1:54:47.7.
  Lengths match Sherman-Morris & Ali (2024): WHLT 2 h 33 min 18 s; WKRN 3 h 2 min 33 s.
- Clock anchors: on-screen station clock read by PS (minute resolution). Fixed-rate fit, all anchors agree within ±30 s.
  WHLT 18:08:55–20:42:13 CDT (paper: 1818–2041; our end matches, start differs by ~9 min).
  WKRN P1 23:10:54–00:18:41 CST (paper: began 2310) · WKRN P2 00:38:40–02:33:27 CST (paper: returned after 0035 warning).
  Check: at P2 100:00 no clock shown; a 2:19 am clock appears shortly after (predicted 02:18:40 at 100:00) — consistent.
- Transcript spoken clock times rejected as anchors: WKRN P1 transcript "is now 12:00" vs on-screen 12:12.
- Ear check: WHLT 2:22 anchor says "Amite County"; transcript has "amid County".
- Config: six NWS offices (JAN/LIX/MOB; OHX/MEG/PAH) as download scope; WKRN split into two recordings.
- Email to Dr. Sherman-Morris (transcript provenance, collaboration) sent 2026-11-26.

## 2026-11-26 — Caption provenance and data-quality protocol (approved by Claude and ChatGPT)
- yt-dlp --list-subs: all three videos have NO uploaded (human) subtitle track; only YouTube automatic captions
  (en-orig = original ASR language track; other languages are machine translations). The 2020 broadcast
  closed captions are therefore not available from YouTube. Upload dates: WHLT 2020-04-22, WKRN 2020-03-07.
- Full caption files kept local (copyright); only numeric summaries shared (tools/caption_summary.py).
- Safeguards: track provenance recorded separately; word-timing granularity checked, not assumed;
  clips within ±60 s of a warning issue/update/expiry flagged for exclusion or sensitivity analysis;
  annotation sample includes audio windows chosen independently of any caption/entity detector;
  gazetteer inventory and annotation criteria frozen before any model output is viewed.

## 2026-11-26 — Step 2 code (proposal under ChatGPT review)
- New: independent completeness check against IEM's storm-based-warning record
  (api/1/vtec/sbw_interval.geojson, every NEW/CON/EXT/CAN polygon) -> outputs/outbreaks/<id>/crosscheck_sbw.json.
  Endpoint parameters taken from IEM's published OpenAPI spec; not yet exercised live (sandbox cannot reach IEM).
- New: station-scope rule (gate1/scope.py): event in scope if any ISSUANCE-polygon vertex is within 200 km of the
  station city; 150/250 km reported as sensitivity (scope.json). Events without a polygon are excluded and listed.
- New: every replay minute carries media_s and near_transition (within ±60 s of a product arrival or VTEC end).
- New: tools/plot_timeline.py -> Figure 2 (warning timeline per outbreak, broadcast spans shaded).
- Tests: 41/41 pass (9 new, synthetic data).

## 2026-11-26 — Step 2 first real-data run (PS's Mac) and fixes (Claude)
- Caption provenance: YouTube auto-caption track vs Sherman-Morris WHLT DOCX: similarity 0.998, identical
  place-name counts -> the supplied WHLT transcript IS the YouTube auto-caption text. WKRN DOCX (both parts in one
  file) vs Part 1/Part 2 tracks: 0.54/0.77, and place-name counts add up exactly (Dixon 57+1=58, Dickson 11+1=12,
  Humphreys 28+2=30, Cheatham 21+3=24) -> same conclusion. Word-level timing on 86% of caption segments.
- Warnings: 87 events / 289 segments (MS: JAN, LIX, MOB), 58 events / 187 segments (TN: OHX, MEG, PAH).
  Independent IEM storm-based-warning record: CLEAN for both nights (no missing events, no missing updates).
  No events missing their NEW product; no ETN gaps. 31 (MS) / 6 (TN) events end by expiry time without a statement.
- Scope (200 km): 75 MS events, 33 TN events (150 km: 56/30; 250 km: 80/40).
- Parser bugs found on real text and fixed, each with a regression test (tests/test_real_nws_snippets.py):
  multi-name "will be near" entries were not split ("Newellton, St. Joseph, Lake Bruin and Somerset");
  wrapped lines ("around 610 / PM CDT") were dropped; "Other locations impacted by THESE ... include" was missed;
  "East Feliciana / West Carroll Parish" were cut to "Feliciana / Carroll Parish"; "St. John the Baptist Parish"
  became "Baptist Parish". Storm-position names ("was located over Little Springs, or 17 miles north of Liberty")
  are now extracted (PROPOSAL, awaiting ChatGPT). Live segments without any place name: MS 14% -> 0%, TN 4% -> 1%.
- NWS spells "Gillsberg" (LIX) for the town Census lists as Gillsburg: spelling variants must be in the
  accepted-variant table that is frozen before any ASR run.
- Timing: ±60 s blanket flag marks 55% (WHLT), 38%, 57% of minutes. New flag `timing_ambiguous`: the active-warning
  list would differ if the clock were off by its ±30 s uncertainty -> 40/154, 12/68, 25/115 minutes (PROPOSAL).
- Independent validation of clock alignment + replay against what anchors SAID (transcript times -> our clock):
  WKRN P1 2:48 (23:13) "tornado warning ... Houston and Humphreys ... until 11:45" = TOR OHX #4 NEW 23:13, ends 23:45,
  Houston+Humphreys. WKRN P1 38:49 (23:49) "expired it for Houston and Humphreys" = OHX #4 EXP 23:45.
  WHLT 26:09 (18:35) "Pike County polygon has been trimmed back" = LIX #7 partial CAN 18:33; "until 7:00" = end 19:00.
- Figure 2 regenerated (broadcast night only). Tests: 47/47.

## 2026-11-26 — Step 2 revisions after ChatGPT review
- Scope rule (f) revised: issuance polygon must INTERSECT the 200 km disk (station inside polygon, or nearest
  polygon edge within 200 km), replacing the vertex-only test. On both nights the decision is identical for every
  event (0 changes); counts stay 75 (MS) and 33 (TN). Inclusion uses the issuance polygon; the warned area at each
  moment comes from the causal replay of every product (shrinking polygons, partial cancellations).
- (d) kept: ±60 s near_transition flag; added timing_ambiguous (±30 s clock) and delay_sensitive (assumed
  delivery delay 0/1/2 min): minutes affected WHLT 40 and 66 of 154; WKRN P1 12 and 22 of 68; P2 25 and 38 of 115.
- (b) wording: the SBW record is an IEM-derived cross-check, not fully independent archive evidence; 120 s is a
  diagnostic tolerance. Live API returned the expected fields (87/87 and 58/58 events matched by full VTEC identity).
- Tests: 50/50.

## 2026-11-26 — Step 2 conditions from ChatGPT implemented
- Storm-position places are a SEPARATE field (Segment/Update.storm_names). Context names = impacted/"will be near"
  places + storm positions, composed once on the event feed (replay.with_storm_positions), so every policy gets the
  same warning information; `replay.include_storm_positions: false` is the ablation. Extraction rules frozen here.
- Figure 2 now distinguishes, per product: update (whole area continues), partial cancellation (some areas removed,
  warning continues; grey triangle), whole warning cancelled/expired (x). Bars run from issue to the effective end
  (explicit end product, else VTEC end time). Crosses inside bars in the earlier figure were partial cancellations.
- Tests: 51/51.

## 2026-11-28 — Alignment v2 (11 on-screen clock readings at exact video positions)
- Method: each HH:MM reading = 60 s interval; feasible recording start = intersection of
  [clock - media, clock + 60 - media]; nominal = midpoint; playback rate fixed at 1 (gate1/align.py:_fit_intervals).
  Operational ±30 s kept as a working sensitivity assumption, not a validated bound. v1 anchors archived in
  data/alignment_audit/alignment_v1_2026-11-26.yaml.
- WHLT (5 readings: 02:22 18:11, 26:09 18:34, 1:00:25 19:09, 1:30:00 19:38, 2:29:41 20:38): start 18:08:38-18:08:51 CDT,
  nominal 18:08:44 (v1 18:08:55; shift -10 s).
- WKRN P1 (3: 03:01 23:13, 38:57 23:49, 1:01:13 00:12): 23:10:47-23:10:59 CST, nominal 23:10:53 (v1 23:10:54).
- WKRN P2 (3: 10:00 00:48, 1:17:04 01:55, 1:40:42 02:19): 00:38:18-00:38:56 CST, nominal 00:38:37 (v1 00:38:40).
  Spoken "1:54 in the morning" at 1:16:28 (heard by PS) -> 00:37:32-00:38:31, consistent; kept as a check, not an anchor.
- ChatGPT's independent recomputation agrees (its upper bounds are 1 s lower: closed vs half-open minute interval).
- Replay rerun: event counts, scope, episodes and all per-minute lists/flags on the 1-min grid unchanged
  (0 differences). Second by second, the active list differs between v1 and v2 for 440 s of WHLT audio (4.8%),
  12 s of WKRN P1 (0.3%), 75 s of P2 (1.1%) - all within 30 s of a warning change, i.e. inside timing_ambiguous zones.
  v2 is the alignment used from now on. Tests: 53/53.

## 2026-11-28 — Step 2 closed (Claude + ChatGPT agree)
- ChatGPT independently recomputed the 11-reading intersections and approved alignment v2:
  WHLT 18:08:44 CDT, WKRN P1 23:10:53 CST, WKRN P2 00:38:37 CST; on-screen clocks are anchors,
  spoken times are checks only; v1 kept as audit record; +/-30 s is a working sensitivity assumption.
- Mac run matched (53/53 tests, identical replay output).
- Carried-forward requirement for the ASR stage: build each clip's context from the clip's own
  start/end timestamps (second-level), not from the 1-minute grid, and keep the timing-sensitivity
  analyses (alignment v1 vs v2, delivery delay 0/1/2 min), because 440 s (WHLT), 12 s (P1) and
  75 s (P2) of audio change active-warning state between v1 and v2.

## 2026-11-28 — Step 3 protocol v2 approved (Claude + ChatGPT); sample drawn
- Replay span now ends at the decoded media length (media_duration_s from PS's ffmpeg: 9198.60, 4066.91,
  6887.67 s). Replay rerun: all lists/flags/episodes unchanged. (WHLT rows differ only by +0.5 s in the timestamp,
  because the earlier local test config had rounded the start to 18:08:44; the nominal start is 18:08:44.5.)
- Window grid: full 30 s windows 306 / 135 / 229 = 670; partial tails of 18.6 / 16.9 / 17.7 s are transcribed
  for history only and never sampled. (The earlier 308/136/230 came from the minute-rounded replay span; ChatGPT caught it.)
- Stale zone = windows starting 0-5 min after a whole-warning end that removed >=1 name from the active list
  (+-60 s). Ends in audio: 15/4/11; qualifying 15/3/9; zone 90/18/64 = 172 windows.
- Sample (run_step3.py sample, seed 20261128): R 59/26/45 (R∩zone 14/6/9), E 37/7/26, fallback tier R80 37/16/27
  + E40 21/4/15 nested inside, practice 2/1/2. Listening order: 5 practice, 120 tier-1, 80 tier-2.
  sample_plan.csv sha256 d657b99d35cb7cd4b0a6b1816593c34b58c98b7174a2ae49dc1c17e20bf3d30a.
- Primary metric: mention-level count matching per window and entity (recall; unsupported occurrences per scored
  audio hour); unique entities secondary. Main estimates from R only, weighted by recording sampling fractions;
  S1 estimates within each recording's zone from (R∩zone) ∪ E, combined by zone size.
- Tools: gate1/step3.py, run_step3.py (sample / clips / check), docs/ANNOTATION_RULES.md. Tests 63/63
  (one test was checked to fail when E is picked non-randomly).
- Reporting limits agreed: only two outbreak days; repeat labelling by PS measures intra-annotator consistency only.
- Mac (PS, MacBook Air M3 16 GB): 63/63 tests; replay identical; `sample` reproduced sha256 d657b99d...3d30a;
  205 clips cut from data/audio/{coGzBFLlmpI,i7Xh4YBM1SA,hTTZgawBskw}.m4a (lengths matched config within 0.5 s,
  else the cutter refuses); 205 clip hashes recorded; checker OK. The .opus copies are NOT used anywhere.

## 2026-11-28 (late) — Step 3 annotation changed to transcript-first, human-verified (Claude + ChatGPT)
- At PS's request, and after a Claude/ChatGPT exchange: the human listens to every whole clip while reading context-free
  machine transcripts (Parakeet-TDT-0.6B-v2 via parakeet-mlx, YouTube en-orig json3), and reviews pre-filled draft
  place-name rows (accept/correct/reject/uncertain/duplicate; missed names added). Whisper-family outputs are excluded
  from reference construction. The sample is NOT redrawn.
- Blind audit: 20 tier-1 R clips (WHLT 9, P1 4, P2 7; seed 20261130; blind_audit.csv sha256 bc47b374679f...),
  plus the 5 practice clips, are labelled blind first. The tool withholds their transcripts until the blind pass
  is done and hashes the blind rows at release; later edits are flagged.
  (Side effect: blind_first=Y reveals that those 20 clips are R, but not their recording, time or warnings.)
- Directional-bias safeguard (Claude): policy-blind pooled adjudication after all Whisper runs. v1 = frozen pre-ASR key,
  v2 = adjudicated. v2 is primary, v1 is reported prominently. ChatGPT's additions: a blind listen before names are revealed;
  random audits of all-agree and zero-name windows; frozen outputs and an immutable log; no tuning after inspection.
  Pre-registered: docs/ADJUDICATION_PROTOCOL.md sha256 e881632f0e99...; ANNOTATION_RULES.md sha256 257e45ce5fd2...
- Reference described in the paper as "human-verified, ASR-assisted; policy-blind adjudicated".
- Tools: gate1/assist.py; run_step3.py blind / gazetteer / assist. Tests 69/69.
- ChatGPT implementation safeguards (2026-11-28, late) addressed:
  (1) The zip no longer ships the label sheets (windows/mentions/clips_index), so unzipping cannot overwrite
  labels; `blind` upgrades the existing sheets in place, keeping every value. New `verify` command checks the
  sample plan, the blind-audit list and all 205 clip hashes.
  (2) At release, each blind-first clip's blind rows and window row are copied to data/step3/local/blind_records/
  (read-only) BEFORE anything machine-made is shown. Blind-vs-assisted comparisons use those copies; the checker
  also flags any later edit to the blind rows.
  (3) Human-added rows (any type, including road/landmark/other) need no gazetteer match; canonical_id = none is
  allowed; drafts never force a match.
  (4) Adjudication protocol unchanged (sha256 e881632f0e99...).
  Timestamp mapping: `assist` estimates the YouTube-vs-Parakeet offset per clip from uniquely matching words
  (Parakeet times come from the .m4a clip itself) and warns if it is over 1 s.
  ANNOTATION_RULES.md now sha256 5ceb3aa908a7... Tests 71/71.

## 2026-11-28 (late) — fixes for ChatGPT's independent code audit of the 121K zip
1. Reconciliation: at release, blind rows are copied to a read-only record (the audit record), REMOVED from
   mentions.csv, and returned as draft candidates with source 'blind'. They are merged with machine candidates,
   so each spoken occurrence is one row (e.g. blind+parakeet). Final key = reviewed rows only. The checker
   verifies record hashes against the release log. any_place_names: the blind state is kept in the record's
   window.json, and the final state in windows.csv.
2. Timing: json3 words keep the caption's real resolution. Only single-word timed segments are 'word'-level;
   others get the segment start plus an upper bound (start_hi, t_res='segment'). The 0.3 s spacing is gone.
   Merging needs time overlap (intervals) AND name compatibility (base name without County/Parish: equal,
   containment, or difflib ratio >= 0.6). Close but incompatible candidates stay separate rows with a
   "different name near same time" note. Regression: Amite County 10.0 s vs Pike County 10.4 s -> two rows
   (the test fails if compatibility is ignored). The offset check uses word-timed captions only and reports
   'not measurable' when n < 3.
3. Parakeet: words come from the sentence text, and times come from character alignment with the tokens,
   independent of the space convention; a mismatch falls back and is flagged. The cache is bound to the wav
   sha256, model id and package version. New `probe` command: real inference on macOS `say` speech
   (non-broadcast), dumping raw tokens plus checks.
4. canonical_id none/empty -> entity_key 'text:<normalized heard_as>', so different unmatched names never
   collapse. New `export` command writes the v1 reference (refuses on checker problems or unfinished clips;
   never overwrites; read-only; hashes). `adjudicate` will be built after the Whisper output format is fixed,
   before any adjudication.
Tests 77/77 (docs/test_output_2026-11-28.txt). ANNOTATION_RULES.md sha256 updated.
- ChatGPT audit of the 128K zip (77/77 independently) found that `verify` printed VERIFY OK with no clip manifest.
  Fixed: verify fails if clip_audio_sha256.json is missing, if its IDs differ from the 205 sampled IDs, or if
  any WAV is missing or changed (regression test covers all four). Export now refuses unless every primary
  mention has a frozen-gazetteer ID or an explicit 'none', and it records the gazetteer sha256 and meta in
  reference_meta.json. Tests 78/78.
- 2026-11-28 23:46: ChatGPT's independent audit of the 129K zip: 78/78 tests, strict verify confirmed (its own
  reproduction now fails correctly). Step 3 implementation APPROVED for the 5-clip pilot (Claude + ChatGPT).
  Still open: PROBE OK on the M3 Mac before the assisted pilot; `adjudicate` before the final evaluation.

## 2026-11-30 — pilot results so far (PS, Mac) and the Annotation Studio
- Pilot: 5/5 blind practice clips done (35 blind mentions); probe PROBE OK; gazetteer 35,276 entries; assist
  released 5 practice clips with 48 draft rows. The YouTube-vs-Parakeet timestamp check was 0/5 measurable.
  To diagnose, `diag-offsets` searches +-30 s and reports numbers only.
- PS found that three windows (Audacity, TextEdit, Terminal) were impractical. Built `run_step3.py studio`:
  a local, standard-library web page (127.0.0.1) with audio + scored-part bar + speed, a clickable read-along,
  and the mention table. Safeguards are enforced SERVER-side:
  * blind-stage clips get no transcript or suggestions;
  * release goes through the audited assist code (read-only blind record first);
  * suggested rows cannot be deleted, `source` cannot be changed by the page, and new rows are 'added';
  * every save is validated with check_labels, and "finish" is refused while there are problems;
  * a version check refuses stale saves; backups are taken before each atomic write;
  * no recording, time or stratum is sent to the page; only clip IDs that pass the regex are served.
  The bulk-accept button was deliberately left out. Tests 83/83 (5 studio API tests). A headless Chrome
  smoke test rendered the review and blind pages.
- ChatGPT audit of the studio zip (83/83 independently, plus its own adversarial tests). Fixes, each with a regression test:
  (1) Server and checker enforce statuses: suggested rows can't be 'added'; own rows are always 'added'.
  (2) Minutes must be finite and >= 0 (NaN/inf/negative/text refused by the server and flagged by the checker).
  (3) Uncertainty consistency: status=uncertain needs confidence uncertain or inaudible; confidence=uncertain
      needs alternatives (server finish refused, checker flags it).
  (4) Editing a suggestion's name, type or onset clears its status in the page. The server refuses 'accept' on an
      edited suggestion, so the reviewer has to choose 'correct' deliberately.
  (5) The page timer restarts after release, so transcription time is not counted (client-side change; checked by
      code review and node --check, no automated browser test).
  (6) Draft onsets have 2 decimals, rounded DOWN (a word at hi-0.05 s stays inside); the page uses 2 decimals.
      Drafts made before this fix use 1 decimal; the checker flags any that landed on the edge.
  (7) Agreed: the screenshot used synthetic data without captions, so 48 vs 35 is not evidence of misalignment;
      diag-offsets decides.
  Studio defaults to PRACTICE ONLY (--max-tier 0); higher tiers have to be enabled explicitly and the server refuses
  them otherwise. Tests 87/87.
- ChatGPT's second audit (87/87 independently; it verified that practice-only mode returns 403 for open/play/save/release)
  found a provenance loophole: edit a suggestion -> save with a blank status -> reload -> 'accept'. Fixed: every draft row
  carries an immutable `suggested` = [heard_as, onset_s, type] written when it is created. The page cannot set it.
  The server and the checker compare 'accept' against it, not against the last save. Drafts created before this fix
  are backfilled ONLY while still unreviewed (no status); reviewed rows without a record are flagged.
  The regression test reproduces ChatGPT's sequence and fails if the comparison is removed. Tests 90/90.
- 2026-11-30 20:36: ChatGPT's third audit (90/90 independently): provenance fix approved; studio APPROVED for the 5-clip practice pilot (Claude + ChatGPT). Open: diag-offsets review, then practice results, before bulk annotation.
- diag-offsets on PS's Mac: all 5 practice clips said "caption file not found: None". PS's config.yaml has no
  captions_json3 (config.example.yaml does), so the practice drafts are Parakeet-only. That explains part of 48 vs 35
  and is NOT evidence of misalignment. Fix: recopy the config. A batch `assist` now refuses to release when any
  recording's captions are missing (test added); single-clip studio releases warn. The practice clips (unscored)
  stay Parakeet-only and this is recorded; no tier-1 clip has been released yet. Tests 91/91.
- ChatGPT (91/91 independently): agreed with the diagnosis and asked for two precautions, both done:
  (1) tools/merge_captions.py adds ONLY the missing captions_json3 lines to config.yaml (backup first; everything
      else stays byte-for-byte; afterwards it re-checks that all other parsed settings are identical). Its dry run
      lists every setting where config.yaml differs from the example.
  (2) Scored clips (tier >= 1) are never released without captions, in batch or single-clip/studio releases. The
      check runs before anything is written (no half-release); the studio reports it as 409. Practice clips only warn.
  Tests 93/93.
- 2026-11-30 20:42: ChatGPT (93/93 independently) approved the config merge tool and the scored-release caption guard. No further code changes requested. Next: config preview/merge on the Mac, then diag-offsets.
- 2026-11-30 20:44, PS's Mac: config merge wrote only the 3 captions_json3 lines ("everything else unchanged: True";
  backup config.backup.1796093039.yaml). config.yaml lacks 4 step3 keys (gazetteer, local_dir, n_blind_audit,
  parakeet_model); the code defaults equal the example values, so behaviour is identical.
  diag-offsets (YouTube en-orig vs Parakeet on the .m4a clips; +-30 s vote search, 0.5 s bins):
    C288PE 0.0 s (46 votes; next -0.5 s, 14) | CAU59Z 0.0 (54; -0.5, 10) | CQ6CBE 0.0 (50; -0.5, 10)
    C5EWRR 0.0 (64; -0.5, 13) | C7F4ZS 0.0 (71; -0.5, 9)
  -> caption times line up with the .m4a timeline to within one 0.5 s bin on all 5 clips; no shift.
  Environment: Parakeet runs in a project .venv (parakeet-mlx 0.8.0, mlx 0.32.5, numpy 2.5.5), frozen in
  requirements-step3-lock.txt; the base conda env was restored (numpy 2.1.3, pip check clean). PROBE OK in the .venv.
  Blind practice pass: 5/5 clips, 35 mentions, 16 min logged (mean 3.2 min/clip; some durations estimated).
  Practice drafts (Parakeet-only, created before captions were configured) include street-name fragments
  ("Point", "Way") as separate rows; the reviewer marks them duplicate or reject.

## 2026-11-30 (late) — simplified, exception-based review (Claude + ChatGPT agreed the method first)
- No third ASR and no forced alignment (pre-specified rule: consider a third model only if > 25% of practice
  name rows show a Parakeet/YouTube conflict AND those dominate review time).
- Studio rewritten: 4 actions per name (Correct / Wrong / Edit -> correct / Unsure -> needs alternatives), missing
  names typed once (time = playhead), advanced fields hidden, content=weather and quality=good preselected.
- "Confirm agreed names & finish": the server refuses it unless played_fraction >= 0.95 (client-reported coverage of
  the scored part; seeking does not count). It only accepts batch_eligible rows: >= 2 agreeing sources, no
  alternatives or conflict note, onset >= 1.0 s from both bounds, unedited relative to `suggested`. All other rows need
  individual decisions before finishing. New provenance columns: mentions.review_action (item | confirm_all),
  windows.played_fraction. The checker flags confirm_all on any non-eligible row.
  ChatGPT's caveats recorded: blind-vs-assisted differences measure the influence of assistance, not absolute error;
  playback coverage shows the audio was played, not that it was heard attentively.
- Candidate extraction: capitalized words + a capitalized road suffix (Drive/Road/Way/...) or Highway/Interstate +
  number become ONE road candidate, so fragments like 'Point' and 'Way' no longer appear as rows. The machine never
  marks duplicate or reject.
- `redraft-practice`: rebuilds the UNREVIEWED drafts of released practice clips with all configured sources (now
  incl. YouTube). The blind records and release log are untouched; old drafts are kept in redraft_log.jsonl. It is
  refused once any row has been reviewed.
- Tests 97/97; headless-Chrome render of the new review page checked.
- ChatGPT audit of the simplified studio (97/97 independently) reproduced 3 issues. Fixed with tests (99/99):
  (1) batch_eligible now needs BOTH parakeet and youtube in the source (blind+parakeet is not model consensus);
  (2) rows with confidence uncertain/inaudible or boundary_cut=Y are never batch-accepted;
  (3) conservative lowercase road extraction for captions: 1-2 lowercase words (>= 3 letters, not on a stoplist of
      function words and generic road adjectives) + a lowercase suffix from a reduced set. Negatives tested:
      "drive down the road", "on the way", "the main street", "the long way home", "test drive". Lowercase and
      capitalized versions of the same road merge as agreement.
  Human-added onsets are labelled "onset approximate (playhead)", and added names near an edge are flagged in the UI.
- 2026-11-30 21:05, PS's Mac: 99/99; redraft-practice rebuilt the 5 practice clips with Parakeet+YouTube: drafts C288PE 12->13, CAU59Z 10->10, CQ6CBE 10->10, C5EWRR 13->13, C7F4ZS 3->3 (48->49); old drafts in redraft_log.jsonl. Next: practice review in the simplified studio.

## 2026-11-30 21:22 — practice pilot results (PS) and follow-ups
- 5/5 practice clips reviewed in the simplified studio; check OK; 49 rows. PS listened at 0.75x (English is not
  PS's first language); when unsure, PS checked spellings and recorded what was heard rather than guessing.
  Minutes, blind -> assisted: 5->5.0, 3->1.6, 3->3.6, 4->1.6, 1->0.4 (mean 3.20 -> 2.44; the blind minutes were partly
  estimates). Client-reported coverage: 1.000, 0.983, 0.942, 0.942, 0.358.
- Coverage finding: C7F4ZS was finished at 35.8%. Its 0.4 min (24 s) of recorded review is shorter than one play of
  the 30 s scored part at 0.75x (40 s), so the scored part was not fully played in the app (it was heard in the blind
  pass, which does not count). Two clips were finished at 94.2%. Finishing without confirm-all had no coverage
  requirement, and coverage was per session (reopening a clip lost it).
  Fixes (proposed to ChatGPT, implemented for audit): coverage is stored as played_bins (0.25 s), unioned over
  sessions and computed by the SERVER over the scored part; EVERY assisted finish (not only confirm-all) requires
  >= 95%; the Finish button stays disabled until then. Tests 101/101.
- New read-only `pilot-summary` (counts only, no names): per-clip source agreement, flags, decisions, batch vs item,
  blind-vs-final matching for blind-first clips, minutes and coverage, plus the third-model rule share.
- Pilot summary (PS, counts only): 49 drafts; both models agree 31 (63%), one model 16 (33%), blind-only 2 (4%);
  flagged 44; decisions: accept 42, duplicate 6, uncertain 1, correct 0, reject 0, added 0; batch-confirmed 0.
  Blind 35 vs final 43 kept mentions (incl. 1 uncertain). Third-model share 37% (> 25%), but the second criterion
  (disagreements dominate review time) is not established -> no third model (Claude + ChatGPT agree).
  Blind-vs-assisted differences measure the influence of assistance, not accuracy; practice clips were all
  blind-first and unscored.
- Cause of 0 batch confirmations: the conflict note fired for ANY different name within 1.5 s, so every name in a
  quickly read street list was flagged. Fix: a nearby name is a conflict only if it has a source the row lacks
  (some source heard it instead); alternatives ignore spelling/spacing-only differences. Competing readings still
  conflict (tested). This only changes which agreed rows may be batch-confirmed; nothing becomes less reviewed.
  Tests 103/103 (the regression test fails with the old rule).
- Plan: tier-1 BLIND passes of the 20 audit clips start now (unaffected by drafts). Releases wait for ChatGPT's audit.

## 2026-11-30 21:35 — Step 3 tier 1 approved; Step 4 requirements agreed (ChatGPT audit 103/103)
- ChatGPT approved the conflict fix and tier 1 (blind passes, then assisted review).
- Step 4: conditional methodological approval with 9 requirements (engine freeze; window-start causality; 10-min
  speech history distinct from the 60-min candidate lookback; active names first; per-rollout history reset at
  recording boundaries; a SHARED per-window scoring vocabulary (gazetteer + reference variants + union of all
  policies' prompted names), never fed back; control_far matched on entity type and token length; a separate
  rollout per delay/alignment; R-only primary with block bootstrap as exploratory; v2 primary + v1 reported;
  compute decided before outcomes; full freeze). Claude confirmed all 9.
- Drafted docs/STEP4_ANALYSIS_PLAN.md (S2 proposed as: recognized vs not recognized by the `none` policy).
- Engine: gate1/whisper_mlx.py (frozen DECODE: temp 0, no fallback, no thresholds, condition_on_previous_text False,
  en). Prompts are pre-cut to <= 223 tokens with the model tokenizer, because the decoder would otherwise keep the
  TAIL and drop the active names. `run_step4.py probe` (synthetic `say` audio only): versions + model revision,
  determinism (2 runs each, 3 prompts), budget check, speed -> runtime estimate. Tests 107/107.

## 2026-11-30 22:18 — blind-pass completion bug (found by PS + ChatGPT) and Step 4 corrections
- PS listened to all 20 tier-1 blind-first clips (85 names, 34.2 min logged), but 0/20 were finished: the simplified
  studio created blind names with confidence "", the checker requires clear/uncertain/inaudible for blind rows, so
  "Finish blind pass" saved the rows but refused to finish (83 problems). Our earlier audits missed it: the server
  tests sent explicit confidences, unlike the real UI.
  Fix: the UI creates names with confidence "clear", and the server turns an empty blind confidence into "clear"
  (a typed name not marked unsure). Regression tests: an HTTP test using the exact addMissing() object (a test
  checks it matches studio.html), and a real-browser end-to-end run (puppeteer + Chrome: type 2 names, press
  Finish -> done=Y). New `recover-blind`: dry run by default; --apply needs a typed YES, backs up and logs. It
  changes ONLY empty confidence -> clear on blind rows (uncertain/inaudible untouched; names, times, types,
  alternatives and minutes unchanged), then finishes clips that pass every check. Tests 111/111.
- Step 4 (ChatGPT audit 107/107): S2 approved as exploratory ("recognized by unprompted Whisper"), with an explicit
  occurrence rule for repeated names; control_far approved as optional (post-truncation token match, entity-type
  mix, excludes every name in that day's warning lists, discrepancies logged). Corrections: the model is pinned to
  one HF revision and snapshot with per-file sha256 (data/step4/engine_lock.json), loaded from the verified local
  path; cache fingerprints hash the complete engine provenance; P1 is the PRIMARY EXPLORATORY contrast
  (thresholds.yaml check5_min_outbreaks_confirmatory = 6; we have 2).
- recover-blind dry run on PS's Mac (111/111): all 20 audit clips listed. Content=weather and quality=good were
  already saved for all 20 (so no defaults would be applied); 83 empty confidences; 2 clips with one name marked
  unsure (kept). ChatGPT (111/111 independently) approved the dry run. Follow-ups, done locally for the next zip:
  recover-blind no longer fills missing content/quality (such a clip stays open); the plan documents S2's
  recognized-first crediting as a convention and reports the opposite allocation as the other bound.
- 2026-11-30 22:25, PS's Mac: `recover-blind --apply`. A lowercase "yes" was refused (not applied), then "YES" ->
  confidence=clear on 83 rows, finished 20/20; backup annotation/.backups/20261130-222548_before-recover_*.
  check: 25/205 done (5 practice + 20 audit), 134 rows, OK. Backup ../blind_tier1_final; verify OK.
- `assist --max-tier 1`: released 120 tier-1 clips (100 regular + 20 audit, blind records locked first), 665
  draft rows (~5.5 per clip). Timestamp check: 119/120 clips measurable; YouTube-vs-Parakeet offsets -0.04 to
  -0.19 s (median about -0.10 s), so caption timing on the .m4a timeline is good to about 0.2 s.
  Next: tier-1 assisted review in the studio (--max-tier 1).

## 2026-12-01 01:00 — tier-1 review audit (Claude, on PS's uploaded annotation sheets; ChatGPT asked for it)
- 732 rows. Every tier-1 suggestion has a decision except 1 row (CF8KDR). Status: accept 583, uncertain 72,
  correct 30, duplicate 23, added 18, reject 5. All decisions were made one by one (confirm-all never used).
  Review time 95.6 min for 120 clips (median 0.7 min/clip).
- Only 6/125 marked finished: decisions were saved with "Save", not finished. Simulating "finish" for every tier-1
  clip gives 0 checker problems apart from CF8KDR. Server-computed coverage: 60 clips are ready (>= 95% heard);
  58 clips had all decisions made but < 95% of the scored part heard (21-94%). In those clips some suggestions were
  decided without hearing the whole window -> those clips need gap listening (the bar shows the gaps).
- Content issues: "uncertain" was used for "not a place" (52 rows whose own alternatives say so, e.g. Okay, county
  line, crossing highway); 4 user-added rows are notes ("not a specific place mentioned"); 9 primary rows are only
  generic words (South, western counties, county line).
- Tools (dry run first, typed YES, backup, log; tests 112/112):
  * `finish-ready`: sets the finish flag ONLY for clips with every suggestion decided, >= 95% heard (server-side
    from played_bins) and no checker problem; lists clips that need listening or have undecided rows.
  * `qa-clean`: R1 uncertain + user's "not a place" note -> reject; R2 removes note rows; R3 generic-only primary
    rows -> type other. Each change logs the row and its old values.
  * Studio: "Finish & next ->" is the primary button, "Save" is now "Save (keep open)", and a not-finished save
    shows an alert.

## 2026-12-01 01:30 — recovery and pass 2 tools (Claude), after ChatGPT's independent audit of the sheets
- ChatGPT independently confirmed the counts (120 tier-1 clips, 683 rows, 682 decided; 61 clips >= 95% recorded
  playback, mean 85.0%; 0 canonical IDs) and asked for: R1 to catch "secific"; all three "no name" placeholders
  (CF8KDR, CL582H, C77DFF); R3 without the accept-on-edited conflict and with a context check; backups of both sheets;
  playback kept as recorded; a >= 95% subset analysis; computational pass 2; adjudication revised; no efficiency claims.
- PS: no further annotation for the reference. (PS also asked that the method not state that clips were not fully
  listened to; Claude's answer: the plan reports the recorded playback per window as measured, without that phrase,
  and the subset analysis only runs if some windows are below 0.95. Closing the gaps by listening would remove it.)
- Built (tests 118/118, docs/test_output_2026-12-01.txt):
  * qa-clean v2 — R1 (66 rows on the uploaded copy; regex tolerates the annotator's spellings and ignores machine
    notes), R2a (4 note rows removed, archived), R2b (3 placeholders -> reject), R3 (8 rows -> other; accept becomes
    correct; skipped and listed when a transcript shows a following gazetteer name/state). Dry run on the copy:
    81 changes, 0 checker problems after applying. review_action = auto marks every automated change.
  * canonicalize (pass 2): home-state exact -> single other-state exact -> home-state spelling match (0.75/0.85,
    margin 0.10) -> none. Type from gazetteer for exact home-state names typed other/road. Spelling-only uncertain
    rows become correct when one entity matches. Uses no NWS text and no Whisper output. Not yet run on real data
    (gazetteer is only on the Mac).
  * finish-ready --below-threshold: finishes decided clips below 95% recorded playback without changing played_bins;
    the log records each clip's coverage and basis.
  * originals: first apply saves read-only copies + SHA-256 of the three sheets (local/annotation_originals/).
  * export: windows.csv gets recorded_playback; meta gets the coverage summary, the change-log hashes and the
    original-sheet hashes.
  * Studio: "Play unheard parts" plays only the grey gaps of the scored part, one after another.
- Plan changes (before any broadcast Whisper run): v1 is the only reference; ADJUDICATION_PROTOCOL withdrawn and
  replaced by a descriptive disagreement report; recorded-playback subset rule; no annotation-efficiency claims.

## 2026-12-01 ~02:00 — targeted gap review done (PS); canonicalization safeguards (ChatGPT audit of ZIP 16)
- PS used "Play unheard parts" on the clips below 95% recorded playback and finished them in the Studio (which
  refuses any finish below 95%). PS's terminal (relayed by ChatGPT): verify OK; finish-ready: ready 0, below 95% 0,
  undecided 0; 125/205 clips finished (5 practice + all 120 tier-1); 732 rows; checker OK. The export re-checks
  per-window recorded playback. So the measured-coverage subset rule is expected not to trigger.
- ChatGPT independently reproduced the 81 qa-clean proposals on the real sheets and approved R1-R3, originals,
  recovery, the subset rule and the withdrawal of v2. Safeguards requested and implemented (tests 118/118):
  1. home state never breaks a tie: an exact name in several states -> id none, shared spelling kept in
     canonical_name, reported ("ambiguous across states"); entity_key uses canonical_name when there is no id;
  2. spelling matches are numbered CANDIDATES, written only when accepted by number (--accept-spelling 1,3);
  3. pass 2 never changes status or confidence (the spelling-doubt upgrade was removed);
  4. reference mentions.csv exports canonical_name;
  5. plan section 5: the subset repeats each contrast with its own sampling rules (P1 from R windows);
  6. ANNOTATION_RULES: outdated "re-labelled blind after 24 h" removed; "What was actually done" added;
  7. plan section 8: reference errors may affect policies differently (stated, with the mechanism).
- Studio used for data collection: gate1/studio.html sha256 f834479a1eff…, gate1/studio.py c5effc539452… (final
  version; the finish button and "Play unheard parts" were added during collection, 2026-12-01).
- DEFERRED to the final publication stage (PS request, not now): polish the Studio's look and wording, make
  publication-quality screenshots, document the actual workflow for reviewers. Keep the data-collection version
  (hashes above) and label any later presentation changes as made after data collection.

## 2026-12-01 ~02:30 — qa-clean applied on the Mac; pass 2 revised after its first real dry run
- PS (Mac): qa-clean applied 78 changes (R1 66, R2a 4, R2b 3, R3 5; 3 "South" rows held as R3? because the
  transcripts show "South Mississippi"/"South Hattiesburg"); 728 rows; checker OK.
- canonicalize dry run (439 rows): 182 exact, 198 ambiguous across states, 12 ambiguous in-state, 36 unmatched,
  11 spelling candidates. ChatGPT and Claude found real problems: single out-of-state exact names got IDs
  (Mississippi -> Mississippi County AR, Tennessee/Kentucky -> AR towns, Cheatham -> AR, Sumner -> MS, South -> KY,
  Fentress -> MS), county lists were treated as towns, and reference misspellings ("Dixon", "Forest County",
  "Tyler town") would make a correctly spelled hypothesis an "insertion" under text scoring.
- Revised (tests 119/119): IDs only for home-state-only exact names; out-of-state names kept as text; state names ->
  type state/region; scoring identity = text of canonical_name for reference and hypothesis (IDs metadata only);
  numbered proposals applied only when accepted: SPELLING (incl. Soundex sound-alike), FRAGMENT, MERGE, LIST,
  COUNTY. Hypothesis variants: gazetteer + reference canonical names, not raw misspellings.
- Noted, not changed (annotator decisions): "good luck" (C8RTE4) accepted as a place; it stays a text entity.

## 2026-12-01 ~03:00 — pass 2 second dry run (PS's Mac) reviewed; fixes; decisions file
- Dry run: 440 automatic rows (143 with ID: home-state-only exact names), 67 numbered proposals.
- Review found false proposals from the new sound-alike step: Soundex keeps 4 characters, so long joined names
  matched short ones (MERGE "Ralston"+"McLaurin" -> Ralston; "Foster" -> Fosterville), and COUNTY used spelling
  guesses ("Brawley" -> Bradley County, "Junction" -> Union County); LIST took "western counties" alone.
- Fixed (tests 119/119): MERGE exact/spelling only; sound-alike needs length difference <= 2; COUNTY and LIST use
  exact home-state county names only; LIST skips generic names; new DUP rule (same name < 0.5 s apart in a
  clip: "Bethlehem" 0.15 s, "Germantown" 0.43 s; second row -> duplicate).
- Decisions are no longer typed as numbers: docs/pass2_decisions.csv lists rule, clip, heard_as, accept/reject and
  the reason (43 decisions by Claude, for ChatGPT's audit). Undecided proposals are printed and not applied.
  Judgement calls flagged for audit: Northfield -> Norfield MS (Lincoln County context), "good luck" -> Goodluck MS,
  Lansing -> Lancing TN, amite -> Amite County; rejected: Lair -> Larue MS.

## 2026-12-01 ~03:20 — third dry run (with decisions): 54 proposals, 48 accepted, 1 rejected, 5 undecided
- ChatGPT approved the dry run (119/119 in its run) and asked to verify LIST fallbacks and the two DUP cases.
- LIST: every accepted LIST output resolved to a real county name (exact, or the same name in several states);
  none used the constructed-name fallback ("no exact county name").
- DUP evidence from the reviewed sheets: CBGKNB Bethlehem 22.51 s (parakeet+youtube) and 22.66 s (youtube only):
  Parakeet has one occurrence, the second YouTube token is a caption repeat. CHFD42 Germantown 25.84 s (parakeet)
  and 26.27 s (parakeet+youtube): YouTube has one occurrence; two starts 0.43 s apart are shorter than the word
  itself, so not two spoken occurrences. Rule changed to keep the better-supported row (more sources) and mark the
  other duplicate (count is the same; the kept onset is the two-source one).
- 5 undecided COUNTY proposals decided (accept): C3HBFB Cumberland and Putnam, C7NHEC Cumberland, CVF7ZX and
  CF2AFE Humphreys — no TN place of those names; each said in a county list.

## 2026-12-01 ~02:00 — REFERENCE v1 FROZEN (Step 3 complete; agreed by Claude and ChatGPT)
- pass 2 applied on PS's Mac: 440 automatic entries + 53 accepted proposals (1 rejected, 0 undecided); checker OK;
  verify OK (205/205 clips, sample_plan d657b99d35cb…, blind_audit bc47b374679f…).
- export --max-tier 1 -> data/step3/reference_v1/ (read-only):
  * 120 clips; 582 kept mention rows (all types). 148 of them have no canonical_id: these are non-primary rows
    (roads, states, regions, other), which pass 2 does not look up. 265 primary rows have canonical_id = none
    (name in several states, ambiguous, or no gazetteer match); they are scored by the text of canonical_name /
    heard_as like every other row (scoring never uses the ID).
  * recorded playback: 120/120 windows >= 0.95 (mean 0.9891) -> the playback-subset rule does not trigger.
  * mentions.csv sha256 eb41076840ba5deee38dfb80664636cac80596969e3089778a9d3b6b7be1277d
  * windows.csv 2b34e945b74af5213ba5fa315514f9740b3940d1423662f6c16ae88d7cab0fe2
  * blind_audit_mentions.csv 08c089d225d37ef0cd6c6b3c0b777ab740b143cb99ecade65e1dc9f6f67e1d50
  * gazetteer 3fb47035458d0ce8b89340473e2c125a7902988068b2b9d55ff7d468f1215c85
  * logs: qa_clean 530fa18b21ac…, canonicalize 99a3154b911d…, recovery fe4b42416427…
  * original sheets (2026-12-01T07:19:49Z): windows 6b39d6c35173…, mentions c1d9727d9128…, clips_index ca2642677487…
  * annotation inputs at export: mentions ac5e3d8d3f12…, windows c3f64e9faddd…, release_log e2b20491bdb8…
- No further annotation or reference changes. Next: Step 4 (probe, runner, scoring), then the plan freeze.

## 2026-12-01 — Step 4 runner and scorer built (not yet run on broadcast audio; plan not yet frozen)
- FINDING (code inspection of mlx-whisper 0.4.3 transcribe.py): when a 30 s window does not end on a single
  timestamp, transcribe() drops the unfinished last segment and decodes that audio again; with
  condition_on_previous_text=False the second pass has NO prompt (prompt_reset_since). The end of a window would be
  decoded unprompted under every policy. Fix: gate1/whisper_mlx.py now decodes each window in ONE pass
  (model.decode on the 30 s mel, all segments kept, word times from the library's add_word_timestamps on that same
  pass); provenance gets decoder = single_pass_v1, so any earlier cache is invalid. The probe must be rerun.
- run_step4.py: `lists` (policy lists and prompt sizes per tier-1 window, no audio), `freeze` (once, read-only
  data/step4/freeze.json: plan, config, engine lock, sample plan, gazetteer, reference v1, code, each recording's
  warning updates and source audio), `run` (refuses unless everything matches the freeze; checks the clock
  alignment against the Step 3 sample; cuts and hashes each 30 s window; 6 static policies on the 120 tier-1
  windows, history_aware rolled out over all 670 full windows; cache by audio+prompt+provenance; runs/*.jsonl +
  manifest), `score` (per policy × window × entity counts against reference v1, plus a no-capitalization-rule
  sensitivity file).
- Scoring decisions added to docs/STEP4_ANALYSIS_PLAN.md §5 for audit: one vocabulary (Census counties/places of the
  6 states + all warning names + reference spellings; bare county forms for warning/reference counties; GNIS left
  out); capitalization rule (+ sensitivity without it); county/parish word dropped from the scoring entity on both
  sides; 1.0 s edge rule. Tier 2 and control_far not run (time), decided before any broadcast output exists.
- Tests: 128 passed (9 new in tests/test_step4_runner.py, fake engine; no audio, no Whisper).

## 2026-12-01 ~02:15 — Step 4 probe on PS's Mac (synthetic `say` audio only)
- mlx-whisper 0.4.3 installed in .venv; pip check clean; requirements-step4-lock.txt written; 128/128 tests.
- Model pinned: mlx-community/whisper-large-v3-mlx@49e6aa286ad60c14352c404340ded53710378a11
  (weights.npz 05ff791ce363…); decoder single_pass_v1; python 3.13.5, mlx 0.32.5, numpy 2.5.5, tiktoken 0.14.0.
- STEP4 PROBE OK: deterministic (text and word times identical on repeat), word times sane, budget kept
  (221/223 tokens, 56 of 209 names, active names first). Median decode 4.55 s, model load 25.6 s;
  ~1.8 h for 1,400 decodes. Engineering check only: on this synthetic audio the unprompted pass wrote
  "Forest County", "Summerall", "Tanjipahoa", and both prompted passes wrote the prompted spellings.
- `lists` preview ran with the earlier accumulate_60m definition (superseded below); must be rerun.

## 2026-12-01 — ChatGPT audit of ZIP (21): corrections (no broadcast output exists)
1. Edge rule replaced by a FIXED eligibility zone [1 s, 29 s) for reference and hypothesis: policy-invariant reference
   denominator, ref = matched + missed exactly; strict no-edge-rule counts reported as sensitivity.
2. `freeze` now requires and checks: all reference v1 files and their export hashes, export from this sample plan,
   reference windows == plan tier-1 windows, sample_meta.json, source audio present for every sampled recording,
   clock alignment unchanged.
3. Freeze/run/score refuse unless the engine provenance equals the probe's and every package in
   requirements-step4-lock.txt is installed at its locked version.
4. `score` requires the freeze, the runs' freeze hash, no failed decoder checks and exactly one result per policy and
   window; a per-policy x window table keeps zero-mention windows.
5. Every decoding result is checked (words joined == text, word times valid); failures recorded, score refuses.
6. Policy semantics documented precisely. Found while doing this (Claude): the runner's accumulate_60m used "active
   at any minute in 60 min", not Step 2's "every name in every product issued in 60 min"; the runner now takes
   every list from replay.policy_lists (the Step 2 definitions the sample was built from) and refuses other settings.
7. Metric described as reference-relative, lexicon-detected unsupported occurrences; vocabulary false positives
   (White, Union, ...) acknowledged; capitalization sensitivity reported next to primary outcomes.
8. Delay/alignment rollouts not run (time); instead pre-specified warning-data flags (delay 0/2 min; clock ± alignment
   uncertainty) and P1/S1 repeated on unflagged windows.
- Tests: 133 passed.

## 2026-12-01 ~02:30 — `lists` preview (Step 2 definitions) on PS's Mac; ChatGPT audit of ZIP (22)
- 120 tier-1 windows: active_only median 19 names (max 47, never truncated); accumulate_60m median 47 (max 89,
  truncated 41/120); recency_15m median 30 (truncated 6); delayed_5m median 18; delayed_15m median 16 (empty in
  9/120). History candidates present in 120/120. Timing flags: delay-sensitive 53/120, alignment-sensitive 35/120.
- ChatGPT: 133/133; approved the lists preview; requested final safeguards (all done in ZIP 23):
  1. `audio-check`: cut all 670 windows once, format check (16 kHz mono 16-bit, exactly 480,000 samples), hash written
     after each cut; each tier-1 window must match the annotated Step 3 clip (correlation >= 0.99, +-1 ms). Required
     by `freeze`.
  2. gate1/step3.py (and the new gate1/step5.py) in FROZEN_CODE; delivery_delay_min = 1.0 enforced; gazetteer checked
     against the reference v1 export hash.
  3. Denominator: 28 eligible s per window (primary), 30 s (strict).
  4. Uncertain-reference bounds implemented (`unc_absent_*`, `unc_present_*`); Step 5 analysis code written now so it
     is frozen before any output: HT weighting, zone-size combination, paired recording-stratified 5-min block
     bootstrap (10,000, seed 20261201), all variants, S2 both allocations.
  5. Probe now applies words_check to the real decoding results and stores the words; env check requires it, so the
     probe is rerun once.
- Tests: 138 passed.

## 2026-12-01 ~02:40 — probe rerun and audio check on PS's Mac; ChatGPT audit of ZIP (23)
- 138 tests; STEP4 PROBE OK incl. words_match_text on the real decoding results (median 4.58 s/decode); VERIFY OK;
  AUDIO CHECK OK: 670 windows cut (16 kHz mono, 30 s), 120/120 tier-1 windows match their annotated clips
  (min correlation 0.99937), 0 failures.
- ChatGPT corrections (ZIP 24):
  1. match_score: the window must be exactly 480,000 samples and the clip segment within 16 samples, else 0
     (ChatGPT reproduced a half-length signal scoring 1.0). Clips must match clip_audio_sha256.json; the audio check
     records source-audio and clip-record hashes and freeze refuses on any difference. Audio check must be rerun.
  2. Timing subset is now a domain estimator (full design sample kept; flagged windows contribute zero), so the
     unflagged population is estimated from the sample instead of assuming the whole zone.
  3. S2 contrast bounds [L_history − U_active, U_history − L_active]; same-allocation differences labelled scenarios.
  4. Unique-entity secondary analysis implemented (uniq_* columns, `unique_entities` variant); uncertain
     absent/present described as scenarios, not bounds.
- Tests: 138 passed.

## 2026-12-01 ~10:40 — ZIP (24) approved by ChatGPT; fresh audio check on PS's Mac
- ChatGPT: 138/138, all four corrections approved; asked for one operational safeguard (no code change): move
  data/step4/audio, audio_sha256.json and audio_check.json to a backup and rerun audio-check from scratch.
- PS's Mac: 138 passed; old window audio moved to ../step4_audio_backup.*; fresh `audio-check`: 670 windows cut
  (16 kHz mono 30 s), 120/120 tier-1 windows match their annotated clips (min correlation 0.99937), 0 failures,
  AUDIO CHECK OK. Both reviewers agree: freeze, then run.

## 2026-12-01 ~10:45–13:45 — FREEZE, RUN, SCORE, ANALYZE (PS's Mac)
- freeze: 34 inputs, data/step4/freeze.json sha256 b74e3907c19e41dcab1efb14d61ef2ad8b609b5733fd5caa7e434c57adf58c04
- run: 1,304 new decodes + 86 cached = 1,390, 185.4 min, no decoder-check failures; runs/manifest.json sha256
  c163f24fa65a44fa075fa7b5326de25faf6f87c395078733dcc85572a0f9de56
- score: vocabulary 3,473 names; 840 policy-window rows (120 x 7)
- analyze (frozen estimators, 10,000 block-bootstrap replicates; R 80 windows, zone sample 55):
  P1 history_aware − active_only (R): unsupported/h +161.3 [−70.3, 451.4]; recall −0.013 [−0.121, 0.092]
  R0 active_only − none (R): unsupported/h +23.1 [−39.9, 132.0]; recall −0.167 [−0.309, −0.042]
  S1 accumulate_60m − active_only (zone): unsupported/h +24.6 [−12.0, 67.3]; recall −0.190 [−0.335, −0.069]
  S1 delayed_5m: +9.7 [−10.1, 38.6], recall −0.001 [−0.079, 0.088]; delayed_15m: +0.8 [−4.5, 9.0], recall +0.058
  [−0.046, 0.186]
  Unique entities P1: unsupported/h −6.4 [−27.2, 14.3]; strict / no-capitalization / uncertain scenarios agree in
  direction with primary; timing-unflagged P1 +281.9 [−32.6, 747.7].
- Not a pre-specified contrast (descriptive only): recency_15m raw unsupported in E windows 114 (98 prompted) vs
  active_only 4.
- POST-HOC (after seeing results): tools/diagnose_step4.py — aggregate check for degenerate outputs (token budget,
  compression ratio, name loops) as a candidate mechanism for the recall drop under prompting. Exploratory only.

## 2026-12-01 ~14:00 — post-hoc diagnostic (PS's Mac) and extension proposal
- tools/diagnose_step4.py (aggregates only): words/window none 84.7, active_only 53.0, accumulate 35.7, recency 40.2,
  delayed_5m 50.7, delayed_15m 52.0, history 49.4. Avg log-prob < −1: none 0/120, active 49/120, accumulate 64,
  recency 60, history 50. Token-budget hits: none 18/120 (dense speech), active 9. CR > 2.4: none 5, active 9,
  accumulate 20, history 13. Of 43 windows where active_only matched fewer names than none, 38 had a shorter output
  and 5 a degenerate one. Unsupported in non-degenerate windows (descriptive): history 28 of 220, recency 26 of 234,
  accumulate 29 of 137.
- Reading: the recall loss looks like DELETION (prompted Whisper writes less), not repetition loops; insertions are
  concentrated in a few degenerate windows. My earlier loop guess for the recall loss is not supported.
- Extension written (not run): docs/EXTENSION_PROTOCOL.md, run_ext.py (E1 mechanism; E2 standard mlx transcribe
  with fallbacks, none + active_only, 240 calls; E3 irrelevant length-matched names, 120 calls; E4 gates G1/G2, no new
  inference). Awaiting ChatGPT audit; `protocol-freeze` before any inference.

## 2026-12-01 ~16:00 — E1 on the Mac; extension protocol revision 2 (not frozen, nothing run)
- E1 `mech` (PS's Mac, aggregates only): median word ratio to none: active 0.95, accumulate 0.05, recency 0.07,
  delayed_5m 0.89, delayed_15m 0.87, history 0.89. Stops >= 5 s early: active 9, accumulate 23, history 15. Gap >= 5 s:
  none 5, active 50, accumulate 78. Top-10% share of unsupported: none 0.53, active 0.79, accumulate 0.99, history
  0.95. Recall none / active by recording: WHLT 0.676 / 0.524, WKRN p1 0.738 / 0.571, WKRN p2 0.574 / 0.340.
- ChatGPT audit of revision 1 (141/141 tests): E1 approved; 8 revisions requested. Revision 2 implements them:
  E1 relabelled (consecutive prompted entities) + literal contiguous list-copy check + Parakeet coverage proxy
  (replaces the optional human audit E7: no new annotation); E2a adds accumulate_60m (360 calls) and is called a
  decoder robustness comparison, with `std-probe` on synthetic audio first; E2b single-pass + Whisper fallback only
  (reuses the frozen output where t = 0 passes Whisper's rule; t = 0 must reproduce the frozen text); E3 unique,
  name- and token-matched "geographically mismatched proxies"; E4 discloses the d2 min-segment log-prob and reports
  calls vs attempts; E5 dosage 5/10/20; E6 one fixed sentence format; safeguards (score-file hashes, exact 120-window
  coverage, NOT RUN listing, per-run decode counts).
- Tests: 145 passed (docs/test_output_2026-12-01g.txt). Not frozen; no broadcast inference until both reviewers agree.

## 2026-12-01 ~14:15 — E1 rev. 2 + std-probe on the Mac; extension protocol revision 3 (not frozen)
- E1 rev. 2 (aggregates): contiguous list copy >= 3: active 0, accumulate 3, others 0 (literal list copying is
  rare). Gap >= 5 s (now including leading/trailing silence): none 28, active 58, accumulate 90. Independent-ASR
  coverage proxy (Parakeet onsets with no Whisper word within 0.5 s; 120/120 windows had a cache; provenance not yet
  verified in this run): none 1636/11750 = 0.139, active 0.437, accumulate 0.636, recency 0.565, delayed_5m 0.463,
  delayed_15m 0.458, history 0.506. Proxy only, not verified deletions.
- std-probe rev. 2 passed but its "prompt" case was wrong (my error): it joined all 209 probe names without the
  223-token builder, and Whisper keeps only the LAST 223 prompt tokens, so the real names were cut and only
  "Testville" names remained (hence "Forest County"/"Summerall" in that output). The broadcast runs were not
  affected: every frozen prompt went through the budgeted builder. Fixed in rev. 3: std-probe uses the frozen probe's
  prompts and requires the fallback decoder to reproduce the frozen probe output exactly.
- ChatGPT audit of rev. 2 (145/145): approved E1–E6 scope; E7 omitted; reuse of identical deterministic outputs
  approved; asked for accumulate_60m in E2b, E3 budget/uniqueness enforcement, Parakeet provenance checks and paired
  DiD contrasts. All implemented in rev. 3. Tests: 145 passed (docs/test_output_2026-12-01h.txt).

## 2026-12-01 ~14:20–15:25 — extension frozen, E2a stopped on 2 check failures, Amendment 1 (not yet re-frozen)
- Mac rev-3 checks passed (145 tests; Parakeet provenance 120/120; fallback decoder reproduces the frozen probe in 1
  attempt; EXT PROBE OK). Extension freeze: ext_freeze.json sha256
  202f45eb5d867a6afcae353956d8e555d671918fea2e9f18ea7a84f10544e39e.
- E2a none_d2: 120 decodes, 2 word/text check failures; user stopped the chain (active_only_d2 partial, cached). No
  scoring or analysis ran; no E2a outcome seen.
- Structure-only diagnosis (tools/diagnose_ext_checks.py, incl. identical re-decode of the 2 windows): transcribe()
  continued past the end of the 30 s audio at temperature 1.0 — zero-length segments with NaN log-prob and, in one
  window, segments starting at 58–59 s with text but no words. Word times valid. Details in
  docs/EXTENSION_PROTOCOL.md, Amendment 1.
- Amendment 1 written before any E2a outcome: exclude segments beyond the audio (reported), per-segment word/text
  check, NaN log-prob -> -99, stop the chain on any check failure. Agreed by ChatGPT: pending.
- ~15:35: Amendment 1 tested on the 2 failing windows only: both still fail. Every failing segment is a temperature-1.0
  segment at 29.5–30 s whose words belong to the neighbouring segment (off-by-one after zero-length segments); no
  t = 0 segment fails. Amendment 2 (docs/EXTENSION_PROTOCOL.md): tolerate and report disagreement only in t > 0
  segments, primary scoring unchanged (words as returned), pre-specified sensitivity dropping those words. Pending:
  re-test on the 2 windows, then ChatGPT agreement, re-freeze.

## 2026-12-01 (later) — Amendment 2 re-freeze, E2a discontinued, NaN sensitivity, remaining extensions completed
- Amendment 2 accepted by both reviewers; extension re-frozen: ext_freeze.json sha256
  ad56da62182bc2a83230b9dcadbeeb5bfd332f7b6d202a1f1970c96861e20a36 (supersedes 202f45eb…). Freeze hash re-checked
  unchanged after archiving.
- E2a attempt 2 stopped on 3 check failures, this time in t = 0 segments (NaN log-prob; "!" segment). Decision agreed
  by both reviewers: E2a ATTEMPTED AND DISCONTINUED due to integrity failures; no Amendment 3 (forking paths). Outputs
  archived (attempt 1: ext/superseded_A1/; attempt 2: ext/superseded_A2_runs/ incl. run_log_attempt2.txt).
  Note: docs/EXTENSION_DECISION_E2a.md.
- Post-hoc NaN sensitivity of the frozen primary contrasts (tools/nan_sensitivity.py v2): originals equal the frozen
  results for all 5 contrasts. R0 recall robust (−0.167 → −0.153 paired); R0 unsupported/h reverses sign (+23.1 →
  −26.1 [−52.5, −1.9]) because the excluded windows hold 30 vs 2 unweighted unsupported names (active_only vs none).
  Exclusion by decoder behaviour may introduce selection bias; reported as robustness, not replacement.
- Remaining extensions run on freeze ad56da62: irrelevant, fallback (none/active_only/accumulate_60m), dosage
  (5/10/20), format (nl); all 120/120 rows, 0 check failures; analyze completed (E2a d2 listed NOT RUN).
- Read-only extension NaN sensitivity written (tools/nan_sensitivity_ext.py; gates non-finite if either source decode
  is; DiD uses the union over its 4 policies; asserts originals equal ext results). Tests: 148 passed
  (docs/test_output_2026-12-01k.txt). Mac run: pending.

## 2026-12-01 ~19:30 — overnight extension proposed (E7–E9), not frozen, nothing decoded
- ChatGPT proposed a final overnight extension: E7 FP32, E8 compute-matched mitigation baselines, E9 second model,
  E10 neutral prompts (optional). Claude's revision: docs/OVERNIGHT_PROTOCOL.md + run_overnight.py.
  - E7 casts the stored float16 weights losslessly to float32. mlx_whisper.load_model(dtype=float32) alone keeps the
    float16 weights (mixed precision); this is shown on a tiny model in tests/test_overnight.py.
  - E8 keeps G2's unprompted member and rule and replaces only the prompted candidate by seeded unprompted samples
    (T = 0.2–0.8); comparisons are candidate-matched (k = 2) and pass-matched (k = 4).
  - E9: large-v3-turbo, described as a same-family replication.
  - E10: not run by design.
- Tests: 156 passed with real MLX 0.32.5 (CPU, Linux) including tiny-model dtype/determinism/probe tests
  (docs/test_output_2026-12-01l.txt). Pending: Mac tests, lock-turbo, probe, ChatGPT review, freeze, run.
- ~20:00 ChatGPT audit of the overnight proposal (154 passed, 2 MLX tests skipped there): E7/E9 approved, E10 drop
  accepted, six corrections requested. Revision 2 implemented: E8 tie-matched rule Lt and its sensitivity contrasts;
  wording "reduces, does not remove" the compute confound (G2_fb 3.458 vs e8_L4 4.075 passes/window); passes also on
  R windows (unweighted and 1/π-weighted); E7 memory rule fails closed; stage-local vs global failures (global =
  any frozen input / audio / run file changed -> abort), final stage statuses never retried, only complete stages
  analysed; 10 h decoding budget from the first run start; overnight freeze verifies ext_freeze = ad56da62 and its
  contents and binds the extension score files. Tests: 159 passed with MLX (docs/test_output_2026-12-01m.txt).

## 2026-12-01 ~20:10 — extension NaN sensitivity (Mac) and overnight probe OK; revision 2 approved by ChatGPT
- tools/nan_sensitivity_ext.py on the Mac: all originals equal ext results. Notable under paired non-finite
  exclusion: G2_fb − none_fb recall robust (+0.088 [0.028, 0.145]); fallback effect 0.150 -> 0.103 [−0.015, 0.236]
  and the E2b prompting-penalty DiD 0.125 -> 0.074 [−0.032, 0.204] become inconclusive; X1fs −0.244 -> −0.155
  [−0.384, 0.096] (29/55 excluded); E3 active − irrelevant 0.089 [−0.019, 0.199] -> 0.140 [0.057, 0.238].
  Non-finite final outputs are MORE frequent under fallback (active_only 8 -> active_only_fb 30; accumulate 13 -> 55):
  a NaN log-prob never triggers a retry, so the ladder stops on numerically invalid attempts.
- Overnight: 159 tests passed on the Mac (MLX). Turbo pinned: mlx-community/whisper-large-v3-turbo@a4aaeec0636e…
  Probe OK, all stages feasible: v3 fp16 path reproduces the frozen probe, 3 windows × 2 policies and the fallback
  probe; seeded sampling deterministic; v3 stored weights float16 (1258 tensors), after the cast all float32, encoder
  and decoder outputs float32; peak memory fp16 3.86 GB, fp32 7.22 GB, turbo 2.15 GB; s/decode on the probe clip
  4.67 / 8.15 / 2.44; rough total ~2.1 h. Pending: ChatGPT check of the probe, protocol-freeze, run.

## 2026-12-01 20:10 – 2026-12-02 00:20 — overnight E7–E9 run (Mac), frozen protocol
- Overnight freeze: data/step4/overnight/overnight_freeze.json sha256
  621e22ed45020da25550930a65c71bda7170145eecae4adae17bf1932e69eb21 (after ChatGPT confirmed the probe).
- All stages complete, 0 check failures, no abort, well inside the 10 h budget: E7 2.10 h (360 fp32 decodes),
  E8 1.50 h (480 samples + 10-window timing subset), E9 0.54 h (360 turbo d0 + 25 fallback decodes).
- Timing subset: 4/10 windows did NOT reproduce a stored output on fresh decoding (which comparison: pending a
  read-only check of timing_subset.json). Reported, did not stop the run (protocol).
- H7a falsified: non-finite avg log-prob windows under float32 — none 8, active_only 8, accumulate_60m 14 (fp16: 7,
  8, 13). fp16 overflow is not the sole cause of the non-finite confidence.
- E7 primaries: P7a recall −0.109 [−0.239, 0.0004]; DiD7a +0.058 [0.0044, 0.134]. By the pre-specified rule:
  "precision-dependent" (borderline). Pre-specified decomposition: fp32_active − active +0.008 [0, 0.021],
  fp32_none − none −0.050 [−0.117, 0]; the DiD comes from the unprompted baseline. Non-finite exclusion:
  P7a −0.130 [−0.275, −0.011], DiD7a 0.024 [0, 0.058]. Stale list unchanged (P7b −0.195 [−0.340, −0.073]).
- E8 primaries: G2_fb − e8_L2 +0.062 [0.0035, 0.116]; G2_fb − e8_L4 +0.070 [−0.0004, 0.143] -> by the rule
  "not distinguishable" (borderline). Tie-matched Lt2 +0.071 [0.008, 0.128], Lt4 = L4. Exclusion: all > 0.
  Other rules P4 +0.100 [0.032, 0.173], C4 +0.079 [0.025, 0.133]. Unsupported/h differences all CI ∋ 0.
- E9 primary: P9a turbo_active − turbo_none −0.059 [−0.170, 0.054] (not replicated). Turbo stale list −0.038
  [−0.120, 0.035]; turbo mitigation G2_fb − none_fb +0.104 [0.044, 0.165]. Turbo prompted unsupported/h point
  estimates large (active 189, accumulate 394 vs none 84; CIs wide).

## 2026-12-02 ~00:45 — ChatGPT flags mlx-examples issue #1463 / PR #1454; decoder defects confirmed in 0.4.3 source
- Verified in the installed mlx-whisper 0.4.3 source (decoding.py, ApplyTimestampRules.apply) and against
  openai-whisper 20250625 (downloaded sdist):
  A. the "timestamps shouldn't decrease" bound uses token positions, not values (empty slice -> never applied);
  B. the timestamp-vs-text decision uses unmasked logits; after a closed timestamp pair it can mask every token
     (row all -inf -> NaN log-softmax, greedy argmax token 0 = "!"), matching our symptoms (NaN avg log-prob, "!").
- tools/ts_rules.py: variants orig/A/B/AB; tests/test_ts_rules.py: orig == 0.4.3 exactly; AB == a line-by-line NumPy
  port of the OpenAI reference on random cases; both defects reproduced synthetically; instrumentation is neutral.
  164 tests passed with MLX (docs/test_output_2026-12-02a.txt).
- tools/diag_timestamp_rules.py (diagnostic, structure only): timing-subset breakdown + instrumented re-decode of the
  frozen fp16 non-finite (window, policy) pairs under orig/A/B/AB. Not run yet. A full corrected-decoder experiment
  (E10) is NOT designed/frozen yet; depends on the diagnostic and both reviewers.

## 2026-12-02 ~01:00 — decoder diagnostic (Mac) and the E10 pipeline proposal
- tools/diag_timestamp_rules.py on the Mac (164 tests passed):
  - Timing subset: greedy none 10/10 and none_fb 10/10 reproduce; the 4 non-reproductions are all active_only_fb
    (sampled fallback; fresh vs stored attempts differ; 3/4 stored outputs non-finite).
  - 28 frozen fp16 non-finite (window, policy) pairs (none 7, active 8, accumulate 13): orig rules reproduce all 28
    texts; first failure = all-masked logit row in 28/28, after a closed timestamp pair in 18/28 (else at step 1);
    NaN logits before the filter in 0/28. Fix B alone: 0/28 non-finite; fix A alone: 27/28; A+B: 0/28.
- Unified pipeline proposed (run_e10.py, docs/E10_PROTOCOL.md): gate P -> E10a (A+B corrected single pass, 3 policies)
  -> E10b (corrected fallback + G2 + reproducibility subset) -> E11 (non-finite-aware retry, only if non-finite
  remains) -> E10c (B-only); E12 not run by design; 7.5 h decode budget. Tests: 168 passed with MLX
  (docs/test_output_2026-12-02b.txt). Not frozen; awaiting both reviewers.
- ~01:30 ChatGPT review of the E10 pipeline (160 passed, 4 MLX tests skipped there): design approved with 5
  amendments, all implemented in revision 2: dependencies by completed status (+ failure-path tests); H10d reports
  sampled-retry windows and is "not testable" if none; earlier overnight/extension run files re-hashed against their
  manifests at freeze and before each stage; B-only and AB-vs-B stale-list contrasts; E10d = E8 L2/L4 (+Lt, P, C)
  repeated under the AB decoder (same temperatures and seeds, runs regardless of E10b's result). Tests: 171 passed
  with MLX (docs/test_output_2026-12-02c.txt).

## 2026-12-02 01:25–04:27 — E10 pipeline run (Mac), frozen protocol
- E10 freeze: data/step4/e10/e10_freeze.json sha256 43f87a0f7eb00641b555dd92243a4661da67c75e8bec9a56ad88fe78e88ba90f
  (after ChatGPT approval). 171 tests passed. Gate P passed (all 10 checks).
- E10a 0.88 h, E10b 0.37 h, E11 not run (pre-specified: no non-finite output remains), E10c 0.81 h, E10d 0.97 h;
  0 check failures; E12 not run by design.
- H10a supported: 0 non-finite windows in all AB and B runs (original: 7/8/13).
- H10b: P10a −0.105 [−0.255, 0.028]; DiD10a +0.062 [−0.005, 0.137] -> "inconclusive" (literal rule). Exclusion
  sensitivity: DiD10a +0.073 [0.015, 0.144]. Decomposition: ab − original +0.0085 (none), +0.071 [0.007, 0.144]
  (active), +0.079 [0.026, 0.135] (stale). Fix B only: b_active − b_none −0.167 [−0.309, −0.044] (= original R0);
  fix A effect: active +0.062 [−0.012, 0.142], none 0, stale +0.0995 [0.033, 0.169].
- Stale list persists: P10b −0.273 [−0.451, −0.110]; DiD10b −0.083 [−0.222, 0.021].
- H10c supported: gate_g2_fb_ab − ab_none_fb +0.083 [0.031, 0.135]; vs original G2 +0.0085 (CI ∋ 0).
- H10d: 10/10 greedy and 10/10 fallback reproduce; 4 windows needed a sampled retry, 4/4 reproduce.
- E10d: G2_fb_ab − ab_e8_L2 +0.083 [0.033, 0.130]; − ab_e8_L4 +0.075 [0.018, 0.137] -> both meet E8's rule;
  Lt2 +0.066 [0.011, 0.121], Lt4 +0.066 [0.004, 0.133], P4 +0.083, C4 +0.087 (all CI > 0); compute alone ≈ 0.
  Costs: passes/window G2_fb_ab 3.175 vs L4 4.10; recorded decode s/window ≈ 23.1 vs ≈ 38.1.

## 2026-12-02 ~10:00 — evidence package tools; E13 (fusion) proposed by ChatGPT, not adopted by Claude
- ChatGPT's E10 review agreed the literal classifications and added: report the unsupported/h increase of the
  corrected single-pass prompted policies (active +27.5 [2.9, 76.3], stale +81.1 [4.6, 231.5] per hour).
- tools/build_evidence.py (read-only): verifies the whole freeze chain (Step 4 -> ext ad56da62 -> overnight 621e22ed
  -> E10 43f87a0f) and every run file against its manifest, then writes data/step4/evidence/evidence_registry.json/.md
  (all contrasts and levels with source sha256 + 18 key numbers). tools/make_figures.py: F1–F5 (aggregates only;
  validated palette; FP32 shown by texture). Tests: 172 passed with MLX + matplotlib
  (docs/test_output_2026-12-02d.txt).
- E13 (transcript fusion toward 90% recall) proposed by ChatGPT; Claude recommends not running it as an evaluated
  method on these 120 windows (target-driven post-hoc design, no held-out data, insertion risk). Pending decision.
- ~10:10 Decision (both reviewers): new method development ends. E13a approved (read-only oracle headroom); E13b–d
  (fusion) and E14 (learned context-reliability prediction) recorded as future work needing new outbreaks and
  annotation. Evidence tools amended per ChatGPT: Step 4 run files re-hashed individually; E10 freeze checked against
  the recorded 43f87a0f…; every E10 level re-estimated from the saved E10 scores and required to equal results.json;
  model passes design-weighted (1/π) on R for every policy (F3 uses them); "unsupported" labelled as
  reference-relative unsupported mentions. tools/e13a_oracle.py added. Tests: 173 passed with MLX + matplotlib
  (docs/test_output_2026-12-02e.txt).
- ~10:45 ChatGPT approved evidence tools rev 2 (its 2 integration tests passed) and asked for: an independent
  recomputation of the key contrasts (not only levels), a per-outbreak G2 breakdown, and rule-selected examples.
  Rev 3: build_evidence recomputes all 18 key contrasts from the saved scores of their own analysis with independent
  definitions (KEYDEF) and requires agreement within rounding (≤ 1.5e-4); tools/g2_breakdown.py: corrected G2 vs
  corrected fallback per outbreak (recording date; domain estimates, same replicates; descriptive) + examples chosen
  by a fixed rule (3 largest gains, 3 largest losses, 3 most unsupported), entity level only, written to
  evidence/local_only/ (never uploaded). Tests: 173 passed with MLX + matplotlib (docs/test_output_2026-12-02f.txt).

## 2026-12-02 ~16:30 — final validation round implemented (E15, E16, E18 pipeline; E17 read-only); not frozen
- Both reviewers approved the designs with ChatGPT's safeguards (15:29). run_final.py + docs/FINAL_PROTOCOL.md:
  gate (v3 AB reproduces 2 E10 outputs; turbo A0B0 reproduces 3 overnight turbo outputs; turbo AB deterministic) ->
  E15 corrected turbo (d0 x3, fallback x2, samples x3; G2 unchanged) -> E16 stale vs matched distractors (delivered-
  token checks, frozen matching rule, eligible/well-matched sensitivity) -> E18 latency (20 fixed R windows, warm,
  uncached, synchronized, rotated order, 2 reps; load timed separately) -> analysis. 6 h budget; E18 depends on E15.
- tools/e17_blind.py: 20 blind-audit windows scored against blind rows and final rows with the same scorer; the
  final-reference route must reproduce E10's saved scores; directions + pooled counts only.
- E13a wording narrowed to "oracle ceiling for per-entity candidate selection" (ChatGPT).
- Tests: 177 passed with MLX + matplotlib (docs/test_output_2026-12-02g.txt); 169 passed + 4 skipped without MLX.
- ~17:00 ChatGPT implementation review of the final round (its suite: 168 + 7 targeted passed; MLX unverified there):
  six amendments, all implemented (revision 2): E16 primary domain = well-matched eligible zone windows (support
  rule: < 10 windows -> inconclusive, criteria never relaxed), wider domains secondary; token-level active prefix
  enforced (verified with the real Whisper tokenizer), builder vs decoder truncation separated, construction failure =
  E16 stage failure (E16ConstructionError); E17 fails closed (blind_meta hash required and matching, exactly 20
  distinct windows, every final-reference comparison must exist); E18 windows recording-stratified (largest
  remainder by tier-1 R counts, seed 20261203), text vs words+timestamps reproduction, model-load label; E18 and
  decoding costs reported only for completed stages; evidence registry extended (final round + E17; K19–K21; pending
  vs not-estimable). Tests: 179 passed with MLX (docs/test_output_2026-12-02h.txt); 171 + 4 skipped without MLX.

## 2026-12-02 15:59–18:10 — final round run (Mac), frozen protocol
- Final freeze: data/step4/final/final_freeze.json sha256
  def62351234180adb2c2cf04eabb2a1341c0389a78e9c62c31d87944afbe10aa. 179 tests passed. Gate 8/8 passed.
- E15 0.90 h, E16 0.31 h, E18 0.93 h; 0 check failures; no non-finite outputs.
- E15 (corrected turbo): G2 − none_fb +0.1087 [0.0493, 0.1681] (G2 0.862 vs 0.753); vs L2 +0.1128 [0.051, 0.175];
  vs L4 +0.0792 [0.028, 0.128]; Lt2/Lt4 +0.100/+0.071 (CI > 0); turbo vs v3 G2 +0.017 [−0.027, 0.060]; turbo stale
  list −0.033 [−0.116, 0.040] (not replicated); turbo active − none −0.063 [−0.175, 0.050]. Passes (R, weighted):
  turbo G2 2.45, L4 4.0.
- E16: 120 eligible, 117 well matched (max |Δtokens| 7; 3 retained-count mismatches); primary domain 54 windows,
  190 reference occurrences. Stale − distractors +0.0115 [−0.156, 0.155]; distractors − active −0.284 [−0.416,
  −0.149] -> "consistent with generic overload, but a stale-specific effect cannot be excluded" (no equivalence).
- E18 (20 stratified windows: WHLT 9, p1 4, p2 7; Apple M3 16 GB, AC power, MLX 0.32.5): median / p90 / max s per
  30-s window — v3 single 12.2/16.0/35.2, fallback 11.8/16.5/24.2, G2 26.9/53.2/67.7 (RTF 0.90); turbo single
  5.4/11.6/17.1, fallback 5.4/7.1/13.2, G2 11.6/16.5/30.7 (RTF 0.39). 240/240 trials reproduce text and word
  timestamps. Load (incl. checksum): v3 2.1 s, turbo 0.97 s.
- E17 (run before the freeze): blind reference had 0 scorable occurrences (final 37) -> all directions undefined;
  the tool wrongly printed "same sign False". NOT ESTIMABLE as run. Diagnostic tools/e17_diag.py written (structure
  only); e17_blind.py now reports undefined signs as null and never overwrites an output. Original output preserved.

## 2026-12-02 18:20 — E17 diagnostic (structure only) and the final post-hoc annotation-quality analysis
- tools/e17_diag.py (Mac): blind file 85 rows, all in the 20 audit clips; type "other" 85/85; canonical_name 0/85;
  status/source/review_action empty; confidence clear 83 / uncertain 2; onsets inside 79 / near edge 6 (final rows
  83 / 7). Conversion outcome: non-primary type 85/85. Final rows in these windows: 90 (other 45, place 37, county 4,
  road 3, region 1); sources containing "blind" 79/90. Cause: the blind pass never typed or linked names (done at
  adjudication). Onset, clip-ID and confidence/status causes ruled out. E17 as run: NOT ESTIMABLE (output preserved).
- Both reviewers agreed a final read-only analysis, frozen before scoring in docs/E17_N1_PROTOCOL.md:
  A blind-pass provenance coverage (principal; not independent recall/accuracy) and B N1 reference-independent
  typing (exact Census-2020 / NWS-name match; supplementary; descriptive; <10 scorable occurrences = insufficient
  support; no tuning or alternatives after results). tools/e17_n1.py -> evidence/e17_blind_n1.json.
  e17_blind.py refactored into shared prepare/compare/agreement (output identical to the original tool on the
  harness except same_sign null where undefined). build_evidence reports E17 as NOT ESTIMABLE and adds A/B.
  Tests: 173 passed, 4 skipped (no MLX). Experimentation closes after this analysis.

## 2026-12-02 ~19:10 — close-out run (Mac; read-only; no decoding, no annotation)
- Tests: 181 passed (with MLX). Output logged to data/step4/evidence/closeout_log.txt.
- E17 A (blind-pass provenance coverage; not independent recall/accuracy): 31/37 eligible final-reference occurrences
  (83.8%) list the blind pass; assisted only 6; unrecorded 0.
- E17 B (N1; post-hoc; descriptive; n = 20 windows; no CIs): 85 blind rows -> 28 typed primary (county 5, place 23),
  57 no exact match; 27 inside the zone, 1 edge/boundary; 0 removed by don't-care propagation; 27 scorable (final 37).
  Entity-window pairs: both 19, only N1 3, only final 9 (disagreements, not error rates). All six contrasts have the
  same sign under N1 and the final reference (weighted, audit subset): current − none +7.5 vs +19.0 pp (original),
  +11.2 vs +21.6 (corrected); stale − current −33.6 vs −38.0 (original), −33.6 vs −27.3 (corrected); G2 − fallback
  +14.9 vs +13.6 (both decoders). Directions agree; magnitudes depend on the reference (the context gain is about
  halved under N1). The six contrasts share windows and are not independent checks.
- E13a reproduced: oracle − G2 +3.37 pp [1.04, 6.33]. G2 by outbreak (corrected): 2020-03-03 +5.1 pp [−2.1, 11.8];
  2020-04-19 +11.6 pp [4.3, 18.9].
- build_evidence: integrity OK (all five freezes, all run manifests incl. final); E10 levels re-estimate exactly;
  21/21 key contrasts recompute with max |deviation| 0.0; none pending / not estimable / missing. Figures F1–F5 written.
- EXPERIMENTATION CLOSED. Next: manuscript planning (report written by the user in their own words).
- Close-out approved by both reviewers (19:14). Reading agreed with three qualifications:
  (1) E17 scope: on the 20 audit windows, current − none is positive under both references (+19.0/+21.6 pp final),
      whereas the full R sample is negative (corrected −10.5 pp [−25.5, 2.8]); the audit subset is therefore not
      representative for that contrast, and E17 neither confirms nor refutes the main current-context result.
      It shows only that, within the subset, contrast signs do not depend on how the reference was built.
  (2) G2 by outbreak: positive point estimates in both; the 2020-03-03 interval includes 0 -> report a pooled effect
      that varies between outbreaks, not "improves in both".
  (3) Highest point estimate 86.21% (turbo G2) is not shown to exceed v3 G2 84.51% (+1.7 pp [−2.7, 6.0]); all recalls
      are reference-relative on 80 R windows, one annotator.

## 2026-12-02 ~19:45 — report figures and tables (presentation only; existing results; no decoding)
- Agreed with ChatGPT after checking the IMLO packet (≤10 double-spaced pages incl. figures/tables/AI note; judges read
  only the PDF): 4 figures + 2 tables. tools/make_pub_figures.py -> data/step4/evidence/pub/ (Fig1 framework + G2
  rule; Fig2 harms and G2 gains, v3 original/corrected + turbo corrected, R/zone and pre-specified/exploratory labels;
  Fig3 masking schematic + non-finite counts with the 28/28 qualified as original-FP16 (window, policy) pairs; Fig4
  recall and measured E18 latency, 30-s line labelled as a reference only; tables.md/.csv). Original F1–F5 untouched.
- build_evidence: adds source step4 (frozen analysis/results.json, read as written) and a "Pre-specified outcomes"
  section (P1 inconclusive, R0, S1 incl. delayed_5m/15m with CIs including 0 -> "no clear effect detected", not
  "harmless"); preamble now states R = 80 and zone = 55 windows. Tests: 175 passed, 4 skipped (no MLX).

## 2026-12-04 ~12:30 — research archive and handoff (no experiments; nothing in the project modified)
- tools/make_archive.py: rule-based shareable archive (code, tests, protocols, logs, freeze records, manifests,
  aggregate results, registry, figures); keeps local: audio/video, captions, decode outputs (machine transcripts),
  annotation working files, reference annotations (unless --include-reference), local_only, weights, secrets, caches;
  content scan drops data files with transcript-like fields; FREEZE_CODE_CHECK re-hashes code listed in every freeze
  record; manifest + SHA256SUMS; every member re-hashed after writing. tests/test_archive.py.
- docs/RESEARCH_HANDOFF.md (chronology, direction changes, claim–evidence table, manuscript strategy) and
  docs/EVIDENCE_MATRIX.md (every experiment incl. discontinued/not run). tools/check_matrix_numbers.py: all 99
  intervals in the matrix and 13 in the handoff found in the registry/log (checked against the uploaded registry).
- AI policy: public imlo.org/ai-policy (checked 2026-12-04) still says "a report written by AI" is not allowed; the
  author reports an organizer email revising it — text to be filed with the submission before any AI drafting.
- ~12:20 ChatGPT audit of the archive tools (its archive test passed) found that annotation/readalong/*.txt would be
  included. Fixed: annotation/ working files excluded (only .md kept), any readalong/.backups/backups/blind_records/
  transcripts/captions folder excluded, free-text .txt/.log outside docs/tests excluded unless a checksum/status/
  manifest/requirements/test-output name; 22 REQUIRED files (registry, all results.json, all freeze records,
  window_policy.csv, figure tools, Studio, handoff docs) must be present and included or the build stops; freeze-code
  mismatches printed and listed in ARCHIVE_README (--strict fails). Tests: real harness registry/results/freeze files
  pass the transcript filter; 178 passed, 4 skipped (no MLX). Handoff/matrix wording: "reduced coverage" (proxy), not
  verified deletions or a complete causal account. Author reports organizer authorization for AI-written manuscripts
  (email kept by the author; to be cited in the AI-use note).
- ~12:30 Archive built on the Mac (186 tests passed; 22/22 required; 13/13 freeze code hashes match; 2.8 MB, zip
  sha256 4ebf9e34f2bf…). Claude's audit of the uploaded archive: SHA256SUMS all OK; no prose-like text in any included
  data file; but over-exclusions found: ext/overnight/e10/final/e13a scores/window_policy.csv (their "words" column is
  a word COUNT), run/probe/closeout logs, the package lock file (false secret match) and public NWS text products;
  .DS_Store was included. Fixed in make_archive v3: text-column check looks at values (numeric = fine); logs included
  unless they contain prose-like runs of words; requirements files checked only for credentials in URLs; NWS products
  included as public data; cache* folders labelled as decode caches; OS metadata excluded. Tests 178 passed, 4 skipped.
