"""离线测试，包含危险操作拒绝路径。"""
import math,json,inspect,itertools,time
from pathlib import Path
import numpy as np
import pytest
from edem_mcp import planning as pl,analytics as an,appearance as ap,engineering as eng,server,safety,statistics as stats
from edem_mcp.laboratory import fit_surface,edem_mbd_replay,Pose,Load
from edem_mcp.catalog import capabilities
from edem_mcp import decks,core

@pytest.mark.parametrize('unit,kind,x,expected',[
    ('mm','length',3,.003),('μm','length',1,1e-6),('rpm','angular_speed',60,math.tau),('kg/h','mass_rate',3600,1),
    ('Pa','pressure',2,2),('MPa','pressure',1,1e6),('g/cm³','density',2,2000)])
def test_units(unit,kind,x,expected):
    assert math.isclose(pl.convert([x],unit,kind)['si'][0],expected)
    with pytest.raises(ValueError):pl.convert([x],unit,'unrelated')

@pytest.mark.parametrize('value',[float('inf'),float('nan'),True])
def test_input(value):
    with pytest.raises(ValueError):pl.convert([value],'m','length')
def test_sieve():
    x=pl.edem_sieve('A','diameter,percent\n1,20\n2,80\n3,100','mm',2,True,'volume')
    assert x['distribution']['scales']==[.125,1.,3.375]
    assert x['distribution']['mass_pct']==[20,60,20] and x['quantiles']['D90']==3
    for t in ('1,10\n2,99','1,50\n1,100','1,-1\n2,100','1,90\n2,80\n3,100'):
        with pytest.raises(ValueError):pl.edem_sieve('A','diameter,percent\n'+t,'mm',1)
@pytest.mark.parametrize('opts',[
    dict(goals=['逐次碰撞能量']),dict(goals=['碰撞时长']),dict(dynamic_domain=True,devices=[0,1]),dict(integrator='Verlet'),
    dict(models=['Tribocharging']),dict(models=['Electrostatics']),dict(auto_grid=True),
    dict(models=['Bonding V2'],shapes=['polyhedral'],bond_time_s=0.,contact_radius_verified=True),
    dict(models=['Bonding V2']),dict(models=['Tavares UFRJ'],shapes=['spherocylinder'],fragments=True,contact_radius_verified=True),
    dict(models=['Tavares UFRJ'],shapes=['polyhedral']),dict(models=['Heat Conduction']),dict(models=['Wet Mixing'])])
def test_gpu(opts):
    result=pl.evaluate(pl.Request(engine='CUDA',**opts))
    assert result['conflicts'] and not result['started']
@pytest.mark.parametrize('opts',[dict(cylindrical_deg=151),dict(linear_periodic=True),dict(auto_grid=True),dict(plugin_factory=True),
    dict(models=['Bonding']),dict(coupling=True),dict(rotational=False),dict(periodic_geometry=False)])
def test_cyl(opts):
    params=dict(engine='CPU',cylindrical_deg=150.,rotational=True,periodic_geometry=True)
    assert not pl.evaluate(pl.Request(**params))['conflicts']
    assert pl.evaluate(pl.Request(**(params|opts)))['conflicts']
def test_thermal():
    assert not pl.evaluate(pl.Request(engine='CPU',models=['Heat Conduction','Temperature Update']))['conflicts']
    with pytest.raises(ValueError):pl.Request(engine='OpenCL')
def test_budget():
    data=pl.evaluate(pl.Request(engine='CPU',total_time_s=1.5,step_s=.01,interval_s=.1,bytes_per_frame=100),1.,700)
    assert data['budget']['peak_three_copies_bytes']==3600 and data['budget']['steps']==50
    assert data['budget']['wall_s'] is None and not data['started']
def test_moment():
    assert an.moment([2,0,0],[1,0,0],[0,0,4],[0,5,0],[0,0,-1])==4
    assert an.moment([2,0,0],[1,0,0],[0,0,-1],[0,5,0],[0,0,-1])==-4
    with pytest.raises(ValueError):an.unit([0,0,0])
