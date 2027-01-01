"""只读诊断、版本登记和已发布产物。所有路径均经原有白名单和重解析点检查。"""
import itertools,math,time,shutil
from typing import Literal
from .core import *
from . import __version__,analytics,configure,decks,jobs,physics,planning

def discovery(client_hash='',interfaces=False):
    from .server import app
    schema={t.name:t.parameters for t in app._tool_manager.list_tools()}
    value=digest(schema)
    data=dict(build=__version__,api='2',schema_sha256=value,tool_count=len(schema),
              stale=bool(client_hash and value!=client_hash))
    if data['stale']:data['next_step']='接口摘要不同，请新建会话并重新获取 tools/list'
    if interfaces:data['interfaces']={k:digest(v) for k,v in sorted(schema.items())}
    return data

def _verified_fraction(job):
    start,t,end=job.get('initial_s',0),job.get('verified_s'),job.get('total_time_s')
    if not all(type(x) in (int,float) and math.isfinite(x) for x in (start,t,end)):return None
    if not (0<=start<=t<=end and start<end):return None
    return (t-start)/(end-start)


def wait_job(job_id,wait_s=0):
    require(0<=wait_s<=30,'等待限于 0 至 30 秒')
    start=time.monotonic()
    while True:
        j=jobs.status(job_id)
        left=wait_s-(time.monotonic()-start)
        done=j['state'] in jobs.FINAL|{'unknown','orphaned','paused'}
        if done or left<=0:break
        time.sleep(min(.2,left))
    fraction=None
    progress_basis='未核验'
    if j['state']=='succeeded':fraction=1.;progress_basis='终态成功'
    elif _verified_fraction(j) is not None:
        fraction=_verified_fraction(j);progress_basis='已核验时间'
    elif j.get('kind') in ('calibration','queue') and j.get('plan_id'):
        f=decks.planpath(j['plan_id'])
        if f.exists():
            plan=read(f)
            total=len(plan.get('queue') or plan.get('variants') or plan.get('rows') or [])
            if total:
                completed=j.get('completed',0)
                require(type(completed) is int and 0<=completed<=total,'作业计数与计划不一致')
                fraction=completed/total;progress_basis='成功工况数 / 计划工况数'
                j=dict(j,total_cases=total,completed_cases=completed)
                if j.get('active_child'):
                    child=jobs.status(j['active_child'])
                    require(child.get('parent')==job_id,'子作业与父作业不匹配')
                    child_fraction=_verified_fraction(child)
                    if child['state'] in ('orphaned','unknown','failed','cancelled','partial','paused') or child.get('solver_identity_alive') is False:
                        done=True;progress_basis='子作业中止或状态不可确认，仅计已完成工况'
                    elif child['state'] not in jobs.FINAL and child_fraction is not None and completed<total:
                        fraction+=child_fraction/total
                        progress_basis='成功工况加当前子工况已核验时间比例，按工况等权'
    eta=None
    note=None
    if fraction is not None and not 0<=fraction<=1:fraction=None
    if done:note='终态或状态未核实'
    elif j.get('solver_identity_alive') is False:note='求解进程身份不可确认'
    elif not fraction:note='无有效进度'
    elif fraction>=1:note='已到目标，等待最终核验'
    elif not j.get('started'):note='缺启动时刻'
    else:
        try:stamp=datetime.fromisoformat(j['started'])
        except (ValueError,TypeError):stamp=None
        if not stamp or stamp.tzinfo is None:note='启动时间缺失时区或格式无效'
        else:
            elapsed=(datetime.now(timezone.utc)-stamp).total_seconds()
            if elapsed>0 and math.isfinite(elapsed/fraction):eta=elapsed*(1-fraction)/fraction
            else:note='时间或进度异常'
    updated=datetime.fromtimestamp((jobs.jobdir(job_id)/'status.json').stat().st_mtime,timezone.utc).isoformat()
    return dict(j,progress_basis=progress_basis,progress_verified=fraction,eta_estimate_s=eta,eta_unavailable=note,observed_at=now(),status_updated=updated,
                timed_out=bool(wait_s and not done),waited_s=time.monotonic()-start,cancel_requested_by_wait=False)

