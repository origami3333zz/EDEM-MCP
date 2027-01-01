import pytest
from edem_mcp.stock import Zone,fraction,trajectory_gap,exposure

@pytest.mark.parametrize('kind', ['sphere','cylinder'])
def test_long_chord(kind):
    args={} if kind=='sphere' else dict(axis=[0.,0.,1.],length_m=2.)
    z=Zone(name='z',kind=kind,center_m=[0.,0.,0.],radius_m=1.,**args)
    assert fraction(z,[-1e9,0.,0.],[1e9,0.,0.])==pytest.approx(1e-9,abs=1e-15)
    assert fraction(z,[-1.,1.,0.],[1.,1.,0.])==0.

def test_gap():
    p=[0.,0.,0.]
    assert trajectory_gap(p,p,.4-.3,.1,None,[]) is None
    assert trajectory_gap(p,p,.1001,.1,None,[])=='sampling'
    assert trajectory_gap(p,[.5,0.,0.],.1,None,[p,[1.,1.,1.]],[0])=='periodic'

def test_exposure():
    d={}
    p=[0.,0.,0.]
    z=Zone(name='z',kind='box',center_m=p,size_m=[1.,1.,1.])
    for t in [0.,2.]:exposure(d,z,'p',1,p,p,t,t+1.)
    row=d['z','p',1]
    assert row['inside_s']==2. and row['gaps']==1 and row['intervals']==2
