import json,os,math,subprocess
from pathlib import Path
import pytest
from edem_mcp import core as c,decks as d,jobs as j,sweep as s,analysis as a

@pytest.fixture
def local(tmp_path,monkeypatch):
    root=tmp_path/'中文 路径'
    root.mkdir()
    for mod in (c,d,j,s,a):
        monkeypatch.setattr(mod,'WORK',root)
    monkeypatch.setattr(c,'EXTRA',[tmp_path/'input'])
    return root

def fixture(root):
    folder=root.parent/'input'
    (folder/'A_data').mkdir(parents=True)
    (folder/'A_data/0.h5').write_bytes(b'fake: simulated=true')
    (folder/'B.dem').write_bytes(b'unrelated')
    p=folder/'A.dem';p.write_bytes(b'fake: simulated=true')
    return p

def sample():
    return dict(reader='EDEMpy',frames=1,start_s=0,end_s=0,gravity=[0,0,-9.81],density={'rock':1000},
        static_friction={'rock~rock':.5},particles=[],file_version=1,max_version=2)

@pytest.mark.parametrize('val',[float('nan'),math.inf,-1.,0,False,'3 kg',None])
def test_invalid_density(val):
    with pytest.raises(ValueError):d.changes(sample(),{'density':{'rock':val}})
@pytest.mark.parametrize('invalid',[{'gravity':[1,2]}, {'restitutionX':{}},{'static_friction':{'rock~rock':-1}},{'density':{'Rock':1}}])
def test_bad_request(invalid):
    with pytest.raises(ValueError):d.changes(sample(),invalid)
def test_history():
    with pytest.raises(ValueError):d.changes(dict(sample(),frames=2),{'gravity':[1,2,3]})
def test_paths(local):
    p=fixture(local)
    assert c.source(str(p))==p
    for bad in ['../A.dem',str(p.parent/'..'/'A.dem'),'C:bad.dem',r'\\invalid\share\a.dem',str(p)+':stream.dem',str(local/'A.dem')]:
        with pytest.raises(ValueError):c.source(bad)
    assert len(c.files(p))==2
    (p.parent/'A_data/0.h5').unlink()
    with pytest.raises(ValueError,match='_data'):c.source(str(p))
def test_links(local):
    p=fixture(local)
    (p.parent/'alias').hardlink_to(p)
    with pytest.raises(ValueError,match='hard link'):c.source(str(p))
def test_exclusive(local):
    with c.lock('demo'):
        with pytest.raises(RuntimeError):
            with c.lock('demo'):pass
def test_partial_write_isolation(local,monkeypatch):
    p=fixture(local);fp=c.fingerprint(p)
    monkeypatch.setattr(d,'inspect_deck',lambda _:sample())
    def fault(op,p,**kw):
        assert p.parent.parent==local/'staging'
        p.write_bytes(b'partial')
        raise RuntimeError('simulated=true injected save failure')
    monkeypatch.setattr(d,'bridge',fault)
    m=d.build(str(p),'patch',{'density':{'rock':123}})
    with pytest.raises(RuntimeError):d.publish(m)
    assert not Path(m['output']).exists() and c.fingerprint(p)==fp
    assert c.read(local/'staging'/m['plan_id']/'manifest.json')['state']=='invalid'
def test_fingerprint_and_replay(local,monkeypatch):
    p=fixture(local)
    monkeypatch.setattr(d,'inspect_deck',lambda _:sample())
    m=d.storeplan(d.build(str(p),'patch',{'density':{'rock':123}}))
    p.write_bytes(b'changed')
    with pytest.raises(ValueError,match='fingerprint'):d.fetch(m['plan_id'],'patch')
    d.claim(m['plan_id'])
    with pytest.raises(FileExistsError):d.claim(m['plan_id'])
def test_pollution(local,monkeypatch):
    # 测试替身只处理 worker 协议，签名另行测试。
    monkeypatch.setattr("edem_mcp.safety.trusted",lambda p:None)
    def fake(cmd,**kwargs):
        q=c.read(Path(cmd[-2]))
        c.write(Path(cmd[-1]),dict(request_id=q['request_id'],data={'simulated':True}))
        return subprocess.CompletedProcess(cmd,0,b'noise\n',b'warning\n')
    monkeypatch.setattr(subprocess,'run',fake)
    obj=c.bridge('doctor')
    assert obj['simulated'] and 'noise' in obj['warnings'][0]
@pytest.mark.edem_install
def test_worker_timeout(local):
    with pytest.raises(subprocess.TimeoutExpired):c.bridge('doctor',timeout=.001)
    with pytest.raises(ValueError):c.bridge('exec')
def test_csv(local):
    p=local/'out.csv'
    a.csv_file(p,[dict(text='  =SUM(1)',val=-4)])
    assert "'  =" in p.read_text('utf-8-sig') and ',-4' in p.read_text('utf-8-sig')
