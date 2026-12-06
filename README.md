# When Context Lies

**Contextual Interference and Training-Free Mitigation in Emergency Speech Recognition**

Prince Subedi | The University of Southern Mississippi | Fall IMLO 2026

[Project Website](https://when-context-lies-website.vercel.app) | [Reproduction Notebook](notebooks/Reproduce_Report_Figures.ipynb) | [Evidence Registry](results/evidence_registry.md)

## Research Overview

This study investigates whether time-varying National Weather Service warning context helps or hurts Whisper's transcription of geographic names during live tornado coverage. It examines contextual interference and numerical decoder failures, then evaluates G2, a training-free selection rule for prompted and unprompted transcripts.

The research is motivated by the importance of accurate emergency weather captions for deaf and hard-of-hearing viewers.

![Research framework and G2](figures/publication/Fig1_framework_and_G2.png)

## Main Findings

| Outcome | Estimate |
|---|---|
| Original current warnings vs. no context | −16.7 percentage points (95% CI −30.9 to −4.2) |
| Corrected Large-v3 G2 vs. unprompted fallback | +8.3 pp (3.1 to 13.5) |
| Corrected Turbo G2 vs. unprompted fallback | +10.9 pp (4.9 to 16.8) |
| Corrected Turbo G2 location recall | 86.2% |
| Turbo G2 median processing time | 11.6 s per prerecorded 30-second window |

The original history-aware comparison was inconclusive. G2 is exploratory and evaluated on the same corpus, not an external test set. Recall refers to the single-annotator, machine-assisted reference. Live-streaming readiness and improved public-safety outcomes were not established.

See the [evidence registry](results/evidence_registry.md) for the complete results and uncertainty estimates.

## Reproduce the Report Figures

Use the [figure reproduction notebook](notebooks/Reproduce_Report_Figures.ipynb) in Jupyter or Google Colab (CPU), or run the following commands from the repository root:

```bash
python -m pip install -r requirements.txt
python reproducibility/verify.py
python analysis/check_report_numbers.py
python analysis/generate_report_figures.py
```

The figures and tables are generated in `figures/generated/` from the saved registry, without model inference.

The reviewed publication figures and tables are available in `figures/publication/`, while the original figure versions are preserved in `figures/reference/`.

The publication plotting copy improves presentation without changing estimates or confidence intervals. The numerical checker matches intervals against the registry or experiment log; it is not a full statistical reanalysis.

## Repository Guide

| Directory | Contents |
|---|---|
| [analysis](analysis/) | Figure generation and numerical cross-checks |
| [experiments](experiments/) | Experimental entry points, code links and protocols |
| [results](results/) | Analysis datasets, per-window scores, diagnostics and evidence registry |
| [figures](figures/) | Publication figures, tables and original reference figures |
| [notebooks](notebooks/) | Reproduction of report figures and tables in Colab or Jupyter |
| [data](data/) | Archived weather warnings and data-access instructions |
| [docs](docs/) | Scientific methods, evidence matrix and study history |
| [reproducibility](reproducibility/) | Original implementation, tests, dependency locks and checksum verification |
| [website](website/) | Research project website |

The frozen implementation retains its historical names in a dedicated directory so that original hashes, imports and paths remain valid. The main repository uses scientific descriptions instead of development-stage names. Publication-facing copies of numerical files are verified against the frozen snapshot.

## Reproducibility and Limitations

The 120 evaluation windows cover two tornado outbreak days, with 80 representative windows and 40 additional windows enriched for stale-context comparisons.

The included numerical score tables contain repeated policies across experimental stages, not independent observations.

G2 was selected and evaluated on the same audio corpus. Independent validation across additional outbreaks, annotators and speech recognition model families remains necessary.

Full audio-level reproduction requires authorized local inputs and the original computational environment.

See the [data-access instructions](data/README.md) and [evidence matrix](docs/evidence_matrix.md) for further details.

## Future Work

- Evaluation on independent tornado outbreaks and additional television stations.
- Reference annotations from multiple independent annotators.
- Investigation of contextual interference across different speech recognition architectures.
- Evaluation under real-time streaming and deployment conditions.

## Research Authorship and AI Disclosure

This research was conducted under the direction of Prince Subedi, who formulated the research question, directed and executed the experiments, performed the manual listening and annotations, and reviewed the findings.

Claude (Anthropic) and ChatGPT (OpenAI) assisted with experimental design, code implementation, data analysis, visualization, verification, initial drafting and editing. Grammarly was used for grammatical corrections.

The accompanying research report provides a detailed AI-use disclosure. The author retains responsibility for the research decisions, interpretations and final conclusions.

## Attribution

- **Whisper:** Radford et al., [Robust Speech Recognition via Large-Scale Weak Supervision](https://proceedings.mlr.press/v202/radford23a.html), ICML 2023.
- **Broadcast study:** Sherman-Morris and Ali, [Weather, Climate, and Society (2024)](https://doi.org/10.1175/WCAS-D-23-0011.1).
- **Weather warning data:** [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/).
- **Decoder defects:** Previously reported upstream in [issue #1463](https://github.com/ml-explore/mlx-examples/issues/1463) and [PR #1454](https://github.com/ml-explore/mlx-examples/pull/1454).

## Data Availability and Usage

This repository accompanies the Fall IMLO 2026 research submission and provides experimental code, numerical evidence, scientific documentation and figure reproduction resources.

Raw broadcast audio, captions, reference annotations and model transcripts are not distributed. Access to original third-party materials remains subject to their respective permissions and usage restrictions.

Third-party materials retain their original ownership and applicable licensing terms.

## Author

**Prince Subedi**

The University of Southern Mississippi

[GitHub](https://github.com/Dev-PrinceSubedi) | [Project Website](https://when-context-lies-website.vercel.app)

---

Fall IMLO 2026 | When Context Lies
