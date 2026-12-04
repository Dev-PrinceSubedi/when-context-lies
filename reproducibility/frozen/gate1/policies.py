"""Step 4 context policies (docs/STEP4_ANALYSIS_PLAN.md section 3), built from the Step 2 causal replay.

Every list is computed at the window START time t, with the replay's delivery delay (a product is usable only if
issue + delay <= t). Active names always come first, so the prompt cut (223 tokens) drops history/extra names first.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import assist, replay

STATIC_POLICIES = ("none", "active_only", "accumulate_60m", "recency_15m", "delayed_5m", "delayed_15m")
SEQUENTIAL_POLICY = "history_aware"
ALL_POLICIES = STATIC_POLICIES + (SEQUENTIAL_POLICY,)
HISTORY_WINDOW_MIN = 10.0          # own outputs considered by history_aware
CANDIDATE_LOOKBACK_MIN = 60.0      # warnings that ended within this time are history candidates


PLAN_RC = {"delivery_delay_min": 1.0, "accumulate_window_min": 60.0, "recency_decay_min": 15.0, "history_lookback_min": CANDIDATE_LOOKBACK_MIN}


def lists_at(events: dict, t: datetime, rc: replay.ReplayConfig) -> dict:
    """{policy: [names]} for every non-sequential policy, plus '_candidates' for history_aware.

    Taken directly from the Step 2 replay (replay.policy_lists), so the lists are exactly the ones the Step 3
    sample and stale zone were built from. With delivery delay D (1 min):
      active_only     names of warnings active at t, using products issued by t - D (newest-updated event first)
      accumulate_60m  active, then every name in every product ISSUED in [t - 60 min, t - D] (a naive cache that
                      keeps names later dropped, cancelled or expired)
      recency_15m     active, then names of any warning active at a whole-minute sample t-1 ... t-15 min; this
                      includes ended warnings AND names removed by a partial cancellation or an update
      _candidates     the same with a 60-min lookback, minus names active now (history_aware's candidate pool)
      delayed_5m/15m  products known by t - D - 5 (15) min, with expiry still judged at t: delayed product
                      AVAILABILITY, not a snapshot of the list as it stood 5 (15) min earlier
    """
    for k, v in PLAN_RC.items():
        if float(getattr(rc, k)) != v:
            raise ValueError(f"replay config {k}={getattr(rc, k)} but the plan fixes {v}")
    if not {5.0, 15.0} <= {float(d) for d in rc.delayed_feeds_min}:
        raise ValueError("replay config must include delayed feeds of 5 and 15 min")
    pl = replay.policy_lists(events, t, rc)
    return {"none": [], "active_only": pl["active_only"], "accumulate_60m": pl["accumulate"],
            "recency_15m": pl["recency_decay"], "delayed_5m": pl["delayed_5"], "delayed_15m": pl["delayed_15"],
            "_candidates": pl["_history_candidates"]}


def window_flags(events: dict, t: datetime, rc: replay.ReplayConfig, alignment_uncertainty_s: float) -> dict:
    """Warning-data-only flags (no ASR output): would the active list differ under a delivery delay of 0 or 2 min,
    or with the clock shifted by the alignment uncertainty? Used for pre-specified sensitivity subsets."""
    inc = rc.include_counties
    base = set(replay._active(events, t, timedelta(minutes=rc.delivery_delay_min), inc)[0])
    dly = any(set(replay._active(events, t, timedelta(minutes=dm), inc)[0]) != base for dm in (0.0, 2.0))
    u = timedelta(seconds=alignment_uncertainty_s)
    aln = any(set(replay._active(events, t + o, timedelta(minutes=rc.delivery_delay_min), inc)[0]) != base
              for o in (-u, u))
    return {"delay_sensitive": dly, "alignment_sensitive": aln}


def _tokens(text: str) -> list[str]:
    return assist.norm_tokens(text)


def said(name: str, text_tokens: list[str]) -> bool:
    """Does the normalized name occur as a whole-token sequence in the text? 'X County' also matches a bare 'X'
    followed by 'county' only (the exact form) — no partial-word matches."""
    n = _tokens(name)
    if not n:
        return False
    L = len(n)
    return any(text_tokens[i:i + L] == n for i in range(len(text_tokens) - L + 1))


def history_select(active: list[str], candidates: list[str], own_history: list[tuple[datetime, str]],
                   t: datetime, window_min: float = HISTORY_WINDOW_MIN) -> tuple[list[str], list[str]]:
    """history_aware list at t: active names, then the candidates that the policy's OWN outputs contained in
    [t - window, t), most recent first. own_history = [(window start, output text)] of earlier windows only."""
    lo = t - timedelta(minutes=window_min)
    recent = sorted([(ts, txt) for ts, txt in own_history if lo <= ts < t], key=lambda x: x[0], reverse=True)
    last_seen = {}
    for ts, txt in recent:
        toks = _tokens(txt)
        for c in candidates:
            if c not in last_seen and said(c, toks):
                last_seen[c] = ts
    picked = sorted(last_seen, key=lambda c: last_seen[c], reverse=True)
    return replay._dedupe(active + picked), picked
