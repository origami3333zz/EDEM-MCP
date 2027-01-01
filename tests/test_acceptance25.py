"""2.5 离线专项。所有数值均为解析或合成夹具，真实副本另见 accept25.py。"""
import math
import numpy as np
import pytest
from edem_mcp import packing,stock,transfer,statistics,research,workspace,trials,static_fill,view_export,engineering,design,field_checks

Z=[0.,0.,0.]
I=np.eye(3).tolist()

def test_A28_A32_A38_pair_mapping():
    d={k:{'a~b':.4,'a~a':.15} for k in ['restitution','static_friction','rolling_friction']}
    for k in ['density','shear_pa','poisson']:d[k]={'a':.2,'b':.3}
    s=dict(materials=['a','b'],bulk=['a'],work_functions={'a':0.,'b':0.})
    result=transfer.material_specs(s,d,{'a':'grain','b':'wall'})
    assert len(result['contacts'])==2 and result['contacts'][1]['b']=='wall'
    with pytest.raises(ValueError):transfer.material_specs(s,d,{'a':'X','b':'x'})
    del d['static_friction']['a~a']
    with pytest.raises(ValueError):transfer.material_specs(s,d,{'a':'A'})

@pytest.mark.parametrize('bad',[dict(total_count=0),dict(total_count=1,unlimited=True),
    dict(total_mass_kg=.5,total_count=2),dict(unlimited=False),dict(total_mass_kg=float('nan')),dict(rate_basis='mass')])
def test_A35_targets(bad):
    with pytest.raises(ValueError):engineering.FactoryEdit(geometry_id=1,name='F',**bad)

def fill(**kw):
    args=dict(count=75,seed=123,particle='B',box_m=[Z,[1,1,1]],velocity_m_s=Z,omega_rad_s=Z,family='Random',min_scale=.8,max_scale=1.2)
    return static_fill.StaticFill(**(args|kw))

@pytest.mark.parametrize('kw',[{},dict(family='Normal',location=1.,deviation=.2),
    dict(family='Lognormal',location=0.,deviation=.2),dict(family='Fixed',max_scale=.8)])
def test_A34_A36_deterministic(kw):
    req=fill(**kw)
    a=static_fill.scales(req,np.random.default_rng(req.seed))
    b=static_fill.scales(req,np.random.default_rng(req.seed))
    assert a==b and len(a)==75 and min(a)>=.8 and max(a)<=1.2
    assert (len(set(a))==1)==(req.family=='Fixed')
    if req.family!='Fixed':
        c=stock.compare([dict(scale=x,mass=x**3) for x in a],stock.Distribution(particle='B',family=req.family,low=.8,high=1.2,
            weighting='number',location=req.location,deviation=req.deviation))
        assert c['outside']==0 and c['weighted_cdf_max_error']<.2

@pytest.mark.parametrize('opts',[dict(family='Fixed'),dict(family='Normal'),dict(family='Random',location=1.),
                                  dict(family='Lognormal',location=-234.,deviation=.001)])
def test_A34_A36_invalid(opts):
    with pytest.raises(ValueError):static_fill.scales(fill(**opts),np.random.default_rng(47))

def test_A37_periodic_caps_and_self():
    box=[Z,[1.,1.,1.]]
    one=[('a',[.98,.99,.97],.1)]
    v=packing.solid_bounds(one,box,80,list('xyz'))
    assert v['fraction_min']<=4*math.pi*.1**3/3<=v['fraction_max']
    assert v['sub_spheres_with_images']==8 and not v['overlapping_pairs'] and v['intersecting_particles']==1
    a=packing.solid_bounds([*one,('b',[.02,.99,.97],.1)],box,48,list('xyz'))
    assert a['overlapping_pairs']==1 and math.isclose(a['peak_overlap_m'],.16)
    with pytest.raises(ValueError):packing.solid_bounds([('a',Z,.5)],box,32,['x'])
    with pytest.raises(ValueError):packing.solid_bounds(one,box,32,['x','x'])

def test_A37_A61_clump_rotation():
    q=[.5,.5,.5,.5]
    np.testing.assert_allclose(packing.local_rotation(q)@I[0],I[1])
    np.testing.assert_allclose(packing.local_rotation(q),packing.local_rotation([-x for x in q]))
    with pytest.raises(ValueError):packing.local_rotation([1,1,0,0])
    shape={'particle type':0,'spheres':[dict(center_m=[i,0,0],radius_m=.1) for i in (-.25,.25)]}
    snapshot=dict(gravity=[0,-1,0],shapes={'B':shape})
    p=dict(id=1,type='B',omega=Z,velocity=Z,position=Z,mass=1,scale=1.,orientation=q)
    box=[[-.1,.15,-.1],[.1,.35,.1]]
    r=packing.stored_properties([p],snapshot,Z,box,32)
    assert r['rotational_J'] is None and r['clipped_union']['fraction_min']<=math.pi/6<=r['clipped_union']['fraction_max']
    p['orientation']=None
    assert packing.stored_properties([p],snapshot,Z,box,32)['clipped_union'] is None

def test_A61_orbit_spin():
    info={'gravity':[0,0,-1.],'shapes':{'a':{'particle type':0,'spheres':[dict(center_m=Z,radius_m=.5)],'raw inertia':[1,1,1],'raw mass':2}}}
    p=dict(position=I[0],velocity=I[1],omega=I[2],type='a',id=1,mass=2.,scale=1.)
    r=packing.stored_properties([p],info,Z,None,0)
    assert r['angular_momentum_kg_m2_s']==[0,0,3.] and r['rotational_J']==.5

