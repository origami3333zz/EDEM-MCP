"""只读离散元研究计算。缺测值与真零值分离。"""
import itertools,math,statistics
from typing import Literal,Annotated
import numpy as np
from pydantic import Field
from .core import require,write
from .configure import Item,Vec
from .analytics import output,table,unit
from .drives import Pos,Nonneg

def losses(rows,times,domain,point,u,radius=None,dynamic=False,log=None):
    require(len(times)>=2 and all(math.isfinite(t) for t in times) and
            all(b>a for a,b in itertools.pairwise(times)),'消失审计时间轴无效')
    groups=iter(itertools.groupby(rows,key=lambda r:r['time_s']));g=next(groups,None)
    previous={};lost=[];history={};events={};mapped=set();seen=set()
    import bisect
    for ev in log or []:
        i=bisect.bisect_left(times,ev.time_s)
        require(0<i<len(times) and ev.source.strip() and (ev.reason=='id_change')==(ev.new_id is not None),'事件来源、时刻或改号信息无效')
        k=(ev.particle,ev.id,times[i])
        require(k not in events,'同一消失区间多条记录，需先消歧')
        events[k]=ev
    for t in times:
        active={}
        if g and g[0]==t:
            for r in g[1]:
                key=(r['type'],r['id'])
                require(key not in active,'同帧粒型和 ID 重复')
                active[key]=r
                if key in history:
                    rec=lost[history.pop(key)]
                    require(rec['log_source'] is None,'已归因的粒型与 ID 在后帧重现，日志冲突')
                    rec.update(reappeared_s=t,reason='reappeared')
            g=next(groups,None)
        for key in previous.keys()-active.keys():
            r=previous[key];pos=np.array(r['position']);dr=pos-point;z=float(dr@u)
            hint='unknown'
            if not dynamic and (np.any(pos<domain[0]) or np.any(pos>domain[1])):hint='last_observed_outside_domain'
            elif z>=0 and (radius is None or np.linalg.norm(dr-z*u)<=radius):hint='last_observed_beyond_plane'
            ev=events.pop((*key,t),None)
            if ev and ev.reason=='id_change':
                target=(key[0],ev.new_id)
                require(target not in seen and target in active and (target,t) not in mapped,'改号目标未首次出现或映射重复')
                mapped.add((target,t))
            history[key]=len(lost)
            lost.append(dict(type=key[0],id=key[1],last_frame=r['frame'],last_s=r['time_s'],first_missing_s=t,position_m=pos.tolist(),
                          reason=ev.reason if ev else 'unknown',evidence=hint,reappeared_s=None,log_source=ev.source if ev else None,logged_s=ev.time_s if ev else None,new_id=ev.new_id if ev else None,note='依据外部日志匹配，未核实原生来源' if ev else '末见位置无法证明删除、改号或越界原因'))
        seen.update(active)
        previous=active
    require(g is None,'存在时间轴以外或顺序异常的颗粒记录')
    require(not events,'存在无法与已存帧匹配的事件')
    return lost

class Feed(Item):
    material:str=Field(min_length=1)
    ratio:Pos
    rate_kg_s:Pos
    inlet:str=Field(min_length=1)
    wait_s:Nonneg=0.
    start_s:Nonneg|None=None
    mass_kg:Pos|None=None
class Batches(Item):
    kind:Literal['batches']
    total_kg:Pos
    feeds:list[Feed]=Field(min_length=1,max_length=1000)
def batches(s):
    total=sum(x.ratio for x in s.feeds)
    require(math.isfinite(total),'配比和超限')
    rows=[];cursor=0.
    for i,x in enumerate(s.feeds):
        m=s.total_kg*x.ratio/total
        require(x.mass_kg is None or math.isclose(m,x.mass_kg,rel_tol=1e-9),'给定质量和配比不符')
        start=cursor if x.start_s is None else x.start_s
        require(start>=cursor,'批次顺序或等待时间冲突，第 '+str(i+1)+' 步')
        end=start+m/x.rate_kg_s
        require(math.isfinite(end) and end>start,'持续时间或速率超限')
        rows.append(dict(index=i+1,material=x.material,inlet=x.inlet,mass_kg=m,rate_kg_s=x.rate_kg_s,start_s=start,end_s=end,wait_s=x.wait_s))
        cursor=end+x.wait_s
    require(math.isclose(math.fsum(r['mass_kg'] for r in rows),s.total_kg,rel_tol=1e-10),'质量不闭合')
    return rows,dict(total_kg=s.total_kg,end_s=cursor,basis='串行分批，实际生成量未验证')

