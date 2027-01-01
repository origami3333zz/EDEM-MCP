"""材料标定。分层采样或全因子设计，按时间对齐后做归一化误差排序。"""
from pathlib import Path
from typing import Literal
import math,random,itertools,copy,shutil
from pydantic import Field
from . import decks,compute,jobs
from .configure import Item,Box,check_box
from .analysis import csv_file
from .core import (source,bridge,inspect_deck,fingerprint,require,read,write,WORK,uid,TOOLS,safe,now,
                   digest,lock,ident,files,clean)

class Axis(Item):
    field:Literal['density','shear_pa','poisson','static_friction','rolling_friction','restitution']
    target:str=Field(min_length=1)
    low:float
    high:float
    scale:Literal['linear','log']='linear'

class Target(Item):
    metric:Literal['count','mass_kg','volume_m3','solid_fraction','mean_speed_m_s','max_speed_m_s','mean_x_m','mean_y_m','mean_z_m','mean_vx_m_s','mean_vy_m_s','mean_vz_m_s']
    time_s:float=Field(gt=0)
    observed:float
    tolerance:float=Field(gt=0)
    weight:float=Field(default=1,gt=0)
    time_tolerance_s:float=Field(default=.0005,ge=0)

class Batch(Item):
    total_time_s:float=Field(gt=0)
    write_interval_s:float=Field(gt=0)
    step_s:float=Field(gt=0)
    engine:Literal['CPU','CUDA']='CUDA'
    device:int=0
    threads:int=4
    checkpoint_every:int=20
    timeout_s:int=3600
    max_mib:int=2048

def validate_axes(axes):
    require(1<=len(axes)<=6 and len({(x.field,x.target) for x in axes})==len(axes),'需要 1 至 6 个不同参数')
    for a in axes:
        require(0<=a.low<a.high and (a.low>0 or (a.scale=='linear' and a.field not in ('density','shear_pa'))),'参数范围或对数下限无效')
        if a.field=='poisson':require(a.high<.5,'泊松比上限须低于 0.5')
        if a.field=='restitution':require(a.high<=1,'恢复系数不得超过 1')

def validate_targets(targets):
    require(1<=len(targets)<=100 and len({(t.metric,t.time_s) for t in targets})==len(targets),'需 1 至 100 个不重复的指标与时间组合')
    for t in targets:
        if not t.metric.startswith('mean_') or t.metric=='mean_speed_m_s':require(t.observed>=0,'该观测量不能为负')
        if t.metric=='count':require(t.observed.is_integer(),'颗粒数应为整数')

def design(axes,method,samples,levels,seed):
    validate_axes(axes)
    if method=='grid':
        require(2<=levels<=32 and levels**len(axes)<=48,'全因子组合上限 48')
        points=itertools.product([j/(levels-1) for j in range(levels)],repeat=len(axes))
    else:
        require(method=='lhs' and 2<=samples<=48,'分层样本数需为 2 至 48')
        rng=random.Random(seed);cols=[]
        for _ in axes:
            v=[(j+.5)/samples for j in range(samples)];rng.shuffle(v);cols.append(v)
        points=zip(*cols)
    output=[]
    for row in points:
        fields={}
        for a,x in zip(axes,row):
            v=a.low if x==0 else a.high if x==1 else (math.exp(math.log(a.low)*(1-x)+math.log(a.high)*x) if a.scale=='log' else a.low+(a.high-a.low)*x)
            fields.setdefault(a.field,{})[a.target]=v
        output.append(fields)
    require(len(set(map(digest,output)))==len(output),'数值精度不足以区分候选')
    return output