def test_A41_A43_A69_discontinuous():
    assert stock.trajectory_gap([.9,0.,0.],[.02,0.,0.],1.,1.,[Z,[1.,1.,1.]],[0])=='periodic'
    assert stock.trajectory_gap(Z,I[0],2.,1.,None,[])=='sampling'
    assert not stock.trajectory_gap(Z,I[0],1.,1.,None,[])

def test_A20_A58_dimensions():
    f={'ParticleTypes/0/position':[4,2],'ParticleTypes/0/orientation':[4,4],'GeometryGroups/1/force torque':[6,7]}
    row=dict(state='full',particles={'0':4},geometry_sizes={'1':6,'2':4},fields=f)
    d=workspace.field_evidence(row,[dict(goal='轨迹',required=['position'])])
    assert d['particle_field_defects']['position']==['0'] and d['uncertain_load_geometries']==['2']
    assert 'orientation' in d['observed'] and 'geometry.force' not in d['observed']
    row['state']='invalid'
    assert not workspace.field_evidence(row,[])['observed']

def test_A26_A47_A70_camera():
    v=view_export.ViewExport(geometries=['Box'],dfg_camera='B',max_error_s=.1)
    raw={'CAMERA:POSITION':['3D VECTOR:(0,0,1)'],'CAMERA:TARGET':['3D VECTOR:(0,0,0)'],'CAMERA:UP VECTOR':['3D VECTOR:(0,1,0)']}
    target,M=view_export.camera(v,{'B':raw})
    assert np.isclose(np.linalg.det(M),1) and np.allclose(target,Z)
    with pytest.raises(ValueError):view_export.camera(v,{'B':dict(raw,**{'TRACK GEOM':['INT:2']})})
    assert view_export.color(0,[.1,1],True)=='#858585'
    assert view_export.color(.01,[.1,1],True)==view_export.color(.1,[.1,1],True)

def test_A79_spectrum():
    item=dict(ids=[1,2],frame=3,start=1.,end=2.,normal_energy=2.,shear_energy=1.)
    rev=dict(item,ids=[2,1])
    with pytest.raises(ValueError):statistics.spectrum([item,rev],[0,1])
    data,info=statistics.spectrum([item,dict(rev,start=2,end=3.)],[0,2.,3.])
    assert info['energy_by_bin_J']==[0,0,6] and data[-1]['pair_cumulative_J']==6
    assert statistics.spectrum([item,rev],[0,1],False)[1]['distinct_pairs']==2

def test_A79_fabric():
    def edge(u):return dict(center_direction=u,sum_force_magnitudes_N=3.)
    assert statistics.fabric([edge(u) for u in I])['principal_axis'] is None
    assert statistics.fabric([edge(None)])['tensor'] is None
    assert statistics.fabric([edge([-1,0,0]),edge(I[0])])['principal_axis']==I[0]

def test_A60_no_false_order():
    c=dict(kind='convergence',metric='a',unit='m',varying='step_s',axis=[.04,.02,.01],tolerance=1.)
    for obs in ([[1],[1],[1]],[[1],[2],[1]],[[1],[2],[4]],[[1,5],[2,2],[1.9,1.9]]):
        assert research.convergence(research.Convergence(**c,observations=obs))[1]['apparent_order'] is None

def test_A18_number_mass():
    spec=field_checks.Breakage.model_validate(dict(kind='breakage',parent='p',parent_mass_kg=18.,parent_diameter_m=5.,mass_tolerance_kg=0.,
        fragments=[dict(count=8,diameter_m=1.,name='dust',single_mass_kg=1.),dict(count=1,diameter_m=3.,name='stone',single_mass_kg=10.)]))
    _,v=field_checks.breakage(spec)
    assert v['within_tolerance'] and v['number_percentiles']['D50_m']==1 and v['mass_percentiles']['D50_m']==3

def test_A30_disconnected_integral():
    rec=dict(edem_force_N=Z,peer_force_N=Z,peer_moment_Nm=Z,edem_moment_Nm=Z)
    model=trials.Coupled(kind='exchange',peer='CFD',common_frame='world',origin_m=Z,tolerance_s=.1,tolerance_N=.1,tolerance_Nm=.1,
        max_interval_s=2.,samples=[dict(rec,sequence=i,edem_s=float(i),peer_s=float(i)) for i in (0,3)])
    x=trials.exchange(model)[1]
    assert x['impulse_residual_Ns'] is None and not x['integrated_all']

def test_A66_leave_one_out(tmp_path,monkeypatch):
    monkeypatch.setattr(design,'output',lambda:tmp_path)
    x=np.array([0.,.25,.5,1.]);y=x**2
    events=[design.Observation(variables={'x':float(a)},responses={'y':float(b)},source='解析夹具') for a,b in zip(x,y)]
    score=design.edem_optimize(events,{'y':'min'},[{'x':.75}],1,{'x':'s','y':'m'})['leave_one_out']
    errors=[]
    for i in range(4):
        train=np.delete(x,i);response=np.delete(y,i)
        def kernel(d):return np.exp(-d*d/(2*.35**2))
        coef=np.linalg.solve(kernel(train[:,None]-train)+1e-7*np.eye(3),response-response.mean())
        errors.append(response.mean()+kernel(x[i]-train)@coef-y[i])
    assert math.isclose(score['rmse']['y'],np.sqrt(np.mean(np.square(errors))),rel_tol=1e-10)

