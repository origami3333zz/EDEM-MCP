"""2.3 离线判据。全程不调用 EDEM 主程序。"""
import sys,subprocess,math
from pathlib import Path
import numpy as np
import pytest
from edem_mcp import decks,core,solid_contact as solid,meshes,trials,stock,research,analytics,objects,quantities,workspace,materials
from edem_mcp.process_budget import bounded

Z=[0.,0.,0.]
I=np.eye(3).tolist()
T=[Z]+I
F=[[0,2,1],[0,1,3],[0,3,2],[1,2,3]]
def test_A14_contact():
    a=solid.body('tet',T,F)
    b=solid.body('capsule',[[-.1,.2,.1],[-.1,.2,.3]],r=.15)
    x=solid.contact(a,b)
    assert math.isclose(x['depth_m'],.05) and np.allclose(x['direction'],I[0])
    assert solid.contact(a,solid.body('point',[[.4,.4,.4]],r=.01)) is None
    assert solid.contact(a,solid.body('tet2',np.asarray(T)+[.3,0,0],F))['depth_m']>0
    assert solid.contact(a,solid.body('tangent',[[0.,0.,-1]],r=1)) is None
    assert solid.contact(b,solid.body('wall',[[-.2,0,0],[-.2,1,0],[-.2,0,1]],[(0,1,2)],wall=True))
@pytest.mark.parametrize('faces',[F[:-1],[*F,[0,1,2]],[[0,1,2],*F[1:]],[[0,0,0]]])
def test_A14_invalid(faces):
    with pytest.raises(ValueError):solid.body('bad',T,faces)
def test_A40_refine():
    a,b=meshes.refine(np.asarray(T),np.asarray(F),[0])
    t=meshes.topology(a,b)
    assert len(b)==10 and t['boundary']==t['same_direction_edges']==0 and math.isclose(t['signed_volume_m3'],1/6)
    with pytest.raises(ValueError):meshes.refine(a,b,[1,1])
def test_A53_process_limit(tmp_path):
    child=bounded([sys.executable,'-IB','-c',"import time,os\nwhile not os.path.exists('ready'): time.sleep(.01)\ntry: a=bytearray(160*2**20)\nexcept MemoryError: print('bounded')"],tmp_path,10,96)
    assert child.returncode==0 and child.stdout.strip()==b'bounded' and 0<child.peak<=96*2**20
def test_A57_A78_guards(tmp_path):
    p=tmp_path/'中文 带空格.dem';p.write_bytes(b'test')
    d=tmp_path/(p.stem+'_data');d.mkdir();(d/'0.h5').write_bytes(b'fixture')
    with p.open('r+b'):
        with pytest.raises(RuntimeError):
            with decks.deny_writers(p):pass
    with decks.deny_writers(p):
        with pytest.raises(PermissionError):p.open('r+b')
    assert p.read_bytes()==b'test'
    p.with_suffix('.lock').touch()
    with pytest.raises(ValueError):core.fingerprint(p)
    with pytest.raises(ValueError):core.safe(Path(r'\\disconnected\cannot-use\demo.dem'))
def test_A57_lock_after_crash():
    name=core.uid()
    cmd=[sys.executable,'-IB','-c',f"from edem_mcp.core import lock; import os\nwith lock('{name}'): os._exit(12)"]
    with core.lock(name):
        assert b'busy:' in subprocess.run(cmd,capture_output=True,timeout=30).stderr
    assert subprocess.run(cmd,timeout=30).returncode==12
    with core.lock(name):pass
def test_A23_attribution():
    def particle(i,t):return dict(time_s=t,type='P',id=i,frame=t,position=Z)
    def loss(rows,events):
        return research.losses(rows,[0,1,2],[[-1]*3,[1]*3],Z,np.asarray(I[0]),log=events)
    e=analytics.LossLog(particle='P',id=3,time_s=.5,reason='id_change',new_id=4,source='合成')
    a,b=particle(3,0),particle(4,1)
    assert loss([a,b],[e])[0]['new_id']==4
    assert loss([a],[])[0]['reason']=='unknown'
    assert loss([a,particle(3,2)],[])[0]['reason']=='reappeared'
    for records,log in [([a],[e]),([a,b],[e,e]),([a,b,particle(3,2)],[e])]:
        with pytest.raises(ValueError):loss(records,log)
    for reason in ['domain','exit','deleted']:
        assert loss([a],[e.model_copy(update=dict(reason=reason,new_id=None))])[0]['reason']==reason
