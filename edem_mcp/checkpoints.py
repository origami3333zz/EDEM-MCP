"""只对已发布、已验证的分段末帧决策。任何读取不确定都停止接力。"""
from pydantic import Field
from typing import Literal
import math,shutil
from .core import require,source,WORK,digest,fingerprint,read,bridge
from .configure import Item,Box,check_box
from .analytics import Query,extract,lines,mixing
class ResumeFrame(Item):
    frame:int=Field(ge=0)
    time_s:float=Field(ge=0)
    particles:int=Field(ge=0)
    event_delta:int|None=None


class ResumeTrace(Item):
    """Declared frame counts only. event_delta is the net change since the prior frame."""
    fingerprint:str=Field(min_length=1,max_length=128)
    checkpoint:ResumeFrame
    resumed:list[ResumeFrame]=Field(min_length=1,max_length=10000)
    max_gap_s:float=Field(gt=0)


def audit_resume(trace,fp):
    require(trace.fingerprint==digest(fp),'续算记录与本次工程摘要不符')
    last=trace.checkpoint
    repeated=False
    first=None
    checked=0
    for i,row in enumerate(trace.resumed):
        gap=row.time_s-last.time_s
        delta=row.particles-last.particles
        reason=None
        if i==0 and gap==0 and delta==0 and row.event_delta in (None,0):
            repeated=True
            continue
        if gap<=0:reason='duplicate_time' if gap==0 else 'time_reversal'
        elif gap>trace.max_gap_s+2*math.ulp(row.time_s):reason='time_gap'
        elif delta and row.event_delta is None:reason='unexplained_count_change'
        elif row.event_delta is not None and row.event_delta!=delta:reason='event_count_mismatch'
        if reason:
            first=dict(index=i,frame=row.frame,time_s=row.time_s,reason=reason,
                       gap_s=gap,particle_delta=delta,event_delta=row.event_delta)
            break
        checked+=1
        last=row
    return dict(repeated_endpoint=repeated,checked_intervals=checked,first_anomaly=first,
                status='anomaly' if first else 'consistent' if checked else 'insufficient',
                trace_digest=digest(trace.model_dump()),native_verified=False,
                scope='仅核声明的时刻、颗粒总数和净事件量，未核原生日志或颗粒身份')


class Rule(Item):
    metric:Literal['mass_kg','peak_speed_m_s','free_mib','overlap_m','mixing_cv']
    compare:Literal['ge','le']
    limit:float=Field(ge=0)
    hold_s:float=Field(default=0,ge=0)
    component:str=''
    box_m:Box|None=None
    grid:list[int]|None=None
    def valid(self):
        if self.metric=='mixing_cv':
            require(self.component and self.box_m and self.grid and len(self.grid)==3 and min(self.grid)>0 and math.prod(self.grid)<=5000,'混合条件需粒型与三维区域')
            check_box(self.box_m)
        else:require(not (self.component or self.box_m or self.grid),'该指标不接受区域参数')
        return self

def _elapsed_order(start,end,duration):
    """Compare a sampled interval with its boundary, allowing only roundoff."""
    if start==end:return 0 if duration==0 else -1
    delta=end-start
    tolerance=min(2*max(math.ulp(start),math.ulp(end),math.ulp(duration)),duration*1e-9)
    if abs(delta-duration)<=tolerance:return 0
    return 1 if delta>duration else -1


def decide(rules,observed,t,previous):
    require(type(t) in (int,float) and math.isfinite(t) and t>=0,'检查点时刻无效')
    require(len(rules)==len(observed),'指标数与规则数不符')
    result={}
    for i,r in enumerate(rules):
        v=observed[i];require(v is not None and not isinstance(v,bool) and math.isfinite(v),'检查点指标未核实 '+r.metric)
        hit=v>=r.limit if r.compare=='ge' else v<=r.limit
        last=previous.get(str(i),{})
        require(last.get('time_s',-1)<t,'重复或倒退的检查点')
        start=last.get('since_s')
        require(start is None or (math.isfinite(start) and 0<=start<=last.get('time_s',-1)),'持续窗口起点无效')
        rule_digest=digest(r.model_dump())
        if last.get('metric',r.metric)!=r.metric or last.get('rule_digest',rule_digest)!=rule_digest:
            start=None
        if hit and start is None:start=t
        if not hit:start=None
        result[str(i)]=dict(metric=r.metric,value=v,time_s=t,since_s=start,rule_digest=rule_digest,
                            trigger=hit and _elapsed_order(start,t,r.hold_s)>=0)
    return result
