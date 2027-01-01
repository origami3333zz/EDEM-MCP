"""Synthetic assembly replay only."""
from copy import deepcopy
import numpy as np
import pytest
from edem_mcp.assembly import _check_parent_replay, _check_pose_replay


def snapshots():
    binding = dict(order=[4, 22], effective=[dict(child=22, parent=4, rotation=True)])
    matrices = np.tile(np.eye(4), (2, 2, 1, 1))
    matrices[1, :, :2, :2] = [[0., -1.], [1., 0.]]
    matrices[1, 1, 0, 3] = .125
    pose = dict(order=[4, 22], times_s=[0., .5], world_delta_matrices=matrices.tolist())
    return binding, pose


@pytest.mark.parametrize('inherit', [False, True])
def test_offline_replay(inherit):
    binding, pose = snapshots()
    binding['effective'][0]['rotation'] = inherit
    if not inherit:
        pose['world_delta_matrices'][1][1] = np.eye(4).tolist()
    _check_parent_replay(binding, deepcopy(binding))
    result = _check_pose_replay(binding, pose, deepcopy(pose))
    assert result == dict(relative_delta_checks=2, native_readback_verified=False)


@pytest.mark.parametrize('key,value,error', [
    ('child', 23, '子件 ID'), ('parent', 5, '父件 ID'),
    ('rotation', False, '旋转继承'), ('order', [22, 4], '层级顺序')])
def test_changed_binding(key, value, error):
    binding, _ = snapshots()
    current = deepcopy(binding)
    if key == 'order':
        current[key] = value
    else:
        current['effective'][0][key] = value
    with pytest.raises(Exception, match=error):
        _check_parent_replay(binding, current)


@pytest.mark.parametrize('mode,error', [
    ('child', '父件 4 子件 22 在 0.5 s'), ('both', '轨迹重算'),
    ('time', '重放时刻'), ('bad', '数值异常'), ('singular', '不可逆')])
def test_pose_difference(mode, error):
    binding, pose = snapshots()
    current = deepcopy(pose)
    a, b = current['world_delta_matrices'][1]
    if mode in ('child', 'both'):
        b[0][3] += 1.
        if mode == 'both':
            a[0][3] += 1.
    elif mode == 'time':
        current['times_s'][1] = .4
    elif mode == 'bad':
        b[1][3] = float('nan')
    else:
        a[0] = [0.] * 4
    with pytest.raises(Exception, match=error):
        _check_pose_replay(binding, pose, current)
