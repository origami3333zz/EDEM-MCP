"""Controller inputs only, without invoking EDEM."""
import math
from types import SimpleNamespace
import pytest
from edem_mcp.motion import Motion, direction


base = dict(ids=[4], name='test', start_s=0., end_s=1.)
x, y, z = [1.,0.,0.], [0.,1.,0.], [0.,0.,1.]
zero = [0.,0.,0.]


def force(**updates):
    values = dict(equations_N=['0','0','1'], initial_m_s=x)
    return Motion(**base, kind='Force Translation', force={**values, **updates})


def torque(end=z, **updates):
    values = dict(equations_Nm=['0','0','1'], initial_rad_s=z)
    return Motion(**base, kind='Torque Rotation', start_m=zero, end_m=end,
                  point_m=zero, torque={**values, **updates})


@pytest.mark.parametrize('axes', [[], [x], [x,y]])
def test_allowed_translation(axes):
    assert force(axes=axes, speed_cap_m_s=1.).force.initial_m_s == x


def test_diagonal_roundoff_and_transverse_error():
    axis = [[math.sqrt(.5),math.sqrt(.5),0.]]
    assert force(axes=axis, initial_m_s=[1e6,1e6,0.])
    with pytest.raises(Exception, match='初速度不在'):
        force(axes=axis, initial_m_s=[1e6,1e6+1.,0.])


@pytest.mark.parametrize('kw,pattern', [
    (dict(axes=[zero]), '单位向量'), (dict(axes=[x,x]), '正交'),
    (dict(axes=[y,z]), '初速度不在'), (dict(speed_cap_m_s=.999), '超限'),
    (dict(damping_per_s=.3), 'damping_per_s'), (dict(gravity_point_m=x), 'gravity_point_m'),
    (dict(speed_cap_rad_s=1.), 'speed_cap_rad_s')])
def test_invalid_translation(kw, pattern):
    with pytest.raises(Exception, match=pattern):
        force(**kw)


def test_rotation():
    t = torque(damping_per_s=.31, limits_rad=[-1.,1.], speed_cap_rad_s=1.)
    assert t.torque.damping_per_s == .31
    assert torque(constrained=False, initial_rad_s=y)
    assert direction(t).tolist() == z


@pytest.mark.parametrize('end', [None, zero, [float('inf'),0.,0.]])
def test_axis_guard(end):
    with pytest.raises(Exception, match='运动轴'):
        direction(SimpleNamespace(start_m=zero, end_m=end))


def test_large_direction_does_not_collapse():
    axis = direction(SimpleNamespace(start_m=zero, end_m=[0.,0.,1e200]))
    assert axis.tolist() == z


def test_rounded_axis_does_not_project_twice():
    assert force(axes=[[.999999999,0.,0.]], initial_m_s=[1000.,0.,0.])


@pytest.mark.parametrize('kw,pattern', [
    (dict(initial_rad_s=x), '平行'), (dict(damping_per_s=-1.), 'damping_per_s'),
    (dict(damping_per_s=float('inf')), 'damping_per_s'),
    (dict(constrained=False, limits_rad=[-1.,1.]), '位移限值'),
    (dict(limits_rad=[.5,1.]), '位移限值'), (dict(speed_cap_rad_s=.5), '超限'),
    (dict(speed_cap_m_s=2.), 'speed_cap_m_s')])
def test_invalid_rotation(kw, pattern):
    with pytest.raises(Exception, match=pattern):
        torque(**kw)
