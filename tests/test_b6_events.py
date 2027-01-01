import pytest
from edem_mcp.statistics import spectrum
r=dict(ids=[1,2],frame=0,start=0.,end=0.,normal_energy=.25,shear_energy=.75)

@pytest.mark.parametrize('ids',[None,[1,1],[None,2],[True,2]])
def test_bad_ids(ids):
    with pytest.raises(Exception,match='ID'):
        spectrum([dict(r,ids=ids)],[0,1])

def test_geometry_namespace():
    _,s=spectrum([dict(r,ids=[1,1])],[0,1],False)
    assert s['counts']==[0,1] and s['zero_duration_events']==1

def test_reverse_duplicate():
    with pytest.raises(Exception,match='重复'):
        spectrum([r,dict(r,ids=[2,1])],[0,1])

def test_sum():
    with pytest.raises(Exception,match='溢出'):
        spectrum([dict(r,normal_energy=1e308,shear_energy=1e308)],[0,1])
