"""Deterministic, bounded static friction studies; never auto-launch the solver."""
from .jobs import *
from .analysis import analyze,csv_file
def plan(path,pair,values,total_time_s,write_interval_s,geometry):
    require(1<=len(values)<=6 and len(set(values))==len(values),'1..6 distinct values')
    m=plan_run(path,total_time_s,write_interval_s,60,'initial')
    require(geometry is None or geometry in m['before']['geometries'],'unknown geometry')
    require(m['free_bytes']>(len(values)+1)*MAX_BYTES,'insufficient disk for sweep')
    m.pop('args');m.pop('cli_copy')
    if m['file_version']<m['before']['max_version']:m['upgrade_to']=m['before']['max_version']
    m.update(kind='sweep',pair=pair,values=values,case_count=len(values),geometry=geometry,serial=True,
        cases=[changes(m['before'],{'static_friction':{pair:v}}) for v in values],
        solver_wall_budget_s=60*len(values),output_budget_bytes=MAX_BYTES*len(values),
        summary_root=str(planpath(m['plan_id']).parent))
    m['output_pattern']=str(WORK/'cases'/'<new-id>'/Path(path).name)
    return storeplan(m)
def checkpoint(i):return safe(planpath(i).parent/'progress.json')
def checked_rows(m,rows,complete=True):
    n=len(m['cases'])
    require(len(rows)==n if complete else len(rows)<=n,'incomplete checkpoint: call prepare again')
    for k,r in enumerate(rows):
        require(r['index']==k and r['value']==m['values'][k],'checkpoint order or parameter changed')
        p=source(r['path'])
        require(p.is_relative_to(WORK/'cases'),'variant must be a published case')
        info=read(p.parent/'manifest.json')
        require(info.get('parent')==m['plan_id'] and info.get('kind')=='variant' and
                info['changes']==m['cases'][k] and info['fingerprint']==m['fingerprint'],
                'variant provenance mismatch')
        current=fingerprint(p)
        require(current==info['output_files'] and digest(current)==r['fingerprint'],'variant modified')
        if r['state'] in ('succeeded','export_failed'):
            out=source(r['result'])
            require(out.is_relative_to(WORK/'cases') and out.parent.name==ident(r['job_id']),'result path mismatch')
            result=read(out.parent/'manifest.json')
            require(result.get('validation',{}).get('reason')=='verified' and
                    result['fingerprint']==r['fingerprint'] and result['output_files']==fingerprint(out),
                    'result changed or unverified')
    return rows

def prepare(i):
    with lock('sweep-'+i):
        m=fetch(i,'sweep')
        cp=checkpoint(i)
        rows=checked_rows(m,read(cp),False) if cp.exists() else []
        for k,diff in enumerate(m['cases']):
            if k<len(rows):continue
            variant=copy.deepcopy(m);vid=uid()
            variant.update(kind='variant',plan_id=vid,parent=i,changes=diff,
                output=str(WORK/'cases'/vid/Path(m['source']).name),upgrade_to=m['before']['max_version']
                if m['file_version']<m['before']['max_version'] else None)
            result=publish(variant)
            path=result['path']
            rows.append(dict(index=k,value=m['values'][k],path=path,fingerprint=digest(fingerprint(source(path))),
                             state='prepared',job_id=None,result=None,reason=None))
            write(cp,rows)
        return dict(cases=rows,artifacts=[str(cp)],solver_started=False)
def execute(i,action):
    ident(i)
    if action=='prepare':return prepare(i)
    require(action in ('run','resume'),'prepare, run or resume')
    require(checkpoint(i).exists(),'prepare first')
    ev=WORK/'last_cpu.json'
    require(ev.exists() and (last:=read(ev))['status']=='PASS' and last['base']==str(BASE),'real CPU smoke test must pass first')
    m=fetch(i,'sweep')
    checked_rows(m,read(checkpoint(i)))
    submitted=planpath(i).parent/'submitted'
    if action=='resume':require(submitted.exists(),'nothing to resume')
    return start(i,'sweep',action=='resume')
