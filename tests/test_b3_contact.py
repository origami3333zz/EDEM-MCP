"""Read the installed 2024 solver table, never launch an engine."""
import pytest
from pydantic import ValidationError
from edem_mcp.catalog import contact_review


@pytest.mark.parametrize('model,shape,engine,mark', [
    ('Hertz Mindlin', 'Multi-Sphere', 'CPU', 'Yes'),
    ('Hertz', 'Multi-Sphere', 'CPU', None),
    ('Wet Mixing Model', 'Polyhedral', 'CUDA', 'No'),
    ('Bonded V2', 'Polyhedral', 'CUDA', 'No'),
    ('Spray Coating Model', 'Multi-Sphere', 'CUDA', 'Yes'),
    ('Field Data Import', 'Sphero-Cylinder', 'CPU', None),
    ('Magnus Lift', 'Multi-Sphere', 'CUDA', 'Yes'),
    ('Saffman Lift', 'Multi-Sphere', 'CPU', 'Yes'),
])
@pytest.mark.edem_install
def test_installed_help(model, shape, engine, mark):
    r = contact_review(dict(model=model, shape=shape, engine=engine))
    assert r['mark'] == mark and r['sha256'] and not r['native_verified']
    assert r['parameter_check'] == 'not_checked'
    assert (r['documentation_status'] == 'unconfirmed') == (mark is None)


spec = dict(model='Hydrodynamic Lubrication', shape='Multi-Sphere', engine='CPU')
values = dict(fluid_viscosity_pa_s=.001, inner_cutoff=.01, outer_cutoff=.1)


@pytest.mark.edem_install
def test_bounds_not_support():
    r = contact_review(dict(spec, lubrication=values))
    assert r['parameter_check'] == 'offline_bounds_only'
    assert r['documentation_status'] == 'unconfirmed' and not r['native_verified']


@pytest.mark.parametrize('change', [
    dict(inner_cutoff=0), dict(inner_cutoff=.2), dict(outer_cutoff=.01),
    dict(fluid_viscosity_pa_s=-1), dict(fluid_viscosity_pa_s=float('inf')),
    dict(inner_cutoff=float('nan')), dict(inner_cutoff=True), dict(unknown=1)])
def test_invalid_lubrication(change):
    with pytest.raises(ValidationError):
        contact_review(dict(spec, lubrication={**values, **change}))


def test_wrong_model():
    with pytest.raises(ValidationError):
        contact_review(dict(spec, model='Hertz Mindlin', lubrication=values))
