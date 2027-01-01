"""One local supervisor per job. Never signal processes by name or a persisted PID."""
import time,win32api,win32process,win32job,win32event,win32con
from .decks import *
MAX_BYTES=256*1024**2
FINAL={'succeeded','failed','cancelled','partial','paused'}
def jobdir(i):return safe(WORK/'jobs'/ident(i))
def stamp(handle):return win32process.GetProcessTimes(handle)['CreationTime'].isoformat()
def process_state(pid,created):
    """Distinguish an exited process from a live process whose handle is inaccessible."""
    if not isinstance(pid,int) or pid<=0 or not created:return 'dead'
    try:
        h=win32api.OpenProcess(0x1000|win32con.SYNCHRONIZE,False,pid)
        if stamp(h)!=created:return 'dead'
        return 'alive' if win32event.WaitForSingleObject(h,0)==258 else 'dead'
    except Exception as exc:
        code=getattr(exc,'winerror',None)
        if code is None and getattr(exc,'args',None):
            code=exc.args[0] if isinstance(exc.args[0],int) else None
        return 'unknown' if code==5 else 'dead'
def alive(pid,created):return process_state(pid,created)=='alive'
def _run_manifest(job_id):
    p=safe(WORK/'cases'/ident(job_id)/'manifest.json')
    if not p.exists():return None
    try:return read(p)
    except (ValueError,KeyError,OSError):return None
def _recover_status(j,supervisor_state,solver_state):
    """Recover persisted completion or report the exact orphaned/failed condition."""
    folder=jobdir(j['job_id']);manifest=_run_manifest(j.get('plan_id','')) if j.get('kind')=='run' else None
    if manifest:
        validation=manifest.get('validation') or {}
        reason=validation.get('reason')
        if manifest.get('state')=='published' and reason=='verified':
            j.update(state='succeeded',validation=validation,finished=manifest.get('finished') or manifest.get('solver',{}).get('finished'),
                     recovered_from_manifest=True,reason='终态从已验证的发布清单恢复。')
            write(folder/'status.json',j);return j
        if manifest.get('state')=='invalid' and reason:
            state='cancelled' if reason=='cancelled' else 'failed'
            j.update(state=state,validation=validation,finished=manifest.get('finished'),
                     recovered_from_manifest=True,reason='终态从无效运行清单恢复：'+str(reason))
            write(folder/'status.json',j);return j
    if solver_state=='alive':
        j.update(state='orphaned',solver_identity_alive=True,supervisor_identity_alive=False,
                 reason='监督进程已退出，EDEM 求解器仍在运行。结果尚未完成验证。')
    elif supervisor_state=='unknown' or solver_state=='unknown':
        j.update(state='unknown',solver_identity_alive=None,supervisor_identity_alive=None,
                 reason='无法访问进程句柄，进程身份未能确认。')
    elif j.get('cancel_requested') or j.get('state')=='cancelling':
        j.update(state='cancelled',solver_identity_alive=False,supervisor_identity_alive=False,
                 finished=now(),reason='已确认求解进程退出，取消请求完成。')
    else:
        diag=' | '.join(x for x in (tail(folder/'supervisor.log',1200),tail(folder/'console.log',1200),tail(folder/'solver.log',1200)) if x)
        j.update(state='failed',solver_identity_alive=False,supervisor_identity_alive=False,
                 finished=now(),reason='监督进程与求解进程均已退出，且没有通过验证的发布清单。',
                 diagnostic_tail=clean(diag)[-2400:])
    if manifest and manifest.get('state')=='running' and j.get('state') in ('failed','cancelled'):
        manifest.update(state='invalid',finished=j.get('finished'),
                        validation=dict(reason='cancelled' if j['state']=='cancelled' else 'supervisor_lost',
                                        actual_s=manifest.get('result',{}).get('end_s'),frames=manifest.get('result',{}).get('frames')))
        write(WORK/'cases'/ident(j['plan_id'])/'manifest.json',manifest)
    write(folder/'status.json',j);return j
