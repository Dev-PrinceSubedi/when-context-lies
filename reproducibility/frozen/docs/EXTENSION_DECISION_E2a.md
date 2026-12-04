# Extension decision: E2a discontinued (2026-12-01, ~16:45 CT)

Status: approved by both reviewers (Option A). Recorded outside the frozen protocol file so that the extension freeze
ad56da62182bc2a83230b9dcadbeeb5bfd332f7b6d202a1f1970c96861e20a36 stays valid; no code changed.

E2a (stock mlx_whisper.transcribe() defaults) is reported as ATTEMPTED AND DISCONTINUED DUE TO INTEGRITY FAILURES,
not as "not run":
- Attempt 1 (freeze 202f45eb…): none_d2 120/120 decoded, 2 word/text failures (transcribe() continued past the end
  of the 30 s audio at temperature 1.0; segments starting at 58–59 s; NaN segment log-probs) -> Amendment 1.
- Amendment 1 tested on the 2 windows: still failing (word-to-segment misassignment in t = 1.0 fallback segments)
  -> Amendment 2 (tolerate and report only in t > 0 segments; sensitivity pre-specified).
- Attempt 2 (freeze ad56da62…): none_d2 120/120, 0 failures; active_only_d2 120/120, 3 failures, all in t = 0
  segments (WHLT 23, 191, 235): NaN average log-prob in nearly all segments, a segment consisting only of "!" in two
  windows, and a growing word-to-segment offset after it; window-level word stream equal to the text in 2 of 3.
  transcribe() accepted these decodes (NaN is not < −1).
- Decision: no Amendment 3. Successive relaxations after observing failures would create a forking-paths problem.
  The stock pipeline failing our integrity requirements is reported as a descriptive finding.
- All outputs are preserved: ext/superseded_A1/ (attempt 1 freeze, runs, log), ext/superseded_A2_runs/ (attempt 2
  none_d2 and active_only_d2 runs + manifest), ext/cache_d2/ (all raw decodes), ext/run_log.txt of attempt 2 is
  moved to ext/superseded_A2_runs/run_log_attempt2.txt.
- E2b remains the decoder-robustness test. It tests CONTROLLED FALLBACK (the validated single-pass decoder + Whisper's
  retry rule), not the complete stock transcribe() pipeline. Its retry rule, like Whisper's own, does not treat a
  non-finite log-prob as a failure (frozen code; faithful to Whisper); the number of non-finite windows is reported
  and the paired NaN-exclusion sensitivity is applied to its contrasts as well.

NaN audit (read-only, tools/audit_nan.py): non-finite average log-prob in frozen tier-1 windows: none 7, active_only 8,
accumulate_60m 13, recency_15m 11, delayed_5m 6, delayed_15m 10, history_aware 10 (of 120 each). A leading "!" token:
none 7, delayed_5m 3, active_only 2, accumulate_60m 1, delayed_15m 1, others 0. Non-finite confidence is a numerical
invalidity; fp16 overflow is a suspected, not established, cause; a leading "!" is a diagnostic indicator only.
Sensitivity (tools/nan_sensitivity.py, defined before it was computed): the frozen primary contrasts re-estimated
with paired exclusion of windows where either compared policy was non-finite (and a stricter any-policy variant);
original estimates preserved.

## NaN sensitivity result (Mac, 2026-12-01 ~16:50 CT; post-hoc robustness analysis, does NOT replace the originals)
Recomputed originals equal the frozen results for all 5 contrasts (estimate and CI; checked by eye on this run, and
asserted automatically by the tool from this version on). R pool 80 windows, zone sample 55.
- R0 active_only − none (R): recall −0.1671 [−0.309, −0.042] original; −0.1525 [−0.308, −0.026] paired exclusion
  (11 R windows excluded); −0.1629 [−0.304, −0.052] any-policy exclusion (28). Unsupported/h +23.1 [−39.9, 132.0]
  original; −26.1 [−52.5, −1.9] paired; −34.7 [−64.5, −8.8] any-policy (sign reverses).
- S1 accumulate_60m − active_only (zone): recall −0.190 [−0.335, −0.069]; −0.165 [−0.308, −0.048] (5 excluded);
  −0.216 [−0.415, −0.049] (18). Unsupported/h +24.6 / +26.8 / +36.2, all CIs include 0.
- S1 delayed_5m: recall −0.001 / −0.001 / −0.045 [−0.109, 0.011]; delayed_15m: recall +0.058 / +0.061 / +0.063, CIs
  include 0 throughout.
- P1 history_aware − active_only (R): recall −0.013 / −0.019 / −0.030 (CIs include 0); unsupported/h +161 / +178 /
  +294 [−11.9, 719.4].
Reading (exploratory): the recall reductions (R0, S1 accumulate) persist when non-finite decodes are excluded; the
sign of the R0 unsupported-rate contrast depends on non-finite decodes. Exclusion depends on decoder behaviour, which
the prompt can influence, so these estimates may carry selection bias; numerical instability is not shown to be
unrelated to prompting.
