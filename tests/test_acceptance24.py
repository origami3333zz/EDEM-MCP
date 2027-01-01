"""2.4.0 离线验收与负例。使用解析输入，不启动求解器。"""
import math
from datetime import datetime,timezone,timedelta
import numpy as np
import pytest
from edem_mcp import packing,stock,trials,research,field_checks,objects,workspace,unit_io

Z=[0.,0.,0.]
I=np.eye(3).tolist()

@pytest.mark.parametrize('size',[4,32,80])
def test_A37_clipped_union(size):
    box=[[-1]*3,[1]*3]
    s=packing.solid_bounds([('A',Z,1),('B',Z,1),('C',[2,0,0],1)],box,size)
    assert s['fraction_min']<=math.pi/6<=s['fraction_max']
    assert s['overlapping_pairs']==1 and s['peak_overlap_m']==2
    assert s['intersecting_particles']==2
    t=packing.solid_bounds([('A',[0,0,1],1)],box,size)
    assert t['fraction_min']<=math.pi/12<=t['fraction_max']

def test_A37_budget():
    with pytest.raises(ValueError):packing.solid_bounds([('A',Z,2)]*10,[[-1]*3,[1]*3],256)
    with pytest.raises(ValueError):packing.solid_bounds([('A',Z,math.inf)],[[0]*3,[1]*3],4)

def test_A61_missing():
    particle=dict(type='B',id=1,mass=8,scale=2,position_m=I[1],position=I[1],omega=[0,1,0])
    shape={'raw inertia':[1,1,1],'raw mass':1,'spheres':[dict(center_m=Z,radius_m=1)],'particle type':0}
    info=dict(gravity=[0,-10,0],shapes={'B':shape})
    a=packing.stored_properties([particle],info,Z,None,0)
    assert a['rotational_J']==16 and a['potential_J']==80
    shape['raw inertia'][2]=2
    assert packing.stored_properties([particle],info,Z,None,0)['rotational_J'] is None
    particle['mass']=None
    assert packing.stored_properties([particle],info,Z,None,0)['potential_J'] is None

def test_A13_A35_factory_reset():
    assert stock.counters({}, {},1,.1)['difference'] is None
    assert stock.counters({'f':3},{'f':2},1,.1)['recorded_births'] is None
    assert stock.counters({'f':1},{'f':3},1,.1)['difference']==1

def test_A34_weight():
    p=stock.Distribution(particle='B',family='Random',low=.5,high=1.5,weighting='mass')
    x=stock.compare([dict(mass=2,scale=1),dict(mass=1,scale=3)],p)
    assert x['outside']==1 and x['distinct_scales']==2
    assert math.isclose(x['mean_scale'],5/3) and math.isclose(x['effective_n'],1.8)

def test_A43_A69_exposure():
    z=stock.Zone(name='Z',kind='sphere',radius_m=1,center_m=Z)
    data={}
    for t in (0,4):
        stock.exposure(data,z,'ball',0,[-2,0,0],[2,0,0],t,t+2)
    row=data['Z','ball',0]
    assert row['gaps']==1 and row['entries']==row['exits']==2
    assert row['inside_s']==2 and row['first_inside_s']==.5 and row['last_inside_s']==5.5

def test_A72_nodal_couple():
    opts=dict(kind='loads',frame='world',origin_m=I[0],tolerance_m=1,
        inputs=[dict(face_id=1,centroid_m=Z,force_N=[1,2,3],couple_Nm=[4,5,6],time_s=0.)],
        targets=[dict(face_id=1,centroid_m=[1/3,1/3,0],vertices_m=[Z,I[0],I[1]],node_ids=[1,2,3])])
    rows,r=research.loads(research.MapLoads(**opts))
    f=np.asarray([a['force_N'] for a in r['nodal_loads']])
    assert np.allclose(f.sum(axis=0),[1,2,3]) and np.allclose(np.cross([Z,I[0],I[1]],f).sum(axis=0),[4,5,6])
    opts['targets'][0].update(centroid_m=Z,vertices_m=[Z,Z,Z])
    with pytest.raises(ValueError):research.loads(research.MapLoads(**opts))

def test_A19_tetra():
    nodes=[Z,[2,0,0],[2,1,0],[1,0,1]]
    spec=field_checks.FieldAudit(kind='flow_field',frame='world',domain_m=[Z,[2,1,1]],times_s=[0,1],max_gap_s=1,
            probes_m=[[1.25,.25,.25]],points=[dict(time_s=0.,position_m=p,velocity_m_s=p) for p in nodes],
            tetrahedra=[[0,1,2,3]])
    rows,_=field_checks.flow_field(spec)
    assert np.allclose(rows[0]['probe_velocity_m_s'],spec.probes_m) and rows[1]['probe_velocity_m_s']==[None]

def test_A08_free_precession():
    r=trials.Rigid(kind='rigid',mass_kg=1,inertia_kg_m2=np.diag([2,3,4]).tolist(),force_point_m=Z,center_m=Z,force_N=Z,torque_Nm=Z,
            gravity_m_s2=Z,velocity_m_s=Z,omega_rad_s=[1,2,3],linear_damping_per_s=0,angular_damping_per_s=0,times_s=[0,.1,.25],max_step_s=.005)
    rows,s=trials.rigid(r)
    assert np.allclose(rows[-1]['angular_momentum_kg_m2_s'],[2,6,12],rtol=1e-8)
    assert math.isclose(rows[-1]['rotational_J'],25,rel_tol=1e-8) and s['halving_max_omega_rad_s']<1e-7

def test_A11_A32_cycle():
    data={'geometry/'+k:dict(native_id=True,name=k,inbound=v,references={}) for k,v in [('1',['geometry/2']),('2',['geometry/3']),('3',[])]}
    req=objects.Impact(operation='replace',target='geometry/1',replacement='geometry/3',mappings={'geometry/2':'geometry/3'})
    x=objects.impact(data,req)
    assert x['indirect']==['geometry/3'] and not x['publishable'] and any('循环' in i for i in x['issues'])

@pytest.mark.parametrize('stamp,alive',[('missing',True),('2026-01-01',True),((datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat(),False)])
def test_A49_clock(tmp_path,monkeypatch,stamp,alive):
    (tmp_path/'status.json').touch()
    monkeypatch.setattr(workspace.jobs,'jobdir',lambda _:tmp_path)
    monkeypatch.setattr(workspace.jobs,'status',lambda _:dict(state='running',verified_s=.1,total_time_s=.2,started=stamp,solver_identity_alive=alive))
    r=workspace.wait_job('id')
    assert r['progress_verified']==.5 and r['eta_unavailable'] and r['eta_estimate_s'] is None

def test_A55_constants():
    from edem_mcp.server import app
    schema=app._tool_manager.get_tool('edem_plan_recipe').fn_metadata.original
    log=[]
    args={'spec':{'motions':[{'force':{'equations_N':['3 kN','2*t','10']}}]}}
    out=unit_io.compile_args('edem_plan_recipe',schema,args,log)
    assert out['spec']['motions'][0]['force']['equations_N']==[3000.,'2*t','10'] and log[0]['si']==3000