class Balance(Item):
    kind:Literal['balance']
    boundary:str=Field(min_length=1)
    start_s:Nonneg
    end_s:Pos
    mass_kg:dict[Literal['initial','fed','inlet','outlet','deleted','breakage_delta','final'],float]
    momentum_Ns:dict[Literal['initial','inlet','outlet','deleted','impulse','final'],Vec]={}
    energy_J:dict[Literal['initial','inlet','outlet','deleted','external_work','dissipated','final'],float]={}
def balance(s):
    require(s.boundary.strip(),'控制体边界不能为空白')
    require(s.energy_J.get('dissipated',0.)>=0,'耗散项按正值扣除')
    require(s.end_s>s.start_s and all(k=='breakage_delta' or v>=0 for k,v in s.mass_kg.items()),'时间窗或质量无效')
    result=[]
    for key,plus,minus in [('mass_kg','initial fed inlet breakage_delta','outlet deleted final'),('momentum_Ns','initial inlet impulse','outlet deleted final'),('energy_J','initial inlet external_work','outlet deleted dissipated final')]:
        values=getattr(s,key);terms={k:1 for k in plus.split()}|{k:-1 for k in minus.split()}
        missing=sorted(terms.keys()-values.keys())
        residual=None
        if values:
            if key=='momentum_Ns':
                residual=[math.fsum(v[i]*terms[k] for k,v in values.items()) for i in range(3)]
            else:
                residual=math.fsum(v*terms[k] for k,v in values.items())
        result.append(dict(quantity=key,known_terms=values,signs=terms,missing=missing,known_subtotal=residual,residual=None if missing else residual))
    return result,dict(boundary=s.boundary,window_s=[s.start_s,s.end_s],basis='输入为控制体时间窗内累计量，fed 和 inlet 不得重复，破碎计质量净变化。动量入口含投料，冲量含全部外力。')
class Run(Item):
    case:str=Field(min_length=1)
    sample:str=Field(min_length=1)
    values:dict[str,float]
    parameters:dict[str,float]={}
    seed:int|None=None
class Goal(Item):
    name:str
    unit:str=Field(min_length=1)
    target:float
    tolerance:Pos
    weight:Pos
    source:str=Field(min_length=1)
    holdout:bool=False
class Repeats(Item):
    parameter_units:dict[str,str]={}
    kind:Literal['repeats']
    runs:list[Run]=Field(min_length=2,max_length=2000)
    goals:list[Goal]=Field(min_length=1,max_length=100)
    uncontrolled:list[str]
    independent:bool