def test_process_validation():
    b=sample();new=dict(b,frames=2,end_s=.1)
    assert j.assess(0,b,b,'')=='no_new_frame'
    assert j.assess(0,b,new,'License error')=='license'
    assert j.assess(1,b,new,'')=='cli_exit'
    assert j.assess(0,b,new,'')=='verified'
    assert not j.alive(os.getpid(),'wrong-time')
def test_uncertain_and_cancel(local,monkeypatch):
    i=c.uid();j.jobdir(i).mkdir(parents=True)
    row=dict(job_id=i,state='running',supervisor=os.getpid(),supervisor_created='wrong-time')
    j.update(row);assert j.status(i)['state']=='failed'
    with pytest.raises(ValueError):j.cancel(i)
    j.update(row,supervisor_created=j.stamp(j.win32api.GetCurrentProcess()))
    assert j.cancel(i)['cancellation_requested']
    assert (j.jobdir(i)/'cancel').exists()
def test_blocked_batch(local):
    i=c.uid();d.planpath(i).parent.mkdir(parents=True);s.checkpoint(i).touch()
    with pytest.raises(ValueError,match='smoke test'):s.execute(i,'run')
def test_simulated_batch_and_resume(local,monkeypatch):
    i=c.uid()
    d.planpath(i).parent.mkdir(parents=True)
    paths=[local/str(x) for x in range(3)]
    rows=[dict(index=k,value=k/10,path=str(p),fingerprint=c.digest({}),state='prepared',job_id=None,result=None,reason=None) for k,p in enumerate(paths)]
    c.write(s.checkpoint(i),rows)
    monkeypatch.setattr(s,'checked_rows',lambda m,rows:rows)
    monkeypatch.setattr(s,'source',Path)
    monkeypatch.setattr(s,'fingerprint',lambda p:{})
    monkeypatch.setattr(s,'plan_run',lambda p,*args:dict(plan_id=c.uid(),kind='run',output=p,simulated=True))
    calls=[]
    def fake(plan,sub,stop):
        calls.append(plan['output'])
        sub['state']='failed' if len(calls)==2 else 'succeeded'
        sub['output']=plan['output']
    monkeypatch.setattr(s,'supervise',fake)
    monkeypatch.setattr(s,'analyze',lambda *args,**kw:dict(simulated=True,last=dict(time_s=.001),artifacts=['simulated.csv']))
    m=dict(plan_id=i,write_interval_s=.0002,total_time_s=.001,geometry=None)
    for expected in ['partial','succeeded']:
        job=dict(job_id=c.uid(),supervisor=0,supervisor_created='',simulated=True)
        j.jobdir(job['job_id']).mkdir(parents=True)
        s.batch(m,job,local/'stop')
        assert job['state']==expected
    assert calls==list(map(str,paths))+[str(paths[1])]



def test_changed_preview(local,monkeypatch):
    p=fixture(local)
    monkeypatch.setattr(d,'inspect_deck',lambda _:sample())
    m=d.storeplan(d.build(str(p),'patch',{'density':{'rock':1200}}))
    file=d.planpath(m['plan_id'])
    edited=c.read(file)
    edited['changes'][0]['new']=1400
    c.write(file,edited)
    with pytest.raises(ValueError,match='changed'):d.apply(m['plan_id'])
    assert not Path(m['output']).exists()

@pytest.mark.parametrize('t',[True,-.01,float('inf'),'sec'])
def test_bad_factory_start(t):
    a=dict(sample(),factories=[dict(name='f',start_s=0)])
    with pytest.raises(ValueError):d.changes(a,{'factory_start_s':{'f':t}})

def test_ambiguous_factory():
    a=dict(sample(),factories=[dict(name='f',start_s=0)]*2)
    with pytest.raises(ValueError,match='unique'):d.changes(a,{'factory_start_s':{'f':0.1}})

def test_density_unrelated_mass():
    a=dict(sample(),particles=[dict(name='sand',count=0,material='sand',mass_kg=1.)])
    b=dict(a,density={'rock':1111},particles=[dict(a['particles'][0],mass_kg=2.)])
    with pytest.raises(ValueError,match='inertia'):d.compare(a,b,d.changes(a,{'density':{'rock':1111}}))

def test_results_on_continuation():
    plan=dict(before=dict(frames=2),initial_s=.001,total_time_s=.002,write_interval_s=.0002)
    previous={'A_data/0.h5':'a','A_data/1.h5':'b'}
    later=dict(previous,**{'A_data/2.h5':'c'})
    check=lambda seconds,files:j.verify_results(plan,dict(frames=3,end_s=seconds),previous,files)
    assert check(.002,previous)=='missing_results'
    assert check(.0012,later)=='incomplete_time_window'
    assert check(.002,later)=='verified'

