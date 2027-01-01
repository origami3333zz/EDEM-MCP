"""与原生存盘回读分开统计的数值小样。"""
import math
import pytest
import numpy as np
from edem_mcp import flow,sensors
from edem_mcp.analytics import Cylinder

def particle(z,mass,tag='A',x=0.):
    return dict(position=[x,0.,z],velocity=[1.,0.,2.*z],mass=mass,type=tag)

@pytest.mark.parametrize('kind',['box','cylinder'])
def test_mass(kind):
    r=sensors.Region(name='区域',**(dict(box_m=[[-1.,-1.,0.],[1.,1.,1.]]) if kind=='box' else dict(cylinder=Cylinder(start_m=[0.,0.,0.],end_m=[0.,0.,1.],radius_m=1.))))
    s,p=sensors.profile(r,[particle(.1,1.),particle(.7,3.,'B'),particle(1.,2.),particle(.2,2.,x=1.)],2,'A',1,0)
    assert s['count']==2 and s['mass_kg']==4 and s['coverage']==1
    assert s['segregation']==1. and s['component_mass_fraction']==.25
    assert s['density_kg_m3']==pytest.approx(4/math.pi if kind=='cylinder' else 1)
    assert s['mean_axial_m_s']==pytest.approx(1.1)
    assert p[0]['mean_axial_m_s']==pytest.approx(.2)
    assert sensors.profile(r,[],3,'A',1,0)[0]['segregation'] is None

def test_bad_region():
    with pytest.raises(ValueError):sensors.region_spec(sensors.Region(name='缺失'))
    with pytest.raises(ValueError):sensors.region_spec(sensors.Region(name='空',cylinder=Cylinder(start_m=[0.,0.,0.],end_m=[0.,0.,0.],radius_m=1.)))

def test_crossings():
    a=dict(position=[1.,0.,-1.],distance_m=-1.,last_s=1.,created_s=0.)
    b=dict(position=[1.,0.,1.],time_s=3.,mass=2.,type='A',id=1)
    args=[a,b,[0,0,0],np.array([0.,0.,1.])]
    assert flow.crossing(*args,1.) is None
    x=flow.crossing(*args,2.)
    assert x['time_s']==x['residence_s']==2 and x['direction']==1
    s,rows,gaps=flow.analyze([x,dict(x,time_s=2.5,direction=-1),dict(x,time_s=4.,residence_s=4.)],[0.,2.,3.,5.,7.],2.)
    assert s['count']==1 and s['mean_s']==2
    assert rows[-1]['cumulative_kg']==2 and rows[1]['net_kg_s']==-2.
    assert len(gaps)==3 and gaps[-1]['right_censored']
    x.update(mass_kg=None,residence_s=None)
    s,rows,_=flow.analyze([x],[0.,3.,4.],None)
    assert s['unknown']==1 and rows[-1]['cumulative_kg'] is None

def test_drum():
    p=np.array([[i+.5,0.,(i+.5)/2] for i in range(10) for _ in range(4)])
    a=sensors.slope_angle(p,[[0,0,0],[10,1,6]],0,2,10)
    assert a['angle_deg']==pytest.approx(math.degrees(math.atan(.5)))
    rows=[dict(time_s=float(i),rpm=v,**a) for i,v in enumerate([0,1,5,5.1,5,-5,-5])]
    w=sensors.stable_window(rows,.2,1.,1e-6,3,2.)
    assert w['first_s']==2 and w['last_s']==4
    assert sensors.stable_window(rows,.2,1.,1e-6,4,2.) is None
    with pytest.raises(ValueError):sensors.slope_angle(p[:5],[[0,0,0],[10,1,6]],0,2,10)


from edem_mcp.planning import edem_size_distribution
from edem_mcp.engineering import Recipe,instance_guard

@pytest.mark.parametrize('law,c,s',[('normal',4.,.5),('lognormal',4.,1.2),('uniform',None,None),('fixed',None,None)])
def test_size(law,c,s):
    lo,hi={'fixed':(4.,4.),'lognormal':(2.,8.)}.get(law,(2.,6.))
    r=edem_size_distribution('Ball',law,'mm',4.,lo,hi,c,s,9,'volume')
    assert sum(r['distribution']['mass_pct'])==pytest.approx(100)
    assert r['target_quantiles']['D50']==pytest.approx(4)
    assert r['distribution']['scales'][len(r['distribution']['scales'])//2]==pytest.approx(1)

def test_initial_overlap():
    spec=Recipe(provenance='单球',particles=[dict(name='A',material='B',shape='multisphere',spheres=[dict(radius_m=.1,center_m=[0.,0.,0.])])],
                instances=[dict(particle='A',positions=[[.25,.25,.25],[.35,.25,.25]])])
    domain=np.array([[0.,0.,0.],[1.,1.,1.]])
    with pytest.raises(ValueError,match='重叠'):instance_guard(spec,domain)
    spec.instances[0].positions[1][0]=.45
    assert instance_guard(spec,domain)['sphere_count']==2
    spec.instances[0].positions[1][0]=.98
    with pytest.raises(ValueError,match='越域'):instance_guard(spec,domain)


def test_transfer(tmp_path):
    from edem_mcp.surface import save_stl,load_table
    faces=np.array([[[1.,0.,0.],[1.,3.,0.],[1.,0.,3.]]])
    assert save_stl(tmp_path/'surface.stl',faces,1000.)==0.
    d=load_table(tmp_path/'loads.csv',faces,np.array([9]),np.array([[0.,2.,0.]]),np.array([[0.,0.,1.]]),[0.,0.,0.])
    assert d['moment_Nm']==[-2.,0.,3.] and d['residual_N']==d['residual_Nm']==0.
    with pytest.raises(ValueError):save_stl(tmp_path/'bad.stl',np.zeros_like(faces),1.)