@pytest.mark.parametrize('kind,kw',[('sphere',dict(radius_m=1.)),('box',dict(size_m=[2]*3)),('cylinder',dict(radius_m=1.,axis=I[2],length_m=2.))])
def test_A69_zone(kind,kw):
    z=stock.Zone(kind=kind,center_m=Z,name='区域',**kw)
    for v in I:
        assert stock.fraction(z,np.multiply(v,-2),np.multiply(v,2))==.5
    assert stock.fraction(z,Z,Z)==1. and stock.fraction(z,[3]*3,[3]*3)==0.
@pytest.mark.parametrize('family,mu',[('Random',None),('Lognormal',0.),('Normal',1.)])
def test_A34_distribution(family,mu):
    s=stock.Distribution(particle='x',family=family,location=mu,deviation=.1 if mu is not None else None,low=.5,high=1.5,weighting='mass')
    v=stock.compare([dict(scale=x,mass=1.) for x in [1.,1.]],s)
    assert v['outside']==0 and v['weighted_cdf_max_error']>=.5
    with pytest.raises(ValueError):stock.compare([dict(scale=1.,mass=None)],s)
def test_A17_parameters():
    tab=dict(columns=['name1','name2','value'],rows=[['x','y',2.]])
    v,w=materials.pair_parameters({'SurfaceGeometry':[dict(name='Archard Wear',params={'data':tab})]})
    assert next(iter(v.values()))['unit']=='1/Pa' and not w
    tab['rows'].append(['y','x',1.])
    with pytest.raises(ValueError):materials.pair_parameters({'SurfaceSurface':[dict(name='unknown',params={'data':tab})]})
def test_A55_dimension():
    args=dict(spec=dict(motions=[dict(kind='Linear Rotation',speed='1 rev/s',torque=dict(gravity=True,damping_per_s='120 1/min',equations_Nm=['0']*3))],
        factories=[dict(basis='mass',rate_per_s='1.2 t/h')],density_kg_m3=dict(value='1.1 g/cm3',basis='particle')))
    d=quantities.normalize(args,[])['spec']
    assert math.isclose(d['motions'][0]['speed'],60) and d['motions'][0]['torque']['damping_per_s']==2
    assert d['density_kg_m3']==1100 and math.isclose(d['factories'][0]['rate_per_s'],1/3)
    for bad in [dict(density_kg_m3=dict(value=2,basis='bulk')),dict(force_N='12 kg'),dict(mass_kg='1e999 kg')]:
        with pytest.raises(ValueError):quantities.normalize(bad,[])
def test_A08_rigid():
    s=trials.Rigid(kind='rigid',mass_kg=2,inertia_kg_m2=I,center_m=Z,force_point_m=I[0],force_N=I[1],torque_Nm=Z,
           gravity_m_s2=Z,omega_rad_s=Z,velocity_m_s=I[1],linear_damping_per_s=.5,angular_damping_per_s=0)
    d=trials.rigid(s)[0][0]
    assert d['angular_acceleration_rad_s2']==I[2] and d['acceleration_m_s2']==Z
    with pytest.raises(ValueError):trials.rigid(s.model_copy(update=dict(inertia_kg_m2=np.diag([1,2,5]))))
def test_A79_lifetime():
    s=trials.Bonds(kind='bond_history',start_s=0,end_s=2,complete_population=True,bonds=[dict(bond_id='a',created_s=0,broken_s=1),dict(bond_id='b',created_s=0)])
    v=trials.bonds(s)[1]
    assert v['fraction']==.5 and v['per_bond_second']==1/3
    with pytest.raises(ValueError):trials.bonds(s.model_copy(update=dict(bonds=s.bonds*2)))
def test_A58_missing():
    d=workspace.field_evidence(dict(state='partial',particles={'0':1},fields={'ParticleTypes/0/position':[0,3]}),[dict(goal='混合',required=['position'])])
    assert d['observed']==['time'] and d['unconfirmed_by_goal']['混合']==['position']
def test_A32_impact():
    objects_={'material/a':dict(name='a',inbound=['particle/P'],native_id=False)}
    assert '删除将产生悬空引用' in objects.impact(objects_,objects.Impact(operation='delete',target='material/a'))['issues']
    with pytest.raises(ValueError):objects.impact(objects_,objects.Impact(operation='replace',target='material/a',replacement='material/a'))