def sampling_check(batch,targets):
    step=batch.step_s
    interval=max(1,round(batch.write_interval_s/step))
    final=math.ceil(batch.total_time_s/step-1e-8)
    require(math.ceil(final/interval)<=49999,'批算采样帧数超过评分上限')
    for t in targets:
        nearest=min(final,max(1,round(t.time_s/(interval*step)))*interval)
        options=[final,nearest,(nearest//interval)*interval]
        require(any(k>0 and abs(t.time_s-k*step)<=t.time_tolerance_s+1e-10 for k in options),
                '观测时刻未对齐预计保存帧，请调整保存间隔或核实时间容差 '+str(t.time_s))

def edem_plan_calibration(path:str,axes:list[Axis],targets:list[Target],target_source:str,
                          method:Literal['grid','lhs']='lhs',samples:int=8,levels:int=3,seed:int=2024,
                          particle:str='',box_m:Box|None=None,batch:Batch|None=None)->dict:
    """预览多参数标定，axes 列范围，targets 列各时刻目标和容差，target_source 注明实测或演示来源。grid 全因子或 lhs 分层。可选 batch 仅记录后续批算预算。"""
    validate_targets(targets)
    require(0<len(target_source.strip())<=200,'必须注明目标来源')
    if box_m:check_box(box_m)
    variants=design(axes,method,samples,levels,seed)
    m=decks.build(path,'calibration');d=m['before']
    require(not m['references'] and d['file_version']==d['max_version'],'需要无外部引用的当前格式工程')
    if particle:require([p['name'] for p in d['particles']].count(particle)==1,'未知颗粒名')
    for x in variants:decks.changes(d,x)
    if batch:
        require(batch.total_time_s>=max(t.time_s for t in targets),'批算时长未覆盖观测时刻')
        compute.budget(0,batch.total_time_s,batch.write_interval_s,batch.step_s,batch.checkpoint_every,
                       batch.threads,batch.timeout_s,batch.max_mib,batch.engine,batch.device)
        sampling_check(batch,targets)
    size=sum(x.stat().st_size for x in files(source(path)))
    require(len(variants)*size+256*2**20<shutil.disk_usage(WORK).free,'准备副本空间不足')
    m.update(axes=[a.model_dump() for a in axes],targets=[t.model_dump() for t in targets],target_source=target_source,
             method=method,samples=samples,levels=levels,seed=seed,particle=particle,box_m=box_m,case_count=len(variants),
             variants=variants,batch=batch.model_dump() if batch else None,solver_started=False)
    if any(a.field=='density' for a in axes):m['warnings'].append('密度改变后批算将重算全部颗粒物性，请核查手动物性。')
    return decks.storeplan(m)

def progress(i):return safe(decks.planpath(i).parent/'variants.json')
def verified(m,rows):
    require(len(rows)<=len(m['variants']),'记录数量异常')
    for j,r in enumerate(rows):
        p=source(r['path']);meta=read(p.parent/'manifest.json')
        require(r['index']==j and meta['parent']==m['plan_id'] and meta['kind']=='calibration_variant'
                and meta['changes']==decks.changes(m['before'],m['variants'][j])
                and meta['output_files']==fingerprint(p) and meta['fingerprint']==m['fingerprint'],'候选被改动或顺序异常')
    return rows

def prepare(m):
    i=m['plan_id'];cp=progress(i)
    with lock('calibration-'+i):
        rows=verified(m,read(cp)) if cp.exists() else []
        for j in range(len(rows),len(m['variants'])):
            v=copy.deepcopy(m);vid=uid()
            changes=decks.changes(m['before'],m['variants'][j])
            v.update(kind='calibration_variant',plan_id=vid,parent=i,changes=changes,output=str(WORK/'cases'/vid/Path(m['source']).name),
                     recalculate=m['recalculate'] or 'density' in m['variants'][j])
            info=decks.publish(v)
            rows.append(dict(index=j,path=info['path'],parameters=m['variants'][j]))
            write(cp,rows)
    return dict(variants=rows,artifacts=[str(cp)],solver_started=False)

def errors(rows,targets):
    components=[];square=weight=0.
    for t in targets:
        row=min((r for r in rows if r['time_s']>0),key=lambda r:abs(r['time_s']-t.time_s))
        actual=row[t.metric]
        require(abs(row['time_s']-t.time_s)<=t.time_tolerance_s+1e-10,'无匹配观测时刻 '+str(t.time_s))
        require(actual is not None and math.isfinite(actual),'观测时刻指标缺失 '+t.metric)
        z=(actual-t.observed)/t.tolerance
        components.append(dict(metric=t.metric,target_time_s=t.time_s,time_s=row['time_s'],expected=t.observed,
                               actual=actual,residual=actual-t.observed,normalized=z,weight=t.weight,tolerance=t.tolerance))
        square+=t.weight*z*z;weight+=t.weight
    return math.sqrt(square/weight),components

def signature(d,a,axes):
    info={k:copy.deepcopy(d[k]) for k in ['density','shear_pa','poisson','static_friction','rolling_friction','restitution','models','gravity','geometries','factories']}
    for axis in axes:info[axis.field].pop(axis.target)
    info['particles']=[(p['name'],p['material']) for p in d['particles']]
    info['shape']=[a[k] for k in ['domain_m','radii_m','parts','motions']]
    info['feed']=[{k:v for k,v in x.items() if k!='enabled'} for x in a['factories']]
    return digest(info)

def edem_score_results(paths:list[str],axes:list[Axis],targets:list[Target],target_source:str,
                       particle:str='',box_m:Box|None=None)->dict:
    """从已保存工程直接读取材料参数与真实帧，对齐观测时刻后按加权标准化均方根误差排名，导出误差明细及下一轮局部范围。不会求解。"""
    validate_axes(axes);validate_targets(targets)
    require(1<=len(paths)<=48 and 0<len(target_source.strip())<=200,'需要 1 至 48 个结果和目标来源')
    if box_m:check_box(box_m)
    rank=[];detail=[];seen=set();sig=None
    for k,path in enumerate(paths):
        p=source(path);fp=fingerprint(p)
        require(p not in seen,'同一文件不可重复评分');seen.add(p)
        d=inspect_deck(p);require(d['frames']>=2,'不能用未求解的候选评分')
        a=bridge('audit',p,timeout=360)
        require(all(x.target in d[x.field] for x in axes),'参数不匹配')
        current=signature(d,a,axes)
        if sig is None:sig=current
        require(sig==current,'模型、非标定参数、进料或几何不一致，不能混合排名')
        values={x.field+'.'+x.target:d[x.field][x.target] for x in axes}
        require(all(a.low<=val<=a.high for a,val in zip(axes,values.values())),'结果参数超出标定范围')
        begin=max(0.,min(t.time_s-t.time_tolerance_s for t in targets))
        end=max(t.time_s+t.time_tolerance_s for t in targets)
        data=bridge('samples',p,start=begin,end=end,stride=1,particle=particle,box=box_m,dest='',max_frames=50000,timeout=360)
        require(fingerprint(p)==fp,'评分期间输入有变化')
        score,parts=errors(data['rows'],targets)
        rank.append(dict(index=k,score=score,path=str(p),fingerprint=digest(fp),**values))
        detail.extend(dict(index=k,**x) for x in parts)
    rank.sort(key=lambda x:x['score'])
    refinement=[]
    for a in axes:
        b=rank[0][a.field+'.'+a.target]
        low=(a.low+b)/2 if a.scale=='linear' else math.sqrt(a.low*b)
        high=(a.high+b)/2 if a.scale=='linear' else math.sqrt(a.high*b)
        refinement.append(dict(a.model_dump(),low=low,high=high))
    base=safe(WORK/'exports'/uid());base.mkdir(parents=True)
    csv_file(base/'ranking.csv',rank);csv_file(base/'residuals.csv',detail)
    result=dict(ranking=rank,refined_axes=refinement,best=rank[0],target_source=target_source,
                artifacts=[str(base/n) for n in ('ranking.csv','residuals.csv','score.json')],solver_started=False,
                warnings=['排名只针对所选目标与已评估组合。下一轮范围按最佳点收缩，未检验唯一性。结果文件需另核实时间步、硬件和随机种子等条件。'])
    write(base/'score.json',dict(result,axes=[x.model_dump() for x in axes],targets=[t.model_dump() for t in targets],
                                particle=particle,box_m=box_m,signature=sig,created=now(),tools=TOOLS))
    return result

def edem_calibration(plan_id:str,action:Literal['prepare','preview_batch','start']='prepare',confirm_solve:bool=False)->dict:
    """prepare 生成并回读候选工程，重复调用复用已核验副本。preview_batch 逐个预检时间步和预算。明确授权求解后才能 start 并传 confirm_solve=true。"""
    m=decks.fetch(plan_id,'calibration')
    if action=='prepare':return prepare(m)
    require(m['batch'],'没有批算参数，须重新预览计划')
    rows=verified(m,read(progress(plan_id)))
    require(len(rows)==m['case_count'],'先准备完整候选集')
    marker=decks.planpath(plan_id).parent/'budget.json'
    if action=='preview_batch':
        report=[]
        for row in rows:
            plan=compute.build_plan(row['path'],mode='initial',allow_unverified_step=False,**m['batch'])
            report.append(dict(index=row['index'],steps=plan['estimated_steps'],segments=plan['estimated_segments'],
                               bytes_min=plan['minimum_copy_bytes'],check=plan['step_check']['status'],input_hash=plan['fingerprint']))
        r=dict(cases=report,solver_started=False,estimated_steps=sum(x['steps'] for x in report),minimum_copy_bytes=sum(x['bytes_min'] for x in report))
        write(marker,r);return r
    require(action=='start' and confirm_solve,'未授权批量求解')
    b=read(marker)
    require(len(b['cases'])==len(rows) and b['minimum_copy_bytes']<shutil.disk_usage(WORK).free,'先预检预算和空间')
    return jobs.start(plan_id,'calibration')

def run_batch(m,j,stop):
    rows=verified(m,read(progress(m['plan_id'])));paths=[]
    require(len(rows)==m['case_count'],'候选数量不一致')
    for row in rows:
        if stop.exists():jobs.update(j,state='cancelled',finished=now());return
        sub=compute.build_plan(row['path'],mode='initial',allow_unverified_step=False,**m['batch'])
        cid=sub['plan_id'];decks.storeplan(sub);decks.claim(cid)
        jobs.jobdir(cid).mkdir(parents=True)
        item=dict(job_id=cid,plan_id=cid,kind='compute',parent=j['job_id'],state='preparing',supervisor=j['supervisor'],supervisor_created=j['supervisor_created'])
        jobs.update(item);jobs.update(j,state='running',active_child=cid,index=row['index'],completed=len(paths))
        try:compute.execute(sub,item,stop)
        except Exception as ex:
            jobs.update(item,state='failed',error=clean(str(ex)),finished=now());raise
        if item['state']!='succeeded':
            jobs.update(j,state='cancelled' if item['state']=='cancelled' else 'partial',results=paths,finished=now());return
        paths.append(item['output']);jobs.update(j,results=paths,completed=len(paths))
    report=edem_score_results(paths,[Axis(**x) for x in m['axes']],[Target(**x) for x in m['targets']],m['target_source'],m['particle'],m['box_m'])
    jobs.update(j,state='succeeded',artifacts=report['artifacts'],best=report['best'],finished=now())