def storage_stages(n,budget):
    forecast=(budget or {}).get('estimate_bytes')
    archive=math.ceil(n*1.03)+512*2**20
    return [
        dict(stage='建模',additional_bytes=n,retain='完整副本和源文件清单，发布前保留旧版'),
        dict(stage='计算',additional_bytes=(budget or {}).get('peak_three_copies_bytes'),
             retain='保留全部工厂历史及帧和求解日志，未给每帧字节与时长时不估算',projected_bytes=forecast),
        dict(stage='分析',additional_bytes=None,retain='提取指标、源帧索引、公式和原始列，按查询单独核算'),
        dict(stage='归档',additional_bytes=archive,retain='当前快照使用 ZIP64 DEFLATE，移交 project.zip 与 manifest.json，按整个压缩包及成员 SHA256 复核'),
        dict(stage='恢复',additional_bytes=n,retain='独立目录解包，校验成员，重开检查完整帧。此步骤不确认可续算')]
from .checkpoints import Rule,ResumeTrace,audit_resume

class Derivation(configure.Item):
    frame:int
    factory_history:Literal['keep','reset']
    time:Literal['keep','reset']
    random_state:Literal['keep','reset']
    custom_properties:Literal['keep','reset']

def _full_candidate(row):
    return (row['state']=='full' and row.get('missing_or_wrong_size') in ([],{},())
            and isinstance(row.get('fields'),dict) and bool(row['fields'])
            and isinstance(row.get('particles'),dict)
            and all(type(n) is int and n>=0 for n in row['particles'].values()))


def field_evidence(row,goals):
    present=set()
    if row['state']!='invalid':present.add('time')
    active=[k for k,n in row['particles'].items() if n and n>0]
    defects={}
    for native,name,size in [('ids','IDs',1),('position','position',3),('velocity','velocity',3),('creation time','creationTime',1),('scale','scale',1),('angular velocity','angularVelocity.particle',3),('orientation','orientation',4)]:
        bad=[]
        for k in active:
            n=row['particles'][k]
            shape=row['fields'].get('ParticleTypes/'+k+'/'+native)
            if shape!=[n,size] and not (size==1 and shape==[n]):bad.append(k)
        if bad:defects[name]=bad
        elif active and row['state']!='invalid' and None not in row['particles'].values():present.add(name)
    sizes=row.get('geometry_sizes',{})
    active_geo=[k for k,v in sizes.items() if v>0]
    mismatched=[k for k in active_geo if row['fields'].get('GeometryGroups/'+k+'/force torque')!=[sizes[k],7]]
    if active_geo and not mismatched and min(sizes.values())>=0 and row['state']!='invalid':
        present.update(['geometry.force','geometry.torque'])
    if _full_candidate(row):present.add('full timestep')
    return dict(row,particle_field_defects=defects,uncertain_load_geometries=mismatched,observed=sorted(present),unconfirmed_by_goal={x['goal']:sorted(set(x['required'])-present) for x in goals})

