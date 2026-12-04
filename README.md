# When Context Lies

**Diagnosing contextual interference and recovering geographic information in emergency speech recognition**

Prince Subedi · Fall IMLO 2026

This study tests time-varying National Weather Service warning context in Whisper transcription of tornado broadcasts. It investigates contextual interference and numerical decoder failures, then evaluates G2, a training-free selection rule for prompted and unprompted transcripts.

![Research framework and G2](figures/publication/Fig1_framework_and_G2.png)

## Main findings

| Outcome | Estimate |
|---|---|
| Original current warnings vs no context | −16.7 percentage points (95% CI −30.9 to −4.2) |
| Corrected Large-v3 G2 vs unprompted fallback | +8.3 pp (3.1 to 13.5) |
| Corrected Turbo G2 vs unprompted fallback | +10.9 pp (4.9 to 16.8) |
| Corrected Turbo G2 location recall | 86.2% |
| Turbo G2 median processing time | 11.6 s per prerecorded 30-s window |

The original history-aware comparison was inconclusive. G2 is exploratory and evaluated on the same corpus, not an external test set. Recall refers to the single-annotator, machine-assisted reference. Live-streaming readiness and improved public-safety outcomes were not established. See the [evidence registry](results/evidence_registry.md) for the complete results and uncertainty.

## Reproduce the report figures

Use the [figure reproduction notebook](notebooks/Reproduce_Report_Figures.ipynb) in Jupyter or Colab (CPU), or run the following from the repository root:

```bash
python -m pip install -r requirements.txt
python reproducibility/verify.py
python analysis/check_report_numbers.py
python analysis/generate_report_figures.py
```

The figures and tables are generated in `figures/generated/` from the saved registry, without model inference. The reviewed publication figures and tables are in `figures/publication/`; the original figure versions are preserved in `figures/reference/`. The publication plotting copy improves labels; it does not change estimates or confidence intervals. The numeric checker matches intervals against the registry or experiment log; it is not a full statistical reanalysis.

## Repository guide

| Directory | Contents |
|---|---|
| [analysis](analysis/) | Figure generation and numerical cross-checks |
| [experiments](experiments/) | Descriptive experiment entry points, code links and protocols |
| [results](results/) | Named analysis datasets, per-window scores, diagnostics and evidence registry |
| [figures](figures/) | Publication figures and tables, plus original reference figures |
| [notebooks](notebooks/) | Reproduce report figures and tables in Colab or Jupyter |
| [data](data/) | Archived weather warnings and data-access instructions |
| [docs](docs/) | Scientific methods, evidence matrix and study history |
| [reproducibility](reproducibility/) | Original implementation, tests, dependency locks and checksum verification |

The frozen implementation retains its historical names in one dedicated directory so that original hashes, imports and paths remain valid. The main repository uses scientific descriptions instead of development-stage names. Publication-facing copies of numerical files are verified against the frozen snapshot.

## Reproducibility and limitations

The 120 evaluation windows cover two outbreak days; 80 are representative and 40 enriched. Raw audio, captions, reference annotations and model transcripts are not redistributed. The included numeric score tables contain repeated policies across stages, not independent observations. Full audio-level reproduction requires authorized local inputs and the original environment. See [data access](data/README.md) and [the evidence matrix](docs/evidence_matrix.md).

## Attribution

Whisper: Radford et al., ICML 2023. Broadcast study: Sherman-Morris and Ali, [Weather, Climate, and Society (2024)](https://doi.org/10.1175/WCAS-D-23-0011.1). Timestamp-rule defects were reported upstream in [issue #1463](https://github.com/ml-explore/mlx-examples/issues/1463) and [PR #1454](https://github.com/ml-explore/mlx-examples/pull/1454). Claude and ChatGPT assisted with implementation, review, analysis and writing; the final submission will disclose the actual use of both tools.

Private staging release. Public redistribution and licensing review remain pending.
