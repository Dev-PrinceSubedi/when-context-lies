"""Independent adversarial tests for updated Gate 1 package (Nov 23, 2026).

Place in gate1_feasibility/tests/ and run: python -m pytest -q tests/test_round2_adversarial.py
These are intentionally failing tests against the uploaded updated ZIP.
"""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import csv
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_gate1
from gate1 import asr, crosscheck, nwsparse, replay, report, score

FIX = Path(__file__).parent / 'fixtures' / 'synthetic_products.txt'


def test_missing_middle_update_must_not_be_certified_complete():
    """Latest-event index cannot prove intermediate updates were captured.

    Keep NEW at 01:05 and EXP at 01:46; delete the 01:25 CAN+CON partial
    cancellation. A final-state VTEC index still has the same event keys and
    final update timestamps, but context between 01:25 and 01:46 is wrong.
    """
    segs = nwsparse.parse_dump(FIX.read_text(), datetime(2020, 4, 20, tzinfo=timezone.utc))
    full = replay.group_by_event(replay.segments_to_updates(segs))
    corrupted = {k: [u for u in ups if u.issue.minute != 25] for k, ups in full.items()}
    index = {k: {'updated': max(u.issue for u in ups), 'status': {'EXP'}} for k, ups in full.items()}
    cc = crosscheck.compare(corrupted, index)
    diag = replay.diagnostics(corrupted, [s for s in segs if s.issue.minute != 25])
    gate_status, _ = report.check1_status({}, {'outbreak': diag}, ['outbreak'], {'outbreak': cc})
    assert gate_status != 'PASS', ('Lost a real intermediate CAN/CON warning update, '
                                    'but Gate 1 still declares the raw warning timeline complete. '
                                    'A final-state event index alone cannot certify full history.')


def test_gate4_must_not_pass_if_primary_policy_pair_is_unchanged():
    """A secondary 'accumulate' change must not validate Active-only vs History-aware P1."""
    clips, anns, rows = [], {}, []
    for i in range(10):
        cid = f'clip_{i}'
        ob = 'outbreak_a' if i < 5 else 'outbreak_b'
        clips.append({'clip_id': cid, 'outbreak': ob, 'media_start': 0, 'media_end': 30,
                      'lists': {'active_only': ['Hattiesburg'],
                                'accumulate': ['Hattiesburg', 'Jackson']},
                      'history_candidates': []})
        anns[cid] = {'complete': True, 'names': [], 'roles': [], 'unsure': False}
        for condition, utterance in [('none', 'Quiet afternoon'),
                                     ('active_only', 'Quiet afternoon'),
                                     ('history_aware', 'Quiet afternoon'),
                                     ('accumulate', 'Jackson')]:
            rows.append({'clip_id': cid, 'condition': condition, 'text': utterance})
    scores = score.score(clips, rows, anns)
    md = report.build_report({}, 'synthetic prereg', {}, {}, {}, {'n_clips': 10}, scores)
    gate4 = md.split('## Check 4:')[1].split('## Check 5:')[0]
    assert '**Status: PASS**' not in gate4, ('Gate check 4 PASSes because accumulate changes '
                                            'while primary P1 active_only/history_aware '
                                            'are identical. Require a P1-specific diagnostic.')


def test_rerunning_same_clip_id_after_input_change_must_invalidate_old_asr(tmp_path, monkeypatch):
    """Clip identifiers alone cannot establish that saved ASR matches current audio.

    A new sampling run may reuse clip_id with a different wav. Existing ASR rows
    are silently re-used for the new audio, unless the transcript cache is
    validated against clip/audio hashes or forcibly invalidated.
    """
    out = tmp_path / 'outputs'
    out.mkdir()
    th = tmp_path / 'thresholds.yaml'
    th.write_text('check3_min_verified_names: 40\n')
    report.preregister(th, out)
    old = out / 'old.wav'
    new = out / 'new.wav'
    old.write_bytes(b'old fake audio')
    new.write_bytes(b'new fake audio')
    # The old ASR result and fresh clip manifest have the SAME clip_id.
    (out / 'asr.jsonl').write_text('{"clip_id":"clip_0","condition":"none","text":"old speech"}\n')
    (out / 'clips.jsonl').write_text(
        '{"clip_id":"clip_0","wav":"' + str(new) + '","lists":{},"history_candidates":[]}\n')
    with (out / 'annotations.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['clip_id', 'heard_place_names', 'roles', 'unsure', 'annotator', 'notes'])
        writer.writerow(['clip_0', '', '', '', 'human', ''])
    calls = []
    class FakeTranscriber:
        def __init__(self, *args, **kwargs):
            self.counter = type('C', (), {'exact':True, 'count': lambda self,text:len(text.split())})()
        def transcribe(self, wav, prompt):
            calls.append((wav, prompt))
            return 'new speech'
    monkeypatch.setattr(asr, 'Transcriber', FakeTranscriber)
    cfg = {'_out':out, 'thresholds_file':str(th), 'asr':{'backend':'faster-whisper'}}
    try:
        run_gate1.cmd_asr(cfg)
    except SystemExit:
        return  # properly refusing mismatched cached results is acceptable
    assert calls, ('No new ASR was computed and no error raised, despite new sampled audio '
                   'with an old clip_id. Must use audio hashes / clip manifests.')