def _audit_sampling(rows,req,interval,enriched,save,derive=None,fp=None):
    """Stream frame evidence once. A regular clock alone does not verify field coverage."""
    candidate=None
    available={x['goal']:dict(complete_frames=0,missing={},max_gap_s=None) for x in req}
    previous_available={}
    last=None;largest=None;first_missing={};jumps=[];full_candidates=0;seen_frames=0
    with enriched.open('x',encoding='utf8') as f:
        for row in rows:
            t=row['time_s']
            require(type(t) in (int,float) and math.isfinite(t),'保存时间必须为有限数值')
            evidence=field_evidence(row,req)
            seen_frames+=1
            if _full_candidate(row):full_candidates+=1
            for goal,unknown in evidence['unconfirmed_by_goal'].items():
                item=available[goal]
                if unknown:
                    first_missing.setdefault(goal,dict(frame=row['frame'],fields=unknown))
                    for fld in unknown:item['missing'][fld]=item['missing'].get(fld,0)+1
                else:
                    item['complete_frames']+=1
                    if goal in previous_available:
                        item['max_gap_s']=max(item['max_gap_s'] or 0.,row['time_s']-previous_available[goal])
                    previous_available[goal]=row['time_s']
            if last is not None:
                dt=row['time_s']-last['time_s']
                largest=max(dt,largest or 0.)
                require(math.isfinite(dt) and dt>0,'保存时间重复或倒退，或间隔非有限')
                if interval is not None and dt>interval and len(jumps)<50:jumps.append(row['frame'])
                evidence['delta_s']=dt
                evidence['particle_change']={k:row['particles'][k]-last['particles'][k] for k in row['particles'].keys()&last['particles'].keys()
                    if row['particles'][k] is not None and last['particles'][k] is not None}
            last=row
            f.write(json.dumps(evidence,ensure_ascii=False,allow_nan=False)+'\n')
            if derive and row['frame']==derive.frame:
                require(candidate is None,'派生帧编号不唯一')
                require(_full_candidate(row),'指定帧不是已验证的全量候选')
                candidate=dict(source_digest=digest(fp),frame_digest=digest(row),stored_datasets=sorted(row['fields']),
                    custom_fields=[k for k in row['fields'] if 'custom' in k.lower()],
                    native_random_state_verified=False,native_factory_history_verified=False,request=derive.model_dump(),time_s=row['time_s'],particles=row['particles'],written=False,
                    restart_verified=False,reason='缺原生派生接口，四项保留策略均未执行。禁止修改时间步元数据')
    require(not derive or candidate,'找不到指定帧')
    for item in available.values():
        count=item['complete_frames']
        item['coverage']=('no_frames' if not seen_frames else 'no_complete_frames' if not count
                          else 'partial' if count<seen_frames else 'complete')
        item['continuous_sampling_verified']=bool(interval is not None and item['complete_frames']==seen_frames and seen_frames>=2 and item['max_gap_s']<=interval)
    cadence=None if interval is None or largest is None else largest<=interval
    sufficient=None if cadence is None else cadence and all(
        item['continuous_sampling_verified'] for item in available.values())
    save.update(goal_readiness=available,observed_max_interval_s=largest,empty_output=seen_frames==0,
                cadence_sufficient=cadence,actual_sampling_sufficient=sufficient,
                undersampled_frames_first50=jumps,first_unconfirmed=first_missing,frame_count=seen_frames,full_candidates=full_candidates)
    return candidate