@pytest.mark.parametrize('args',[(0,.003,.000001,45),(0,.021,.005,45),(0,.001,.001,300),(0,.001,.001,True)])
def test_limits_checked_at_execution(args):
    with pytest.raises(ValueError):j.validate_budget(*args)

def test_checkpoint_on_disk(local,monkeypatch):
    i=c.uid()
    m=dict(cases=[[{'target':'rock~rock'}]],values=[.2],plan_id=i,fingerprint='x')
    case=local/'cases'/c.uid()
    case.mkdir(parents=True)
    (case/'A_data').mkdir()
    (case/'A_data/0.h5').write_bytes(b'simulated=true')
    p=case/'A.dem';p.write_bytes(b'simulated=true')
    hashes=c.fingerprint(p)
    info=dict(output=str(p),parent=i,kind='variant',state='published',changes=m['cases'][0],fingerprint='x',output_files=hashes)
    c.write(case/'manifest.json',info)
    rows=[dict(index=0,value=.2,path=str(p),state='prepared',fingerprint=c.digest(hashes))]
    with pytest.raises(ValueError,match='incomplete'):s.checked_rows(m,[])
    with pytest.raises(ValueError,match='order'):s.checked_rows(m,[dict(rows[0],value=.25)])
    assert s.checked_rows(m,rows)==rows
    p.write_bytes(b'changed')
    with pytest.raises(ValueError,match='modified'):s.checked_rows(m,rows)

def test_only_reexport_when_solver_done(local,monkeypatch):
    i=c.uid();d.planpath(i).parent.mkdir(parents=True)
    c.write(s.checkpoint(i),[dict(index=0,value=.2,state='succeeded',job_id=c.uid(),reason=None,result='simulated')])
    monkeypatch.setattr(s,'checked_rows',lambda m,rows:rows)
    monkeypatch.setattr(s,'supervise',lambda *a:pytest.fail('unexpected solver rerun'))
    def fail(*a,**kw):raise OSError('export failed')
    monkeypatch.setattr(s,'analyze',fail)
    m=dict(plan_id=i,write_interval_s=.0002,total_time_s=.001,geometry=None)
    for expected in ['partial','succeeded']:
        job=dict(job_id=c.uid(),simulated=True)
        j.jobdir(job['job_id']).mkdir(parents=True)
        s.batch(m,job,local/'stop')
        assert job['state']==expected
        monkeypatch.setattr(s,'analyze',lambda *a,**kw:dict(simulated=True,last=dict(time_s=.001),artifacts=['ok.csv']))

def test_interrupted_case(local,monkeypatch):
    i=c.uid();f=local/'cases'/i/'manifest.json'
    def fault(*args):
        f.parent.mkdir(parents=True)
        c.write(f,dict(state='running',simulated=True))
        raise RuntimeError('simulated interruption')
    monkeypatch.setattr(j,'_supervise',fault)
    with pytest.raises(RuntimeError):j.supervise({'plan_id':i},{},local/'cancel')
    assert c.read(f)['state']=='invalid'

def test_jobs_page(local):
    i=c.uid();j.jobdir(i).mkdir(parents=True)
    j.update(dict(job_id=i,state='cancelled'))
    assert j.recent_jobs(0,10)['items'][0]['job_id']==i
    assert j.recent_jobs(1,10)['items']==[]



def test_job_status_recovers_published_manifest(local,monkeypatch):
    ident='a'*32
    folder=j.jobdir(ident);folder.mkdir(parents=True)
    c.write(folder/'status.json',dict(job_id=ident,plan_id=ident,kind='run',state='verifying',supervisor=123,
                                      supervisor_created='old',pid=456,process_created='old'))
    case=local/'cases'/ident;case.mkdir(parents=True)
    c.write(case/'manifest.json',dict(state='published',finished='done',validation=dict(reason='verified',actual_s=.02,frames=5)))
    monkeypatch.setattr(j,'process_state',lambda pid,created:'dead')
    recovered=j.status(ident)
    assert recovered['state']=='succeeded' and recovered['recovered_from_manifest']
    assert c.read(folder/'status.json')['validation']['frames']==5

def test_job_status_allows_supervisor_startup_grace(local):
    ident='e'*32
    folder=j.jobdir(ident);folder.mkdir(parents=True)
    c.write(folder/'status.json',dict(job_id=ident,plan_id=ident,kind='run',state='submitted'))
    recovered=j.status(ident)
    assert recovered['state']=='submitted' and '等待 supervisor' in recovered['reason']