def batch(m,j,stop):
    i=m['plan_id'];cp=checkpoint(i)
    with lock('sweep-'+i):
        rows=checked_rows(m,read(cp))
        for r in rows:
            if stop.exists():break
            if r['state'] in ('succeeded','export_failed'):continue
            # Recover a terminal child if the supervisor exited between the two atomic writes.
            if r['state']=='running' and r.get('job_id'):
                child=status(r['job_id'])
                if child['state']=='succeeded':
                    r.update(state='succeeded',result=child['output'])
                    checked_rows(m,rows)
                    write(cp,rows)
                    continue
                require(child['state'] in FINAL or (child['state']=='unknown' and
                        not child.get('solver_identity_alive')),'child still active')
            try:
                p=source(r['path'])
                require(digest(fingerprint(p))==r['fingerprint'],'variant modified')
                plan=plan_run(str(p),m['total_time_s'],m['write_interval_s'],60,'initial')
                storeplan(plan);cid=plan['plan_id'];claim(cid)
                jobdir(cid).mkdir(parents=True)
                sub=dict(job_id=cid,plan_id=cid,kind='run',parent=j['job_id'],supervisor=j['supervisor'],
                         supervisor_created=j['supervisor_created'],started=now())
                r.update(job_id=cid,state='running',reason=None,result=None,csv=None)
                update(j,state='running',current_job=cid,case_index=r['index'])
                update(sub,state='preparing')
                write(cp,rows)
                try:supervise(plan,sub,stop)
                except Exception as exc:
                    update(sub,state='failed',error=clean(str(exc)),finished=now());raise
                r.update(state=sub['state'],reason=sub.get('validation',{}).get('reason'))
                if sub['state']=='succeeded':r.update(result=sub['output'])
            except Exception as exc:r.update(state='failed',reason=clean(str(exc))[:250])
            write(cp,rows)
            if r['reason']=='license':break
        table=[]
        for r in rows:
            stats={}
            if r['state'] in ('succeeded','export_failed') and not stop.exists():
                try:
                    a=analyze(r['result'],geometry=m['geometry'],start_s=m['write_interval_s']*.5,
                              end_s=m['total_time_s']+1e-12,export=True)
                    stats=a['last']
                    missing=[k for k,v in stats.items() if v is None]
                    r.update(csv=a['artifacts'][0],state='succeeded',reason=None,missing=missing)
                except Exception as ex:r.update(state='export_failed',csv=None,reason=clean(str(ex))[:250])
            out={k:r[k] for k in ['index','value','state','reason','job_id']}
            out.update(window_start_s=m['write_interval_s']*.5,window_end_s=m['total_time_s'])
            for key in ['time_s','particle_count','mean_speed_m_s','Fx_N','Fy_N','Fz_N','Tx_Nm','Ty_Nm','Tz_Nm']:out[key]=stats.get(key)
            out['missing_fields']=','.join(r.get('missing',[]))
            out['series']=r.get('csv')
            table.append(out)
        write(cp,rows)
        f=jobdir(j['job_id'])/'summary.csv';csv_file(f,table)
        final='cancelled' if stop.exists() else 'succeeded' if all(r['state']=='succeeded' for r in rows) else 'partial'
        times=[x['time_s'] for x in table if x['time_s'] is not None]
        warnings=[]
        if len(times)!=len(rows):warnings.append('部分算例缺少共同时间窗口内的结果。')
        if times and max(times)-min(times)>1e-12:warnings.append('末帧时刻不同，不能直接当作同步结果。')
        if any(r.get('missing') for r in rows):warnings.append('存在缺测字段，详见 missing_fields。')
        update(j,state=final,finished=now(),cases=rows,artifacts=[str(f),str(cp)],warnings=warnings)