def repeats(s):
    from .unit_io import parameter_units
    parameter_units(s.parameter_units,s.runs)
    by={};scores=[]
    require(len({g.name for g in s.goals})==len(s.goals) and any(not g.holdout for g in s.goals),'目标重名或缺训练目标')
    require(len({r.sample for r in s.runs})==len(s.runs),'重复试验标识')
    for r in s.runs:by.setdefault(r.case,[]).append(r)
    rows=[];sensitivity=[]
    # 双侧 95% Student t 分位数，n>31 采用保守的 30 自由度。
    quantiles=[None,12.7062,4.3027,3.1825,2.7765,2.5706,2.4469,2.3647,2.3061,2.2622,2.2282,2.2010,2.1789,2.1604,2.1448,2.1315,2.1199,2.1099,2.1010,2.0931,2.0860,2.0797,2.0739,2.0687,2.0639,2.0596,2.0556,2.0519,2.0485,2.0453,2.0423]
    means={}
    for case,runs in by.items():
        require(all(r.parameters==runs[0].parameters for r in runs),'同一工况参数不同')
        seeds=[r.seed for r in runs if r.seed is not None]
        require(len(set(seeds))==len(seeds),'同种子不视为独立重复')
        require(len(seeds)==len(runs) or s.uncontrolled,'未记录种子须注明不可控因素')
        n=len(runs);sumw=[0.,0.];ss=[0.,0.];means[case]={}
        for g in s.goals:
            require(all(g.name in r.values for r in runs),'缺少响应 '+g.name)
            data=[r.values[g.name] for r in runs];mu=statistics.fmean(data);sd=statistics.stdev(data) if n>1 else None
            half=quantiles[min(30,n-1)]*sd/math.sqrt(n) if n>1 and s.independent else None
            err=(mu-g.target)/g.tolerance
            ss[g.holdout]+=g.weight*err**2;sumw[g.holdout]+=g.weight
            means[case][g.name]=mu
            rows.append(dict(case=case,metric=g.name,unit=g.unit,n=n,mean=mu,sample_sd=sd,
                     ci95=[mu-half,mu+half] if half is not None else None,standardized_error=err,holdout=g.holdout,source=g.source))
        scores.append(dict(case=case,fit=math.sqrt(ss[0]/sumw[0]),validation=math.sqrt(ss[1]/sumw[1]) if sumw[1] else None))
    require(len(by)<=200,'工况过多')
    for a,b in itertools.combinations(by,2):
        x,y=by[a][0].parameters,by[b][0].parameters
        diff=[k for k in x if x[k]!=y.get(k)]
        if x.keys()!=y.keys() or len(diff)!=1:continue
        k=diff[0]
        sensitivity.append(dict(pair=[a,b],parameter=k,slopes={g.name:(means[b][g.name]-means[a][g.name])/(y[k]-x[k]) for g in s.goals}))
    return rows,dict(ranking=sorted(scores,key=lambda v:v['fit']),sensitivity=sensitivity,uncontrolled=s.uncontrolled,
                     basis='用户提供观察值，留出响应不参与排序，置信区间要求独立且近似正态。n>31 使用 df=30 保守近似。')
class Face(Item):
    face_id:int
    centroid_m:Vec
class LoadFace(Face):
    force_N:Vec
    couple_Nm:Vec
    time_s:Nonneg
class TargetFace(Face):
    vertices_m:list[Vec]|None=Field(default=None,min_length=3,max_length=3)
    node_ids:list[int]|None=Field(default=None,min_length=3,max_length=3)

class MapLoads(Item):
    kind:Literal['loads']
    expected_face_ids:list[int]|None=Field(default=None,min_length=1,max_length=100000)
    expected_times_s:list[Nonneg]|None=Field(default=None,min_length=1,max_length=100000)
    matching:Literal['centroid','surface']='centroid'
    frame:str=Field(min_length=1)
    origin_m:Vec
    inputs:list[LoadFace]=Field(min_length=1,max_length=100000)
    source_to_target:list[Vec]|None=None
    translation_m:Vec=[0.,0.,0.]
    targets:list[TargetFace]=Field(min_length=1,max_length=100000)
    tolerance_m:Nonneg
