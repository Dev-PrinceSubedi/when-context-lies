"""Figure 2: what the National Weather Service had issued, minute by minute, during each broadcast.

Reads the outputs of `run_gate1.py replay` (updates.json, scope.json, broadcast_meta.json) and draws,
for every IN-SCOPE warning, a bar from issuance to end, with follow-up statements marked.
Broadcast spans (from the clock alignment) are shaded. Retrospective view: bar ends use the full record;
the experiment itself only ever uses what was known at each minute.

Usage (from gate1_feasibility/):
  python3 tools/plot_timeline.py --config config.yaml
Writes outputs/figures/fig02_timeline_<outbreak>.png and .pdf
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate1 import replay  # noqa: E402
from gate1.nwsparse import ENDING_ACTIONS  # noqa: E402

COLORS = {"TO": "#c0392b", "SV": "#e67e22"}
LABEL = {"TO": "Tornado warning", "SV": "Severe thunderstorm warning"}
TZ = ZoneInfo("America/Chicago")


def t(x: str) -> datetime:
    return datetime.fromisoformat(str(x).replace("Z", "+00:00"))


def load_updates(path: Path) -> dict[str, list[replay.Update]]:
    raw = json.loads(path.read_text())
    out = {}
    for k, ups in raw.items():
        out[k] = [replay.Update(**{**u, "issue": t(u["issue"]), "end": t(u["end"]) if u.get("end") else None})
                  for u in ups]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    a = ap.parse_args()
    cfg = yaml.safe_load(Path(a.config).read_text())
    out = Path(cfg.get("out_dir", "outputs"))
    figdir = out / "figures"
    figdir.mkdir(parents=True, exist_ok=True)
    for ob in cfg["outbreaks"]:
        d = out / "outbreaks" / ob["id"]
        if not (d / "updates.json").exists():
            print(f"{ob['id']}: run `replay` first", file=sys.stderr)
            continue
        events = load_updates(d / "updates.json")
        radius = None
        if (d / "scope.json").exists():
            sc = json.loads((d / "scope.json").read_text())
            radius = int(sc["radii_km"][0])
            keep = {r["event_key"] for r in sc["events"] if r.get(f"in_{radius}km")}
            events = {k: v for k, v in events.items() if k in keep}
        spans = []
        for b in cfg["broadcasts"]:
            if b["outbreak"] != ob["id"]:
                continue
            bm = out / "broadcasts" / b["id"] / "timeline.jsonl"
            if bm.exists():
                rows = [json.loads(l) for l in bm.read_text().splitlines()]
                spans.append((b["id"], t(rows[0]["utc"]), t(rows[-1]["utc"]), sum(r["near_transition"] for r in rows), len(rows)))
        if not events:
            print(f"{ob['id']}: no in-scope events", file=sys.stderr)
            continue
        far = max(u.issue for v in events.values() for u in v) + timedelta(hours=12)
        if spans:   # show only the broadcast night: 60 min before the first broadcast to 30 min after the last
            w0 = min(sp[1] for sp in spans) - timedelta(minutes=60)
            w1 = max(sp[2] for sp in spans) + timedelta(minutes=30)
            def _overlaps(ups):
                st = replay.event_state(ups, far, far)
                e = st.ended_at or max((u.end for u in ups if u.end), default=st.last_update)
                return st.first_issue <= w1 and e >= w0
            events = {k: v for k, v in events.items() if _overlaps(v)}
        bars = []
        for k, ups in events.items():
            st = replay.event_state(ups, far, far)
            end = st.ended_at or max((u.end for u in ups if u.end), default=st.last_update)
            office, ph, _, etn, _ = k.split(".")
            bars.append((st.first_issue, end, ph, f"{'TOR' if ph == 'TO' else 'SVR'} {office[1:]} #{int(etn)}", ups))
        bars.sort(key=lambda b: b[0])
        h = max(3.2, 0.32 * len(bars) + 2.2)
        fig, ax = plt.subplots(figsize=(11, h))
        for i, (s, e, ph, lab, ups) in enumerate(bars):
            y = len(bars) - 1 - i
            ax.barh(y, (e - s).total_seconds() / 86400, left=s.astimezone(TZ), height=0.6,
                    color=COLORS.get(ph, "grey"), alpha=0.85, edgecolor="none")
            # one marker per follow-up PRODUCT: a product can cancel some areas and continue others
            prods = {}
            for u in ups:
                prods.setdefault(u.product_id, []).append(u)
            first_pid = ups[0].product_id
            for pid, group in prods.items():
                if pid == first_pid:
                    continue
                ending = any(g.action in ENDING_ACTIONS for g in group)
                continuing = any(g.action not in ENDING_ACTIONS for g in group)
                tt = group[0].issue.astimezone(TZ)
                if ending and continuing:      # partial cancellation: some counties removed, warning goes on
                    ax.plot(tt, y, marker="v", color="#555555", ms=6, mew=0)
                elif ending:                   # whole warning cancelled or expired: bar ends here
                    ax.plot(tt, y, marker="x", color="black", ms=6, mew=1.4)
                else:                          # update that keeps the whole warning
                    ax.plot(tt, y, marker="|", color="black", ms=7, mew=1.2)
        for j, (bid, s, e, nflag, n) in enumerate(spans):
            ax.axvspan(s.astimezone(TZ), e.astimezone(TZ), color="#3b6fb6", alpha=0.10, lw=0)
            ax.text(s.astimezone(TZ), 0.995, f" {bid} on air", fontsize=8, color="#3b6fb6", va="top",
                    transform=ax.get_xaxis_transform())
        if spans:
            ax.set_xlim(w0.astimezone(TZ), w1.astimezone(TZ))
        ax.set_ylim(-0.8, len(bars) + 0.4)   # headroom for the on-air labels
        ax.set_yticks(range(len(bars)))
        ax.set_yticklabels([b[3] for b in reversed(bars)], fontsize=7)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%-I:%M %p", tz=TZ))
        ax.set_xlabel("Local time (America/Chicago)")
        ttl = f"Warnings in effect, {ob['id']}  (retrospective view; bar = issue to effective end; no marker at end = expired on time)"
        if radius:
            ttl += f"\nwarning areas intersecting {radius} km of the station"
        ax.set_title(ttl, fontsize=11)
        handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in COLORS.values()]
        handles += [plt.Line2D([], [], marker="|", ls="", color="black"),
                    plt.Line2D([], [], marker="v", ls="", color="#555555", mew=0),
                    plt.Line2D([], [], marker="x", ls="", color="black"),
                    plt.Rectangle((0, 0), 1, 1, color="#3b6fb6", alpha=0.15)]
        fig.legend(handles, list(LABEL.values()) + ["update (whole area continues)",
                   "partial cancellation (some areas removed)", "whole warning cancelled / expired", "broadcast on air"],
                   fontsize=7, loc="lower center", ncol=3, frameon=False)
        ax.grid(axis="x", alpha=0.3)
        fig.tight_layout(rect=(0, 0.05, 1, 1))
        for ext in ("png", "pdf"):
            fig.savefig(figdir / f"fig02_timeline_{ob['id']}.{ext}", dpi=200)
        plt.close(fig)
        info = "; ".join(f"{bid}: {nf}/{n} min near a change" for bid, _, _, nf, n in spans)
        print(f"{ob['id']}: {len(bars)} in-scope warnings plotted -> {figdir}/fig02_timeline_{ob['id']}.png  [{info}]")


if __name__ == "__main__":
    main()
