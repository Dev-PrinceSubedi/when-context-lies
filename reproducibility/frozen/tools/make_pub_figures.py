"""Report figures and tables for the IMLO PDF, from existing results only (no decoding, no new analysis).
Reads data/step4/evidence/evidence_registry.json (run tools/build_evidence.py first). The original F1–F5 in
evidence/figures/ are not touched.

  python3 tools/make_pub_figures.py   -> data/step4/evidence/pub/Fig1..Fig4 (.png 300 dpi, .pdf), tables.md, tables.csv

Sized for a 6.5-inch text column (US letter, 1-inch margins). Palette: categorical slots 1–3 of the validated dataviz
palette; every series also has its own marker shape, so colour is never the only cue."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_step4 as r4  # noqa: E402

EV = r4.S4 / "evidence"
OUT = EV / "pub"
INK, INK2, GRID, FILL = "#191919", "#666666", "#e6e6e6", "#f4f4f4"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
# series for the forest and deployment figures
V3_ORIG = ("Large-v3, original decoder (0.4.3)", BLUE, "o", 0.45)
V3_CORR = ("Large-v3, corrected decoder", AQUA, "D", 1.0)
TU_CORR = ("Turbo, corrected decoder", ORANGE, "^", 1.0)

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5, "axes.edgecolor": INK2, "axes.labelcolor": INK,
                     "xtick.color": INK2, "ytick.color": INK, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False,
                     "savefig.dpi": 300, "savefig.bbox": "tight"})


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}")
    plt.close(fig)
    print(f"-> {OUT / name}.png/.pdf")


def con(reg, src, name):
    x = reg["contrasts"].get(src, {}).get(name)
    if x is None:
        raise SystemExit(f"registry has no contrast {src}: {name} — run build_evidence first")
    return x["original"] if "original" in x else x


def lvl(reg, src, pol):
    x = reg["levels_R"].get(src, {}).get(pol)
    if x is None:
        raise SystemExit(f"registry has no level {src}: {pol}")
    return x


def dot(ax, y, m, series, scale=100.0, label=True):
    lab, col, mk, a = series
    lo, hi = (v * scale for v in m["ci95"])
    ax.plot([lo, hi], [y, y], color=col, lw=2, alpha=a, solid_capstyle="round", zorder=2)
    ax.plot(m["estimate"] * scale, y, marker=mk, ms=6.5, color=col, alpha=a, mec="white", mew=1.0, ls="none",
            zorder=3, label=lab if label else None)


# ---------------------------------------------------------------- Figure 1: framework and G2
def box(ax, x, y, w, h, text, fc=FILL, ec=INK2, fs=7.0):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.006,rounding_size=0.01", fc=fc, ec=ec, lw=0.9))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=INK, linespacing=1.3)


def arrow(ax, a, b, col=INK2):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=8, lw=0.9, color=col, shrinkA=1, shrinkB=1))


def fig1():
    fig, ax = plt.subplots(figsize=(6.5, 3.5))
    ax.set_xlim(-0.005, 1.005)
    ax.set_ylim(0, 1)
    ax.axis("off")
    w, h = 0.19, 0.13
    xs = [0.0, 0.27, 0.54, 0.81]
    ax.text(0.0, 0.99, "A  How every 30-s window is tested", fontsize=8.5, fontweight="bold", color=INK, va="top")
    box(ax, xs[0], 0.74, w, h, "NWS warnings\nchange over time")
    box(ax, xs[1], 0.74, w, h, "Prompt at time t:\nnone, current, or\npast-60-min list")
    box(ax, xs[0], 0.52, w, h, "Broadcast audio\n(30-s window at t)")
    box(ax, xs[1], 0.52, w, h, "Whisper\n(large-v3 or turbo)", fc="#e9f2fc", ec=BLUE)
    box(ax, xs[2], 0.52, w, h, "Extract place\nnames (Census\n2020 + NWS)")
    box(ax, xs[3], 0.52, w, h, "Score against the\nhuman reference")
    arrow(ax, (xs[0] + w, 0.805), (xs[1], 0.805))
    arrow(ax, (xs[1] + w / 2, 0.74), (xs[1] + w / 2, 0.65))
    for i in range(3):
        arrow(ax, (xs[i] + w, 0.585), (xs[i + 1], 0.585))
    ax.text(xs[3] + w / 2, 0.49, "recall; unmatched\nmentions per hour", ha="center", va="top", fontsize=6.6,
            color=INK2)
    ax.plot([0, 1], [0.41, 0.41], color=GRID, lw=1)
    ax.text(0.0, 0.385, "B  G2: a fixed selection rule (no training, no learned parameters)", fontsize=8.5,
            fontweight="bold", color=INK, va="top")
    box(ax, 0.0, 0.11, 0.15, 0.13, "Same 30-s\naudio window")
    box(ax, 0.20, 0.20, 0.29, 0.12, "Whisper + fallback,\nprompt: current warnings → P", fc="#e9f2fc", ec=BLUE)
    box(ax, 0.20, 0.03, 0.29, 0.12, "Whisper + fallback,\nno prompt → U", fc="#e9f2fc", ec=BLUE)
    box(ax, 0.55, 0.085, 0.27, 0.18, "Keep the transcript with\nmore timestamped words:\nU if words(U) > words(P),\n"
        "otherwise P (ties → P)", fc="#e6f8f3", ec=AQUA, fs=6.7)
    box(ax, 0.87, 0.115, 0.13, 0.12, "One transcript\nper window", fs=6.7)
    arrow(ax, (0.15, 0.20), (0.20, 0.26))
    arrow(ax, (0.15, 0.15), (0.20, 0.09))
    arrow(ax, (0.49, 0.26), (0.55, 0.205))
    arrow(ax, (0.49, 0.09), (0.55, 0.145))
    arrow(ax, (0.82, 0.175), (0.87, 0.175))
    save(fig, "Fig1_framework_and_G2")


# ---------------------------------------------------------------- Figure 2: harms and G2 gains
def fig2(reg):
    harms = [("Current warnings − no context\n[R · pre-specified R0]",
              [(V3_ORIG, con(reg, "ext", "REF frozen R0 active_only - none (R), recomputed")),
               (V3_CORR, con(reg, "e10", "E10 P10a [primary] ab_active_only - ab_none (R)")),
               (TU_CORR, con(reg, "final", "E15 turbo active vs none, corrected: turbo_ab_active_only - turbo_ab_none (R)"))]),
             ("Past-60-min list − current warnings\n[zone · pre-specified S1]",
              [(V3_ORIG, con(reg, "ext", "REF frozen S1 accumulate_60m - active_only (zone), recomputed")),
               (V3_CORR, con(reg, "e10", "E10 P10b ab_accumulate_60m - ab_active_only (zone)")),
               (TU_CORR, con(reg, "final", "E15 [primary] turbo stale list, corrected: turbo_ab_accumulate_60m - "
                                           "turbo_ab_active_only (zone)"))]),
             ("Current + matched distractor names\n− current warnings [zone · exploratory]",
              [(V3_CORR, con(reg, "final", "E16 overload, well-matched eligible zone windows: "
                                           "ab_active_plus_distractors - ab_active_only (zone)"))]),
             ("Irrelevant names − no context\n[R · exploratory · original only]",
              [(V3_ORIG, con(reg, "ext", "E3 X2a irrelevant_d0 - none (R)"))])]
    gains = [("G2 − no prompt + fallback\n[R · exploratory]",
              [(V3_ORIG, con(reg, "ext", "E4 gate_g2_fb - none_fb (R)")),
               (V3_CORR, con(reg, "e10", "E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R)")),
               (TU_CORR, con(reg, "final", "E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - "
                                           "turbo_ab_none_fb (R)"))]),
             ("G2 − best of 2 unprompted\n(same candidates) [R · exploratory]",
              [(V3_ORIG, con(reg, "ovn", "E8 [primary] candidate-matched: gate_g2_fb - e8_L2 (R)")),
               (V3_CORR, con(reg, "e10", "E10d [key] candidate-matched, corrected: gate_g2_fb_ab - ab_e8_L2 (R)")),
               (TU_CORR, con(reg, "final", "E15 turbo candidate-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L2 (R)"))]),
             ("G2 − best of 4 unprompted\n(more passes) [R · exploratory]",
              [(V3_ORIG, con(reg, "ovn", "E8 [primary] pass-matched: gate_g2_fb - e8_L4 (R)")),
               (V3_CORR, con(reg, "e10", "E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R)")),
               (TU_CORR, con(reg, "final", "E15 turbo pass-matched: gate_g2_fb_turbo_ab - turbo_ab_e8_L4 (R)"))])]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(6.5, 5.3), gridspec_kw={"height_ratios": [4, 3], "hspace": 0.42})
    seen = set()
    for ax, rows, title in ((a1, harms, "A  Context that lowered location recall"),
                            (a2, gains, "B  G2 against unprompted baselines")):
        for i, (lab, ms) in enumerate(rows):
            for j, (ser, m) in enumerate(ms):
                off = {V3_ORIG: -0.25, V3_CORR: 0.0, TU_CORR: 0.25}[ser] if len(ms) > 1 else 0.0
                dot(ax, i + off, m["recall"], ser, label=ser[0] not in seen)
                seen.add(ser[0])
        ax.axvline(0, color=INK2, lw=1, zorder=1)
        ax.set_yticks(range(len(rows)), [r[0] for r in rows], fontsize=7.6)
        ax.set_ylim(len(rows) - 0.5, -0.5)
        ax.grid(axis="y", visible=False)
        ax.set_title(title, loc="left", fontsize=8.8, color=INK, fontweight="bold")
    a1.set_xlim(-50, 12)
    a2.set_xlim(-5, 25)
    a2.set_xlabel("Difference in location recall (percentage points), 95% block-bootstrap CI")
    h, l = a1.get_legend_handles_labels()
    order = [l.index(s[0]) for s in (V3_ORIG, V3_CORR, TU_CORR)]
    a2.legend([h[i] for i in order], [l[i] for i in order], loc="upper center", bbox_to_anchor=(0.32, -0.3),
              ncol=3, fontsize=7.4, handletextpad=0.3, columnspacing=1.2)
    save(fig, "Fig2_harms_and_G2")


# ---------------------------------------------------------------- Figure 3: decoder failure
def vocab_bar(ax, x, y, w, masked_text, masked_ts):
    """A vocabulary row: text tokens | timestamp tokens; masked parts hatched grey."""
    for x0, ww, masked, name in ((x, 0.6 * w, masked_text, "text"), (x + 0.63 * w, 0.37 * w, masked_ts, "timestamps")):
        ax.add_patch(Rectangle((x0, y), ww, 0.13, fc="#d9d9d9" if masked else "#e9f2fc",
                               ec=INK2 if masked else BLUE, hatch="////" if masked else None, lw=0.8))
        ax.text(x0 + ww / 2, y + 0.065, name, ha="center", va="center", fontsize=6.4, color=INK,
                bbox=dict(fc="white", ec="none", pad=0.6) if masked else None)


def fig3(reg):
    d_o, d_e = reg["descriptives"]["ovn"], reg["descriptives"]["e10"]
    diag = (reg.get("diag") or {}).get("summary") or {}
    o, A, B, AB = (diag.get(k, {}) for k in ("orig", "A", "B", "AB"))
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(6.5, 4.6), gridspec_kw={"height_ratios": [0.9, 1.35], "hspace": 0.32})
    a1.set_xlim(0, 1)
    a1.set_ylim(0, 1)
    a1.axis("off")
    a1.set_title("A  How one decoding step can end with no allowed token (masked tokens hatched)", loc="left",
                 fontsize=8.4, color=INK, fontweight="bold")
    steps = [("1  Two timestamps in a row:\n    timestamps are masked, so the\n    next token must be text", False, True),
             ("2  Defect B (0.4.3): 'timestamp or\n    text?' is decided on unmasked\n    logits; if timestamps win, "
              "\n    text is masked too", True, True),
             ("3  Nothing is left: log-softmax\n    is NaN, token 0 (\"!\") is emitted,\n    and confidence is "
              "non-finite", True, True)]
    for i, (txt, mt, ms) in enumerate(steps):
        x = i * 0.345
        a1.text(x, 0.97, txt, fontsize=6.6, color=INK, va="top", linespacing=1.3)
        vocab_bar(a1, x, 0.27, 0.31, mt, ms)
        if i < 2:
            arrow(a1, (x + 0.315, 0.335), (x + 0.34, 0.335))
    a1.text(0.0, -0.02, "Fix B (OpenAI reference rules): make the decision on the masked logits.  Fix A (a separate "
            "defect): the bound that stops\ntimestamps decreasing compared positions instead of values, so it never "
            "applied.", fontsize=6.6, color=INK2, va="bottom")
    pols = [("No context", "none"), ("Current warnings", "active_only"), ("Past-60-min list", "accumulate_60m")]
    series = [("FP16, original rules", BLUE, "", d_o, "nonfinite_logprob_windows", None),
              ("FP32, original rules", BLUE, "fp32_", d_o, "nonfinite_logprob_windows", "////"),
              ("Fix B only (FP16)", ORANGE, "b_", d_e, "nonfinite_any_constituent", None),
              ("Fix A + B, corrected (FP16)", AQUA, "ab_", d_e, "nonfinite_any_constituent", None)]
    w = 0.19
    for j, (lab, col, pre, d, key, hatch) in enumerate(series):
        for i, (_, p) in enumerate(pols):
            v = d.get(pre + p, {}).get(key)
            if v is None:
                continue
            x = i + (j - 1.5) * (w + 0.02)
            if v == 0:                                     # a visible tick so a zero bar is not mistaken for missing
                a2.plot([x - w / 2, x + w / 2], [0.12, 0.12], color=col, lw=2.4, solid_capstyle="butt", zorder=3,
                        label=lab if i == 0 else None)
            else:
                a2.bar(x, v, width=w, color="white" if hatch else col, edgecolor=col, hatch=hatch, lw=1.1,
                       label=lab if i == 0 else None, zorder=2)
            a2.annotate(str(v), (x, max(v, 0.12)), xytext=(0, 2), textcoords="offset points", ha="center",
                        fontsize=6.8, color=INK)
    a2.set_xticks(range(len(pols)), [p for p, _ in pols], fontsize=7.6)
    a2.set_yticks(range(0, 17, 4))
    a2.set_ylim(0, 16.5)
    a2.set_ylabel("Windows with non-finite\nconfidence (of 120)", fontsize=7.4)
    a2.grid(axis="x", visible=False)
    a2.set_title("B  Non-finite outputs by decoder variant (large-v3)", loc="left", fontsize=8.4, color=INK,
                 fontweight="bold")
    a2.legend(loc="upper left", fontsize=6.8, ncol=2, handlelength=1.4, columnspacing=1.0)
    if o:
        a2.text(0.0, -0.2, f"Instrumented re-decode of the {o.get('decodes')} FP16 (window, policy) pairs that "
                f"failed under the original rules: {o.get('nonfinite')}/{o.get('decodes')} reproduce,\nall "
                f"{o.get('first_bad_is_all_masked')} start at an all-masked step; still non-finite with fix A only "
                f"{A.get('nonfinite', '?')}, fix B only {B.get('nonfinite', '?')}, A + B {AB.get('nonfinite', '?')}.",
                transform=a2.transAxes, fontsize=6.6, color=INK2, va="top")
    save(fig, "Fig3_decoder_failure")


# ---------------------------------------------------------------- Figure 4: deployment feasibility
METHODS = [("Large-v3 · single pass", "v3/single", "e10", "ab_none"),
           ("Large-v3 · fallback", "v3/fallback", "e10", "ab_none_fb"),
           ("Large-v3 · G2", "v3/g2", "e10", "gate_g2_fb_ab"),
           ("Turbo · single pass", "turbo/single", "final", "turbo_ab_none"),
           ("Turbo · fallback", "turbo/fallback", "final", "turbo_ab_none_fb"),
           ("Turbo · G2", "turbo/g2", "final", "gate_g2_fb_turbo_ab")]


def fig4(reg):
    lat = reg["e18_latency"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6.5, 2.75), sharey=True, gridspec_kw={"wspace": 0.1})
    for i, (lab, mk, src, pol) in enumerate(METHODS):
        ser = V3_CORR if mk.startswith("v3") else TU_CORR
        dot(a1, i, lvl(reg, src, pol)["recall"], ser, label=False)
        s = lat["summary"][mk]
        col, m = ser[1], ser[2]
        a2.plot([s["median_s"], s["p90_s"]], [i, i], color=col, lw=2, zorder=2)
        a2.plot(s["median_s"], i, marker=m, ms=6.5, color=col, mec="white", mew=1.0, zorder=3)
        a2.plot(s["max_s"], i, marker="|", ms=8, mew=1.6, color=col, zorder=3)
    a1.set_yticks(range(len(METHODS)), [m[0] for m in METHODS], fontsize=7.6)
    a1.set_ylim(len(METHODS) - 0.5, -0.9)
    for ax in (a1, a2):
        ax.grid(axis="y", visible=False)
    a1.set_xlim(60, 95)
    a1.set_xlabel("Location recall (%), 80 R windows,\n95% CI", fontsize=7.4)
    a1.set_title("A  Recall (corrected decoder)", loc="left", fontsize=8.4, color=INK, fontweight="bold")
    a2.axvline(30, color=INK2, lw=1, ls="--", zorder=1)
    a2.text(31, -0.62, "30 s = audio length (reference only)", fontsize=6.6, color=INK2, va="center")
    a2.set_xlim(0, 75)
    a2.set_xlabel("Seconds per 30-s window (20 timed windows):\nmedian (marker), to p90 (bar end); max ( | )",
                  fontsize=7.4)
    a2.set_title("B  Processing time, MacBook Air M3", loc="left", fontsize=8.4, color=INK, fontweight="bold")
    save(fig, "Fig4_deployment")


# ---------------------------------------------------------------- tables
def pct(m, nd=1):
    lo, hi = m["ci95"]
    return f"{m['estimate'] * 100:.{nd}f} [{lo * 100:.{nd}f}, {hi * 100:.{nd}f}]"


def pp(m, scale=100, nd=1):
    lo, hi = m["ci95"]
    return f"{m['estimate'] * scale:+.{nd}f} [{lo * scale:+.{nd}f}, {hi * scale:+.{nd}f}]"


def tables(reg):
    t1 = [["Outcome", "Contrast", "Windows", "Recall (pp)", "Unmatched mentions/h"]]
    for r in reg.get("prespecified", {}).get("primary", []):
        t1.append([r["id"], r["contrast"], r["domain"], pp(r["recall"]), pp(r["unsupported_per_hour"], 1)])
    lat = reg["e18_latency"]["summary"]
    pw = reg["passes_R_weighted"]
    t2 = [["Row", "Recall", "Unmatched mentions/h", "Cost"]]
    for lab, mk, src, pol in METHODS:
        x = lvl(reg, src, pol)
        passes = pw.get(pol, reg["descriptives"].get(src, {}).get(pol, {}).get("model_passes_R_weighted"))
        if passes is None:
            raise SystemExit(f"no R-weighted pass count for {pol}")
        cost = f"{passes:.2f} passes (R-weighted); median {lat[mk]['median_s']:.1f} s per window"
        t2.append([lab + " (level, %)", pct(x["recall"]), f"{x['unsupported_per_hour']['estimate']:.1f} "
                   f"[{x['unsupported_per_hour']['ci95'][0]:.1f}, {x['unsupported_per_hour']['ci95'][1]:.1f}]", cost])
    for lab, src, name in (
            ("G2 − fallback, large-v3 (pp)", "e10", "E10b [primary] mitigation, corrected decoder: gate_g2_fb_ab - ab_none_fb (R)"),
            ("G2 − best of 4, large-v3 (pp)", "e10", "E10d [key] pass-matched, corrected: gate_g2_fb_ab - ab_e8_L4 (R)"),
            ("G2 − fallback, turbo (pp)", "final", "E15 [primary] turbo G2 mitigation, corrected: gate_g2_fb_turbo_ab - turbo_ab_none_fb (R)"),
            ("Turbo G2 − large-v3 G2 (pp)", "final", "E15 turbo vs v3 G2 (both corrected): gate_g2_fb_turbo_ab - gate_g2_fb_ab (R)"),
            ("Current warnings − no context, large-v3 (pp)", "e10", "E10 P10a [primary] ab_active_only - ab_none (R)"),
            ("Past-60-min list − current, large-v3, zone (pp)", "e10", "E10 P10b ab_accumulate_60m - ab_active_only (zone)"),
            ("Distractors added − current, large-v3, zone (pp)", "final", "E16 overload, well-matched eligible zone "
                                                                          "windows: ab_active_plus_distractors - ab_active_only (zone)")):
        c = con(reg, src, name)
        t2.append([lab, pp(c["recall"]), pp(c["unsupported_per_hour"], 1), ""])
    if "e17n1" in reg:
        a = reg["e17n1"]["provenance_A"]
        same = sum(bool(d["same_sign"]) for d in reg["e17n1"]["directions"])
        t2.append(["Annotation check (20 audited windows, descriptive)",
                   f"blind pass found {a['with_blind_provenance']}/{a['eligible_occurrences']} reference mentions",
                   f"N1 re-scoring: {same}/{len(reg['e17n1']['directions'])} contrasts same sign", ""])
    OUT.mkdir(parents=True, exist_ok=True)
    md = ["# Report tables (generated from evidence_registry.json; do not edit numbers by hand)", "",
          "## Table 1. Pre-specified outcomes (Step 4; original 0.4.3 decoder, large-v3 FP16)", ""]
    for i, r in enumerate(t1):
        md.append("| " + " | ".join(r) + " |")
        if i == 0:
            md.append("|" + "---|" * len(r))
    md += ["", "## Table 2. Key results (corrected decoder unless stated; 95% block-bootstrap CIs)", ""]
    for i, r in enumerate(t2):
        md.append("| " + " | ".join(r) + " |")
        if i == 0:
            md.append("|" + "---|" * len(r))
    (OUT / "tables.md").write_text("\n".join(md) + "\n")
    with open(OUT / "tables.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["table"] + t1[0])
        w.writerows([["1"] + r for r in t1[1:]])
        w.writerow([])
        w.writerow(["table"] + t2[0])
        w.writerows([["2"] + r for r in t2[1:]])
    print(f"-> {OUT / 'tables.md'} / tables.csv")


def main():
    reg = json.loads((EV / "evidence_registry.json").read_text())
    fig1()
    fig2(reg)
    fig3(reg)
    fig4(reg)
    tables(reg)
    (OUT / "pub_meta.json").write_text(json.dumps({"matplotlib": matplotlib.__version__,
                                                   "registry_generated_utc": reg["generated_utc"],
                                                   "sources": {k: v["sha256"] for k, v in reg["sources"].items()}},
                                                  indent=1))


if __name__ == "__main__":
    main()