def edem_project_health(path:str,request:planning.Request,offset:int=0,limit:int=5,
                        shortest_event_s:float|None=None,samples_per_event:int=10,resources:list[str]|None=None,seed:int|None=None,seed_source:str='',derive:Derivation|None=None,checkpoint_rules:list[Rule]|None=None,
                        replay_rules:list[Rule]|None=None,replay_max_gap_s:float|None=None,resume_trace:ResumeTrace|None=None)->dict:
    """体检、目标保存建议和逐帧证据。replay_rules 和 replay_max_gap_s 只回放已存全帧，断档后重新计时。仅已有 HDF5 数据集形状作为字段证据。输出环境、引用、阈值、存储与恢复清单。"""
    require(offset>=0 and 1<=limit<=50 and 2<=samples_per_event<=10000,'分页或采样要求无效')
    require(shortest_event_s is None or math.isfinite(shortest_event_s) and shortest_event_s>0,'事件时间应为正秒数')
    p=source(path);fp=fingerprint(p);out=analytics.output();doc=doctor()
    findings=[];checks={}
    def note(level,reason,tool):findings.append(dict(severity=level,reason=reason,entry=tool))
    if not doc.get('cli_usable'):note('阻断','主程序签名或可执行性检查未通过，禁止启动','edem_doctor')
    for key,func,args in [('audit',configure.edem_audit,(str(p),)),('preflight',planning.edem_preflight,(request,str(p))),
                          ('step',physics.edem_check_timestep,(str(p),request.step_s)),('inspect',inspect_deck,(p,))]:
        try:checks[key]=func(*args)
        except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired) as e:
            note('阻断',key+' 未完成 '+clean(str(e))[:450],'edem_inspect_deck')
    a=checks.get('audit',{});pre=checks.get('preflight',{});step=checks.get('step',{})
    if a.get('missing_material_ids'):note('阻断',a['missing_material_ids'],'edem_plan_setup')
    if a and not a['bulk']:note('阻断','未定义散体材料','edem_plan_setup')
    refs=decks.check_refs(p)+checks.get('inspect',{}).get('reference_flags',[])
    for x in refs:note('阻断',x,'edem_inspect_deck')
    for x in pre.get('conflicts',[]):note('阻断',x,'edem_preflight')
    for x in a.get('warnings',[]):note('警告',x,'edem_plan_recipe')
    for x in pre.get('warnings',[]):note('警告',x,'edem_preflight')
    for x in step.get('warnings',[]):note('警告',x,'edem_check_timestep')
    for k in ['step_s','total_time_s','interval_s']:
        if getattr(request,k) is None:note('建议','求解计划缺 '+k,'edem_plan_compute')
    if step.get('status')=='above_reference':note('警告','超出 Rayleigh 参考比例','edem_check_timestep')
    dest=out/'frames.jsonl'
    timeline=bridge('timeline',p,dest=str(dest),timeout=480)
    if timeline['invalid']:note('阻断','帧结构异常','edem_inspect_deck')
    req=pre.get('requirements',[])
    required=sorted({f for r in req for f in r['required']})
    interval=shortest_event_s/samples_per_event if shortest_event_s else None
    save=dict(required=required,declared=request.saved_fields,not_declared=sorted(set(required)-set(request.saved_fields)),
              per_goal=req,recommended_max_interval_s=interval,written=False,verified_restart=False)
    require((replay_rules is None)==(replay_max_gap_s is None),'历史回放须同时提供条件和最大采样间隔')
    enriched=out/'readiness.jsonl'
    candidate=_audit_sampling(analytics.lines(dest),req,interval,enriched,save,derive,fp)
    jumps=save['undersampled_frames_first50']
    if jumps:note('警告','实存采样间隔超过目标，不能据此还原更短事件','edem_read_objects')
    save.update(derivation=candidate,readiness_sha256=sha(enriched))
    if save['not_declared']:note('警告',save['not_declared'],'edem_preflight')
    if interval and request.interval_s and request.interval_s>interval:note('警告','保存间隔超过事件采样要求','edem_plan_compute')
    n=sum(x.stat().st_size for x in files(p))
    storage=dict(stages=storage_stages(n,pre.get('budget')),source_bytes=n,copy_bytes=n,archive_budget_bytes=math.ceil(n*1.03)+512*2**20,available_bytes=shutil.disk_usage(WORK).free,
                 retain=['源工程和全部伴随文件','续算保留全部帧和工厂历史','分析原始字段及指标、清单和日志'],archive='edem_archive',restore='edem_verify_archive(trial_read=true)',cleanup=False)
    run={}
    if p.is_relative_to(WORK/'cases'):
        m=read(p.parent/'manifest.json')
        run={k:m[k] for k in ('plan_id','kind','changes','validation','source','completed','engine','total_time_s','step_s','write_interval_s') if k in m}
    observed=(run.get('validation') or {}).get('engine_observed')
    from .compute import devices
    try:
        hardware=devices()
    except (OSError,subprocess.TimeoutExpired) as e:
        hardware=[];note('警告','设备信息不可用 '+str(e)[:120],'edem_doctor')
    meta=dict(hardware=hardware,tool='edem_project_health',created=now(),environment=doc,interface=discovery(),path=str(p),files=fp,request=request.model_dump(),
              storage=storage,run=run,actual_engine=observed,missing=['随机种子','外部插件版本']+([] if hardware else ['实际驱动版本'])+([] if observed else ['实际引擎']),
              checks=checks,references=refs,save=save,timeline=timeline,frames_sha256=sha(dest),findings=findings)
    require(fingerprint(p)==fp,'fingerprint changed')
    from .receipts import run_manifest
    meta['reproduction']=run_manifest(p,fp,meta,resources,seed,seed_source)
    meta['missing']=meta['reproduction']['missing']
    if checkpoint_rules is not None:
        from .checkpoints import evaluate
        require(1<=len(checkpoint_rules)<=12 and p.is_relative_to(WORK/'cases'),'只核验已发布的运行结果')
        meta['checkpoint_review']=evaluate(p,fp,timeline['end_s'],checkpoint_rules,{})
        meta['checkpoint_scope']='仅当前末帧，不继承持续窗、不暂停作业'
    if resources and len(meta['reproduction']['static'])!=len(resources):note('阻断','声明的静态资源有缺失','edem_archive')
    replay_summary=None
    if replay_rules is not None:
        from .checkpoints import replay
        outcome=replay(p,fp,replay_rules,replay_max_gap_s)
        meta['replay']=dict(outcome,rules=[r.model_dump() for r in replay_rules])
        replay_summary=dict(outcome,frames=outcome['frames'][offset:offset+limit])
    if resume_trace is not None:
        meta['resume_review']=audit_resume(resume_trace,fp)
    require(fingerprint(p)==fp,'工程摘要过期')
    manifest=out/'run.json';write(manifest,meta)
    return dict(fingerprint=digest(fp),replay=replay_summary,checkpoint_review=meta.get('checkpoint_review'),resume_review=meta.get('resume_review'),missing_conditions=meta['missing'],findings=findings,blocked=any(x['severity']=='阻断' for x in findings),
                checks=list(checks),timeline=timeline,save=save,storage=storage,frames=list(itertools.islice(analytics.lines(enriched),offset,offset+limit)),
                artifacts=[str(manifest),str(dest),str(enriched)],source_unchanged=True,solver_started=False)