def test_job_status_distinguishes_orphaned_solver(local,monkeypatch):
    ident='b'*32
    folder=j.jobdir(ident);folder.mkdir(parents=True)
    c.write(folder/'status.json',dict(job_id=ident,plan_id=ident,kind='run',state='running',supervisor=123,
                                      supervisor_created='old',pid=456,process_created='current'))
    monkeypatch.setattr(j,'process_state',lambda pid,created:'alive' if (pid,created)==(456,'current') else 'dead')
    recovered=j.status(ident)
    assert recovered['state']=='orphaned' and recovered['solver_identity_alive']

def test_job_status_reports_failed_with_diagnostics(local,monkeypatch):
    ident='c'*32
    folder=j.jobdir(ident);folder.mkdir(parents=True)
    c.write(folder/'status.json',dict(job_id=ident,plan_id=ident,kind='run',state='preparing',supervisor=123,
                                      supervisor_created='old'))
    (folder/'supervisor.log').write_text('worker exited before output verification',encoding='utf8')
    monkeypatch.setattr(j,'process_state',lambda pid,created:'dead')
    recovered=j.status(ident)
    assert recovered['state']=='failed' and 'worker exited' in recovered['diagnostic_tail']

def test_supervisor_launch_is_detached(monkeypatch,tmp_path):
    from edem_mcp import jobs
    seen={}
    class FakeProc:
        pid=777
        _handle=10
    monkeypatch.setattr(jobs,'fetch',lambda *args:dict(plan_id='d'*32))
    monkeypatch.setattr(jobs,'lock',lambda *args:__import__('contextlib').nullcontext())
    monkeypatch.setattr(jobs,'status',lambda *args:dict(state='succeeded'))
    monkeypatch.setattr(jobs,'claim',lambda *args:None)
    monkeypatch.setattr(jobs,'jobdir',lambda i:tmp_path/i)
    monkeypatch.setattr(jobs,'write',lambda *args:None)
    monkeypatch.setattr(jobs,'stamp',lambda *args:'created')
    monkeypatch.setattr(jobs,'safe',lambda p:p)
    monkeypatch.setattr(jobs,'WORK',tmp_path)
    def fake_popen(*args,**kwargs):
        seen.update(kwargs=kwargs)
        return FakeProc()
    monkeypatch.setattr(jobs.subprocess,'Popen',fake_popen)
    jobs.start('d'*32)
    flags=seen['kwargs']['creationflags']
    assert flags & getattr(jobs.subprocess,'DETACHED_PROCESS',0x00000008)
    assert flags & getattr(jobs.subprocess,'CREATE_NEW_PROCESS_GROUP',0x00000200)
    assert flags & getattr(jobs.subprocess,'CREATE_BREAKAWAY_FROM_JOB',0x01000000)


def test_empty_timestep_count_is_zero_without_edempy_probe(monkeypatch):
    from types import SimpleNamespace
    from edem_mcp import worker38
    class Group:
        def __init__(self,values=None,attrs=None):self.values=values or {};self.attrs=attrs or {}
        def __contains__(self,key):
            try:self[key];return True
            except (KeyError,TypeError):return False
        def __getitem__(self,key):
            value=self
            for part in key.strip('/').split('/'):
                value=value.values[part]
            return value
        def keys(self):return self.values.keys()
    class File(Group):
        def __enter__(self):return self
        def __exit__(self,*args):return False
    empty=File({'TimestepData':Group({'0':Group({'ParticleTypes':Group()})})})
    class H5:
        def File(self,*args):return empty
    monkeypatch.setattr(worker38,'h5py',H5(),raising=False)
    particle=SimpleNamespace(_ParticleType__fname='empty.h5',_ParticleType__particlePath='TimestepData/0/ParticleTypes/0')
    step=SimpleNamespace(particle=[particle])
    assert worker38.count_at(step,0)==0

def test_particle_count_rejects_inconsistent_saved_size(monkeypatch):
    from types import SimpleNamespace
    from edem_mcp import worker38
    class Group:
        def __init__(self,values=None,attrs=None):self.values=values or {};self.attrs=attrs or {}
        def __contains__(self,key):
            try:self[key];return True
            except (KeyError,TypeError):return False
        def __getitem__(self,key):
            value=self
            for part in key.strip('/').split('/'):
                value=value.values[part]
            return value
        def keys(self):return self.values.keys()
    node=Group({'ids':[1]}, {'size':2})
    root=Group({'TimestepData/1/ParticleTypes':Group({'0':node})})
    class File(Group):
        def __enter__(self):return self
        def __exit__(self,*args):return False
    root=File(root.values)
    class H5:
        def File(self,*args):return root
    monkeypatch.setattr(worker38,'h5py',H5(),raising=False)
    particle=SimpleNamespace(_ParticleType__fname='bad.h5',_ParticleType__particlePath='TimestepData/1/ParticleTypes/0')
    step=SimpleNamespace(particle=[particle])
    assert worker38.count_at(step,0) is None
