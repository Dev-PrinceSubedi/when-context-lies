> **WITHDRAWN 2026-12-01 (logged deviation, made before any Whisper run on broadcast audio).** No further human
> listening is available, so no v2 is built. v1 is the only reference; see docs/STEP4_ANALYSIS_PLAN.md section 8.
> The text below is kept unchanged for the record.

# Post-ASR adjudication protocol — pre-registered 2026-11-28 (Claude + ChatGPT)

Written and hashed **before any Whisper run on broadcast audio**. Changing it later must be logged as a deviation.

## Reference versions
- **v1** is the human-verified, ASR-assisted answer key.
  - It is frozen before any Whisper run: its SHA-256, the gazetteer, the variant table, the sample plan, the blind-audit list and the release log are recorded in EXPERIMENT_LOG.
- **v2** is v1 plus the corrections from this adjudication. The same v2 is applied to every policy.
- **Primary estimates use v2. Every primary estimate is also reported on v1**, in the main text, not only an appendix.
- If a conclusion changes between v1 and v2 (the sign of Δ_ins or Δ_rec, or whether a CI excludes 0), this is reported prominently. It is investigated as a reference-quality concern.

## What gets frozen before adjudication
- v1.
- The outputs of all Whisper policies and settings, with SHA-256 hashes.
- This protocol and the pool-building code version.
- No prompts, settings or systems are tuned after the outputs have been inspected.

## The pool
All runs of all policies (including delays and sensitivity settings) are compared with v1 per scored window and entity, using count matching. The pool contains:
1. **Unsupported hypothesis mentions**, from any policy: a hypothesis count above the reference count.
2. **Reference mentions missed by every policy.**
3. **Random audits**, drawn by seed from the R windows that contribute no item to (1) or (2):
   - 10 windows with at least one reference mention (all policies agree with the key);
   - 10 windows with zero reference mentions and zero hypothesized mentions.

Items are deduplicated by (window, normalized entity). Reviewers never see which policy produced an item or how many policies produced it. The windows are shuffled.

## Procedure for each pooled window
1. **Blind listen first.** Play the whole clip without seeing any pooled name, and write every place name heard.
2. **Then reveal** the pooled names for that window (names only).
3. For each pooled name, decide: spoken (give the onset), not spoken, or uncertain.
4. Decisions are made **by ear only**, never from plausibility or warning-list membership.
5. Each correction is written to an append-only log: window, entity, old count, new count, reason, and whether the blind listen agreed.

## Reporting
For both v1 and v2, report:
- the number of pooled items;
- corrections by type (missed spoken name added, non-spoken name removed);
- the audit findings;
- per-source recall (blind human, assisted human, Parakeet, YouTube) on the 20 blind-audit clips.

**Limitation stated in the paper:** pooling cannot find a name that every system and the human missed.
