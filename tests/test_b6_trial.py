import pytest
from edem_mcp import trials,tables

def check(monkeypatch,times,limit=None):
    data=[dict(t=str(t),x=str(t*2)) for t in times]
    monkeypatch.setattr(tables,'read_table',lambda path:(data,'fixture'))
    return trials.response(trials.Trial(kind='response',path='x',time_column='t',value_column='x',time_unit='s',
        value_unit='N',metric='force',start_s=.31,end_s=.39,max_sample_gap_s=limit))[1]

def test_window(monkeypatch):
    r=check(monkeypatch,[0,.3,.4,2],.1)
    assert r['time_mean']==pytest.approx(.7) and r['interpolated_boundaries_s']==[.31,.39]
    assert r['gap_checked'] and not r['native_cal']

def test_gap(monkeypatch):
    with pytest.raises(Exception,match='断档'):
        check(monkeypatch,[0,1],.1)
    assert not check(monkeypatch,[0,1])['gap_checked']

def test_empty(monkeypatch):
    with pytest.raises(Exception,match='两个样本'):
        check(monkeypatch,[])
