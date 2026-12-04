# When Context Lies

**Diagnosing contextual interference and recovering geographic information in emergency speech recognition**

Prince Subedi · University of Southern Mississippi · Fall IMLO 2026

This study examines whether time-varying National Weather Service warning lists improve recognition of spoken county and place names in tornado broadcasts. It compares Whisper context policies, investigates numerical failures in the original MLX decoder, and evaluates G2, a training-free rule that selects between prompted and unprompted transcripts.

![Evaluation pipeline and G2 selection](data/step4/evidence/pub/Fig1_framework_and_G2.png)

## Findings

- In the original decoder, current warning context reduced location recall by 16.7 percentage points (95% CI −30.9 to −4.2). The original primary history-aware comparison was inconclusive.
- After decoder correction, accumulated context still reduced Large-v3 recall; the corresponding Turbo contrast was inconclusive. Matched distractors support contextual interference as a possible explanation, not a universal causal mechanism.
- G2 improved recall over unprompted fallback by 8.3 points for corrected Large-v3 (95% CI 3.1 to 13.5) and 10.9 points for corrected Turbo (4.9 to 16.8). These are exploratory comparisons on the same corpus, not external validation.
- Turbo G2 achieved 86.2% reference-relative recall and a median processing time of 11.6 seconds per prerecorded 30-second window. Operational live-streaming readiness was not tested.

See the [evidence registry](data/step4/evidence/evidence_registry.md) for exact estimates, domains and uncertainty. The corpus comprises 120 annotated evaluation windows across two outbreak days, with 80 representative windows and 40 enriched windows. The reference was produced by one annotator with machine assistance; unmatched mentions are reference-relative, not independently verified hallucinations.

## Reproduce the figures

The figure workflow uses saved results, not model inference. Run from the repository root in a fresh Python environment:

```bash
python -m pip install -r requirements-figures.txt
python reproducibility/verify_source.py
python tools/make_pub_figures.py
python tools/check_matrix_numbers.py
```

Outputs: `data/step4/evidence/pub/` (four figures in PNG and PDF plus tables). Generated files may differ in rendering metadata across platforms. The source manifest verifies the archived input snapshot before regeneration; regenerated outputs should not be expected to have identical file hashes. No MLX, GPU or broadcast audio is required for this figure workflow.

## Repository guide

| Path | Purpose |
| --- | --- |
| `gate1/` | Replay, sampling, annotation, decoding, scoring and statistical implementation |
| `run_*.py` | Original experimental stage entry points |
| `tools/` | Diagnostics, evidence consolidation, figures and verification |
| `data/step4/` | Frozen aggregate results, per-window scores, manifests and figures |
| `data/raw_products/` | Archived NWS warning products |
| `docs/` | Protocols, experiment matrix, chronological handoff and historical tests |
| `tests/` | Automated safeguards and regression tests |
| `reproducibility/` | Source checksums and environment records |

Read the [code map](docs/CODE_MAP.md), [data notes](data/README.md), [research handoff](docs/RESEARCH_HANDOFF.md), and [experiment log](EXPERIMENT_LOG.md) for the full investigation. Original paths are retained deliberately because freeze records and import paths depend on them.

## Reproducibility scope

This repository contains the original archived implementation and numeric score tables. Raw broadcast audio, full captions, machine transcripts and reference annotations remain local. Full inference and independent audio-level scoring require those inputs and the Apple-silicon MLX environment documented in the lock files. The full `build_evidence.py` integrity workflow requires local-only inputs and run files; use the saved registry for figure reproduction here. No result values have been altered in this staging release.

## Attribution and release status

Whisper: Radford et al., ICML 2023. Broadcast source study: Sherman-Morris and Ali, *Weather, Climate, and Society* (2024), DOI [10.1175/WCAS-D-23-0011.1](https://doi.org/10.1175/WCAS-D-23-0011.1). Timestamp-rule defects were reported upstream in [issue #1463](https://github.com/ml-explore/mlx-examples/issues/1463) and [PR #1454](https://github.com/ml-explore/mlx-examples/pull/1454). The project used Claude and ChatGPT for implementation, review, analysis assistance and writing; the final report must disclose their actual contributions accurately.

Private staging release. Licensing, publication permissions, manuscript corrections and final privacy review are pending. Do not redistribute the excluded broadcast material.
