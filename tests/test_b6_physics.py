import math
import pytest
from edem_mcp.research import physics,Physics

def check(model,p,y=None,tol=0.):
    return physics(Physics(kind='physics',model=model,parameters=p,observed=y,absolute_tolerance=tol))[0][0]

@pytest.mark.parametrize('model,p,y',[
    ('fall',dict(g_m_s2=10.,time_s=2.,initial_m_s=-1.),18.),
    ('bounce',dict(speed_m_s=2.,restitution=.5),1.),
    ('slide',dict(g_m_s2=10.,angle_rad=0.,friction=.5),-5.),
    ('rotation',dict(rpm=30.,time_s=1.),math.pi),
    ('bond',dict(force_N=-4.,area_m2=.5),-8.)])
def test_reference(model,p,y):
    row=check(model,p,y,1e-10)
    assert row['within'] and row['relative_error']<1e-10

def test_zero():
    r=check('bounce',dict(speed_m_s=1.,restitution=0.))
    assert r['relative_error'] is r['within'] is None

def test_boundary():
    p=dict(speed_m_s=1.,restitution=.3)
    assert check('bounce',p,.4,.1)['within']
    assert not check('bounce',p,.400001,.1)['within']

def test_overflow():
    with pytest.raises(Exception,match='数值范围'):
        check('bond',dict(force_N=1e308,area_m2=1e-200))
