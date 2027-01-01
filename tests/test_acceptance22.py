"""2.2 回归。仅合成数据和本地临时文件。真实副本走 accept22.py。"""
import json,math,zipfile
from pathlib import Path
import pytest
from edem_mcp import drives as d,workspace as w,engineering as e,pipeline as pipeline,quantities as units
from edem_mcp.outlines import polygon,rotation
from edem_mcp.core import lock,safe
from edem_mcp.server import app

def test_A75():
    old=json.loads(Path('tests/contract_210.json').read_text('utf8'))
    tools={t.name:t.parameters for t in app._tool_manager.list_tools()}
    assert w.discovery('old')['stale'] and not w.discovery(w.discovery()['schema_sha256'])['stale']
    for name,v in old.items():
        t=tools[name]
        assert set(t.get('required',[]))<=set(v.get('required',[]))
        for k,field in v['properties'].items():
            now=t['properties'][k]
            if field.get('type') in ('integer','number') and 'anyOf' in now:
                original={p:v for p,v in field.items() if p not in ('default','description','title')}
                assert original in now['anyOf'] and any(v.get('type')=='string' for v in now['anyOf'])
                now=dict(now,type=original['type'])
            assert now.get('default')==field.get('default') and field.get('type')==now.get('type')
            assert set(field.get('enum',[]))<=set(now.get('enum',[]))

@pytest.mark.parametrize('angle',[-.00001,-120,2,28,110])
def test_A01(angle):
    rows,m=d.scurve(d.SCurve(mode='s_curve',angle_rad=angle,max_rpm=80,max_accel_rad_s2=3,max_jerk_rad_s3=8))
    assert math.isclose(rows[-1]['fit_angle_rad'],angle,rel_tol=1e-9)
    assert len(rows)<=101 and abs(rows[-1]['rpm'])<1e-9 and abs(rows[-1]['accel_rad_s2'])<1e-10
    assert all(abs(a['jerk_rad_s3'])<=8 for a in m['sections'])
    assert max(abs(r['rpm']) for r in rows)<=80+1e-8
    assert max(abs(r['accel_rad_s2']) for r in rows)<=3+1e-8
    assert math.isclose(m['fit_max_angle_error_rad'],max(abs(r['fit_angle_rad']-r['angle_rad']) for r in rows))
    with pytest.raises(ValueError):d.scurve(d.SCurve(mode='s_curve',angle_rad=0,max_rpm=80,max_accel_rad_s2=3,max_jerk_rad_s3=8))

def test_A02(tmp_path):
    args=dict(mode='table',columns=dict(time='t',speed='v',angle='a',displacement='x'),units=dict(time='ms',speed='rpm',angle='deg',displacement='mm'))
    p=tmp_path/'数据 1.csv';text='t,v,a,x\n0,0,0,0\n500,12,90,5\n1000,20,180,10'
    p.write_text(text,'utf8')
    rows,meta=d.measured(d.Measured(path=str(p),**args))
    assert rows[-1]['angle_rad']==math.pi and rows[-1]['position_m']==.01 and meta['leave_one_out']['rpm']['rmse']==2
    q=tmp_path/'数据 1.xlsx'
    xml='<worksheet><sheetData>'+''.join('<row>'+''.join(f'<c r="{col}{i}" t="inlineStr"><is><t>{v}</t></is></c>' for col,v in zip('ABCD',r.split(',')))+'</row>' for i,r in enumerate(text.splitlines(),1))+'</sheetData></worksheet>'
    with zipfile.ZipFile(q,'x') as z:z.writestr('xl/worksheets/sheet1.xml',xml)
    assert rows==d.measured(d.Measured(path=str(q),**args))[0]
    for bad in ['0,12','500,','500,NaN']:
        p.write_text(text.replace('500,12',bad),'utf8')
        with pytest.raises(ValueError):d.measured(d.Measured(path=str(p),**args))
def test_A03():
    rows,m=d.sync(d.Sync(mode='sync',master_rpm=60,duration_s=2.25,axes=[dict(name='B',ratio=1.5,direction=-1,phase_deg=30)]))
    assert m['checkpoints']==3 and m['max_error_deg']<1e-10 and math.isclose(rows[-1]['angle_deg'],-1185)
    with pytest.raises(ValueError):d.Axis(name='B',ratio=0,direction=1,phase_deg=10)
