from pathlib import Path
import pytest
from edem_mcp import checkpoints as cp,core


def rule(limit=1.):
    return cp.Rule(metric='mass_kg',compare='ge',limit=limit,hold_s=.1)


def test_exact_duration_and_rule_change():
    previous=cp.decide([rule()],[2.],.2,{})
    assert cp.decide([rule()],[2.],.3,previous)['0']['trigger']
    assert not cp.decide([rule(1.5)],[2.],.3,previous)['0']['trigger']
    assert not cp.decide([rule()],[2.],.29999,previous)['0']['trigger']
    assert cp.decide([rule()],[0.],.3,previous)['0']['since_s'] is None


@pytest.mark.parametrize('t',[float('nan'),float('inf'),-1.,True])
def test_time(t):
    with pytest.raises(Exception,match='时刻无效'):
        cp.decide([rule()],[2.],t,{})


def test_replay_gaps_and_missing(monkeypatch):
    times=[.3,.4,.6,.7,.8,.9]
    data=[dict(time_s=t,mass=None if t==.7 else 2.) for t in times]
    meta=dict(rows=len(data),times=times,fingerprint=cp.digest('fp'))
    monkeypatch.setattr(core,'bridge',lambda *a,**k:dict(frames=6,full_count=6,invalid=False))
    monkeypatch.setattr(cp,'extract',lambda *a:(Path('.'),meta,None))
    monkeypatch.setattr(cp,'lines',lambda p:iter(data))
    monkeypatch.setattr(cp,'fingerprint',lambda p:'fp')
    result=cp.replay('mock','fp',[rule()],.1)
    assert [r['gap_reset'] for r in result['frames']]==[False,False,True,False,False,False]
    assert [r['conditions'][0]['trigger'] for r in result['frames']]==[False,True,False,None,False,True]
    assert result['first']==[dict(frame=1,time_s=.4)]
    assert not result['solver_started'] and not result['paused']
