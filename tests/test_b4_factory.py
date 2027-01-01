import pytest
from edem_mcp.stock import counters


def test_separate_factories():
    result=counters({'a':1,'b':0},{'a':4,'b':0},2,.5)
    assert result['factory_rates_per_s']=={'a':6.,'b':0.}
    assert result['recorded_rate_s']==6 and result['difference']==1


def test_partial_evidence():
    r=counters({'a':3,'b':1,'c':2,'e':False},{'a':1,'b':5,'d':2,'e':2},4,2.)
    assert r['recorded_rate_s'] is r['difference'] is None
    assert r['factory_rates_per_s']['b']==2
    assert r['unconfirmed_factories']==dict(a='counter_decreased',c='missing_counter',
                                           d='missing_counter',e='invalid_counter')
    assert counters({},{},0,1.)['recorded_births'] is None


@pytest.mark.parametrize('dt',[0,-1,True,float('inf'),float('nan'),1e-320])
def test_invalid_interval(dt):
    with pytest.raises(Exception,match='工厂'):
        counters({'a':0},{'a':3},1,dt)