def browse(offset,limit,category):
    from .lab import LAB
    folders={k:WORK/k for k in ('plans','jobs','cases','staging','exports','projects','archive_trials','flows','streams')}
    folders['archives']=LAB/'MCP'
    require(not category or category in folders,'未知目录类型')
    items=[]
    for group,base in folders.items():
        if category and group!=category:continue
        if not safe(base).exists():continue
        for d in base.iterdir():
            if not re.fullmatch(('Archive_' if group=='archives' else '')+'[0-9a-f]{32}',d.name):continue
            if safe(d).is_dir():items.append((d.stat().st_mtime,group,d))
    rows=[]
    for stamp,group,d in sorted(items,reverse=True)[offset:offset+limit]:
        f=safe(d/('status.json' if group=='jobs' else 'manifest.json'))
        try:
            m=read(f) if f.exists() else {}
            size=sum(safe(x).stat().st_size for x in d.rglob('*') if safe(x).is_file())
            row=dict(id=d.name,group=group,path=str(d),state=m.get('state'),source=m.get('source') or m.get('path'),bytes=size,modified=stamp,published=False)
            if group=='cases' and m.get('state')=='published':
                p=source(m['output'])
                require(p.parent==d and fingerprint(p)==m['output_files'],'发布摘要不符')
                row.update(published=True,verified_path=str(p))
            if group=='exports':
                from .receipts import inspect_export
                row.update(inspect_export(d))
            if group=='plans':
                row['state']='planned' if not m.get('state') else m['state']
                row['kind']=m.get('kind')
                if f.with_suffix('.sha256').exists() and f.with_suffix('.sha256').read_text('ascii')==sha(f):row['verified_path']=str(f)
            if group=='archives':
                require(m['archive_id']==d.name[8:] and sha(safe(d/'project.zip'))==m['zip_sha256'],'归档摘要不符')
                row.update(state='archived',verified_path=str(d/'project.zip'))
            if group=='projects':
                cur=m['versions'][m['current']]
                require(fingerprint(source(cur['path']))==cur['files'],'当前登记版本已变化')
                row.update(state='registered',verified_path=cur['path'],version=m['current'])
            rows.append(row)
        except (OSError,ValueError,RuntimeError,KeyError) as e:rows.append(dict(id=d.name,group=group,unavailable=clean(str(e))[:160]))
    return dict(total=len(items),items=rows,offset=offset)

