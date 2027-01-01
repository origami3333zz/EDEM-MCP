import pytest
from edem_mcp.research import balance,Balance

def run(**kwargs):
    return balance(Balance(kind='balance',boundary='A',start_s=0.,end_s=1.,**kwargs))[0]

def test_cancellation():
    v=[1e17,0.,0.]
    z=[0.,0.,0.]
    a,b,c=run(mass_kg=dict(initial=1e17,fed=1.,inlet=0.,outlet=1e17,deleted=0.,breakage_delta=0.,final=0.),
        momentum_Ns=dict(initial=v,inlet=z,impulse=[1.,2.,3.],outlet=v,deleted=z,final=z))
    assert a['residual']==1. and b['residual']==[1.,2.,3.]
    assert c['residual'] is None

def test_incomplete():
    r=run(mass_kg={'initial':1.})[0]
    assert r['known_subtotal']==1. and r['residual'] is None

def test_loss_sign():
    with pytest.raises(Exception,match='耗散'):
        run(mass_kg={},energy_J={'dissipated':-1.})
