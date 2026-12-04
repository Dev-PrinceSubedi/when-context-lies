# Code map

The original implementation is preserved, including historical entry points and comments. This guide describes the scientific responsibilities of each stage rather than refactoring hash-bound files.

| Stage | Entry point | Core modules |
| --- | --- | --- |
| Feasibility and causal warning replay | `run_gate1.py` | `gate1/iem.py`, `nwsparse.py`, `replay.py`, `scope.py`, `align.py` |
| Sampling and reference preparation | `run_step3.py` | `gate1/step3.py`, `assist.py`, `canon.py` |
| Annotation Studio (as used) | `run_step3.py ... studio` | `gate1/studio.py`, `studio.html` |
| Original pre-specified experiment | `run_step4.py` | `gate1/policies.py`, `whisper_mlx.py`, `step4score.py`, `step5.py` |
| Exploratory extensions | `run_ext.py` | `docs/EXTENSION_PROTOCOL.md` |
| Precision and compute baselines | `run_overnight.py` | `docs/OVERNIGHT_PROTOCOL.md` |
| Corrected timestamp rules | `run_e10.py` | `tools/ts_rules.py`, `diag_timestamp_rules.py` |
| Turbo, distractors and timing | `run_final.py` | `docs/FINAL_PROTOCOL.md` |
| Reference robustness and oracle analyses | `tools/e17_n1.py`, `e13a_oracle.py`, `g2_breakdown.py` | Saved evidence files |
| Registry and report figures | `tools/build_evidence.py`, `make_pub_figures.py` | `data/step4/evidence/` |

See `EVIDENCE_MATRIX.md` for experiment IDs, outcomes and limitations. `FEASIBILITY_README.md` is the historical README and should not be mistaken for instructions for the completed study. Full model reruns require the private inputs; figure reproduction does not. Any later cleanup of frozen code should be maintained separately and tested against the original implementation.
