import numpy as np
import pytest
from types import SimpleNamespace
from edem_mcp.research import losses

def check(pairs,times=(0,1,2),events=None):
    rows=[dict(type='p',id=i,position=[0,0,0],frame=t,time_s=t) for t,i in pairs]
    return losses(rows,times,[[-1]*3,[1]*3],np.zeros(3),np.array([1,0,0]),log=events)

def test_id_change():
    events=[SimpleNamespace(particle='p',id=1,new_id=2,time_s=2,source='fixture',reason='id_change')]
    assert check([(1,1),(2,2)],events=events)[0]['reason']=='id_change'
    with pytest.raises(Exception,match='改号目标'):
        check([(0,2),(1,1),(2,2)],events=events)

@pytest.mark.parametrize('t',[(0,1,1),(0,2,1),(0,float('nan'))])
def test_clock(t):
    with pytest.raises(Exception,match='时间轴'):
        check([],t)

def test_stream():
    with pytest.raises(Exception,match='顺序异常'):
        check([(0,1),(.5,2)])
    assert check([(0,1),(2,1)])[0]['reason']=='reappeared'