def loads(s):
    require(s.frame.strip(),'载荷坐标系不能为空白')
    require((s.expected_face_ids is None)==(s.expected_times_s is None),'需同时提供预期源面和载荷时刻')
    coverage=None
    if s.expected_face_ids is not None:
        ids=set(s.expected_face_ids);times=set(s.expected_times_s)
        require(len(ids)==len(s.expected_face_ids) and all(a<b for a,b in itertools.pairwise(s.expected_times_s)),
                '预期源面重复或载荷时刻非递增')
        require(len(ids)*len(times)<=100000,'预期载荷记录数超限')
        actual={(x.time_s,x.face_id) for x in s.inputs}
        require(all(t in times and i in ids for t,i in actual),'存在预期时刻或源面以外的载荷')
        absent=[(t,i) for t in s.expected_times_s for i in ids if (t,i) not in actual]
        coverage=dict(missing_count=len(absent),missing_time_face_first50=sorted(absent)[:50])
    require(len(s.inputs)*len(s.targets)<=20000000,'映射需分块')
    require(len(set(x.face_id for x in s.targets))==len(s.targets) and len({(x.face_id,x.time_s) for x in s.inputs})==len(s.inputs),'面 ID 重复')
    target=np.array([x.centroid_m for x in s.targets])
    rows=[];missing=[];balance={}
    nodal=any(y.vertices_m is not None or y.node_ids is not None for y in s.targets)
    require(s.matching!='surface' or nodal and len(s.inputs)*len(s.targets)<=2000000,'按三角面实际距离匹配须提供节点，面配对数不大于两百万')
    nodes={};matrices=[];forces={}
    if nodal:
        require(len(s.inputs)<=30000,'节点力转换最多三万条面载荷')
        for y in s.targets:
            require(y.vertices_m and y.node_ids and len(set(y.node_ids))==3,'全部目标面须提供三个顶点与不重复的节点 ID')
            for key,pos in zip(y.node_ids,y.vertices_m):
                require(nodes.setdefault(key,pos)==pos,'同一节点 ID 的坐标不一致')
            xyz=np.array(y.vertices_m);r=xyz-xyz.mean(axis=0)
            require(np.allclose(xyz.mean(axis=0),y.centroid_m,atol=1e-10,rtol=0),'目标面心与顶点不符')
            A=np.eye(3)*np.sum(r*r)-r.T@r
            require(np.linalg.cond(A)<1e9,'目标三角形退化或病态')
            matrices.append((xyz.mean(axis=0),r,A))
    if s.matching=='surface':
        from .assembly import projection_distances
        mesh=np.asarray([x.vertices_m for x in s.targets])
    ref=np.array(s.origin_m)
    rot=np.asarray(s.source_to_target) if s.source_to_target is not None else np.eye(3)
    require(rot.shape==(3,3) and np.allclose(rot@rot.T,np.eye(3),atol=1e-9,rtol=0) and np.linalg.det(rot)>0,'源到目标必须为正交右手旋转')
    for x in s.inputs:
        p=rot@x.centroid_m+s.translation_m;force=rot@x.force_N;m=rot@x.couple_Nm
        if s.matching=='surface':dist,_=projection_distances(p,mesh)
        else:dist=np.linalg.norm(target-p,axis=1)
        i=int(dist.argmin())
        acc=balance.setdefault(x.time_s,np.zeros((4,3)))
        acc[0]+=force;acc[1]+=m+np.cross(p-ref,force)
        matched=dist[i]<=s.tolerance_m and (np.abs(dist-dist[i])<=1e-12).sum()==1
        if not matched:missing.append([x.face_id,x.time_s]);continue
        moment=m+np.cross(p-target[i],force)
        if nodal:
            center,r,A=matrices[i]
            # 节点力取满足给定合力与合力矩的最小二范数解；同一节点按时刻累加。
            lam=np.linalg.solve(A,m+np.cross(p-center,force))
            for k,f in zip(s.targets[i].node_ids,force/3+np.cross(lam,r)):
                forces.setdefault((x.time_s,k),np.zeros(3))[:]+=f
        else:
            acc[2]+=force;acc[3]+=moment+np.cross(target[i]-ref,force)
        rows.append(dict(time_s=x.time_s,source=x.face_id,target=s.targets[i].face_id,distance_m=float(dist[i]),force_N=force.tolist(),couple_Nm=moment.tolist(),target_center_m=target[i].tolist(),source_center_transformed_m=p.tolist()))
    items=[]
    for (t,k),force in sorted(forces.items()):
        acc=balance[t];acc[2]+=force;acc[3]+=np.cross(np.asarray(nodes[k])-ref,force)
        items.append(dict(time_s=t,node_id=k,point_m=nodes[k],force_N=force.tolist()))
    return rows,dict(unmatched=missing,frame=s.frame,nodal_loads=items,matching=s.matching,
        complete_mapping=not missing and (coverage is None or not coverage['missing_count']),
        declared_coverage=coverage,receiver_verified=False,
        basis='目标三角形节点合力和力矩等效分配。按时刻累加共享节点，仅施加节点力，不能再叠加面力。无原生 CAE 验证。' if nodal else '源点先旋转再平移，参考点及最近面心均用目标坐标，保留等效力偶，接收端须同时支持力和力偶。通用交换，不调用下游软件。',
        conservation=[dict(time_s=t,residual_N=(z[0]-z[2]).tolist(),residual_Nm=(z[1]-z[3]).tolist(),source_N=z[0].tolist(),source_Nm=z[1].tolist()) for t,z in sorted(balance.items())])
