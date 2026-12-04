"""Broadcast alignment and blind, feed-selected clip sampling.

A video's upload date is not its air time. Each broadcast is anchored to wall
clock time with one or more anchors (an on-screen clock, or a spoken
"a warning was just issued at 8:42"). With two or more anchors we fit
utc = a + b * media_seconds and report the largest residual as the alignment
uncertainty; with one anchor the uncertainty is a configured default.

Clips are drawn uniformly at random from the disagreement windows found in the
*warning feed*. Nothing about the audio or any ASR output influences selection,
so the sample cannot favour a method.
"""

from __future__ import annotations

import csv
import random
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass
class Alignment:
    a: float           # utc epoch seconds at media time 0
    b: float           # clock rate (should be ~1)
    uncertainty_s: float
    n_anchors: int
    note: str
    start_lo: float | None = None   # interval method: earliest / latest feasible utc epoch at media 0
    start_hi: float | None = None

    def media_to_utc(self, media_s: float) -> datetime:
        return datetime.fromtimestamp(self.a + self.b * media_s, tz=timezone.utc)

    def utc_to_media(self, t: datetime) -> float:
        return (t.timestamp() - self.a) / self.b


def hms_to_s(x) -> float:
    if isinstance(x, (int, float)):
        return float(x)
    parts = [float(p) for p in str(x).split(":")]
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def anchor_utc(anchor: dict) -> datetime:
    if "utc" in anchor:
        return datetime.fromisoformat(str(anchor["utc"]).replace("Z", "+00:00")).astimezone(timezone.utc)
    local = datetime.fromisoformat(str(anchor["clock"]))
    return local.replace(tzinfo=ZoneInfo(anchor.get("tz", "America/Chicago"))).astimezone(timezone.utc)


def fit_alignment(anchors: list[dict], default_uncertainty_s: float = 60.0,
                  fixed_rate: bool = True) -> Alignment:
    """Map media seconds to UTC from clock anchors.

    fixed_rate=True (default): a recording plays in real time, so only the offset is fitted
    (mean of clock - media). On-screen clocks show whole minutes, so a free slope fitted to 2-3
    readings mostly absorbs reading error. The free slope is still computed and reported in
    `note` as a check for cuts or edits inside the video.
    """
    if not anchors:
        raise ValueError("each broadcast needs at least one time anchor")
    if all("resolution_s" in a for a in anchors):
        return _fit_intervals(anchors, default_uncertainty_s)
    xs = [hms_to_s(a["media"]) for a in anchors]
    ys = [anchor_utc(a).timestamp() for a in anchors]
    if len(anchors) == 1:
        return Alignment(ys[0] - xs[0], 1.0, default_uncertainty_s, 1,
                         "single anchor: uncertainty is the configured default, add more anchors")
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    b_free = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx > 0 else 1.0
    if fixed_rate:
        b, a = 1.0, my - mx
    else:
        b, a = b_free, my - b_free * mx
    resid = max(abs(y - (a + b * x)) for x, y in zip(xs, ys))
    # on-screen clocks show whole minutes, so never claim better than +-30 s
    unc = max(resid, 30.0)
    drift_s_per_hour = (b_free - 1.0) * 3600
    note = "ok" if resid <= 90 else f"anchors disagree by up to {resid:.0f} s: check readings or edits in the video"
    note += f"; free-fit drift {drift_s_per_hour:+.0f} s/h"
    return Alignment(a, b, unc, n, note)


def _fit_intervals(anchors: list[dict], operational_uncertainty_s: float) -> Alignment:
    """Clock readings with a display resolution (an on-screen clock showing HH:MM has resolution 60 s).

    Each reading says: true time at `media` lies in [clock, clock + resolution). So the recording's start
    (utc at media 0) lies in [clock - media, clock + resolution - media]. All readings must share a start,
    so the feasible start is the INTERSECTION of the intervals. Nominal start = its midpoint. Playback
    rate is fixed at 1. The reported uncertainty is the operational value (default 30 s) or the half-width
    of the intersection, whichever is larger; it is a working assumption, not a validated error bound
    (station clocks can lag or be set wrong, which no internal check can detect).
    """
    los, his = [], []
    for a in anchors:
        t = anchor_utc(a).timestamp()
        m = hms_to_s(a["media"])
        los.append(t - m)
        his.append(t + float(a["resolution_s"]) - m)
    lo, hi = max(los), min(his)
    n = len(anchors)
    fmt = lambda x: datetime.fromtimestamp(x, tz=timezone.utc).strftime("%H:%M:%SZ")
    if lo > hi:
        mid = (lo + hi) / 2
        return Alignment(mid, 1.0, max(operational_uncertainty_s, (lo - hi) / 2 + 30), n,
                         f"INCONSISTENT clock readings: intervals do not overlap (gap {lo - hi:.0f} s); check readings",
                         lo, hi)
    mid = (lo + hi) / 2
    return Alignment(mid, 1.0, max(operational_uncertainty_s, (hi - lo) / 2), n,
                     f"ok: {n} readings, feasible start {fmt(lo)}-{fmt(hi)} ({hi - lo:.0f} s wide)", lo, hi)


def media_duration(audio_path: str | Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(audio_path)],
        check=True, capture_output=True, text=True)
    return float(out.stdout.strip())


def windows_to_media(windows: list[dict], al: Alignment, duration_s: float) -> list[tuple[float, float]]:
    ivs = []
    for w in windows:
        s = max(0.0, al.utc_to_media(w["start"]))
        e = min(duration_s, al.utc_to_media(w["end"]))
        if e - s > 1.0:
            ivs.append((s, e))
    return ivs


def sample_clips(intervals: list[tuple[float, float]], n: int, clip_s: float, seed: int,
                 max_tries: int = 10000) -> list[tuple[float, float]]:
    """Uniform random, non-overlapping clips whose whole span lies inside a feed-selected window."""
    usable = [(s, e - clip_s) for s, e in intervals if e - s >= clip_s]
    total = sum(e - s for s, e in usable)
    if total <= 0:
        return []
    rng = random.Random(seed)
    chosen: list[tuple[float, float]] = []
    tries = 0
    while len(chosen) < n and tries < max_tries:
        tries += 1
        r = rng.uniform(0, total)
        for s, e in usable:
            if r <= e - s:
                start = s + r
                break
            r -= e - s
        clip = (start, start + clip_s)
        if all(clip[1] <= c[0] or clip[0] >= c[1] for c in chosen):
            chosen.append(clip)
    return sorted(chosen)


def extract_wav(audio_path: str | Path, start_s: float, dur_s: float, out_path: str | Path) -> None:
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start_s:.3f}", "-t", f"{dur_s:.3f}",
         "-i", str(audio_path), "-ac", "1", "-ar", "16000", str(out_path)],
        check=True)


ANNOTATION_FIELDS = ["clip_id", "heard_place_names", "roles", "unsure", "annotator", "notes"]


def write_annotation_template(clip_ids: list[str], path: str | Path) -> None:
    """Blank sheet for labelling by ear BEFORE looking at any ASR output.

    heard_place_names: every place name actually spoken, separated by ';'
    roles: one per name, same order: in_danger | safe | mention
    """
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ANNOTATION_FIELDS)
        w.writeheader()
        for cid in clip_ids:
            w.writerow({"clip_id": cid})


def to_iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat()


def seconds(td: timedelta) -> float:
    return td.total_seconds()