def test_A05():
    load=[dict(time_s=i,torque_Nm=v) for i,v in enumerate([11,0,12,9,9,9,9,4])]
    rows,m=d.overload(d.Overload(mode='overload',load=load,trip_Nm=10,reset_Nm=5,delay_s=1.5,stop_s=.5,reverse_s=1.,run_rpm=20))
    assert [r['state'] for r in rows]==['pending','run','pending','pending','reverse','latched','latched','run']
    assert rows[4]['rpm']==-20 and m['transitions'][3]['time_s']==3.5
    with pytest.raises(ValueError):d.overload(d.Overload(mode='overload',load=load,trip_Nm=5,reset_Nm=5,delay_s=0,stop_s=1,reverse_s=1,run_rpm=50))
def test_A06():
    x=d.PID(mode='pid',load=[dict(time_s=t,torque_Nm=0) for t in [0,1]],gains=[dict(kp=1,ki=0),dict(kp=2,ki=1,anti_windup=False)],inertia_kg_m2=1,target_rpm=600,limit_Nm=1,step_s=.01,band_rpm=1)
    rows,m=d.pid(x)
    assert math.isclose(rows[-1]['rpm'],30/math.pi) and m['comparison'][0]['settling_s'] is None
    assert m['comparison'][1]['peak_integral_rad']>0==m['comparison'][0]['peak_integral_rad']
    with pytest.raises(ValueError):d.pid(x.model_copy(update={'step_s':1e-9}))
def test_A33_A35_A37_A39():
    sample=json.loads(Path('docs/原生建模验收示例.json').read_text('utf8'))
    spec=e.Recipe(**sample)
    assert spec.factories[0].unlimited and spec.particles[1].manual
    assert math.isclose(polygon(spec.contours[0].outline_m)[2],.0056)
    for typ,kw in [(e.Manual,dict(mass_kg=1,volume_m3=1,inertia_kg_m2=[1,1,3])),(e.Factory,dict(sample['factories'][0],total=1)),(e.Packing,dict(sample['packing'][0],overlap_pct=120)),(e.Particle,dict(sample['particles'][0],sides=2))]:
        with pytest.raises(ValueError):typ(**kw)
    with pytest.raises(ValueError):polygon([[0,0],[1,1],[1,0],[0,1]])
    with pytest.raises(ValueError):rotation([[1,0,0],[0,1,0],[0,0,-1]])
def test_A49(monkeypatch,tmp_path):
    p=tmp_path/'status.json';p.touch()
    monkeypatch.setattr(w.jobs,'jobdir',lambda _:tmp_path)
    monkeypatch.setattr(w.jobs,'status',lambda _:dict(kind='compute',state='running',verified_s=2.,total_time_s=5.))
    r=w.wait_job('test',.01)
    assert r['timed_out'] and r['progress_verified']==.4 and not r['cancel_requested_by_wait']
    with pytest.raises(ValueError):w.wait_job('test',31)
def test_A51_A76():
    with pytest.raises(ValueError):pipeline.Flow(version='2',nodes=[dict(name='a',action='inspect',path='a')],provenance='测试')
    with pytest.raises(ValueError):pipeline.Node(name='a',action='solve',path='a')
    with pytest.raises(ValueError):pipeline.plan(pipeline.Flow(nodes=[dict(name='a',upstream='b',action='clone'),dict(name='b',upstream='a',action='audit')],provenance='测试'))
@pytest.mark.parametrize('v,u,x',[('5 mm','m',.005),('120 rpm','rad/s',4*math.pi),('1.2 t/h','kg/s',1/3),('1 g/cm³','kg/m3',1000)])
def test_A55(v,u,x):
    assert math.isclose(units.convert(v,u)[0],x)
    with pytest.raises(ValueError):units.convert('5 W',u)
    with pytest.raises(ValueError):units.convert('1e999 mm','m')
def test_A57_A78(tmp_path,monkeypatch):
    from edem_mcp import core
    monkeypatch.setattr(core,'WORK',tmp_path)
    with lock('test'):
        with pytest.raises(RuntimeError):
            with lock('test'):pass
    for x in [Path(r'\\offline\share\A.dem'),tmp_path/'A.dem:stream',tmp_path/'..'/'invalid.dem']:
        with pytest.raises(ValueError):safe(x)
    root=tmp_path/'中文 空格'
    for n in range(6):root=root/('a'*45)
    safe(root).mkdir(parents=True)
    p=safe(root/'abc.dem');p.write_text('只测路径','utf8')
    with pytest.raises(FileExistsError):p.open('x')
    assert p.read_text('utf8')=='只测路径'

