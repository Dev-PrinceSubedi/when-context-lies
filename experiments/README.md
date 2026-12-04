# Experimental implementation

The original Python implementation is preserved byte-for-byte in [reproducibility/frozen](../reproducibility/frozen). This preserves the imports, recorded hashes, protocols and relative paths used during the experiments. The following links open the actual code, not a rewritten implementation.

| Experiment | Original source | Protocol |
|---|---|---|
| Warning retrieval, replay and alignment | [run](../reproducibility/frozen/run_gate1.py) | [historical feasibility record](../reproducibility/frozen/docs/FEASIBILITY_README.md) |
| Sampling and annotation | [run](../reproducibility/frozen/run_step3.py) · [Studio](../reproducibility/frozen/gate1/studio.py) | [annotation](../docs/reference_annotation_protocol.md) |
| Pre-specified context comparisons | [run](../reproducibility/frozen/run_step4.py) · [scoring](../reproducibility/frozen/gate1/step4score.py) · [statistics](../reproducibility/frozen/gate1/step5.py) | [analysis plan](../docs/prespecified_analysis_plan.md) |
| Context interference and G2 | [run](../reproducibility/frozen/run_ext.py) | [protocol](../docs/context_interference_protocol.md) |
| Precision, compute controls and model comparison | [run](../reproducibility/frozen/run_overnight.py) | [protocol](../docs/precision_compute_model_protocol.md) |
| Decoder correction | [run](../reproducibility/frozen/run_e10.py) · [timestamp rules](../reproducibility/frozen/tools/ts_rules.py) | [protocol](../docs/decoder_correction_protocol.md) |
| Turbo, matched distractors and latency | [run](../reproducibility/frozen/run_final.py) | [protocol](../docs/turbo_distractor_latency_protocol.md) |

Full inference requires a separate working copy, the original authorized inputs and the recorded Apple-silicon environment. The descriptive launcher here does not replace the original code or run experiments automatically. See `python experiments/run_experiment.py --help`. For the public numerical and figure workflow, no inference is required.
