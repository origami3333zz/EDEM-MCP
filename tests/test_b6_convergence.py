import pytest
from edem_mcp.research import Convergence,convergence
def run(values):
    return convergence(Convergence(kind='convergence',metric='height',unit='m',varying='step_s',
        axis=[.4,.2,.1],observations=[[v] for v in values],tolerance=0.))[1]

@pytest.mark.parametrize('scale',[1.,-1.,1e-200,-1e-200])
def test_order(scale):
    r=run([v*scale for v in (16,4,1)])
    assert r['apparent_order']==pytest.approx(2.)
    assert r['extrapolated']/scale==pytest.approx(0.)

@pytest.mark.parametrize('values',[[1.,2.,1.],[1.,1.,1.],[3.,2.,1.]])
def test_no_order(values):
    assert run(values)['apparent_order'] is None
