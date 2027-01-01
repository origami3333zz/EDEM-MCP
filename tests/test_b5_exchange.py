"""Offline fixtures only. Capture replay output in memory."""
from pathlib import Path
import math
import pytest
from edem_mcp import laboratory as lab


@pytest.fixture
def saved(monkeypatch):
    saved={}
    monkeypatch.setattr(lab,'output',lambda:Path('offline'))
    monkeypatch.setattr(lab,'table',lambda path,data:saved.update(rows=data))
    monkeypatch.setattr(lab,'write',lambda path,data:saved.update(inputs=data))
    return saved


def replay(ts=(.3,.4,.5),pt=(.3,.4,.5),step=.1,limit=.1):
    loads=[lab.Load(time_s=t,body='A',point_m=[0.,1.,0.],force_N=[2.,0.,0.],
                    moment_Nm=[0.,0.,0.]) for t in ts]
    poses=[lab.Pose(time_s=t,center_m=[0.,0.,0.],
                    quaternion=[(-1.)**i*1.00000005,0.,0.,0.]) for i,t in enumerate(pt)]
    return lab.edem_mbd_replay(loads,poses,step,limit)


def test_decimal_boundary_and_distant_unused_pose(saved):
    r=replay(pt=(0.,.3,.4,.5,1.))
    assert r['pose_gap_limit_checked'] and not r['connected']
    assert r['observed_max_pose_gap_s']==pytest.approx(.1)
    assert r['impulse_Ns']==pytest.approx([.4,0.,0.])
    assert r['last']['moment_at_center_Nm']==[0.,0.,-2.]
    assert saved['inputs']['max_pose_gap_s']==.1
    assert all(math.hypot(*row['quaternion'])==pytest.approx(1.,abs=1e-14) for row in saved['rows'])


def test_gap_only_between_load_samples(saved):
    with pytest.raises(Exception,match='姿态断档'):
        replay(ts=(.3,.5),pt=(.3,.5),step=.2)
    assert not saved


def test_legacy_reports_unchecked(saved):
    r=replay(pt=(.3,.5),limit=None)
    assert not r['pose_gap_limit_checked']
    assert r['observed_max_pose_gap_s']==pytest.approx(.2)


@pytest.mark.parametrize('kw,why',[
    (dict(limit=0.),'间隔上限'),(dict(limit=float('inf')),'间隔上限'),
    (dict(step=float('nan')),'时间步'),(dict(ts=(.3,.3,.5)),'重复'),
    (dict(ts=(.3,.5)),'掉帧'),(dict(pt=(.31,.4,.5)),'越界')])
def test_invalid_data_without_output(saved,kw,why):
    with pytest.raises(Exception,match=why):
        replay(**kw)
    assert not saved