from edem_mcp import research as rs,design as de,assembly as asm,meshes as mesh
from edem_mcp.analytics import mixing
import numpy as np

def test_A04_A09_A14():
    f=np.array([[[0.,0,0],[1,0,0],[0,1,0]]])
    h={1:np.eye(4),2:np.eye(4)}
    pairs=asm.screen([1,2],{1:f,2:f+np.array([0,0,2])},[h],[0],{1:0,2:0},{(1,2)},.01)
    assert pairs[0]['known_fit'] and pairs[0]['lower_bound_m']==2 and not pairs[0]['possible']
    pts=np.array([[x,math.cos(t),math.sin(t)] for t in np.arange(24)*math.pi/12 for x in [-2,2]])
    axis=asm.circle(pts)
    assert math.isclose(axis['radius_m'],1.) and abs(axis['axis'][0])>.99
    bodies=[asm.Body(particle_id=i,world_spheres=[dict(center_m=[.3,.3,z],radius_m=.1)]) for i,z in enumerate([.05,.2])]
    hits=asm.overlap(bodies,{1:f})
    assert len(hits)==2 and all(math.isclose(x['depth_m'],.05) for x in hits)
    assert hits[0]['direction']==[0,0,1]
    with pytest.raises(ValueError):asm.overlap(bodies*2,{1:f})
def test_A10_A16():
    q=e.outline_mesh(dict(name='cube',size_m=[1,1,1],center_m=[0,0,0]))
    x,t=map(np.array,(q['vertices'],q['faces']))
    assert mesh.topology(x,t[:-1])['boundary']==3
    assert mesh.topology(x,np.vstack([t,t[0]]))['duplicates']==1
    damaged=t.copy();damaged[0]=damaged[0,::-1]
    assert mesh.mesh_worker.repair(x,damaged,0)[2]['flipped']>=1
    fit=mesh.fit(x,t,3,12,None)
    assert 1<=len(fit['spheres'])<=3 and math.isclose(fit['original']['volume_m3'],1)
    assert max(abs(v-1/6) for v in fit['original']['principal_inertia_per_density_m5'])<.002
def test_A12():
    f=dict(material='A',ratio=1.,rate_kg_s=1,inlet='In',wait_s=1)
    s=rs.Batches(kind='batches',total_kg=6,feeds=[f,dict(f,ratio=2)])
    rows,m=rs.batches(s)
    assert m['end_s']==8 and rows[1]['start_s']==3 and rows[1]['mass_kg']==4
    s.feeds[1].start_s=2
    with pytest.raises(ValueError):rs.batches(s)
def test_A22_A23():
    particles=[dict(type=n,id=i,frame=0,time_s=0.,position=[x,.5,.5],velocity=[0,0,0]) for x in [.25,.75] for i,n in enumerate('AB')]
    q,_=mixing(particles,[[0,0,0],[1,1,1]],[2,1,1],'A','number',1,.1)
    assert q['cv']==0 and q['lacey']==2 and q['slow_bins']==2
    trace=[particles[0],dict(particles[0],time_s=2.,frame=2)]
    lost=rs.losses(trace,[0.,1.,2.,3.],[[0,0,0],[1,1,1]],[0,0,1],np.array([0,0,1]))
    assert [v['reason'] for v in lost]==['reappeared','unknown']
def test_A27_A67():
    runs=[dict(case='A',sample=str(i),values=dict(fit=x,hold=50.),seed=i) for i,x in enumerate([1,2,3])]
    g=dict(name='fit',unit='kg',target=2.,weight=1.,tolerance=1.,source='合成')
    spec=rs.Repeats(kind='repeats',goals=[g,dict(g,name='hold',holdout=True)],runs=runs,independent=True,uncontrolled=[])
    rows,m=rs.repeats(spec)
    assert rows[0]['sample_sd']==1 and rows[0]['ci95'][1]==pytest.approx(4.484,abs=.001)
    assert m['ranking'][0]==dict(case='A',fit=0,validation=48)
    spec.runs[1].seed=0
    with pytest.raises(ValueError):rs.repeats(spec)
