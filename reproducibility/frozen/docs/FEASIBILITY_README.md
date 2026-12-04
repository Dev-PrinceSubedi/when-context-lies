# Gate 1 feasibility pipeline

Project: *When External Evidence Expires: Temporal Reliability in Contextual Speech Recognition* (IMLO 2026).

This code answers one question before any real experiment: **can the main study be run at all?** It produces a
report with six checks, judged against thresholds you fix in advance. It does not produce scientific findings.

| Check | Question | Needs |
| --- | --- | --- |
| 1 Causal replay | Can every warning update be replayed from raw products, without the archive's final state? | Network (once) |
| 2 Context disagreement | How many minutes do the context policies actually differ, judged from the feed alone? | Warning data + broadcast time span |
| 3 Two-sided audio check | How many place names are really spoken in those windows, including ones Whisper misses? | Your blind labels |
| 4 Useful changes | Do the lists change Whisper's place names (corrections or insertions), not just its wording? | Whisper + labels |
| 5 Outbreaks | How many independent outbreak days? (6+ needed for a confirmatory test) | Labels |
| 6 Fair baseline | Does history-aware selection run from past output only? | Whisper |

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # core
pip install faster-whisper openai-whisper  # for the asr stage (GPU recommended; HPC is best)
# ffmpeg must be on PATH (Mac: brew install ffmpeg)
python -m pytest -q tests                # 30 tests on SYNTHETIC products (incl. ChatGPT's 6 adversarial tests)
cp config.example.yaml config.yaml
```

## Workflow (order matters)

1. **Get audio.** WHLT (Apr 19, 2020) and WKRN (Mar 2–3, 2020) links are in the data availability statement of
   Sherman-Morris & Ali (2024), *Weather, Climate, and Society* 16. Ask each station for research permission
   and record the reply. Convert to WAV and set `audio_path`. Never put audio in the submission ZIP.
2. **Add time anchors.** For each broadcast, read at least 3 on-screen clocks spread across the recording:
   `{media: "01:12:40", clock: "2020-04-19 17:05:00", tz: "America/Chicago"}`. The fit reports its uncertainty.
3. `python run_gate1.py fetch` downloads raw TOR/SVR/SVS products from IEM into `data/raw_products/`
   (cached; later runs need no network). Also download the independent event index CSV for the same dates
   and offices from https://mesonet.agron.iastate.edu/request/gis/watchwarn.phtml and set `vtec_index_csv`.
   It is used only to check that no raw product is missing; nothing from it enters a context list.
   That index holds each warning's FINAL state, so it cannot show a lost intermediate update. For the key
   broadcasts, also build `product_inventory_csv` (event_key, issue_utc, source) by reading each event's
   product list in the IEM VTEC browser. Check 1 can PASS only with both; otherwise it is PROVISIONAL.
4. `python run_gate1.py replay` writes `outputs/outbreaks/*/diagnostics.json` (check 1) and
   `outputs/broadcasts/*/windows.json`, `episodes.json`, `timeline.jsonl` (check 2).
5. **Edit `thresholds.yaml`, then `python run_gate1.py preregister`.** This freezes the thresholds with a
   timestamp and hash before you count anything.
6. `python run_gate1.py sample` draws random 30 s clips from the feed-selected windows and writes a blank
   `outputs/annotations.csv`.
7. **Label every clip by ear before running ASR.** Write every place-name OCCURRENCE you hear (`;`-separated;
   a town said twice is listed twice) and its role (`in_danger`, `safe` or `mention`), and fill `annotator`. Include clips where you hear none (leave names empty
   but fill `annotator`). Have a second person label 20% of clips for agreement.
8. `python run_gate1.py asr` runs Whisper under every policy (`--limit 5` for a quick test). It refuses to run
   until thresholds are pre-registered and every clip is labelled; it records a hash of the labels, and `score`
   flags any label edited afterwards. `--allow-unannotated` exists only for pipeline tests and is recorded.
9. `python run_gate1.py score` then `python run_gate1.py report` writes `outputs/gate1_report.md`.

## What the safeguards are

- **No hindsight in the warning feed.** IEM's VTEC event database stores each warning's latest state, so it is
  never read. Raw products are replayed in issue order; a product is usable at time *t* only if
  `issue + delivery_delay <= t`. A warning with no explicit expiry product ends at the end time it
  *declared at that moment*, and diagnostics record every such inference.
- **Windows chosen by the feed, not by results.** Clips are drawn uniformly at random from disagreement windows
  computed from the warning feed alone. Windows include every moment where history-aware selection *could*
  differ from active-only (active names plus all recently ended names), so the primary comparison is never
  excluded by the sampling.
- **Check 1 never passes by default.** FAIL if any outbreak has no data or any independent source shows a
  loss; PROVISIONAL until intermediate updates are matched against a per-product inventory; REVIEW while ETN
  gaps or long silences between updates remain unexplained; PASS only after all of that.
- **Check 4 tests the primary pair.** 4a: any policy changes verified place names (responsiveness). 4b:
  history-aware vs active-only on the same clips changes verified place names. Both are required.
- **ASR results are tied to their inputs.** Each row stores a fingerprint of the clip audio, history audio,
  timing, lists and model settings. Changed inputs under an old clip id are refused (`--discard-stale` archives
  and recomputes); `score` ignores mismatched rows and clips that were transcribed before labelling.
  `sample` will not overwrite labelled clips without `--force-resample`, which archives the old outputs.
- **Placeholder time anchors are rejected.** Every anchor needs a real `source`.
- **Blind labels.** Annotation happens before any ASR output is read; `asr` warns if labels are missing.
- **Fixed prompt budget, no padding.** Each list is cut in recency order to Whisper's 223-token prompt limit;
  token counts are saved for every call.
- **History-aware uses past audio only, as a proxy.** It keeps a recently ended name only if an independent
  no-context transcript of the previous 5 minutes contains it. This is not a sequential rollout of the
  history-aware system (which would condition on its own context-biased output); the main study must run that.
- **Occurrence-level scoring.** Repeated mentions count each time; longer names are matched first;
  substitutions are estimated per clip (exact substitutions need timestamped labels, planned for the main study).
- **Pre-registered thresholds.** The report uses the first frozen copy and flags later edits.

## Known limitations (state them in the report)

- Town names come from warning text by pattern matching ("Locations impacted include…", "will be near…",
  county names). Check `segments_without_names_frac` and read a few products by eye.
- Name counts per clip do not show which place a shelter instruction refers to; that needs timestamped,
  span-level labels (planned for the main study).
- Entity detection in ASR output matches a per-clip vocabulary; an unspoken name outside every list is not
  counted as an insertion. A gazetteer file (`gazetteer_file`) widens the vocabulary.
- ETN gaps can be legitimate (warnings outside the fetched dates). Check each one in the IEM VTEC browser and
  log it; if updates are truly missing, say so and do not fill them.
- Delayed feeds (5/15/30 min) are simulated stress tests, not measured station delays.
- Partial cancellations remove counties named in the cancelled segment; town lists come from the continuing
  segment. Unusual product formats may need parser fixes; add a test for each one you find.

## Files

`gate1/iem.py` fetch · `gate1/nwsparse.py` product parser · `gate1/replay.py` causal replay, policies, windows,
episodes, diagnostics · `gate1/align.py` anchors, sampling, clip extraction · `gate1/asr.py` Whisper conditions ·
`gate1/score.py` occurrence-level scoring · `gate1/crosscheck.py` independent completeness check ·
`gate1/report.py` pre-registration and report · `run_gate1.py` CLI ·
`EXPERIMENT_LOG.md` log template (IMLO asks for one).

## Step 3 — blind answer key (protocol v2)
```
python3 run_step3.py --config config.yaml sample     # already drawn: data/step3/private (seed 20261128)
python3 run_step3.py --config config.yaml clips --media WHLT_2020-04-19=/path/WHLT.m4a \
    --media WKRN_2020-03-03_p1=/path/P1.m4a --media WKRN_2020-03-03_p2=/path/P2.m4a