def evaluate(p,fp,at,rules,previous):
    manifest=read(p.parent/'manifest.json')
    require(manifest.get('state')=='published' and manifest['output_files']==fp and manifest['validation']['reason']=='verified' and manifest['validation']['actual_s']==at,'非核验段')
    meta=bridge('timeline',p,timeout=240)
    require(meta['last_full'] and meta['end_s']==at and not meta['invalid'],'末帧无效')
    observed=[]
    for r in rules:
        r.valid()
        if r.metric=='free_mib':
            observed.append(shutil.disk_usage(WORK).free/2**20);continue
        contact=r.metric=='overlap_m'
        q=Query(kind='contact' if contact else 'particle',frame=meta['frames']-1,columns=['physical_overlap'] if contact else ['mass','velocity','position'])
        d,m,_=extract(str(p),q)
        require(m['rows']>0 and m['fingerprint']==digest(fp),'无对应检查点数据')
        rows=lines(d/'data.jsonl')
        if contact:value=max(v['physical_overlap'] for v in rows)
        elif r.metric=='mass_kg':value=math.fsum(v['mass'] for v in rows)
        elif r.metric=='peak_speed_m_s':value=max(math.hypot(*v['velocity']) for v in rows)
        else:value=mixing(rows,r.box_m,r.grid,r.component,'number',2,None)[0]['cv']
        observed.append(value)
    require(fp==fingerprint(p),'复核时工程变化')
    return decide(rules,observed,at,previous)

def replay(path,fp,rules,maximum_gap_s):
    """仅在已核验全帧间积累时间窗。缺样本、时间断层或字段中断时重置对应连续窗。"""
    import itertools
    from .core import bridge
    require(1<=len(rules)<=12 and math.isfinite(maximum_gap_s) and maximum_gap_s>0,'回放必须给出正的最大采样间隔和 1 至 12 个条件')
    require(all(r.valid().metric!='free_mib' for r in rules),'当前磁盘余量不能代替历史磁盘数据')
    meta=bridge('timeline',path,timeout=300)
    require(1<meta['frames']<=5000 and meta['frames']==meta['full_count'] and not meta['invalid'],'仅接受 2 到 5000 个经核查全帧')
    streams={};timeline=None
    for kind in ('particle','contact'):
        if not any((r.metric=='overlap_m')==(kind=='contact') for r in rules):continue
        q=Query(kind=kind,columns=['physical_overlap'] if kind=='contact' else ['mass','velocity','position'])
        d,m,_=extract(str(path),q)
        require(m['fingerprint']==digest(fp) and m['rows']<=2000000,'帧摘要变化或超过回放预算')
        require(timeline is None or m['times']==timeline,'接触与颗粒帧错位')
        timeline=m['times']
        groups=iter(itertools.groupby(lines(d/'data.jsonl'),lambda r:r['time_s']))
        streams[kind]=[groups,next(groups,None)]
    rows=[];first=[None]*len(rules);previous={};last=None
    require(len(timeline)==meta['frames'],'缺少保存帧')
    for index,t in enumerate(timeline):
        require(type(t) in (int,float) and math.isfinite(t) and t>=0 and (last is None or t>last),'时间无效、重复或回退')
        gap=last is not None and _elapsed_order(last,t,maximum_gap_s)>0
        if gap:previous={}
        batch={}
        for name,(groups,group) in streams.items():
            batch[name]=[]
            if group and group[0]==t:
                batch[name]=list(itertools.islice(group[1],100001))
                require(len(batch[name])<=100000,'单帧记录数超过回放预算')
                streams[name][1]=next(groups,None)
        observed=[];parts=batch.get('particle',[])
        for i,r in enumerate(rules):
            value=None
            if r.metric=='overlap_m':
                data=[v['physical_overlap'] for v in batch['contact']]
                if data and None not in data:value=max(data)
            elif r.metric=='mass_kg' and parts and all(v['mass'] is not None for v in parts):
                value=math.fsum(v['mass'] for v in parts)
            elif r.metric=='peak_speed_m_s' and parts and all(v['velocity'] is not None for v in parts):
                value=max(math.hypot(*v['velocity']) for v in parts)
            elif r.metric=='mixing_cv' and parts and all(v['position'] is not None and v['velocity'] is not None for v in parts):
                value=mixing(iter(parts),r.box_m,r.grid,r.component,'number',2,None)[0]['cv']
            if value is None:
                previous.pop(i,None)
                observed.append(dict(metric=r.metric,value=None,trigger=None,reason='无非空记录或指标不可用'))
            else:
                previous[i]=decide([r],[value],t,previous.get(i,{}))
                event=previous[i]['0'];observed.append(event)
                if first[i] is None and event['trigger']:first[i]=dict(frame=index,time_s=t)
        rows.append(dict(frame=index,time_s=t,gap_reset=gap,conditions=observed))
        last=t
    require(all(x[1] is None for x in streams.values()) and fingerprint(path)==fp,'流未消耗完或工程变化')
    return dict(first=first,frames=rows,maximum_gap_s=maximum_gap_s,paused=False,solver_started=False,
                scope='只在离散全帧上回放。间隔超限或指标未知时断窗。无实际停止指令。')