def test_A59_A60_A61_A72():
    a=rs.Physics(kind='physics',model='fall',parameters=dict(g_m_s2=9.81,time_s=2,initial_m_s=0),absolute_tolerance=.01)
    assert rs.physics(a)[0][0]['expected']==19.62
    a=rs.Convergence(kind='convergence',metric='流量',unit='kg/s',axis=[.1,.05,.025],varying='step_s',observations=[[1],[1.1],[1.11]],tolerance=.02)
    assert rs.convergence(a)[1]['last_pair_within']
    a.axis[1]=.07
    with pytest.raises(ValueError):rs.convergence(a)
    q=rs.Balance(kind='balance',boundary='罐体',start_s=0,end_s=1,mass_kg=dict(initial=1,final=1))
    assert rs.balance(q)[0][0]['residual'] is None
    q.mass_kg.update(fed=0,deleted=0,inlet=0,outlet=0,breakage_delta=0)
    assert rs.balance(q)[0][0]['residual']==0
    q=rs.MapLoads(kind='loads',frame='world',origin_m=[0,0,0],tolerance_m=1,
        inputs=[dict(face_id=3,centroid_m=[1,0,0],force_N=[0,2,0],couple_Nm=[0,0,0],time_s=0)],
        targets=[dict(face_id=1,centroid_m=[0,0,0])])
    rows,r=rs.loads(q)
    assert rows[0]['couple_Nm']==[0,0,2] and r['conservation'][0]['residual_Nm']==[0,0,0]
    q.tolerance_m=.2
    assert rs.loads(q)[1]['unmatched']==[[3,0]]
def test_A50_A65_A68():
    v=de.Variable(name='x',unit='mm',values=[1,2])
    rows,_=de.design([v,de.Variable(name='y',unit='m',formula='x*2')],'')
    assert rows[-1]['y']==.004
    with pytest.raises(ValueError):de.design([v.model_copy(update=dict(values=['1 mm','.001 m']))],'')
    for code in ["__import__('os')",'x.x','a[0]','lambda:1','3**2','x+1','x/0']:
        with pytest.raises(ValueError):de.expression(code,dict(x=(1,de.DIMS['m'])))
    r=de.Metrics(object_id='A',time_column='t',time_unit='s',start_s=.5,end_s=2.,max_gap_s=1,units=dict(power='W'),
        metrics=[dict(name='work',operation='integral',column='power',output_unit='J'),dict(name='time',operation='above_s',column='power',threshold=1.25,output_unit='s')])
    assert de.metrics([dict(t=i,power=i) for i in range(3)],r)==dict(work=1.875,time=.75)


def test_A43_A48_A58_A64_A74():
    from edem_mcp.guidance import route
    from edem_mcp.planning import Request
    q=route('检查料斗工程，建模运行',{'edem_project_health':{'path':'abc','request':{'engine':'illegal'}}},Request(engine='CPU'))
    health=next(x for x in q['routes'] if x['tool']=='edem_project_health')
    assert health['validation'] and not q['executed']
    assert any(x['approval'] for x in q['routes'])
    with pytest.raises(ValueError):w.edem_project_health('absent',Request(engine='CPU'),limit=0)

def test_A15_A17():
    from edem_mcp.materials import LibraryItem
    from edem_mcp.records import changes
    with pytest.raises(ValueError):LibraryItem(provenance='test',materials=[dict(name='Grain',bulk=True,poisson=.2,density_kg_m3=1000,shear_pa=1e6)],original_units=dict(length='kg')).spec()
    diff=list(changes({'a~b':{'mu':.3}},{'a~b':{'mu':.5,'extra':0}}))
    assert diff[0]['field']=='/a~0b/extra' and diff[0]['before'] is None
def test_A53_A54_A56():
    from edem_mcp.streaming import Chunk
    with pytest.raises(ValueError):Chunk(action='start',seconds=0)
    with pytest.raises(ValueError):w.edem_workspace(action='browse',category='../')
    with pytest.raises(ValueError):w.edem_workspace(action='switch',project_id='../')
def test_A62():
    from edem_mcp.checkpoints import decide,Rule
    r=[Rule(metric='mass_kg',limit=4,compare='ge',hold_s=1)]
    prev={}
    for time,value,expected in [(1,5,False),(1.9,2,False),(2,5,False),(3.1,5,True)]:
        prev=decide(r,[value],time,prev)
        assert prev['0']['trigger']==expected
    with pytest.raises(ValueError):decide(r,[5],3,prev)
    with pytest.raises(ValueError):decide(r,[None],4,prev)
    with pytest.raises(ValueError):Rule(metric='mixing_cv',limit=1,compare='le').valid()
