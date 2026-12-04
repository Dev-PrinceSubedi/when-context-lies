"""Publication figures from the evidence registry (aggregates only; run tools/build_evidence.py first).

  python3 tools/make_figures.py      -> data/step4/evidence/figures/F1..F5 .png (300 dpi) and .pdf

Palette: categorical slots 1–4 of the dataviz reference palette (validated: CVD and normal-vision separation pass;
contrast vs white is below 3:1 for slots 2–4, so every series also has its own marker shape and a legend, and the
numbers are in the registry table)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_step4 as r4  # noqa: E402

EV = r4.S4 / "evidence"
OUT = EV / "figures"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
DEC = [("Original (mlx-whisper 0.4.3)", "#257de0", "o"), ("Fix B only", "#f47230", "s"),
       ("Corrected (OpenAI reference rules)", "#00b894", "D")]
POL = [("No context", "none"), ("Current warnings", "active_only"), ("Accumulated\nwarnings (60 min)", "accumulate_60m")]
PREFIX = ["", "b_", "ab_"]

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": INK2, "axes.labelcolor": INK,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False,
                     "savefig.dpi": 300, "savefig.bbox": "tight"})


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}")
    plt.close(fig)
    print(f"-> {OUT / name}.png/.pdf")


def ci_dot(ax, y, m, color, marker, scale, label=None):
    lo, hi = (v * scale for v in m["ci95"])
    ax.plot([lo, hi], [y, y], color=color, lw=2, solid_capstyle="round", zorder=2)
    ax.plot(m["estimate"] * scale, y, marker=marker, ms=7, color=color, mec="white", mew=1.2, zorder=3,
            ls="none", label=label)


def levels_figure(reg, metric, scale, xlabel, name, title):
    lv = reg["levels_R"]["e10"]
    fig, ax = plt.subplots(figsize=(6.4, 2.9))
    for i, (plab, p) in enumerate(POL):
        for j, (dlab, col, mk) in enumerate(DEC):
            ci_dot(ax, i + (j - 1) * 0.22, lv[PREFIX[j] + p][metric], col, mk, scale, dlab if i == 0 else None)
    ax.set_yticks(range(len(POL)), [p for p, _ in POL])
    ax.invert_yaxis()
    ax.set_xlabel(xlabel)
    ax.grid(axis="y", visible=False)
    ax.set_title(title, loc="left", fontsize=10, color=INK)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=3, fontsize=8)
    save(fig, name)


def forest(reg):
    c = reg["contrasts"]

    def g(src, name):
        x = c.get(src, {}).get(name)
        return None if x is None else (x["original"] if "original" in x else x)["recall"]
    rows = [("Current warnings − no context",
             [g("ext", "REF frozen R0 active_only - none (R), recomputed"),
              g("e10", "E10c P10c (fix B only) b_active_only - b_none (R)"),
              g("e10", "E10 P10a [primary] ab_active_only - ab_none (R)")]),
            ("Accumulated − current warnings\n(zone windows)",
             [g("ext", "REF frozen S1 accumulate_60m - active_only (zone), recomputed"),
              g("e10", "E10c P10c-stale (fix B only) b_accumulate_60m - b_active_only (zone)"),
              g("e10", "E10 P10b ab_accumulate_60m - ab_active_only (zone)")]),
            ("G2 − single unprompted\n(both with fallback)",
             [g("ext", "E4 gate_g2_fb - none_fb (R)"), None,
              g("e10", "E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R)")]),
            ("G2 − best of 2 unprompted\n(longest)",
             [g("ovn", "E8 [primary] candidate-matched: gate_g2_fb - e8_L2 (R)"), None,
              g("e10", "E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R)")]),
            ("G2 − best of 4 unprompted\n(longest; more compute)",
             [g("ovn", "E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R)"), None,
              g("e10", "E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R)")])]
    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    seen = set()
    for i, (lab, ms) in enumerate(rows):
        for j, m in enumerate(ms):
            if m is None:
                continue
            dlab, col, mk = DEC[j]
            ci_dot(ax, i + (j - 1) * 0.24, m, col, mk, 100, dlab if j not in seen else None)
            seen.add(j)
    ax.axvline(0, color=INK2, lw=1, zorder=1)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Difference in location recall (percentage points), 95% CI")
    ax.set_title("Context harm and mitigation, before and after the decoder correction", loc="left",
                 fontsize=10, color=INK)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=3, fontsize=8)
    save(fig, "F2_contrasts_before_after")


def cost(reg):
    lv, pw = reg["levels_R"]["e10"], reg["passes_R_weighted"]
    # (policy, label, x nudge so overlapping intervals stay readable, label offset in points)
    pts = [("ab_none", "Single pass", -0.06, (-8, -3, "right")), ("ab_none_fb", "Fallback", 0.06, (7, -3, "left")),
           ("ab_e8_L2", "Best of 2\n(longest)", -0.06, (0, 52, "center")),
           ("ab_active_only_fb", "Current warnings\n+ fallback", 0.06, (7, -6, "left")),
           ("ab_e8_L4", "Best of 4 (longest)", -0.12, (-8, 4, "right")),
           ("ab_e8_P4", "Best of 4 (confidence)", 0.0, (7, 10, "left")),
           ("ab_e8_C4", "Best of 4 (consensus)", 0.12, (7, -8, "left")),
           ("gate_g2_fb_ab", "G2 (current warnings\n+ unprompted)", 0.0, (7, -3, "left"))]
    fig, ax = plt.subplots(figsize=(6.4, 3.6))
    for p, lab, dx, (ox, oy, ha) in pts:
        if p not in lv or p not in pw:
            continue
        ctx = p in ("ab_active_only_fb", "gate_g2_fb_ab")
        col, mk = (DEC[1][1], "s") if ctx else (DEC[0][1], "o")
        x = pw[p] + dx
        m = lv[p]["recall"]
        ax.plot([x, x], [v * 100 for v in m["ci95"]], color=col, lw=2, zorder=2)
        ax.plot(x, m["estimate"] * 100, marker=mk, ms=7, color=col, mec="white", mew=1.2, zorder=3)
        ax.annotate(lab, (x, m["estimate"] * 100), xytext=(ox, oy), textcoords="offset points", fontsize=7.5,
                    color=INK, ha=ha, va="center")
    ax.plot([], [], "o", color=DEC[0][1], label="Unprompted candidates only")
    ax.plot([], [], "s", color=DEC[1][1], label="Uses current warnings as context")
    ax.set_xlabel("Model decoding passes per window (R sample, design-weighted; points nudged apart)")
    ax.set_ylabel("Location recall (%), 95% CI")
    ax.set_title("Accuracy vs. compute, corrected decoder", loc="left", fontsize=10, color=INK)
    ax.set_xlim(0.3, 5.6)
    ax.set_ylim(60, 92)
    ax.legend(loc="lower right", fontsize=8)
    save(fig, "F3_accuracy_vs_compute")


def nonfinite(reg):
    d_o, d_e = reg["descriptives"].get("ovn", {}), reg["descriptives"]["e10"]
    # FP32 keeps the original rules, so it keeps their hue and adds a texture (a 4th hue failed the validator)
    series = [("FP16, original rules", "#257de0", "", d_o, "nonfinite_logprob_windows", None),
              ("FP32, original rules", "#257de0", "fp32_", d_o, "nonfinite_logprob_windows", "////"),
              ("Fix B only", "#f47230", "b_", d_e, "nonfinite_any_constituent", None),
              ("Corrected (A+B)", "#00b894", "ab_", d_e, "nonfinite_any_constituent", None)]
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    w = 0.19
    for j, (lab, col, pre, d, key, hatch) in enumerate(series):
        for i, (_, p) in enumerate(POL):
            v = d.get(pre + p, {}).get(key)
            if v is None:
                continue
            x = i + (j - 1.5) * (w + 0.02)
            ax.bar(x, v, width=w, color="white" if hatch else col, edgecolor=col, hatch=hatch, lw=1.2,
                   label=lab if i == 0 else None, zorder=2)
            ax.annotate(str(v), (x, v), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7.5,
                        color=INK)
    ax.set_xticks(range(len(POL)), [p for p, _ in POL])
    ax.set_ylabel("Windows with non-finite\nconfidence (of 120)")
    ax.grid(axis="x", visible=False)
    diag = reg.get("diag", {}).get("summary", {})
    if diag:
        o = diag.get("orig", {})
        ax.set_title(f"Non-finite decodes: {o.get('first_bad_is_all_masked', '?')}/{o.get('decodes', '?')} start at a "
                     "step where every token is masked", loc="left", fontsize=10, color=INK)
    ax.legend(loc="upper left", fontsize=8, ncol=2)
    save(fig, "F4_nonfinite_by_decoder")


def main():
    reg = json.loads((EV / "evidence_registry.json").read_text())
    levels_figure(reg, "recall", 100, "Location recall (%), R sample, 95% CI", "F1_recall_by_decoder",
                  "Location recall by context policy and decoder")
    forest(reg)
    cost(reg)
    nonfinite(reg)
    levels_figure(reg, "unsupported_per_hour", 1,
                  "Reference-relative unsupported location mentions per hour, R sample, 95% CI",
                  "F5_unsupported_by_decoder", "Location mentions without a reference match, by policy and decoder")
    meta = {"matplotlib": matplotlib.__version__, "registry_generated_utc": reg["generated_utc"],
            "sources": {k: v["sha256"] for k, v in reg["sources"].items()}}
    (OUT / "figures_meta.json").write_text(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