def test_statistics():
    s=stats.summarize([1,3,5],[1,2,7])
    assert s['p50']==5 and s['mean']==4.2 and s['total']==9
    assert stats.summarize([],[])['mean'] is None
def test_lacey():
    def rows(items):return [dict(position=[i//2+.5,0.,0.],mass=1.,velocity=[0.,0.,0.],type=x) for i,x in enumerate(items)]
    args=([[0.,0.,0.],[2.,1.,1.]],[2,1,1],'A','number',2,.01)
    assert an.mixing(rows('AABB'),*args)[0]['lacey']==0
    assert an.mixing(rows('ABAB'),*args)[0]['lacey']==2
    assert an.mixing(rows('AAAA'),*args)[0]['lacey'] is None
    assert an.mixing(rows('ABAB'),*args[:3],'mass',2,None)[0]['lacey'] is None
def test_fit():
    x=np.repeat(np.arange(-5,6,dtype=float),4)
    pts=np.column_stack((x,x*0,5-np.abs(x)))
    l,r=fit_surface(pts,[[-5.5,-1,-1],[5.5,1,8]],0,2,11)
    assert l['angle_deg']==pytest.approx(45.) and r['rms_m']<1e-12
@pytest.mark.parametrize('value',[0,.5,1])
def test_dfg(value):
    def group(k):
        prefix=f'ANALYST:DISPLAY OPTIONS:{k:05d}:'
        return ''.join(prefix+x+'\r\n' for x in [f'NAME=QT STRING:t{k}','TYPE=QT STRING:Geometry','TRANSPARENCY=FLOAT:1']).encode()
    raw=b'\xef\xbb\xbf\r\n'+b''.join(group(k) for k in range(125))
    old,new=ap.replace(raw,121,value)
    assert old==1 and ap.replace(new,121,value)[0]==value and group(12) in new
    with pytest.raises(ValueError):ap.replace(raw+group(121),121,value)
    with pytest.raises(ValueError):ap.replace(raw,126,value)
@pytest.mark.parametrize('name,kw',[
    ('edem_compute',dict(action='start',identifier='x',confirm_solve=True)),('edem_start_run',dict(plan_id='x')),
    ('edem_run_sweep',dict(action='run',plan_id='x')),('edem_run_sweep',dict(action='resume',plan_id='x')),
    ('edem_queue',dict(action='start',identifier='x',confirm_solve=True)),('edem_calibration',dict(action='start',plan_id='x',confirm_solve=True)),
    ('solve',dict(folder='x',seconds=1.,interval=.1)),('edem_cleanup',dict(job_id='x',confirm_token='x'))])
def test_denied(name,kw,monkeypatch):
    monkeypatch.setattr('subprocess.Popen',lambda *a,**k:pytest.fail('不得启动子进程'))
    monkeypatch.setattr(Path,'unlink',lambda *a,**k:pytest.fail('不得删除'))
    res=server.app._tool_manager.get_tool(name).fn(**kw)
    assert not res['ok'] and res['error']['code']=='AUTH_REQUIRED'
@pytest.mark.parametrize('name,action',[('edem_run_sweep','prepare'),('edem_queue','plan_remaining'),('edem_compute','devices'),
   ('edem_compute','progress'),('edem_compute','pause'),('edem_compute','plan_resume'),('edem_calibration','preview_batch'),
   ('edem_calibration','prepare'),('edem_queue','pause'),('edem_queue','cancel'),('edem_queue','status'),('edem_cleanup','')])
def test_other_actions(name,action):
    assert safety.intent(name,{'action':action}) is None
def test_signature(monkeypatch):
    monkeypatch.setattr(safety,'signature',lambda p:dict(status='HashMismatch',signer='Altair Engineering'))
    with pytest.raises(ValueError,match='SIGNATURE_BLOCKED'):safety.trusted(core.CLI)
def test_permit(tmp_path,monkeypatch):
    for module in [core,safety]:monkeypatch.setattr(module,'WORK',tmp_path)
    monkeypatch.setattr(safety,'trusted',lambda *a:None)
    monkeypatch.setattr(safety,'scope',lambda k,kw:kw)
    tok=safety.issue('run',{'id':1},'SOLVE')['authorization_id']
    with pytest.raises(ValueError):safety.consume('run',{'id':2},tok)
    safety.consume('run',{'id':1},tok)
    with pytest.raises(FileExistsError):safety.consume('run',{'id':1},tok)
    with pytest.raises(ValueError):safety.issue('delete',{},'SOLVE')
def test_expired(tmp_path,monkeypatch):
    for module in [core,safety]:monkeypatch.setattr(module,'WORK',tmp_path)
    monkeypatch.setattr(safety,'trusted',lambda *a:None)
    monkeypatch.setattr(safety,'scope',lambda k,kw:kw)
    token=safety.issue('run',{},'SOLVE')['authorization_id']
    later=time.time()+301
    monkeypatch.setattr(time,'time',lambda:later)
    with pytest.raises(ValueError):safety.consume('run',{},token)
def test_categories():
    tools=server.app._tool_manager
    for row in capabilities():
        if row['tool']:assert tools.get_tool(row['tool']),row
    old=json.loads(Path('tests/contract_160.json').read_text('utf8'))
    for name,args in old.items():
        schema=tools.get_tool(name).parameters
        assert set(args['properties'])<=set(schema['properties'])
        assert set(schema.get('required',[]))<=set(args.get('required',[]))
@pytest.mark.parametrize('action',server.app._tool_manager.get_tool('edem_desktop').parameters['properties']['action']['enum'])
def test_dispatch_desktop(monkeypatch,action):
    targets=[]
    def fake(exe,worker,work,data,**kw):
        targets.append(json.loads(data));return '{}'
    monkeypatch.setattr(server.lab,'worker',fake)
    monkeypatch.setattr(server.delivery,'checked',lambda x:True)
    monkeypatch.setattr(server.lab,'allowed_deck',lambda x:Path(x))
    monkeypatch.setattr(safety,'trusted',lambda x:True)
    out=server.edem_desktop(action,hwnd=1,expected_pid=1,path='C:/Deck_test/Model.dem',geometry='Housing',opacity=.5)
    assert out['ok'] and targets[0]['action']==action and targets[0]['geometry']=='Housing' and targets[0]['opacity']==.5
def test_model_bad():
    with pytest.raises(ValueError):eng.Particle(name='Test',material='A',shape='multisphere',spheres=[{'center_m':[0,0,0],'radius_m':.1,'contact_m':.01}])
    with pytest.raises(ValueError):eng.Particle(name='Test',material='A',shape='custom',vertices_m=[],triangles=[])
    with pytest.raises(ValueError):eng.Distribution(particle='Test',basis='radius',scales=[1.,2.],mass_pct=[40.,20.])
def test_shape_protection():
    s=eng.Recipe(provenance='test',chains={'SurfaceSurface':[{'name':'Hertz-Mindlin (no slip)'}]})
    with pytest.raises(ValueError):eng.verify_chains(s,{'chains':{'SurfaceSurface':[{'name':'plugin','attrs':{}}]}},{'A'},{'B'},['multisphere'])
def test_mbd(monkeypatch,tmp_path):
    monkeypatch.setattr('edem_mcp.laboratory.output',lambda:tmp_path)
    loads=[Load(time_s=t,body='X',point_m=[1,0,0],force_N=[0,2,0],moment_Nm=[0,0,1]) for t in (0.,.1,.2)]
    poses=[Pose(time_s=t,center_m=[0,0,0],quaternion=q) for t,q in [(0.,[1,0,0,0]),(.2,[0,0,1,0])]]
    data=edem_mbd_replay(loads,poses,.1)
    assert not data['connected'] and data['last']['moment_at_center_Nm']==[0.,0.,3.] and data['impulse_Ns']==[0.,.4,0.]
    with pytest.raises(ValueError):edem_mbd_replay(loads,poses,.2)

