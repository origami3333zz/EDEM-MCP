from pathlib import Path
import pytest
from edem_mcp import design as d

def obs(x,y,src='fixture'):
    return d.Observation(variables={'x':x},responses={'y':y},source=src)

def run(monkeypatch,items):
    monkeypatch.setattr(d,'output',lambda:Path('.'))
    monkeypatch.setattr(d,'write',lambda *args:None)
    return d.edem_optimize([obs(x,x*x) for x in (0.,1.,2.)],{'y':'min'},[{'x':.5},{'x':1.5}],2,
                           {'x':'m','y':'N'},reruns=items)

def test_comparison(monkeypatch):
    before=run(monkeypatch,None)
    after=run(monkeypatch,[obs(1.5,20.)])
    assert before['proposed']==after['proposed']
    r=after['rerun_comparisons'][0]
    assert r['index']==1 and not r['native_verified']
    p=next(x for x in after['proposed'] if x['index']==1)
    assert r['observed_minus_prediction']['y']==pytest.approx(20.-p['predicted']['y'])

@pytest.mark.parametrize('items',[[obs(.6,1.)],[obs(.5,1.),obs(.5,2.)],[obs(.5,1.,' ')]])
def test_reject(monkeypatch,items):
    with pytest.raises(Exception,match='复算'):
        run(monkeypatch,items)
