import pytest
from edem_mcp.stock import Distribution,compare
s=Distribution(particle='p',family='Random',low=.5,high=3.,weighting='mass')

def test_mass():
    r=compare([dict(scale=1.,mass=1e308),dict(scale=2.,mass=1e308)],s)
    assert r['mean_scale']==1.5 and r['effective_n']==2 and r['std_scale']==pytest.approx(.5)

@pytest.mark.parametrize('mass,scale',[(None,1),(float('inf'),1),(True,1),(1,float('nan')),(1,-1)])
def test_bad(mass,scale):
    with pytest.raises(Exception,match='权重'):
        compare([dict(scale=scale,mass=mass)],s)
