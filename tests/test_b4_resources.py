"""Synthetic budgets, no resource or license acquisition."""
from edem_mcp.research import Resources,resources


def sample(engine,elapsed,ram=50.,vram=None):
    return dict(engine=engine,elapsed_s=elapsed,peak_ram_mib=ram,peak_vram_mib=vram,
                source='fixture',steps=10,particles=100,shape='multisphere')


def plan(*samples,**kw):
    args=dict(kind='resources',steps=10,particles=100,shape='multisphere',licenses=4,
              free_ram_mib=200.,free_vram_mib=100.,max_parallel=4,seconds=10.)
    return resources(Resources(**{**args,**kw},benchmarks=list(samples)))[1]


def test_fastest_unsafe():
    r=plan(sample('CPU',1.),sample('CPU',11.),sample('CUDA',9.,vram=50.))
    assert r['best_case_sample']['engine']=='CPU'
    assert r['selection']['engine']=='CUDA'
    assert r['selection']['limiting_factors']==['vram']


def test_worst_memory_and_time_from_different_samples():
    chosen=plan(sample('CPU',10.),sample('CPU',1.,ram=101.))['selection']
    assert chosen['capacity_upper']==1 and chosen['estimate_s']==10.
    assert chosen['limiting_factors']==['ram']


def test_missing_peak():
    r=plan(sample('CUDA',1.,vram=50.),sample('CUDA',2.))
    assert r['selection'] is None
    assert r['repeat_envelope'][0]['capacity_upper'] is None
    assert r['repeat_envelope'][0]['missing_limits']==['vram']


def test_unknown_vs_zero_licenses():
    for value in (None,0):
        r=plan(sample('CPU',1.),licenses=value)
        assert r['selection'] is None
        assert r['repeat_envelope'][0]['capacity_upper']==value


def test_joint_bottlenecks():
    r=plan(sample('CPU',1.))
    assert set(r['selection']['limiting_factors'])=={'licenses','max_parallel','ram'}


def test_wrong_scale_and_insufficient_memory():
    assert plan(sample('CPU',1.),particles=99)['selection'] is None
    assert plan(sample('CPU',1.,ram=201.))['selection'] is None