python3 run_step3.py --config config.yaml check      # after labelling; prints problems and minutes per clip
```
- `annotation/`: what the listener sees (clip IDs, label sheets, rules). `annotation/clips/` is audio and stays on the Mac.
- `data/step3/private/`: recording, time and stratum for each clip. Do not open it while labelling.
- Rules: `docs/ANNOTATION_RULES.md` (also copied into `annotation/`).

### Step 3 assisted review (transcript-first, human-verified)
```
python3 run_step3.py --config config.yaml blind                     # 5 practice + 20 audit clips = blind-first
python3 run_step3.py --config config.yaml gazetteer --counties 2020_Gaz_counties_national.zip \
    --places 2020_Gaz_place_national.zip --gnis <GNIS populated places file>
python3 run_step3.py --config config.yaml assist --max-tier 0       # 0 practice, 1 tier 1, 2 all
python3 run_step3.py --config config.yaml check
```
`data/step3/local/` (machine transcripts, release log) and `annotation/readalong/` stay on the Mac and are never zipped.
Post-ASR adjudication is pre-registered in `docs/ADJUDICATION_PROTOCOL.md`.

### Annotation Studio (one browser page)
```
python3 run_step3.py --config config.yaml assist --max-tier 1   # prepare transcripts for tier 1 first
python3 run_step3.py --config config.yaml studio                # opens http://127.0.0.1:8765
```
It is local only (127.0.0.1), uses no extra packages, and saves to the same CSVs with the same checks (backups in annotation/.backups/).
Don't edit the CSVs in Excel while the studio is open.