def test_A63_A66():
    q=rs.Resources(kind='resources',shape='multisphere',particles=1000,steps=5000,free_ram_mib=8000,free_vram_mib=0,licenses=0,max_parallel=3,seconds=50,benchmarks=[dict(engine='CPU',shape='multisphere',particles=1000,steps=100,elapsed_s=.2,peak_ram_mib=1024,source='合成')])
    assert rs.resources(q)[1]['selection'] is None
    history=[de.Observation(variables={'x':x},responses={'f':x},source='合成') for x in (1,2,3)]
    with pytest.raises(ValueError):de.edem_optimize(history,{'f':'min'},[{'x':5}],1,{'x':'s','f':'N'})
def test_A79():
    from edem_mcp.statistics import spectrum
    event=dict(ids=[1,2],frame=1,start=.1,end=.2,normal_energy=.3,shear_energy=.1)
    rows,s=spectrum([event,dict(event,start=.2,end=.4)],[0,.1,.4,1])
    assert s['counts']==[0,0,2,0] and rows[-1]['cumulative_J']==.8
    for invalid in [[],[event,event],[dict(ids=[1,2])]]:
        with pytest.raises(ValueError):spectrum(invalid,[0,1])


def test_A18_A19():
    from edem_mcp.field_checks import charge,breakage,flow_field,FieldAudit,Breakage,Charge
    with pytest.raises(ValueError):charge(Charge(kind='charge',required_materials=['A'],properties=[dict(material='B',source='合成',work_function_eV=2,relative_permittivity=2,initial_charge_C=0)]))
    p=Breakage(kind='breakage',parent='a',parent_mass_kg=1,parent_diameter_m=1,mass_tolerance_kg=.1,
               fragments=[dict(name='x',diameter_m=.5,count=2,single_mass_kg=.25)])
    assert breakage(p)[1]['unaccounted_kg']==.5 and not breakage(p)[1]['within_tolerance']
    nodes=[dict(time_s=t,position_m=[i,j,k],velocity_m_s=[i,j,t]) for i,j,k,t in __import__('itertools').product([0.,1.],repeat=4)]
    def sample(data):
        return flow_field(FieldAudit(kind='flow_field',frame='world',domain_m=[[0,0,0],[1,1,1]],times_s=[0,.5],max_gap_s=.1,points=data))
    assert sample(nodes)[1]['unmapped']==1 and sample(nodes)[0][1]['right_weight'] is None
    with pytest.raises(ValueError):sample(nodes[:-1])
    with pytest.raises(ValueError):sample(nodes+nodes[:1])
    log=[]
    result=units.normalize(dict(initial_charge_C='-1 nC',work_function_eV='1 eV',viscosity_pa_s='2 mPa*s'),log)
    assert result=={'initial_charge_C':-1e-9,'work_function_eV':1.,'viscosity_pa_s':.002} and log[1]['si_unit']=='J'

def test_A51_A76_windows():
    for keys in [('a','A'),('CON','safe')]:
        with pytest.raises(ValueError,match='保留名'):
            pipeline.plan(pipeline.Flow(nodes=[dict(name=k,action='inspect',path='x') for k in keys],provenance='测试'))

def test_A24(tmp_path,monkeypatch):
    from edem_mcp import analytics as a
    rows=[dict(time_s=t,moment_c=[0,0,t],center=[1,0,0],force=[0,2,0],omega=[0,0,1],velocity=None) for t in [0,1,2]]
    monkeypatch.setattr(a,'extract',lambda *_:(tmp_path,dict(missing_fields=[]),None))
    monkeypatch.setattr(a,'lines',lambda _:iter(rows))
    monkeypatch.setattr(a,'output',lambda:tmp_path)
    r=a.edem_shaft_load('x',['a'],[0,0,1],[0,0,0],input_kg=2,output_kg=1,basis='output',mass_source='合成')
    assert r['peak_abs_Nm']==4 and r['peak_abs_power_W']==4 and r['net_drive_kWh_t']==-6/3600 and r['mass_difference_kg']==1
    with pytest.raises(ValueError):a.edem_shaft_load('x',['a','a'],[0,0,1],[0,0,0])
def test_A77():
    assert w.storage_stages(100,None)[1]['additional_bytes'] is None
    r=w.storage_stages(100,dict(estimate_bytes=120,peak_three_copies_bytes=360))
    assert r[1]['additional_bytes']==360 and r[3]['additional_bytes']>100 and r[4]['additional_bytes']==100