class Physics(Item):
    kind:Literal['physics']
    model:Literal['fall','bounce','slide','rotation','bond']
    parameters:dict[str,float]
    observed:float|None=None
    absolute_tolerance:Nonneg
def physics(s):
    p=s.parameters
    keys={'fall':'g_m_s2 time_s initial_m_s','bounce':'speed_m_s restitution','slide':'g_m_s2 angle_rad friction','rotation':'rpm time_s','bond':'force_N area_m2'}
    require(set(p)==set(keys[s.model].split()),'需要 SI 参数 '+keys[s.model])
    for k in ['g_m_s2','area_m2','speed_m_s']:require(k not in p or p[k]>0,'尺度应为正')
    require(0<=p.get('restitution',0)<=1 and p.get('time_s',0)>=0 and p.get('friction',0)>=0 and 0<=p.get('angle_rad',0)<=math.pi/2,'参数范围错误')
    if s.model=='fall':expected=(p['initial_m_s']+.5*p['g_m_s2']*p['time_s'])*p['time_s'];label='向下位移 m'
    if s.model=='bounce':expected=p['speed_m_s']*p['restitution'];label='法向反弹速率 m/s'
    if s.model=='slide':expected=p['g_m_s2']*(math.sin(p['angle_rad'])-p['friction']*math.cos(p['angle_rad']));label='已下滑质点加速度 m/s²，忽略滚动'
    if s.model=='rotation':expected=p['rpm']*math.pi/30*p['time_s'];label='恒转速角位移 rad'
    if s.model=='bond':expected=p['force_N']/p['area_m2'];label='纯轴向均匀法向应力 Pa，非断键判据'
    require(math.isfinite(expected),'理论值超出数值范围')
    delta=None if s.observed is None else s.observed-expected
    require(delta is None or math.isfinite(delta),'偏差超出数值范围')
    err=None if delta is None else abs(delta)
    relative=err/abs(expected) if expected and err is not None else None
    bound=s.absolute_tolerance
    within=None if err is None else (err<=bound or err-bound<=min(2*math.ulp(max(abs(s.observed),abs(expected),bound)),bound*1e-9))
    return [dict(metric=label,expected=expected,observed=s.observed,error=err,within=within,
                 signed_error=delta,relative_error=relative if relative is not None and math.isfinite(relative) else None,
                 absolute_tolerance=bound)],dict(basis='仅理论参考，偏差为观测减理论，理论为零时不计算相对误差。观测值由调用者提供')
class Convergence(Item):
    kind:Literal['convergence']
    metric:str=Field(min_length=1)
    unit:str=Field(min_length=1)
    varying:Literal['step_s','interval_s','grid_m']
    axis:list[Pos]=Field(min_length=2,max_length=20)
    observations:list[list[float]]
    tolerance:Nonneg
