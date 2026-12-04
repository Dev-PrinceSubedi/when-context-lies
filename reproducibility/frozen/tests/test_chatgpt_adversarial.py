import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))  # added so pytest finds gate1
"""Independent adversarial tests for Claude's Gate 1 pipeline.

Run inside an extracted gate1_feasibility project:
  python -m pytest -q /path/to/test_gate1_adversarial.py

The three assertions are expected to FAIL on the original 2026-11-23 ZIP.
They express requirements to fix, not claims that the bundled tests fail.
"""
from datetime import datetime, timedelta, timezone

from gate1.replay import Update, ReplayConfig, policy_lists, timeline
from gate1.report import build_report
from gate1.score import score


def test_context_windows_include_potential_history_aware_difference():
    now = datetime(2020, 4, 19, 22, tzinfo=timezone.utc)
    u = Update(
        event_key="K.JAN.TO.W.0001.2020", action="NEW",
        issue=now - timedelta(hours=2), end=now - timedelta(minutes=30),
        names=["Hattiesburg"], counties=[], ugcs=[], product_id="P", phenomena="TO"
    )
    events = {u.event_key: [u]}
    cfg = ReplayConfig(delivery_delay_min=0, accumulate_window_min=60,
                       recency_decay_min=15, history_lookback_min=60)
    lists = policy_lists(events, now, cfg)
    assert lists["active_only"] == []
    assert "Hattiesburg" in lists["_history_candidates"]
    # A name from a long-running warning recently expired: the history-aware
    # method may include it even if the other feed-only policies are identical.
    row = timeline(events, now, now, cfg)[0]
    assert row["context_disagreement"], (
        "Sampling windows omit a potential difference between the PRIMARY "
        "Active-only and History-aware policies."
    )


def test_reference_entity_mentions_are_counted_by_occurrence():
    clip = {"clip_id": "c", "media_start": 0, "media_end": 30,
            "outbreak": "E", "lists": {"active_only": ["Jackson"]},
            "history_candidates": []}
    ann = {"c": {"complete": True,
                 "names": ["Jackson", "Jackson"],
                 "roles": ["mention", "mention"], "unsure": False}}
    outputs = [
        {"clip_id": "c", "condition": "none", "text": "Jackson Jackson"},
        {"clip_id": "c", "condition": "active_only", "text": "Jackson"},
    ]
    scored = score([clip], outputs, ann)
    assert scored["check3"]["verified_names"] == 2, (
        "One town mentioned twice is incorrectly counted only once."
    )


def test_missing_warning_diagnostics_cannot_pass_replay_check():
    report = build_report({}, "test", {}, {}, {}, {}, None)
    first_check = report.split("## Check 2")[0]
    assert "**Status: PASS" not in first_check, (
        "Replay check can PASS even when no warning data were loaded."
    )