def test_A01_speed_plateau():
    for v in range(1,161):
        rows,result=d.scurve(d.SCurve(mode='s_curve',angle_rad=1000,max_rpm=v,max_accel_rad_s2=1000,max_jerk_rad_s3=5))
        assert all(a['time_s']<b['time_s'] for a,b in zip(rows,rows[1:]))
        assert abs(result['final_error_rad'])<1e-8
        assert len(result['sections'])==5

def test_A09_groups():
    from types import SimpleNamespace
    graph={1:[SimpleNamespace(kind='Linear Rotation')],2:[],3:[],4:[]}
    fits=[dict(id=i,coaxial=[j for j in [1,2,3] if j!=i]) for i in [1,2,3]]
    g=asm.rotating_groups(graph,fits,{2:(1,True),4:(1,False)},graph)[0]
    assert g['members']==[1,2] and g['independent_or_not_inherited']==[4]
    assert g['coaxial_without_inheritance']==[3] and not fits[2]['rotation_groups']
    assert asm.rotating_groups({1,2},fits,{},dict.fromkeys([1,2],[]))==[]

def test_A10_triangles():
    a=np.array([[0.,0.,0.],[1,0,0],[0,1,0]])
    for b,expected in [
        (a+[.1,.1,0],'coplanar_overlap'),(a[::-1],'coplanar_overlap'),
        (np.array([[.2,.1,1],[.2,.1,-1],[.8,.1,0]]),'cross'),
        (np.array([[.2,.1,0],[.2,.1,1],[.5,.5,1]]),'touch'),
        (np.array([[0,0,0],[1,0,0],[0,0,1]]),None),
        (np.array([[0,1,0],[1,0,0],[1,1,0]]),None),(a+[0,0,1],None)]:
        r=mesh.self_check(np.stack([a,b]))
        assert r['complete'] and r['counts']==({expected:1} if expected else {})
    assert not mesh.self_check(np.zeros((1,3,3)))['complete']
    assert mesh.topology(np.array([[0.,0,0],[1,0,0],[.5,.001,0]]),np.array([[0,1,2]]))['thin_faces']==[0]
    q=e.outline_mesh(dict(name='cube',size_m=[1,1,1],center_m=[0,0,0]))
    x,t=np.array(q['vertices']),np.array(q['faces'])
    assert not mesh.self_check(x[t])['examples']
    assert mesh.topology(x,t)['same_direction_edges']==0
    t[0]=t[0,::-1]
    assert mesh.topology(x,t)['same_direction_edges']==3
def test_A25_A71_no_peak(tmp_path):
    from edem_mcp.publication import frame_plots,workbook
    (tmp_path/'parameters.json').write_text('{"threshold":null,"query":{"kind":"particle"}}','utf8')
    out=frame_plots(tmp_path,['case1'],[None],'velocity','norm','m/s','equal')
    assert out['cases'][0]['plotted']==0 and 'file' not in out
    with pytest.raises(ValueError):workbook(tmp_path/'empty.xlsx',[])

def test_A29_static(tmp_path):
    from edem_mcp.records import static_resources
    p=tmp_path/'示例.dem';asset=tmp_path/'外部 资源.csv'
    asset.write_text('x\n1\n','utf8')
    files,missing,size=static_resources(p,[asset.name,'x.stl'])
    assert files.keys()=={asset.name} and missing==['x.stl'] and size==asset.stat().st_size
    for case in [['bad.dll'],['../x.csv'],[asset.name,'外部 资源.CSV'],['示例_data/entry.txt'],[str(asset)]]:
        with pytest.raises(ValueError):static_resources(p,case)

def test_A55_factory_context():
    record=[]
    args=units.normalize(dict(basis='mass',rate_per_s='3.6 t/h',total='0.01 t',solid_fraction='40 %',material_pct={'a':'25 %','b':75.},units={'m':'m'}),record)
    assert args['rate_per_s']==1 and args['total']==10 and args['solid_fraction']==.4
    assert args['material_pct']=={'a':25,'b':75} and record[-1]['si']==.75
    with pytest.raises(ValueError):units.normalize(dict(basis='mass',rate_per_s='1 s'),[])
    with pytest.raises(ValueError):units.normalize(dict(basis='number',rate_per_s='3 kg/s'),[])
    assert units.normalize(dict(basis='number',rate_per_s='60 particles/min'),[])['rate_per_s']==1