def test_A49_child_progress(tmp_path,monkeypatch):
    from datetime import datetime,timedelta,timezone
    parent=core.uid();child=core.uid()
    core.write(tmp_path/'status.json',dict(state='running'))
    core.write(tmp_path/'manifest.json',dict(variants=[1,2,3,4]))
    j={parent:dict(kind='calibration',state='running',plan_id=parent,active_child=child,completed=1,
                started=(datetime.now(timezone.utc)-timedelta(seconds=30)).isoformat()),
       child:dict(state='running',parent=parent,initial_s=1.,verified_s=2.,total_time_s=3.)}
    monkeypatch.setattr(workspace.jobs,'status',lambda k:j[k])
    monkeypatch.setattr(workspace.jobs,'jobdir',lambda k:tmp_path)
    monkeypatch.setattr(decks,'planpath',lambda k:tmp_path/'manifest.json')
    x=workspace.wait_job(parent,.01)
    assert x['progress_verified']==.375 and x['timed_out'] and not x['cancel_requested_by_wait'] and x['eta_estimate_s']>0
    j[child]['state']='orphaned'
    x=workspace.wait_job(parent)
    assert x['progress_verified']==.25 and x['eta_estimate_s'] is None

def test_A50_axes():
    from edem_mcp.design import set_scalar
    args=dict(motions=[dict(kind='Linear Rotation',speed=10.,acceleration=0.,point_m=Z.copy())],factories=[dict(basis='mass',rate_per_s=1.)])
    assert math.isclose(set_scalar(args,'motions.0.speed',2*math.pi,'rad/s')['new'],60.)
    assert set_scalar(args,'motions.0.point_m.1',.5,'m')['new']==.5
    assert set_scalar(args,'factories.0.rate_per_s',.2,'kg/s')['new']==.2
    for field in ['motions.0.speed','motions.0.typo','motions.4.speed','motions.0.point_m.7','motions.0.__dict__']:
        with pytest.raises(ValueError):set_scalar(args,field,12.,'kg')

def test_A72_rotation():
    x=research.MapLoads(kind='loads',frame='target',origin_m=Z,inputs=[dict(face_id=2,centroid_m=I[1],force_N=I[0],couple_Nm=Z,time_s=0.)],
        targets=[dict(face_id=4,centroid_m=Z)],tolerance_m=.02)
    r,v=research.loads(x)
    assert v['unmatched'] and not r and v['conservation'][0]['residual_N']==I[0]
    with pytest.raises(ValueError):research.loads(x.model_copy(update=dict(source_to_target=np.diag([1.,1.,-1.]))))

def test_A30_reverse():
    s=trials.Coupled(kind='exchange',peer='CFD',common_frame='world',origin_m=Z,max_interval_s=1.,tolerance_N=0.,tolerance_s=0.,tolerance_Nm=0.,
        samples=[dict(sequence=i,edem_s=i,peer_s=i,edem_force_N=Z,peer_force_N=Z,edem_moment_Nm=Z,peer_moment_Nm=Z) for i in [1,2]])
    assert not trials.exchange(s)[1]['issues']
    s.samples.reverse()
    with pytest.raises(ValueError):trials.exchange(s)

def test_A46_raw_time(tmp_path):
    f=tmp_path/'试验.csv';f.write_text('t,v\n0,0\n1,1\n1,2','utf8')
    t=trials.Trial(kind='response',path=str(f),time_column='t',value_column='v',time_unit='s',value_unit='mm',metric='displacement',start_s=0.,end_s=1.)
    with pytest.raises(ValueError):trials.response(t)

def test_A64_static(tmp_path):
    from edem_mcp.records import static_resources
    d=tmp_path/'demo.dem';f=tmp_path/'字段.csv';f.write_text('a,b\n1,2','utf8')
    x,missing,n=static_resources(d,['字段.csv','missing.stl'])
    assert len(x)==1 and missing==['missing.stl'] and n==f.stat().st_size
    with pytest.raises(ValueError):static_resources(d,['unknown.dll'])


def test_A53_page_type():
    import inspect
    from edem_mcp.streaming import paged
    assert not inspect.isgeneratorfunction(paged)


def test_A40_planar():
    pts=np.array([[0.,0,0],[2,0,0],[2,2,0],[0,1,0],[1,.6,0]])
    fan=np.array([[0,1,4],[1,2,4],[2,3,4],[3,0,4]])
    p,t,r=meshes.planar_edit(pts,fan,True,True)
    assert len(t)==2 and len(p)==4 and r['area_m2']==3 and r['boundary']==4
    _,_,r=meshes.planar_edit(pts,np.array([[0,1,2],[2,3,0]]),False,True)
    assert r['edge_flips']==1
    pts[4,-1]=.001
    _,t,r=meshes.planar_edit(pts,fan,True,True)
    assert len(t)==4 and not r['edge_flips']
    with pytest.raises(ValueError):meshes.planar_edit(pts,fan[[0,0,1]],True,True)

def compile_input(name,**kwargs):
    from edem_mcp.server import app
    from edem_mcp.unit_io import compile_args
    t=app._tool_manager.get_tool('edem_'+name)
    log=[]
    args=compile_args(t.name,t.fn_metadata.original,kwargs,log)
    return t.fn_metadata.arg_model.model_validate(args),log