def status(i):
    j=read(jobdir(i)/'status.json')
    if j['state'] in FINAL:return j
    if j['state']=='submitted' and (jobdir(i)/'owner.json').exists():j.update(read(jobdir(i)/'owner.json'))
    elif j['state']=='submitted' and time.time()-(jobdir(i)/'status.json').stat().st_mtime<=30:
        j['reason']='等待 supervisor 写入进程身份。'
        return j
    supervisor_state=process_state(j.get('supervisor'),j.get('supervisor_created'))
    if supervisor_state=='alive':
        j['supervisor_identity_alive']=True
        if j.get('pid'):j['solver_identity_alive']=alive(j['pid'],j.get('process_created'))
        return j
    solver_state=process_state(j.get('pid'),j.get('process_created'))
    return _recover_status(j,supervisor_state,solver_state)

def recent_jobs(offset,limit):
    require(offset>=0 and 1<=limit<=100,'offset >= 0, limit 1..100')
    root=safe(WORK/'jobs')
    paths=sorted((p for p in root.glob('*/status.json') if re.fullmatch('[a-f0-9]{32}',p.parent.name)),
                 key=lambda p:safe(p).stat().st_mtime_ns,reverse=True)
    rows=[]
    for p in paths[offset:offset+limit]:
        try:
            a=status(p.parent.name)
            rows.append({k:a[k] for k in ('job_id','kind','plan_id','parent','started','finished','state','validation','reason') if k in a})
        except (ValueError,KeyError,OSError):
            rows.append(dict(job_id=p.parent.name,state='unknown',reason='status unavailable'))
    return dict(total=len(paths),items=rows,offset=offset)

def cancel(i):
    j=status(i)
    if j['state']=='orphaned':
        pid=j.get('pid');created=j.get('process_created')
        require(process_state(pid,created)=='alive','orphaned solver is no longer verifiably alive; refresh status')
        h=win32api.OpenProcess(0x0001|win32con.SYNCHRONIZE,False,pid)
        require(stamp(h)==created,'solver process identity changed')
        update(j,state='cancelling',cancel_requested=True,cancellation_requested=now())
        win32api.TerminateProcess(h,1)
        return dict(job_id=i,cancellation_requested=True,direct_termination=True)
    require(j['state'] not in FINAL|{'unknown'},'not active')
    safe(jobdir(i)/'cancel').touch()
    return dict(job_id=i,cancellation_requested=True)
def tail(p,n=10000):
    if not safe(p).exists():return ''
    with p.open('rb') as f:
        f.seek(max(0,p.stat().st_size-n))
        raw=f.read()
    try:s=raw.decode('utf8')
    except UnicodeError:s=raw.decode('gb18030','replace')
    return clean(s)
def logs(i,n=4000):
    require(1<=n<=16000,'chars 1..16000')
    j=jobdir(i);a=status(i)
    file=j/'solver.log'
    if a['state'] in ('running','orphaned') and a.get('cli_copy'):file=Path(a['cli_copy']).parent/'solver.log'
    return dict(job_id=i,state=a['state'],log=tail(file,n),console=tail(j/'console.log',n),supervisor_log=tail(j/'supervisor.log',1000))
def validate_budget(initial,total,interval,timeout):
    duration=number(total)-number(initial)
    step=number(interval)
    require(type(timeout) is int and 5<=timeout<=120 and 0<step and duration>0 and
            duration<=.02+1e-14 and 1-1e-12<=duration/step<=100+1e-10,
            'limit: 0.02 s advance, 1..100 intervals, 5..120 wall seconds')
    return duration,step

def verify_results(m,after,initial_files,results):
    """Require new HDF5 content and the final scheduled save, even on exit 0."""
    new=[name for name in results if name not in initial_files and Path(name).suffix.lower()=='.h5']
    if not new or len(new)<after['frames']-m['before']['frames']:return 'missing_results'
    t0=m['initial_s'];step=m['write_interval_s']
    expected=t0+math.floor((m['total_time_s']-t0)/step+1e-10)*step
    if not math.isfinite(after['end_s']) or after['end_s']+max(1e-14,step*1e-7)<expected:
        return 'incomplete_time_window'
    return 'verified'

