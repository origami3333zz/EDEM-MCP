"""Offline frame fixtures, no solver or deck access."""
import json
import pytest
from edem_mcp.workspace import _audit_sampling


def frame(n, t, present=True):
    return dict(frame=n, time_s=t, particles={'0': 2}, state='partial',
                fields={'ParticleTypes/0/ids': [2]} if present else {},
                missing_or_wrong_size=[])


def audit(tmp_path, rows, interval=0.5):
    save = {}
    out = tmp_path/'readiness.jsonl'
    _audit_sampling(iter(rows), [dict(goal='ids', required=['time', 'IDs'])],
                    interval, out, save)
    evidence = [json.loads(s) for s in out.read_text('utf8').splitlines()]
    assert len(evidence) == save['frame_count']
    return save, save['goal_readiness']['ids']


def test_missing_middle_at_regular_cadence(tmp_path):
    save, item = audit(tmp_path, [frame(0, 0), frame(1, .25, False),
                                  frame(2, .5, False), frame(3, .75)])
    assert save['cadence_sufficient'] is True
    assert save['actual_sampling_sufficient'] is False
    assert save['first_unconfirmed']['ids'] == dict(frame=1, fields=['IDs'])
    assert item['max_gap_s'] == .75 and item['coverage'] == 'partial'
    assert item['missing'] == {'IDs': 2}


@pytest.mark.parametrize('times,expected', [([0, .5], True), ([0, .75], False),
                                             ([0], None), ([], None)])
def test_output(tmp_path, times, expected):
    save, item = audit(tmp_path, [frame(i, t) for i, t in enumerate(times)])
    assert save['empty_output'] == (not times)
    assert save['actual_sampling_sufficient'] is expected
    assert item['continuous_sampling_verified'] is bool(expected)
    assert item['coverage'] == ('complete' if times else 'no_frames')
    assert save['undersampled_frames_first50'] == ([1] if expected is False else [])


def test_no_confirmed_fields(tmp_path):
    save, item = audit(tmp_path, [frame(0, 0, False), frame(1, .5, False)])
    assert not save['empty_output'] and item['coverage'] == 'no_complete_frames'
    assert save['actual_sampling_sufficient'] is False


@pytest.mark.parametrize('bad', [0., -.1, None, float('nan'), float('inf'), True])
def test_invalid_times(tmp_path, bad):
    with pytest.raises(Exception, match='保存时间'):
        audit(tmp_path, [frame(0, 0), frame(1, bad)])
