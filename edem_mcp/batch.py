"""异构计算队列。一次只允许一个作业占用求解器，先校验再接力。"""
import shutil
from typing import Literal
from pathlib import Path
from pydantic import Field
from . import jobs,compute,decks
from .configure import Item
from .core import WORK,require,read,write,source,fingerprint,digest,clean,now,safe,lock

class Task(Item):
    label:str=Field(min_length=1,max_length=64)
    path:str
    total_time_s:float=Field(gt=0)
    write_interval_s:float=Field(gt=0)
    step_s:float=Field(gt=0)
    mode:Literal['initial','continue']='initial'
    engine:Literal['CUDA','CPU']='CUDA'
    device:int=0
    threads:int=4
    checkpoint_every:int=50
    timeout_s:int=3600
    max_mib:int=2048

def build(t):
    return compute.build_plan(**t.model_dump(exclude={'label'}),allow_unverified_step=False)

def edem_plan_queue(tasks:list[Task],on_failure:Literal['stop','skip']='stop')->dict:
    """检查 1 到 24 个初始或续算工况的物性、硬件、时长和磁盘下限。独立复制，按列表顺序串行执行。只预览。"""
    require(1<=len(tasks)<=24 and len({t.label.strip().casefold() for t in tasks if t.label.strip()})==len(tasks),'需 1 到 24 个不同名称的工况')
    seen=set();rows=[];total=0
    for t in tasks:
        x=build(t)
        key=(Path(x['source']),digest(t.model_dump(exclude={'path','label'})))
        require(key not in seen,'检测到重复工况');seen.add(key)
        rows.append(dict(spec=t.model_dump(),input_hash=x['fingerprint'],steps=x['estimated_steps'],segments=x['estimated_segments'],
                    initial_s=x['initial_s'],minimum_copy_bytes=x['minimum_copy_bytes'],check=x['step_check']['status'],
                    device_info=x['hardware'],warnings=x['warnings']))
        total+=x['minimum_copy_bytes']
    require(total+max(t.max_mib for t in tasks)*2**20<shutil.disk_usage(WORK).free,'检查点及临时空间不足')
    m=decks.build(tasks[0].path,'queue')
    require(m['fingerprint']==rows[0]['input_hash'],'预检时来源发生变化')
    m.update(queue=rows,aggregate_limit_mib=sum(r['segments']*r['spec']['max_mib'] for r in rows),
             aggregate_timeout_s=sum(r['segments']*r['spec']['timeout_s'] for r in rows),on_failure=on_failure,minimum_copy_bytes=total,estimated_steps=sum(r['steps'] for r in rows),solver_started=False)
    return decks.storeplan(m)

def verify_row(r):
    t=Task(**r['spec'])
    require(digest(fingerprint(source(t.path)))==r['input_hash'],'排队中的工程已变化，请重新生成计划')
    return t

def edem_queue(identifier:str,action:Literal['status','start','pause','cancel','plan_remaining']='status',confirm_solve:bool=False)->dict:
    """start 传队列 plan_id，必须明确授权并传 confirm_solve=true。其余传队列 job_id。pause 完成本工况后暂停，cancel 停当前计算。plan_remaining 对未成功工况重新预检，不自动启动。"""
    if action=='start':
        require(confirm_solve,'未确认队列求解')
        m=decks.fetch(identifier,'queue')
        for r in m['queue']:verify_row(r)
        return jobs.start(identifier,'queue')
    j=jobs.status(identifier)
    require(j['kind']=='queue','需要队列作业编号')
    if action=='status':
        if j.get('active_child'):j['progress']=compute.progress(j['active_child'])
        return j
    if action=='cancel':return jobs.cancel(identifier)
    if action=='pause':
        require(j['state'] in ['submitted','running','preparing'],'当前不可暂停')
        safe(jobs.jobdir(identifier)/'pause').touch()
        return dict(pause_requested=True,after='case')
    require(action=='plan_remaining' and j['state'] in ('partial','failed','cancelled','paused'),'只允许重新规划已停止队列')
    m=decks.fetch(j['plan_id'],'queue')
    done=set()
    for r in j.get('results',[]):
        if r['state']=='succeeded':
            p=Path(r['output'])
            receipt=jobs.jobdir(p.parent.name)/'cleanup.json'
            if receipt.exists() and not p.exists():
                a=read(receipt)
                require(a['deleted'] and a['result_hash']==r['hash'] and a['job_id']==p.parent.name,'回收记录不匹配')
            else:require(digest(fingerprint(source(r['output'])))==r['hash'],'已完成的输出发生变化')
            done.add(r['index'])
    tasks=[verify_row(r) for i,r in enumerate(m['queue']) if i not in done]
    require(tasks,'无待算工况')
    return edem_plan_queue(tasks,m['on_failure'])

def execute(m,j,stop):
    rows=m['queue'];results=[];ok=0
    jobs.update(j,state='running',count=len(rows),completed=0,results=results,labels=[r['spec']['label'] for r in rows])
    for i,row in enumerate(rows):
        if stop.exists() or (jobs.jobdir(j['job_id'])/'pause').exists():
            jobs.update(j,state='cancelled' if stop.exists() else 'paused',finished=now());return
        child=None
        record=dict(index=i,label=row['spec']['label'],state='failed')
        try:
            plan=build(verify_row(row))
            require(plan['fingerprint']==row['input_hash'],'输入发生变化')
            if plan['engine']=='CUDA':
                key=lambda l:next(v['name'] for v in l if v['index']==plan['device'])
                require(key(plan['hardware'])==key(row['device_info']),'GPU 已变化')
            cid=plan['plan_id'];decks.storeplan(plan);decks.claim(cid)
            jobs.jobdir(cid).mkdir(parents=True)
            child=dict(job_id=cid,plan_id=cid,kind='compute',state='preparing',started=now(),parent=j['job_id'],
                       supervisor=j['supervisor'],supervisor_created=j['supervisor_created'])
            jobs.update(child);jobs.update(j,index=i,active_child=cid)
            record['child']=cid
            compute.execute(plan,child,stop)
            require(child['state']=='succeeded',child.get('error') or child['state'])
            p=source(child['output']);h=digest(fingerprint(p))
            require(h==child['checkpoint_hash'],'计算输出变化')
            record.update(state='succeeded',output=str(p),hash=h,verified_s=child['verified_s'])
            ok+=1
        except Exception as ex:
            record['error']=clean(str(ex))[:600]
            if child and child['state'] not in jobs.FINAL:jobs.update(child,state='failed',error=record['error'],finished=now())
            if stop.exists():record['state']='cancelled'
        results.append(record)
        jobs.update(j,completed=ok,processed=len(results),results=results,active_child=None)
        if stop.exists():jobs.update(j,state='cancelled',finished=now());return
        if record['state']!='succeeded' and m['on_failure']=='stop':break
    jobs.update(j,state='succeeded' if ok==len(rows) else 'partial' if ok else 'failed',finished=now())