def plan_run(path,total_time_s,write_interval_s,timeout_s,mode):
    m=build(path,'run');d=m['before']
    require(CLI.is_file() and d['reader']=='EDEMpy' and not m['references'],'CLI or dependencies unavailable: '+str(m['references']))
    require(mode=='continue' or (mode=='initial' and d['frames']==1 and d['end_s']==0),'use continue for history, or supply initial template')
    if mode=='continue':
        from .core import bridge
        t=bridge('timeline',source(path),timeout=480)
        require(t['last_full'] and not t['invalid'] and t['frames']==d['frames'],'末帧未完整核实，拒绝续算')
    duration,step=validate_budget(d['end_s'],total_time_s,write_interval_s,timeout_s)
    if d['file_version']<d['max_version']:
        m['warnings'].append('求解器可能升级运行副本格式，保留原件和源版本。')
        m['possible_cli_upgrade_to']=d['max_version']
    for f in d['factories']:
        if f.get('start_s') is None:m['warnings'].append('工厂启动时刻未知 '+f['name'])
        elif f['start_s']>=total_time_s:m['warnings'].append('本窗口内工厂未开始生成 '+f['name'])
    free=shutil.disk_usage(WORK).free
    size=sum(f.stat().st_size for f in files(Path(m['source'])))
    require(free>MAX_BYTES+size+128*1024**2 and size<MAX_BYTES,'insufficient space or oversized input')
    m.update(mode=mode,total_time_s=total_time_s,write_interval_s=step,timeout_s=timeout_s,max_bytes=MAX_BYTES,
        free_bytes=free,initial_s=d['end_s'],factories=d['factories'],models=d['models'],engine='CPU',threads=1,
        expected_saved_intervals=math.floor(duration/step+1e-10),steps_at_documented_default_1e_6_s=math.ceil(duration/1e-6-1e-10),
        solver_step='deck/default; actual value unknown before CLI')
    scratch=safe(Path(tempfile.gettempdir())/('edem_cli_'+m['plan_id']))
    require(str(scratch).isascii() and Path(m['output']).name.isascii(),'CLI needs ASCII TEMP and deck basename')
    require(shutil.disk_usage(scratch.parent).free>MAX_BYTES*2,'low TEMP space')
    m['cli_copy']=str(scratch/Path(m['output']).name)
    m['args']=command(m)
    m['warnings'].append('步数仅为默认步长估计；有工程设置时实际步长会不同。')
    return m
def command(m):
    if m.get('advanced'):
        from .compute import command as segment_command
        return segment_command(m)
    path=safe(Path(tempfile.gettempdir())/('edem_cli_'+ident(m['plan_id']))/Path(m['output']).name)
    require(str(path)==m['cli_copy'],'scratch path changed')
    args=[str(CLI),'-c','-i',str(path),'-E','0','-p','1','-r',str(number(m['total_time_s'])),'-w',str(number(m['write_interval_s'])),'--file-logger',str(path.parent/'solver.log')]
    if m['recalculate']:
        require(not any(x.get('auto_properties') is False for x in m.get('before',{}).get('particles',[])),'重算可能覆盖手动物性')
        args.append('--particle-properties')
    return args
def update(j,**changes):
    j.update(changes)
    write(jobdir(j['job_id'])/'status.json',j)
def start(i,kind='run',resume=False):
    m=fetch(i,kind)
    with lock('submission'):
        active=WORK/'active.json'
        if active.exists():
            prior=status(read(active)['id'])
            require(prior['state'] in FINAL,'busy: '+prior['job_id'])
        if not resume:claim(i)
        else:require(kind=='sweep','resume only sweep')
        job=i if not resume else uid()
        folder=jobdir(job);folder.mkdir(parents=True)
        j=dict(job_id=job,plan_id=i,kind=kind,state='submitted',submitted=now(),log=str(folder/'solver.log'))
        update(j);write(active,dict(id=job))
        try:
            with (folder/'supervisor.log').open('xb') as log:
                flags=(subprocess.CREATE_NO_WINDOW|subprocess.DETACHED_PROCESS|subprocess.CREATE_NEW_PROCESS_GROUP|
                       getattr(subprocess,'CREATE_BREAKAWAY_FROM_JOB',0))
                proc=subprocess.Popen([sys.executable,'-I','-m','edem_mcp.jobs',job],cwd=folder,stdout=log,stderr=log,
                    stdin=subprocess.DEVNULL,close_fds=True,creationflags=flags)
                write(folder/'owner.json',dict(supervisor=proc.pid,supervisor_created=stamp(int(proc._handle))))
        except Exception as e:
            update(j,state='failed',error=clean(str(e)),finished=now());raise
        return dict(job_id=job,state='submitted')
def size(root):
    return sum(x.stat().st_size for x in root.rglob('*') if x.is_file())
