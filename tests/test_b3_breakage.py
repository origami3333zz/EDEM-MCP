"""Synthetic Tavares declarations and two fragments."""
import pytest
from pydantic import ValidationError
from edem_mcp.field_checks import Breakage, breakage


params = dict(damage_gamma=5, global_damping_pct=100, global_damping_s=0,
              e_inf_j_kg=60, d0_mm=400, phi=.45, sigma_e=.4, a_pct=67.7,
              b=.029, d_min_mm=1, e_min_j=.0001, ct=1, truncation_ratio=3)
base = dict(kind='breakage', parent='p', parent_mass_kg=.02, parent_diameter_m=.001,
            mass_tolerance_kg=0, fragments=[dict(name='f', count=2,
            diameter_m=.0007, single_mass_kg=.01)])


def test_compatibility_and_units():
    rows, old = breakage(Breakage(**base))
    new_rows, report = breakage(Breakage(**base, tavares=params))
    audit = report.pop('tavares')
    assert report == old and new_rows == rows and old['within_tolerance']
    assert not audit['native_written'] and not audit['native_verified']
    assert not audit['parent_below_minimum']
    _, larger = breakage(Breakage(**base, tavares=dict(params, d_min_mm=2, ct=0)))
    assert larger['tavares']['parent_below_minimum']


@pytest.mark.parametrize('key,value', [
    ('damage_gamma', -1), ('global_damping_pct', 101), ('global_damping_s', -1),
    ('e_inf_j_kg', 0), ('d0_mm', 0), ('phi', float('nan')), ('sigma_e', -1),
    ('a_pct', 101), ('b', float('inf')), ('d_min_mm', 0), ('e_min_j', -1),
    ('ct', 1.1), ('ct', -.1), ('truncation_ratio', 0)])
def test_bad_parameter(key, value):
    with pytest.raises(ValidationError, match=key):
        Breakage(**base, tavares={**params, key:value})


def test_no_defaults():
    with pytest.raises(ValidationError, match='d0_mm'):
        Breakage(**base, tavares={'ct': .5})