def edem_workspace(action:Literal['browse','register','branch','switch','compare','tree','reconcile','locate_export']='browse',path:str='',project_id:str='',
                   version_id:str='',offset:int=0,limit:int=15,category:str='')->dict:
    """浏览产物。locate_export 用 version_id 传导出目录 ID，逐文件核验。reconcile 对账暂存与发布记录。register 登记快照，branch 将已发布的直接派生副本加到当前版本，switch 仅移动版本指针，compare 比较文件摘要。"""
    require(offset>=0 and 1<=limit<=100,'分页越界')
    if action=='browse':return browse(offset,limit,category)
    if action=='locate_export':
        from .receipts import inspect_export
        d=safe(WORK/'exports'/ident(version_id))
        require(d.is_dir(),'导出目录缺失')
        report=inspect_export(d)
        require(report['published'],'历史导出无核验收据')
        return report
    if action=='reconcile':
        from .receipts import reconcile_project
        r=reconcile_project(path);r['total']=len(r['history']);r['history']=r['history'][offset:offset+limit]
        return r
    if action=='register':
        require(not project_id and not version_id,'登记时不指定编号')
        project_id=uid()
    f=safe(WORK/'projects'/ident(project_id)/'manifest.json')
    with lock('project-'+project_id):
        if action=='register':
            f.parent.mkdir(parents=True)
            p=source(path)
            m=dict(project_id=project_id,source=str(p),root=str(p.parent),versions={},current=None,operations=[])
        else:
            m=read(f);require(m['project_id']==project_id,'项目编号不匹配')
        versions=m['versions'];prev=m['current']
        if action in ('branch','register'):
            p=source(path);fp=fingerprint(p);op='登记'
            if prev:
                require(prev==version_id and p.is_relative_to(WORK/'cases'),'需要当前版本编号与已发布副本')
                parent=versions[prev];child=read(p.parent/'manifest.json')
                require(child['source']==parent['path'] and child['source_files']==parent['files'] and child['output_files']==fp,'派生关系或摘要不一致')
                require(fingerprint(source(parent['path']))==parent['files'],'父版本已变化')
                op=child['kind']
            key=digest([str(p),fp])[:32]
            require(key not in versions,'重复版本')
            versions[key]=dict(path=str(p),files=fp,parent=prev,kind=op,created=now())
            m['current']=key
        elif action in ('switch','compare'):
            v=versions[ident(version_id)]
            require(fingerprint(source(v['path']))==v['files'],'目标版本已变化')
            if action=='compare':
                a=versions[prev]['files'];b=v['files']
                require(fingerprint(source(versions[prev]['path']))==a,'当前版本已变化')
                return dict(project_id=project_id,current=prev,other=version_id,changes={k:[a.get(k),b.get(k)] for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)})
            m['current']=version_id
        if action!='tree':
            m['operations'].append(dict(at=now(),action=action,previous=prev,current=m['current']))
            write(f,m)
        return dict(project_id=project_id,root=m['root'],current=m['current'],path=versions[m['current']]['path'],previous=prev,
                    versions={k:dict(path=v['path'],parent=v['parent'],kind=v['kind'],fingerprint=digest(v['files'])) for k,v in versions.items()},artifacts=[str(f)])
