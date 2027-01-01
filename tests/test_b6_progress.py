import pytest
from types import SimpleNamespace
from edem_mcp import workspace as w

@pytest.mark.parametrize('value',[True,None,float('inf'),float('nan'),-1.,11.,'5'])
def test_unknown(value):
    assert w._verified_fraction(dict(verified_s=value,total_time_s=10.)) is None

def test_resume():
    assert w._verified_fraction(dict(initial_s=4.,verified_s=7.,total_time_s=10.))==.5

def test_paused(monkeypatch):
    class Mock:
        def __truediv__(self,p):return self
        def stat(self):return SimpleNamespace(st_mtime=10)
    monkeypatch.setattr(w.jobs,'jobdir',lambda _:Mock())
    monkeypatch.setattr(w.jobs,'status',lambda _:dict(state='paused',verified_s=2.,total_time_s=4.))
    r=w.wait_job('fixture',1.)
    assert r['progress_verified']==.5 and r['eta_estimate_s'] is None and not r['timed_out']
