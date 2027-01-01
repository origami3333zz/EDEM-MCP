import pytest
from edem_mcp.sensors import Region,profile

def check(xs):
    region=Region(name='test',box_m=[[0.,0.,0.],[.1,1.,1.]],direction='X')
    r=[dict(position=[x,.5,.5],velocity=[0.,0.,0.],mass=1.,type='p') for x in xs]
    return profile(region,r,10,'p',1,0.)

def test_edge():
    s,b=check([0.,.03-.000001,.03,.03+.000001,.1])
    assert s['count']==4 and b[2]['count']==1 and b[3]['count']==2
    assert sum(v['mass_kg'] for v in b)==s['mass_kg']

def test_empty():
    assert check([])[0]['mean_axial_m_s'] is None

@pytest.mark.parametrize('x',[float('nan'),float('inf')])
def test_invalid(x):
    with pytest.raises(Exception,match='坐标'):
        check([x])
