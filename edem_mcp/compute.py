"""分段 CPU/CUDA 作业。检查点是完成验证的独立 EDEM 工程。"""
from . import jobs,decks,physics
from .core import (safe,source,WORK,CLI,require,files,bridge,read,write,ident,now,
                   fingerprint,digest,lock,clean)
import re,math,os,subprocess,shutil,tempfile
from typing import Literal
from pathlib import Path

def devices():
    exe=Path(os.environ['SystemRoot'])/'System32/nvidia-smi.exe'
    if not exe.is_file():return []
    # MCP stdio 客户端默认过滤 ProgramFiles，NVML 在此情况下会初始化失败。
    env=dict(os.environ)
    if 'ProgramFiles' not in os.environ:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\Windows\CurrentVersion') as key:
            env['ProgramFiles']=winreg.QueryValueEx(key,'ProgramFilesDir')[0]
    r=subprocess.run([str(exe),'--query-gpu=index,name,memory.free,driver_version','--format=csv,noheader,nounits'],
        env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:return []
    result=[]
    for row in r.stdout.decode('utf8','replace').splitlines():
        fields=[a.strip() for a in row.split(',')]
        if len(fields)==4 and fields[0].isdigit():
            result.append(dict(index=int(fields[0]),name=fields[1],free_mib=fields[2],driver=fields[3]))
    return result

def budget(t0,total,interval,step,chunk,threads,timeout,max_mib,engine,device):
    for x in (t0,total,interval,step):decks.number(x)
    require(engine in ('CPU','CUDA') and 0<=device<=63,'无效引擎或设备编号')
    require(total>t0>=0 and 0<step<=interval and interval<=total-t0+1e-12,'检查时间步、保存间隔与总时长')
    require(1<=threads<=max(1,os.cpu_count() or 1) and 5<=timeout<=604800,'线程数或每段超时无效')
    require(1<=chunk<=10000 and 64<=max_mib<=1048576,'每段间隔数或磁盘预算无效')
    require((total-t0)/interval<=100000 and (total-t0)/step<=1e11,'作业过大，请分批规划')
    require(math.ceil((total-t0)/interval/chunk-1e-10)<=512,'分段超过 512，请增加每段保存间隔数')

def target(m,current):
    """每次以最后实际保存时刻为准，尾段调整间隔来对齐终点。"""
    total=m['total_time_s'];w=m['write_interval_s'];step=m['step_s']
    left=total-current
    require(left>0,'已经完成')
    duration=min(left,w*m['checkpoint_every'])
    count=max(1,math.ceil(duration/w-1e-9))
    # 常规段优先保持每段帧数。尾段使用相同整数步间隔，最后不足一个间隔时单独保存。
    interval_ticks=max(1,round(w/step))
    remain_ticks=max(1,math.ceil(left/step-1e-8))
    if remain_ticks<=interval_ticks:return current+remain_ticks*step,remain_ticks*step
    count=min(count,remain_ticks//interval_ticks)
    return current+count*interval_ticks*step,interval_ticks*step

def checked_scratch(m):
    path=safe(Path(tempfile.gettempdir())/('edem_cli_'+ident(m['plan_id']))/Path(m['output']).name)
    require(str(path).isascii(),'文件名或 TEMP 非英文，请先用 edem_publish_copy 或调整 TEMP')
    return path

def command(m):
    path=checked_scratch(m)
    require(str(path)==m['cli_copy'],'临时目录变化')
    args=[str(CLI),'-c','-i',str(path),'-E','2' if m['engine']=='CUDA' else '0','-p',str(m['threads'])]
    if m['engine']=='CUDA':args+=['-D',str(m['device'])]
    args+=['-r',str(m['total_time_s']),'-w',str(m['write_interval_s']),'-t',str(m['step_s']),'--file-logger',str(path.parent/'solver.log')]
    if m['recalculate']:
        require(not any(x.get('auto_properties') is False for x in m.get('before',{}).get('particles',[])),'重算可能覆盖手动物性')
        args.append('--particle-properties')
    return args

def stage(m,child):
    t0=child['before']['end_s']
    end,actual_w=target(m,t0)
    child.update(advanced=True,initial_s=t0,total_time_s=end,write_interval_s=actual_w,mode='continue' if t0 else 'initial',
                 cli_copy=str(checked_scratch(child)))
    for k in ['step_s','engine','device','threads','timeout_s','max_bytes']:child[k]=m[k]
    child['args']=command(child)
    return child

def validate_segment(m):
    budget(m['initial_s'],m['total_time_s'],m['write_interval_s'],m['step_s'],10000,
           m['threads'],m['timeout_s'],m['max_bytes']//2**20,m['engine'],m['device'])
    require(not m['references'] and m['kind']=='segment' and m['args']==command(m),'计算段参数异常')

def build_plan(path,total_time_s,write_interval_s,step_s,engine,device,threads,checkpoint_every,
               timeout_s,max_mib,allow_unverified_step,mode):
    m=decks.build(path,'compute');d=m['before'];p=source(path)
    require(CLI.is_file() and d['reader']=='EDEMpy' and not m['references'],'求解依赖或引用检查未通过 '+str(m['references'][:4]))
    require(mode=='continue' or (mode=='initial' and d['frames']==1 and d['end_s']==0),'有历史帧时须显式选 continue')
    require(d['particles'] and (any(x.get('count') for x in d['particles']) or d['factories']),'未检测到颗粒来源')
    raw=bridge('stability',p,timeout=300);summary=physics.evaluate(d,raw,step_s,.2)
    if mode=='continue':
        timeline=bridge('timeline',p,timeout=480)
        require(timeline['last_full'] and not timeline['invalid'] and timeline['frames']==d['frames'],'末帧不完整或时间轴不一致，拒绝续算')
    if mode=='initial':
        a=bridge('audit',p,timeout=300)
        require(not a['missing_material_ids'],'存在未赋设备材料的实体，请先配置材料')
        m['warnings']+=a['warnings']
    if step_s is None:
        require(summary['estimated_step_s'],'无法估算时间步，需要指定 step_s')
        step_s=summary['estimated_step_s']
    if summary['status'] in ('above_reference','unknown'):
        require(allow_unverified_step,'时间步高于 20% 参考值或无法估算，请先核查参数并显式确认')
    budget(d['end_s'],total_time_s,write_interval_s,step_s,checkpoint_every,threads,timeout_s,max_mib,engine,device)
    hardware=devices() if engine=='CUDA' else []
    if engine=='CUDA':require(device in [v['index'] for v in hardware],'nvidia-smi 未发现对应设备，未改用 CPU')
    n=math.ceil((total_time_s-d['end_s'])/write_interval_s/checkpoint_every-1e-9)
    used=sum(f.stat().st_size for f in files(p))
    require(used<max_mib*2**20,'源文件超过每段容量上限')
    require(shutil.disk_usage(WORK).free>used+max_mib*2**20+128*2**20,'输出盘可用空间不足')
    require(fingerprint(p)==m['source_files'],'读取过程中源文件发生变化')
    m.update(initial_s=d['end_s'],total_time_s=total_time_s,write_interval_s=write_interval_s,
        step_s=step_s,engine=engine,device=device,threads=threads,timeout_s=timeout_s,mode=mode,
        checkpoint_every=checkpoint_every,max_bytes=max_mib*2**20,hardware=hardware,step_check=summary,
        allow_unverified_step=allow_unverified_step,estimated_segments=n,estimated_steps=math.ceil((total_time_s-d['end_s'])/step_s))
    # 仿照调度器用整数步对齐，尾段可能比名义段数多一段。
    simulated_end=m['initial_s'];schedule=[]
    while simulated_end<total_time_s-step_s*1e-6:
        end,w=target(m,simulated_end)
        require(end>simulated_end and len(schedule)<512,'实际分段超过 512 或浮点精度不足')
        schedule.append(dict(start_s=simulated_end,end_s=end,interval_s=w))
        simulated_end=end
    m.update(estimated_segments=len(schedule),last_segment=schedule[-1],estimated_end_s=simulated_end,
             minimum_copy_bytes=len(schedule)*used,per_segment_mib=max_mib,all_segments_limit_mib=len(schedule)*max_mib,
             aggregate_timeout_s=len(schedule)*timeout_s,solver_started=False)
    require(shutil.disk_usage(WORK).free>len(schedule)*used+128*2**20,'保留全部检查点的最小磁盘空间不足')
    preview=stage(m,dict(m))
    m.update(first_segment_args=preview['args'],first_segment_end_s=preview['total_time_s'],
             first_interval_s=preview['write_interval_s'])
    from .safety import signature
    m['signature_status']=signature(CLI)['status']
    if m['signature_status']!='Valid':m['warnings'].append('签名异常，仅预览，禁止启动')
    m['warnings']+=summary['warnings']+['每段保留完整副本，暂停在当前段验证后生效。尾段可能调整间隔。硬件枚举不代表许可证或实际执行成功。']
    if not math.isclose(m['first_interval_s'],write_interval_s,rel_tol=1e-9):m['warnings'].append('按整数步调整保存间隔，请核实 first_interval_s')
    return m

from .checkpoints import Rule
def edem_plan_compute(path:str,total_time_s:float,write_interval_s:float,step_s:float|None=None,
                      engine:Literal['CPU','CUDA']='CUDA',device:int=0,threads:int=4,checkpoint_every:int=10,
                      timeout_s:int=3600,max_mib:int=2048,allow_unverified_step:bool=False,
                      mode:Literal['initial','continue']='initial',pause_rules:list[Rule]|None=None)->dict:
    """只预览通用分段 GPU 或 CPU 作业，不求解。总时间为绝对秒。checkpoint_every 表示每段保存间隔数，每段独立校验。pause_rules 仅在已验证段边界核查，触发或缺项则暂停。历史工程显式用 continue。"""
    options=locals().copy();rules=options.pop('pause_rules') or []
    require(len(rules)<=16,'暂停规则超过 16 条')
    m=build_plan(**options)
    if rules:m['pause_rules']=[r.valid().model_dump() for r in rules]
    data=decks.storeplan(m);data.pop('output',None)
    return data

def parse_progress(log):
    found=re.findall(r'(?m)^\s*(\d+)\s*\|\s*([0-9.eE+-]+)\s*\|\s*([0-9.eE+-]+)\s*\|',log)
    if not found:return {}
    try:
        it,t,wall=found[-1]
        t=float(t);wall=float(wall)
        if not all(math.isfinite(x) and x>=0 for x in [t,wall]):return {}
        return dict(iteration=int(it),reported_s=t,wall_s=wall)
    except ValueError:return {}

def progress(job_id):
    j=jobs.status(job_id)
    require(j['kind']=='compute','需要分段计算作业编号')
    info={}
    if j.get('child'):
        sub=jobs.status(j['child'])
        info=parse_progress(jobs.tail(jobs.jobdir(j['child'])/'console.log',32000))
        info.update(segment_state=sub['state'],validation=sub.get('validation'))
    info.update(job_id=job_id,state=j['state'],checkpoint=j.get('checkpoint'),completed=j.get('completed',0),
                pause_requested=(jobs.jobdir(job_id)/'pause').exists(),error=j.get('error'),child=j.get('child'))
    if 'initial_s' in j:
        at=j.get('verified_s',j['initial_s'])
        info.update(verified_s=at,total_time_s=j['total_time_s'],verified_percent=round(min(100,100*(at-j['initial_s'])/(j['total_time_s']-j['initial_s'])),5))
    return info

def edem_compute(action:Literal['devices','progress','pause','start','plan_resume'],identifier:str='',confirm_solve:bool=False)->dict:
    """devices 仅读显卡。progress/pause/plan_resume 传 job_id。暂停在最近的下一段校验完毕后生效，plan_resume 仅从已验证检查点生成新计划。只有明确获准求解后用 start + plan_id + confirm_solve=true。"""
    if action=='devices':return dict(devices=devices(),solver_started=False)
    if action=='progress':return progress(identifier)
    if action=='start':
        require(confirm_solve,'未确认启动求解')
        return jobs.start(identifier,'compute')
    j=jobs.status(identifier)
    require(j['kind']=='compute','需要分段计算作业编号')
    if action=='pause':
        require(j['state'] in ('submitted','preparing','running'),'作业未处于活动状态')
        safe(jobs.jobdir(identifier)/'pause').touch()
        return dict(job_id=identifier,pause_requested=True,verified_s=j.get('verified_s'))
    require(action=='plan_resume' and j['state'] in ('paused','cancelled','failed','unknown') and j.get('checkpoint'),'无已验证检查点')
    require(not j.get('solver_identity_alive'),'旧进程仍在执行')
    cp=source(j['checkpoint']);meta=read(cp.parent/'manifest.json')
    require(meta.get('validation',{}).get('reason')=='verified' and meta['output_files']==fingerprint(cp)
            and digest(meta['output_files'])==j['checkpoint_hash'],'检查点已改变')
    opts=dict(j['options'])
    opts['write_interval_s']=min(opts['write_interval_s'],j['total_time_s']-j['verified_s'])
    if opts['write_interval_s']<opts['step_s']:opts['write_interval_s']=opts['step_s']
    m=build_plan(str(cp),mode='continue',**opts)
    m.update(resumed_from=identifier)
    if j.get('pause_rules'):
        m.update(pause_rules=j['pause_rules'],rule_state=j.get('rule_state',{}))
        m['warnings'].append('恢复后继承已审批的暂停条件，下一段再次检查。')
    r=decks.storeplan(m);r.pop('output',None)
    return r

def execute(m,j,stop,run_segment=None):
    from .jobs import update,jobdir
    if run_segment is None:run_segment=jobs.supervise
    folder=jobdir(j['job_id'])
    opts={k:m[k] for k in ('total_time_s','write_interval_s','step_s','engine','device','threads','checkpoint_every','timeout_s','allow_unverified_step')}
    opts['max_mib']=m['max_bytes']//2**20
    p=source(m['source']);t=m['initial_s'];hashes=m['source_files']
    update(j,state='running',options=opts,verified_s=t,initial_s=t,total_time_s=m['total_time_s'],completed=0,engine=m['engine'])
    if m.get('pause_rules'):update(j,pause_rules=m['pause_rules'],rule_state=m.get('rule_state',{}))
    while t<m['total_time_s']-m['step_s']*1e-6:
        if stop.exists():update(j,state='cancelled',finished=now());return
        if (folder/'pause').exists() and j['completed']:
            update(j,state='paused',finished=now());return
        require(j['completed']<512,'分段次数超过限制')
        require(fingerprint(p)==hashes,'计算起点发生变化')
        if m['engine']=='CUDA':
            old=next(x['name'] for x in m['hardware'] if x['index']==m['device'])
            require(any(x['index']==m['device'] and x['name']==old for x in devices()),'目标 GPU 已变更')
        require(shutil.disk_usage(WORK).free>m['max_bytes']+128*2**20 and shutil.disk_usage(tempfile.gettempdir()).free>m['max_bytes']+128*2**20,'磁盘空间不足')
        child=stage(m,decks.build(str(p),'segment'));cid=child['plan_id']
        require(child['source_files']==hashes and child['initial_s']==t,'分段起点不一致')
        validate_segment(child)
        jobdir(cid).mkdir(parents=True)
        sub=dict(job_id=cid,plan_id=cid,kind='segment',state='preparing',parent=j['job_id'],
                 supervisor=j['supervisor'],supervisor_created=j['supervisor_created'],started=now())
        update(sub);update(j,child=cid,segment_target_s=child['total_time_s'])
        try:run_segment(child,sub,stop)
        except Exception as ex:
            update(sub,state='failed',error=clean(str(ex)),finished=now());raise
        if sub['state']!='succeeded':
            update(j,state=sub['state'],error=sub.get('validation',{}).get('reason'),finished=now());return
        p=source(child['output']);meta=read(p.parent/'manifest.json');hashes=fingerprint(p)
        actual=meta['validation']['actual_s']
        require(meta['validation']['reason']=='verified' and hashes==meta['output_files'] and actual>t and
                abs(actual-child['total_time_s'])<=m['step_s']*1.1,'计算段未达到预期时刻')
        t=actual
        update(j,completed=j['completed']+1,verified_s=t,checkpoint=str(p),checkpoint_hash=digest(hashes),output=str(p))
        if m.get('pause_rules'):
            from .checkpoints import evaluate
            try:
                decision=evaluate(p,hashes,actual,[Rule(**x) for x in m['pause_rules']],j.get('rule_state',{}))
            except Exception as e:
                update(j,state='paused',error='指标核查失败，停止接力 '+clean(str(e))[:400],finished=now());return
            update(j,rule_state=decision)
            if any(x['trigger'] for x in decision.values()) and t<m['total_time_s']-m['step_s']*1e-6:
                update(j,state='paused',reason='达到已配置的检查点阈值',finished=now());return
    update(j,state='succeeded',finished=now())
