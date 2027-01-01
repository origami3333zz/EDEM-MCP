import pytest
from edem_mcp.stock import _creation_schedule,Stock

def run(delay,created=.5):
    s=Stock(kind='inventory',path='x',cycles=2,period_s=1.,delay_s=delay)
    births=[dict(created_s=created,observed_s=1.,type='p',id=i,mass=1.,scale=1.) for i in (1,2)]
    return _creation_schedule(births,s,[0.,1.],'fixture')

def test_simultaneous():
    assert [r['offset_s'] for r in run(.25)]==[.75,.75,1.75,1.75]

@pytest.mark.parametrize('delay,t',[(1e20,.5),(0.,1.2),(0.,0.)])
def test_invalid(delay,t):
    with pytest.raises(Exception,match='精度|越界'):
        run(delay,t)