def convergence(s):
    require(s.metric.strip() and s.unit.strip(),'指标名与单位不能为空白')
    require(len(s.axis)==len(s.observations) and all(s.observations),'样本数量错误')
    require(all(x>y and (s.varying!='step_s' or math.isclose(x/2,y)) for x,y in itertools.pairwise(s.axis)),'须降序，时间步须减半')
    out=[];prev=None
    for x,series in zip(s.axis,s.observations):
        mean=statistics.fmean(series);delta=abs(mean-prev) if prev is not None else None
        out.append(dict(scale=x,mean=mean,n=len(series),sd=statistics.stdev(series) if len(series)>1 else None,absolute_change=delta))
        prev=mean
    # 三层等比细化且变化单调收缩时才给出表观阶。重复样本的离散度另列。
    order=extrapolated=None;reason='至少需要三个层级'
    if len(out)>=3:
        a,b,c=out[-3:];r=a['scale']/b['scale']
        x=a['mean']-b['mean'];y=b['mean']-c['mean']
        if not math.isfinite(r) or r<=1 or not math.isclose(r,b['scale']/c['scale'],rel_tol=1e-8):reason='细化倍率不一致'
        elif not (x>y>0 or x<y<0):reason='末三级变化非单调收缩或差值为零'
        elif any((v['sd'] or 0.)/math.sqrt(v['n'])>=abs(y) for v in (a,b,c)):reason='标准误达到末级差值，无法区分随机波动'
        else:
            diff=abs(x)-abs(y)
            log_ratio=math.log1p(diff/abs(y)) if diff<abs(y) else math.log(abs(x))-math.log(abs(y))
            order=log_ratio/math.log(r)
            extrapolated=c['mean']-y*(abs(y)/diff)
            require(math.isfinite(order) and math.isfinite(extrapolated),'表观阶或外推值非有限')
            reason='末三级等比细化均值的表观阶与 Richardson 外推，未经实算背书'
    return out,dict(metric=s.metric,unit=s.unit,apparent_order=order,extrapolated=extrapolated,order_basis=reason,last_pair_within=out[-1]['absolute_change']<=s.tolerance,basis='只比较同工况用户输入值，末两级差值不证明收敛阶')
class Benchmark(Item):
    engine:Literal['CPU','CUDA']
    shape:Literal['multisphere','spherocylinder','polyhedral']
    particles:int=Field(gt=0)
    steps:int=Field(gt=0)
    elapsed_s:Pos
    peak_ram_mib:Pos
    peak_vram_mib:Nonneg|None=None
    source:str=Field(min_length=1)
class Resources(Item):
    kind:Literal['resources']
    shape:Literal['multisphere','spherocylinder','polyhedral']
    particles:int=Field(gt=0)
    steps:int=Field(gt=0)
    free_ram_mib:Pos
    free_vram_mib:Nonneg
    licenses:int|None=Field(default=None,ge=0)
    max_parallel:int=Field(ge=1,le=32)
    seconds:Pos
    benchmarks:list[Benchmark]=Field(min_length=1,max_length=100)
def resources(s):
    from fractions import Fraction
    def slots(free,peak):
        return Fraction(free)//Fraction(peak)
    rows=[]
    for b in s.benchmarks:
        if (s.shape,s.particles)!=(b.shape,b.particles):continue
        if b.engine=='CPU' and b.shape!='multisphere':continue
        require(b.source.strip(),'基准来源不能为空白')
        caps=dict(max_parallel=s.max_parallel,licenses=s.licenses,
                  ram=slots(s.free_ram_mib,b.peak_ram_mib))
        if b.engine=='CUDA':
            caps['vram']=slots(s.free_vram_mib,b.peak_vram_mib) if b.peak_vram_mib else None
        missing=[key for key,v in caps.items() if v is None]
        known=min(v for v in caps.values() if v is not None)
        limit=None if missing and known else known
        tight=[key for key,v in caps.items() if v==limit] if limit is not None else []
        estimate=s.steps*b.elapsed_s/b.steps
        throughput=b.particles*b.steps/b.elapsed_s
        require(0<estimate<math.inf and 0<throughput<math.inf,'基准估算超出数值范围')
        rows.append(dict(engine=b.engine,sample=b.source,particle_steps_s=throughput,estimate_s=estimate,
                         missing_limits=missing,limiting_factors=tight,
                         capacity_upper=limit,serial_feasible=bool(limit and estimate<=s.seconds)))
    feasible=sorted((r for r in rows if r['serial_feasible']),key=lambda x:x['estimate_s'])
    conservative=[]
    for engine in sorted({x['engine'] for x in rows}):
        group=[x for x in rows if x['engine']==engine]
        worst=max(x['estimate_s'] for x in group)
        limits=[x['capacity_upper'] for x in group]
        capacity=0 if 0 in limits else None if None in limits else min(limits)
        missing=sorted({k for x in group for k in x['missing_limits']})
        tight=sorted({k for x in group if x['capacity_upper']==capacity for k in x['limiting_factors']})
        conservative.append(dict(engine=engine,samples=len(group),capacity_upper=capacity,worst_estimate_s=worst,
                                 missing_limits=missing,limiting_factors=tight,
                                 median_estimate_s=statistics.median(x['estimate_s'] for x in group),
                                 within_budget=bool(capacity and worst<=s.seconds)))
    safe=[v for v in conservative if v['within_budget']]
    chosen=min(safe,key=lambda x:x['worst_estimate_s']) if safe else None
    selection=None
    if chosen:
        slowest=max((r for r in rows if r['engine']==chosen['engine']),key=lambda r:r['estimate_s'])
        selection=dict(slowest,capacity_upper=chosen['capacity_upper'],limiting_factors=chosen['limiting_factors'])
    return rows,dict(selection=selection,best_case_sample=feasible[0] if feasible else None,repeat_envelope=conservative,
                     conservative_selection=chosen,basis='同粒形、同颗粒数，按各引擎最慢估算与最低容量筛选。缺许可或显存峰值时不推荐。用户声明未独立验证，队列串行。')
