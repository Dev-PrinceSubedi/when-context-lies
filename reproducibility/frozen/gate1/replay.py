"""Causal replay of NWS warnings and context-selection policies.

Leakage rule: at broadcast time t the system may use a product only if
    product.issue + delivery_delay <= t.
Nothing is read from the final state of an event. An event without an explicit
CAN/EXP product is treated as expired at the end time stated in its latest
*known* VTEC string; that inference is recorded in the diagnostics.

Policies (each returns an ordered list of names at time t):
  active_only     warnings active at t
  accumulate      every warning with any update in the last W minutes, expiry ignored
  recency_decay   active first, then warnings that ended within d minutes (newest first)
  delayed_<D>     active_only as seen through a feed delayed by D minutes (simulated stress test)
History-aware selection needs past ASR output, so it is completed in asr.py from
`recently_ended` candidates exported here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .nwsparse import ENDING_ACTIONS, Segment, normalize_name

MAIN_POLICIES = ("active_only", "accumulate", "recency_decay")
# Windows are selected on a feed-only SUPERSET: 'history_superset' = active names plus every
# history candidate, i.e. the largest list history-aware selection could ever produce at t.
# Any moment where history-aware could differ from active-only is therefore eligible,
# without looking at audio or ASR output (fix for ChatGPT adversarial test 1).
COMPARED = MAIN_POLICIES + ("history_superset",)


def compared_sets(pl: dict) -> dict[str, frozenset]:
    sets = {p: frozenset(normalize_name(n) for n in pl[p]) for p in MAIN_POLICIES}
    sets["history_superset"] = frozenset(
        normalize_name(n) for n in pl["active_only"] + pl["_history_candidates"])
    return sets


@dataclass
class Update:
    event_key: str
    action: str
    issue: datetime
    end: datetime | None
    names: list[str]
    counties: list[str]
    ugcs: list[str]
    product_id: str
    phenomena: str
    polygon: list = field(default_factory=list)   # (lat, lon) vertices from this segment's LAT...LON
    storm_names: list = field(default_factory=list)   # storm-position places, kept separate (ablation)


@dataclass
class EventState:
    key: str
    first_issue: datetime
    last_update: datetime
    active: bool
    ended_at: datetime | None
    end_reason: str | None  # 'explicit' | 'vtec_end' | None
    names: list[str]
    counties: list[str]


@dataclass
class ReplayConfig:
    delivery_delay_min: float = 1.0
    accumulate_window_min: float = 60.0
    recency_decay_min: float = 15.0
    delayed_feeds_min: tuple[float, ...] = (5.0, 15.0, 30.0)
    history_lookback_min: float = 60.0
    include_counties: bool = True
    step_seconds: int = 60


def segments_to_updates(segments: list[Segment]) -> list[Update]:
    ups = []
    for s in segments:
        for v in s.vtecs:
            ups.append(Update(
                event_key=v.event_key(s.issue.year), action=v.action, issue=s.issue, end=v.end,
                names=list(s.names), counties=list(s.counties), ugcs=list(s.ugcs),
                product_id=s.product_id, phenomena=v.phenomena, polygon=list(s.polygon),
                storm_names=list(getattr(s, "storm_names", [])),
            ))
    ups.sort(key=lambda u: (u.issue, u.product_id))
    return ups


def group_by_event(updates: list[Update]) -> dict[str, list[Update]]:
    g: dict[str, list[Update]] = defaultdict(list)
    for u in updates:
        g[u.event_key].append(u)
    return dict(g)


def event_state(ups: list[Update], t_known: datetime, t_eval: datetime) -> EventState | None:
    """State of one event using only updates issued at or before t_known."""
    known = [u for u in ups if u.issue <= t_known]
    if not known:
        return None
    by_product: dict[str, list[Update]] = defaultdict(list)
    order: list[str] = []
    for u in known:
        if u.product_id not in by_product:
            order.append(u.product_id)
        by_product[u.product_id].append(u)

    names: list[str] = []
    counties: list[str] = []
    end_known: datetime | None = None
    explicit_end: datetime | None = None
    for pid in order:
        group = by_product[pid]
        continuing = [u for u in group if u.action not in ENDING_ACTIONS]
        ending = [u for u in group if u.action in ENDING_ACTIONS]
        if continuing:
            explicit_end = None  # a later continuation (e.g. a correction) reopens it
            seg_names = [n for u in continuing for n in u.names]
            seg_counties = [c for u in continuing for c in u.counties]
            if seg_names:
                names = _dedupe(seg_names)
            if seg_counties:
                counties = _dedupe(seg_counties)
            elif ending:
                # partial cancellation: drop counties named in the cancelled segment(s)
                gone = {normalize_name(c) for u in ending for c in u.counties}
                counties = [c for c in counties if normalize_name(c) not in gone]
            ends = [u.end for u in continuing if u.end is not None]
            if ends:
                end_known = max(ends)
        else:
            explicit_end = group[0].issue

    if explicit_end is not None:
        active, ended_at, reason = False, explicit_end, "explicit"
    elif end_known is not None and t_eval >= end_known:
        active, ended_at, reason = False, end_known, "vtec_end"
    else:
        active, ended_at, reason = True, None, None
    return EventState(
        key=ups[0].event_key, first_issue=known[0].issue, last_update=known[-1].issue,
        active=active, ended_at=ended_at, end_reason=reason, names=names, counties=counties,
    )


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for it in items:
        k = normalize_name(it)
        if k and k not in seen:
            seen.add(k)
            out.append(it)
    return out


def _names(st: EventState, include_counties: bool) -> list[str]:
    return st.names + (st.counties if include_counties else [])


def states_at(events: dict[str, list[Update]], t: datetime, delay: timedelta) -> list[EventState]:
    out = []
    for ups in events.values():
        st = event_state(ups, t - delay, t)
        if st is not None:
            out.append(st)
    return out


def _active(events, t: datetime, delay: timedelta, inc: bool) -> tuple[list[str], list[str]]:
    sts = sorted((s for s in states_at(events, t, delay) if s.active), key=lambda s: s.last_update, reverse=True)
    return _flatten(sts, inc), [s.key for s in sts]


def _recently_active(events, t: datetime, delay: timedelta, inc: bool, lookback_min: float,
                     step_min: float = 1.0) -> tuple[list[str], list[str]]:
    """Names (and events) active at ANY moment in (t - lookback, t), newest first.

    Covers both ended warnings and towns dropped by a partial cancellation.
    """
    names, keys = [], []
    k = 1
    while k * step_min <= lookback_min:
        n, e = _active(events, t - timedelta(minutes=k * step_min), delay, inc)
        names += n
        keys += e
        k += 1
    return _dedupe(names), list(dict.fromkeys(keys))


def policy_lists(events: dict[str, list[Update]], t: datetime, cfg: ReplayConfig) -> dict:
    """Return {policy: [names...]} plus the event keys behind each list and history candidates.

    active_only     names in warnings active at t
    accumulate      a naive cache: every name in every product issued in the last W minutes,
                    including towns later dropped or expired, plus active names
    recency_decay   active names, then names active at any moment in the last d minutes
    history cands   names active at any moment in the last H minutes but not now
    """
    delay = timedelta(minutes=cfg.delivery_delay_min)
    inc = cfg.include_counties
    active, active_keys = _active(events, t, delay, inc)
    act_norm = {normalize_name(n) for n in active}

    acc_cut = t - timedelta(minutes=cfg.accumulate_window_min)
    acc_ups = sorted((u for ups in events.values() for u in ups if acc_cut <= u.issue <= t - delay),
                     key=lambda u: u.issue, reverse=True)
    acc_names = _dedupe(active + [n for u in acc_ups for n in (u.names + (u.counties if inc else []))])
    acc_keys = list(dict.fromkeys(active_keys + [u.event_key for u in acc_ups]))

    dec_names, dec_keys = _recently_active(events, t, delay, inc, cfg.recency_decay_min)
    hist_names, hist_keys = _recently_active(events, t, delay, inc, cfg.history_lookback_min)
    hist_names = [n for n in hist_names if normalize_name(n) not in act_norm]

    out = {
        "active_only": active,
        "accumulate": acc_names,
        "recency_decay": _dedupe(active + dec_names),
        "_history_candidates": hist_names,
        "_events": {
            "active_only": active_keys,
            "accumulate": acc_keys,
            "recency_decay": list(dict.fromkeys(active_keys + dec_keys)),
            "_history_candidates": hist_keys,
        },
    }
    for d in cfg.delayed_feeds_min:
        dsts = states_at(events, t, delay + timedelta(minutes=d))
        dact = sorted([s for s in dsts if s.active], key=lambda s: s.last_update, reverse=True)
        out[f"delayed_{int(d)}"] = _flatten(dact, inc)
        out["_events"][f"delayed_{int(d)}"] = [s.key for s in dact]
    return out


def _flatten(states: list[EventState], include_counties: bool) -> list[str]:
    return _dedupe([n for s in states for n in _names(s, include_counties)])


def timeline(events: dict[str, list[Update]], start: datetime, end: datetime, cfg: ReplayConfig) -> list[dict]:
    rows, t = [], start
    step = timedelta(seconds=cfg.step_seconds)
    while t <= end:
        pl = policy_lists(events, t, cfg)
        sets = compared_sets(pl)
        rows.append({
            "utc": t,
            "lists": {k: v for k, v in pl.items() if not k.startswith("_")},
            "history_candidates": pl["_history_candidates"],
            "events": pl["_events"],
            "context_disagreement": len(set(sets.values())) > 1,
            "pairs_differing": [f"{a}|{b}" for i, a in enumerate(COMPARED)
                                for b in COMPARED[i + 1:] if sets[a] != sets[b]],
        })
        t += step
    return rows


def windows_from_timeline(rows: list[dict], step_seconds: int) -> list[dict]:
    """Merge consecutive disagreeing time steps into windows chosen by the feed alone."""
    wins, cur = [], None
    for r in rows:
        if r["context_disagreement"]:
            if cur is None:
                cur = {"start": r["utc"], "end": r["utc"], "pairs": set(r["pairs_differing"]), "events": set()}
            cur["end"] = r["utc"]
            cur["pairs"].update(r["pairs_differing"])
            ev = r["events"]
            sets = [set(ev[k]) for k in MAIN_POLICIES]
            sets.append(set(ev["active_only"]) | set(ev["_history_candidates"]))
            cur["events"].update(set.union(*sets) - set.intersection(*sets))
        elif cur is not None:
            wins.append(cur)
            cur = None
    if cur is not None:
        wins.append(cur)
    out = []
    for w in wins:
        end = w["end"] + timedelta(seconds=step_seconds)
        out.append({
            "start": w["start"], "end": end,
            "minutes": (end - w["start"]).total_seconds() / 60.0,
            "pairs": sorted(w["pairs"]), "events": sorted(w["events"]),
        })
    return out


def episodes(events: dict[str, list[Update]], start: datetime, end: datetime, cfg: ReplayConfig) -> list[dict]:
    """Expiration/update episodes: times when an event ends or its name list changes, as known then."""
    delay = timedelta(minutes=cfg.delivery_delay_min)
    out = []
    for key, ups in events.items():
        prev = None
        moments = sorted({u.issue + delay for u in ups} |
                         {u.end for u in ups if u.end is not None})
        for m in moments:
            if not (start <= m <= end):
                continue
            st = event_state(ups, m - delay, m)
            if st is None:
                continue
            sig = (st.active, tuple(normalize_name(n) for n in st.names))
            if prev is not None and sig != prev:
                kind = "end" if (prev[0] and not st.active) else "update"
                out.append({"event_key": key, "utc": m, "kind": kind,
                            "end_reason": st.end_reason if kind == "end" else None})
            prev = sig
    out.sort(key=lambda e: e["utc"])
    return out


def diagnostics(events: dict[str, list[Update]], segments: list[Segment], max_gap_min: float = 30.0) -> dict:
    """Gate check 1: is the update history complete enough to replay without hindsight?"""
    per_event = {}
    etns: dict[str, set[int]] = defaultdict(set)
    for key, ups in events.items():
        office, phen, sig, etn, year = key.split(".")
        etns[f"{office}.{phen}.{year}"].add(int(etn))
        actions = [u.action for u in ups]
        per_event[key] = {
            "n_updates": len({u.product_id for u in ups}),
            "first_action": actions[0],
            "has_new": "NEW" in actions or "EXA" in actions or "EXB" in actions,
            "explicit_end": any(a in ENDING_ACTIONS for a in actions),
            "first_issue": ups[0].issue.isoformat(),
            "last_issue": ups[-1].issue.isoformat(),
            "products_without_names": sum(1 for u in ups if not u.names),
        }
    gaps = {}
    for k, s in etns.items():
        if len(s) > 1:
            missing = sorted(set(range(min(s), max(s) + 1)) - s)
            if missing:
                gaps[k] = missing
    n_seg = len(segments)
    cont = [s for s in segments if any(v.action not in ENDING_ACTIONS for v in s.vtecs)]
    return {
        "n_events": len(events),
        "n_segments": n_seg,
        "events_missing_new": sorted(k for k, v in per_event.items() if not v["has_new"]),
        "events_end_inferred_from_vtec": sorted(k for k, v in per_event.items() if not v["explicit_end"]),
        "etn_gaps": gaps,
        "update_gaps": _update_gaps(events, max_gap_min),
        # share of NEW/CON segments from which no town name was extracted (parser coverage check)
        "segments_without_names_frac": (sum(1 for s in cont if not s.names) / len(cont)) if cont else None,
        "per_event": per_event,
        "notes": [
            "ETN gaps can be legitimate (warnings issued outside the fetched dates or for other phenomena); "
            "check each against the IEM VTEC browser before treating it as a missing product.",
            "events_end_inferred_from_vtec are not leaks: the end time used is the one known at each moment.",
        ],
    }


def _update_gaps(events, max_gap_min):
    from .crosscheck import update_gaps
    return update_gaps(events, max_gap_min)


def dump_json(obj, path) -> None:
    def default(o):
        if isinstance(o, datetime):
            return o.isoformat()
        if isinstance(o, (set, frozenset)):
            return sorted(o)
        raise TypeError(type(o))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, default=default)


def with_storm_positions(events: dict[str, list[Update]], include: bool) -> dict[str, list[Update]]:
    """Context names = impacted/"will be near" places, plus (if include) storm-position places.
    Applied once to the event feed, so every policy sees exactly the same warning information;
    include=False is the ablation. The original fields stay separate in each Update."""
    out = {}
    for k, ups in events.items():
        new = []
        for u in ups:
            names = _dedupe(list(u.names) + (list(u.storm_names) if include else []))
            new.append(Update(**{**u.__dict__, "names": names}))
        out[k] = new
    return out