def assess(code,before,after,log):
    if re.search(r'(?i)no license is available|license.{0,50}(fail|error|denied|unavailable|not found)|unable to (obtain|checkout)|licensed number|license manager error',log):return 'license'
    if re.search(r'(?i)fatal error|simulation failed|error loading|failed to load|simulation aborted',log):return 'model_or_runtime'
    if re.search('(?i)could not open file|failed to open file',log):return 'input_path'
    if code!=0:return 'cli_exit'
    if re.search(r'(?im)^.*\bERROR\s*:',log):return 'runtime_error'
    if not after or after['frames']<=before['frames'] or after['end_s']<=before['end_s']:return 'no_new_frame'
    return 'verified'
def supervise(m,j,stop):
    manifest=safe(WORK/'cases'/ident(m['plan_id'])/'manifest.json')
    require(not manifest.exists(),'run case already exists')
    try:
        _supervise(m,j,stop)
    finally:
        if manifest.exists():
            case=read(manifest)
            if case.get('state')=='running':
                case.update(state='invalid',finished=now(),reason='cancelled' if stop.exists() else 'interrupted')
                write(manifest,case)

def _supervise(m,j,stop):
    i=m['plan_id'];folder=jobdir(i);p=Path(m['output'])
    if m.get('advanced'):
        from .compute import validate_segment
        validate_segment(m)
    else:validate_budget(m['before']['end_s'],m['total_time_s'],m['write_interval_s'],m['timeout_s'])
    cap=m['max_bytes'] if m.get('advanced') else MAX_BYTES
    require(not m['references'] and m['initial_s']==m['before']['end_s'] and
            m['mode'] in ('initial','continue') and (m['mode']=='continue' or
            (m['before']['frames']==1 and m['initial_s']==0)), 'inconsistent run plan')
    require(command(m)==m['args'],'invalid command')
    require(shutil.disk_usage(WORK).free>cap+128*1024**2,'low disk')
    update(j,state='preparing',args=command(m),output=str(p),exe=str(CLI))
    if stop.exists():
        update(j,state='cancelled',finished=now());return
    publish(m,running=True)
    manifest=p.parent/'manifest.json'
    case=read(manifest)
    scratch=safe(Path(m['cli_copy']).parent)
    scratch.mkdir()
    for rel in case['output_files']:
        dst=safe(scratch/rel);dst.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(safe(p.parent/rel),dst)
    q=scratch/p.name
    require(fingerprint(q)==case['output_files'],'CLI copy mismatch')
    update(j,cli_copy=str(q))
    handle=win32job.CreateJobObject(None,'EdemLocal-'+uid())
    info=win32job.QueryInformationJobObject(handle,win32job.JobObjectExtendedLimitInformation)
    info['BasicLimitInformation']['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(handle,win32job.JobObjectExtendedLimitInformation,info)
    reason=None
    with (folder/'console.log').open('xb') as stream:
        if stop.exists():
            update(j,state='cancelled',finished=now());return
        from .safety import trusted
        trusted(CLI)
        with subprocess.Popen(command(m),cwd=scratch,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
             shell=False,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                h=int(proc._handle)
                if proc.poll() is None:win32job.AssignProcessToJobObject(handle,h)
                update(j,state='running',pid=proc.pid,process_created=stamp(h),solver_started=now())
                t=time.monotonic()
                while proc.poll() is None:
                    if stop.exists() or (folder/'cancel').exists():reason='cancelled'
                    elif time.monotonic()-t>m['timeout_s']:reason='timeout'
                    elif size(scratch)+size(folder)>cap:reason='output_limit'
                    if reason:
                        if stamp(h)==j['process_created']:win32job.TerminateJobObject(handle,1)
                        break
                    time.sleep(.2)
                code=proc.wait(8)
            finally:
                if proc.poll() is None:proc.kill()
                handle.Close()
    update(j,state='verifying',exit_code=code,solver_ended=now())
    if safe(scratch/'solver.log').exists():
        shutil.copyfile(scratch/'solver.log',safe(folder/'solver.log'))
    log=tail(folder/'solver.log',64000)+'\n'+tail(folder/'console.log',64000)
    after=None
    if not reason:
        try:after=inspect_deck(q)
        except Exception as e:j['read_error']=clean(str(e))
    result=reason or assess(code,m['before'],after,log)
    same=fingerprint(Path(m['source']))==m['source_files']
    if not same:result='source_changed'
    if result=='verified' and not log.strip():result='missing_log'
    if result=='verified' and size(scratch)+size(folder)>cap:result='output_limit'
    if result=='verified':
        hashes=fingerprint(q)
        result=verify_results(m,after,case['output_files'],hashes)
    if result=='verified':
        # Copy only EDEM files back into the still-private run. Original input is never writable.
        for rel in hashes:
            dst=safe(p.parent/rel);dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(safe(scratch/rel),dst)
        require(fingerprint(p)==hashes,'result transfer failed')
        after=inspect_deck(p)
        require(assess(code,m['before'],after,log)=='verified','result readback failed')
    if result=='verified':
        from .core import bridge
        timeline=bridge('timeline',p,timeout=480)
        if timeline['invalid'] or timeline['frames']!=after['frames'] or not timeline['last_full']:result='invalid_checkpoint'
        elif any(x.get('count') is None for x in after['particles']):result='unknown_particle_count'
        elif any((x.get('start_s') is not None and x['start_s']<after['end_s']) for x in m['before']['factories']) and not any(x.get('count') for x in after['particles']):result='no_particles_observed'
    if result=='verified' and fingerprint(Path(m['source']))!=m['source_files']:result='source_changed';same=False
    ok=result=='verified'
    if ok or result=='license':evidence('license','PASS' if ok else 'FAIL',i)
    requested=m.get('engine','CPU')
    observed='CUDA' if 'CUDALOG::' in log or 'GPU is chosen for simulation' in log else 'CPU' if 'CPU is chosen for simulation' in log else 'UNKNOWN'
    if ok and observed!='UNKNOWN' and observed!=requested:
        ok=False;result='engine_mismatch'
    if ok and requested=='CUDA' and observed=='UNKNOWN':
        ok=False;result='engine_unconfirmed'
    if reason!='cancelled':evidence(requested.lower(),'PASS' if ok else 'FAIL',dict(id=i,reason=result,engine_requested=requested,engine_observed=observed))
    check=dict(physics_verified=False,requested_s=m['total_time_s'],engine_requested=requested,engine_observed=observed,
        license_error_code=15 if result=='license' and re.search(r'(?i)error code:\s*15\b',log) else None,
        initial_s=m['initial_s'],actual_s=after and after['end_s'],frames=after and after['frames'],
        frames_before=m['before']['frames'],source_unchanged=same,reason=result,log_present=bool(log.strip()))
    terminal='succeeded' if ok else 'cancelled' if reason=='cancelled' else 'failed'
    case.update(state='published' if ok else 'invalid',validation=check,solver=dict(j,state=terminal),finished=now())
    if ok:case.update(output_files=fingerprint(p),result=after,recalculate=False)
    write(manifest,case)
    if ok:
        try:cleanup_copy(scratch,hashes)
        except OSError:j['cleanup_warning']='temporary copy retained'
    update(j,state=terminal,validation=check,finished=now())
def cleanup_copy(scratch,hashes):
        # remove only the disposable duplicate after byte verification
        for rel in hashes:safe(scratch/rel).unlink()
        safe(scratch/'solver.log').unlink(missing_ok=True)
        for sub in sorted(scratch.rglob('*'),reverse=True):
            if sub.is_dir() and not any(sub.iterdir()):safe(sub).rmdir()
        if not any(scratch.iterdir()):scratch.rmdir()
def runner(i):
    folder=jobdir(i);j=read(folder/'status.json')
    try:
        with lock('solver'):
            update(j,started=now(),supervisor=os.getpid(),supervisor_created=stamp(win32api.GetCurrentProcess()),state='preparing')
            from .monitor import follow
            follow(i)
            m=fetch(j['plan_id'],j['kind'])
            if j['kind']=='queue':
                from .batch import execute
                execute(m,j,folder/'cancel')
            elif j['kind']=='calibration':
                from .calibration import run_batch
                run_batch(m,j,folder/'cancel')
            elif j['kind']=='compute':
                from .compute import execute
                execute(m,j,folder/'cancel')
            elif j['kind']=='sweep':
                from .sweep import batch
                batch(m,j,folder/'cancel')
            else:supervise(m,j,folder/'cancel')
    except Exception as err:
        import traceback
        print(clean(traceback.format_exc()),file=sys.stderr)
        update(j,state='failed',error=clean(str(err)),finished=now())
    finally:
        try:
            from .monitor import edem_job_dashboard
            edem_job_dashboard(i)
        except Exception as exc:print(clean(str(exc)),file=sys.stderr)
if __name__=='__main__':runner(sys.argv[1])