from .field_checks import Breakage,Charge,FieldAudit,breakage,charge,flow_field
from .stock import Stock,inventory
from .trials import Coupled,Trial,Bonds,Rigid,exchange,response,bonds,rigid
Study=Annotated[Coupled|Trial|Bonds|Rigid|Stock|Breakage|Charge|FieldAudit|Resources|Batches|Balance|Repeats|MapLoads|Physics|Convergence,Field(discriminator='kind')]
def edem_study(spec:Study,provenance:str)->dict:
    """独立工程核算。exchange 对钟与守恒，response 试验表提取，bond_history 断键率，rigid 刚体瞬态或指定 times_s 的六自由度响应。inventory 可用 frame 单帧核对几何与能量，用 packing_resolution 核对盒内多球并集上下界与重叠，可用 packing_periodic_axes 指定假设周期方向，residence_max_gap_s 限制停留插值间隔，用 energy_origin_m 计算势能和单球转动能。读取存盘颗粒核对存量、平动能、首次出现、停留和截断分布。单次破碎、起电属性、世界坐标流场网格、配方、控制体平衡、重复与留出、守恒载荷转移，目标面含 node_ids 和 vertices_m 时输出等效节点力、解析基准、收敛。provenance 明示数据出处。"""
    require(provenance.strip(),'注明数据出处')
    rows,summary=dict(exchange=exchange,response=response,bond_history=bonds,rigid=rigid,inventory=inventory,breakage=breakage,charge=charge,flow_field=flow_field,resources=resources,batches=batches,balance=balance,repeats=repeats,loads=loads,physics=physics,convergence=convergence)[spec.kind](spec)
    d=output();table(d/'rows.csv',rows);write(d/'study.json',dict(provenance=provenance,spec=spec.model_dump(),summary=summary,rows=rows))
    paths=[str(d/'rows.csv'),str(d/'study.json')]
    if spec.kind=='inventory':
        for field,filename in [('replay','observed_schedule.csv'),('residence','residence.csv')]:
            if summary[field]:
                table(d/filename,summary[field]);paths.append(str(d/filename))
    if summary.get('nodal_loads'):
        table(d/'nodal_loads.csv',summary['nodal_loads']);paths.append(str(d/'nodal_loads.csv'))
    return dict(summary={k:v[:30] if isinstance(v,list) else v for k,v in summary.items()},rows=len(rows),sample=rows[:10],artifacts=paths,solver_started=False,actual_backend='EDEMpy 存盘帧独立核算' if spec.kind=='inventory' else '用户数据离线核算')