def test_A55_recipe_context():
    factory=dict(name='Feeder',geometry='Disk',material='W',basis='mass',total='2 t',rate_per_s='1.2 t/h',
        velocity_m_s=['10 mm/s',0,0],start_s='1 min')
    motion=dict(ids=[2],kind='Linear Rotation',name='Rotor',start_s=0,end_s='2 min',start_m=Z,end_m=I[0],
        stroke=dict(travel='90 deg',max_rate='60 rpm',max_acceleration='1 rad/s2'))
    spec=dict(provenance='120 rpm',factories=[factory],motions=[motion],chains={'SurfaceSurface':[
        dict(name='Edinburgh Elasto-Plastic Adhesion',pairs={'s~m':['1 kN','3 mJ/m²','10 %',1,1,1]})]})
    obj,log=compile_input('plan_recipe',path='100 s',spec=spec)
    assert obj.spec.factories[0].rate_per_s==pytest.approx(1/3)
    assert obj.spec.provenance=='120 rpm' and obj.path=='100 s'
    assert obj.spec.chains['SurfaceSurface'][0].pairs['s~m']==[1000,.003,.1,1,1,1]
    assert obj.spec.motions[0].stroke.max_rate==pytest.approx(math.tau)
    assert any(x['si']==2000 and x['raw']=='2 t' for x in log)
    factory['basis']='number'
    with pytest.raises(ValueError):compile_input('plan_recipe',path='x',spec=spec)

def test_A55_calibration_and_targets():
    x,_=compile_input('plan_compute',path='x',total_time_s='3 h',write_interval_s='30 ms',timeout_s='2 min',
        pause_rules=[dict(metric='free_mib',limit='1 GiB',compare='le')])
    assert x.pause_rules[0].limit==1024 and x.timeout_s==120 and x.write_interval_s==.03
    x,_=compile_input('study',provenance='合成',spec=dict(kind='convergence',metric='F',unit='N',varying='step_s',
        axis=['1 ms','500 us'],observations=[['0.02 kN'],['21 N']],tolerance='0.002 kN'))
    assert x.spec.axis==[.001,.0005] and x.spec.tolerance==2 and x.spec.observations==[[20],[21]]
    with pytest.raises(ValueError):compile_input('plan_run',path='x',timeout_s='1 ms',total_time_s=1,write_interval_s=1)

@pytest.mark.parametrize('bad',['1 kg','1e999 s','1 h xyz','1 ms/s','1e3000 ms','1 ^^s',True])
def test_A55_bad_units(bad):
    with pytest.raises(ValueError):compile_input('query',path='x',query={'nearest_s':bad})

def test_A55_density_and_pid():
    mat=dict(name='Grain',bulk=True,poisson='25 %',shear_pa='4 MPa',density_kg_m3=dict(basis='particle',value='2.4 g/cm³'))
    d,log=compile_input('plan_setup',path='x',spec={'materials':[mat]})
    assert d.spec.materials[0].density_kg_m3==2400 and d.spec.materials[0].shear_pa==4e6
    mat['density_kg_m3']['basis']='bulk'
    with pytest.raises(ValueError):compile_input('plan_setup',path='x',spec={'materials':[mat]})
    pid=dict(mode='pid',load=[dict(time_s=t,torque_Nm='1 Nmm') for t in [0,1]],gains=[dict(kp='1 Nm/rpm',ki='1 Nm/rad')],
        inertia_kg_m2='1 kg*mm²',target_rpm='1 rev/s',limit_Nm='10 Nm',step_s='1 ms',band_rpm=1)
    d,_=compile_input('drive_study',spec=pid)
    assert d.spec.gains[0].kp==pytest.approx(30/math.pi) and d.spec.inertia_kg_m2==1e-6

def test_A55_A75_numeric_branches():
    from edem_mcp.server import app,GATED
    from edem_mcp.unit_io import QuantityMetadata
    def compare(a,b):
        if isinstance(a,dict):
            if a.get('type') in ('integer','number') and 'anyOf' in b:
                assert {k:v for k,v in a.items() if k not in ('title','default','description')}==b['anyOf'][0]
                assert a.get('default')==b.get('default') and b['anyOf'][1]['type']=='string'
                return
            assert set(a)==set(b)
            for k,v in a.items():compare(v,b[k])
        elif isinstance(a,list):
            for v,w in zip(a,b,strict=True):compare(v,w)
        else:assert a==b
    for t in app._tool_manager.list_tools():
        if isinstance(t.fn_metadata,QuantityMetadata):
            assert t.name not in GATED|{'edem_authorize','edem_prepare_inputs','edem_desktop'}
            compare(t.fn_metadata.arg_model.model_json_schema(by_alias=True),t.parameters)

