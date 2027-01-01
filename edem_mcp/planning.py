"""求解前目标反查、引擎冲突和筛分换算，预检不启动程序。"""
from typing import Literal
import math,csv,io,shutil
from pydantic import Field
from .configure import Item
from .core import source,bridge,fingerprint,require,files,WORK,digest
from .engineering import Distribution
UNITS={'m':('length',1),'mm':('length',.001),'μm':('length',1e-6),'um':('length',1e-6),'rpm':('angular_speed',math.pi/30),'rad/s':('angular_speed',1),
       'kg/h':('mass_rate',1/3600),'kg/s':('mass_rate',1),'Pa':('pressure',1),'MPa':('pressure',1e6),'kg/m³':('density',1),'g/cm³':('density',1000)}
def convert(values,unit,kind):
    require(unit in UNITS and UNITS[unit][0]==kind,'量纲或单位不符')
    require(0<len(values)<=2000 and all(type(v) in (int,float) and math.isfinite(v) and math.isfinite(v*UNITS[unit][1]) for v in values),'数值必须有限')
    return dict(values=values,unit=unit,dimension=kind,factor=UNITS[unit][1],si=[v*UNITS[unit][1] for v in values])
def edem_convert(values:list[float],unit:str,quantity:Literal['length','angular_speed','mass_rate','pressure','density'])->dict:
    """换算明确单位至 SI，支持 mm、μm、rpm、kg/h、MPa、g/cm³ 等，不将堆积密度转换为材料密度。"""
    return convert(values,unit,quantity)
def edem_sieve(particle:str,csv_text:str,unit:Literal['m','mm','μm','um'],reference_diameter:float,
               cumulative:bool=True,basis:Literal['radius','volume']='radius')->dict:
    """两列 CSV，表头 diameter,percent。筛孔作为离散代表直径，累计通过率或分级质量占比。返回可用于 recipe 的分布与离散 D10/50/90。"""
    require(0<len(csv_text)<=100000 and math.isfinite(reference_diameter) and reference_diameter>0,'表格尺寸或基准直径无效')
    rows=list(csv.reader(io.StringIO(csv_text.lstrip('\ufeff'))))
    require(rows and rows[0]==['diameter','percent'] and 1<len(rows)<=501,'要求 diameter,percent 表头')
    values=[(float(a),float(b)) for a,b in rows[1:]]
    diams,percents=zip(*values)
    require(all(math.isfinite(v) and v>0 for v in diams) and all(a<b for a,b in zip(diams,diams[1:])),'直径须为正且递增')
    weights=[v-(percents[i-1] if cumulative and i else 0) for i,v in enumerate(percents)]
    require(all(math.isfinite(v) and v>=0 for v in weights),'累计值不可下降')
    bins=[(d,w) for d,w in zip(diams,weights) if w>0]
    dist=Distribution(particle=particle,basis=basis,scales=[(d/reference_diameter)**(1 if basis=='radius' else 3) for d,w in bins],mass_pct=[w for d,w in bins])
    import itertools
    sums=list(itertools.accumulate(weights))
    return dict(distribution=dist.model_dump(),conversion=convert(list(diams),unit,'length'),original=csv_text,reference_diameter=reference_diameter,
                quantiles={f'D{k}':next(d for d,v in zip(diams,sums) if v>=k) for k in (10,50,90)},quantile_unit=unit,
                minimum_length_scale=bins[0][0]/reference_diameter,warnings=['目标离散质量分布，分位数按累计首次达到计算，未验证实际投料。'])
GOALS={'碰撞能量':['Track Collisions','IDs','normalEnergy','shearEnergy','startTime','endTime'],
       '碰撞时长':['Track Collisions','IDs','startTime','endTime'],
       '轴功率':['geometry.force','geometry.torque','CoM','axis','reference','angularVelocity','time'],
       '扭矩':['geometry.force','geometry.torque','CoM','axis','reference','time'],
       '轨迹':['IDs','position','time'],'停留时间':['IDs','position','creationTime','time','boundary'],
       '混合':['IDs','position','type','mass','time'],'质量流量':['IDs','position','mass','time','boundary'],
       '磨损':['geometry.wear','time'],'死区':['position','velocity','time','threshold'],'续算':['full timestep','dependencies','time']}
ALIASES={'力矩':'扭矩','功率':'轴功率','逐次碰撞能量':'碰撞能量','完整碰撞时长':'碰撞时长','停留时间分布':'停留时间','混合均匀度':'混合'}
class Request(Item):
    engine:Literal['CPU','CUDA']
    goals:list[str]=[]
    shapes:list[Literal['multisphere','spherocylinder','polyhedral']]=[]
    models:list[str]=[]
    devices:list[int]=[]
    saved_fields:list[str]=[]
    dynamic_domain:bool=False
    linear_periodic:bool=False
    cylindrical_deg:float|None=None
    rotational:bool=False
    periodic_geometry:bool=False
    auto_grid:bool=False
    plugin_factory:bool=False
    coupling:bool=False
    integrator:Literal['Euler','Verlet']='Euler'
    contact_radius_verified:bool=False
    bond_time_s:float|None=None
    fragments:bool=False
    experimental:bool=False
    total_time_s:float|None=Field(default=None,gt=0)
    interval_s:float|None=Field(default=None,gt=0)
    step_s:float|None=Field(default=None,gt=0)
    bytes_per_frame:int|None=Field(default=None,gt=0)
    seconds_per_step:float|None=Field(default=None,gt=0)
def evaluate(r,initial=0,source_bytes=0):
    cuda=r.engine=='CUDA';errors=[];warnings=[];matrix=[]
    require(len(set(r.devices))==len(r.devices) and all(i>=0 for i in r.devices),'GPU 编号有误')
    if 'unknown' in r.shapes:errors.append(dict(reason='未能验证原生颗粒形状，先检查粒形与版本',source='timeline'))
    models='|'.join(r.models).casefold()
    def has(name):return name.casefold() in models
    def conflict(condition,why,source='solver_capabilities'):
        if condition:errors.append(dict(reason=why,source=source))
    for q in r.goals:
        key=ALIASES.get(q,q)
        require(key in GOALS,'未定义目标，请选择 '+str(list(GOALS)))
        needed=GOALS[key]
        matrix.append(dict(goal=q,required=needed,declared=r.saved_fields,missing=sorted(set(needed)-set(r.saved_fields)),
                           remedy='启动前启用碰撞跟踪和完整保存' if 'Track Collisions' in needed else '补齐保存字段及参考量，在目标时间窗验收',
                           disk='事件数量决定增量' if 'Track Collisions' in needed else '需按对象数和保存间隔估算'))
    conflict(cuda and any('Track Collisions' in v['required'] for v in matrix) or cuda and 'Track Collisions' in r.saved_fields,'CUDA 不支持逐次碰撞跟踪。多球 CPU 可预先启用 Track Collisions，接触快照不能替代完整碰撞。')
    conflict(not cuda and bool(set(r.shapes)-{'multisphere'}),'球柱或多面体需要 CUDA')
    conflict(not cuda and r.devices,'CPU 不能选择 GPU')
    conflict(cuda and r.integrator=='Verlet','CUDA 不支持 Verlet')
    conflict(cuda and r.auto_grid,'自动网格仅用于 CPU')
    conflict(cuda and (has('electrostatics') or has('tribocharg')),'静电和摩擦起电不支持 CUDA')
    conflict(r.dynamic_domain and len(r.devices)>1,'动态域与多 GPU 互斥','dynamic_domain_visualization_known_issues')
    if r.cylindrical_deg is not None:
        for condition,why in [(not 0<r.cylindrical_deg<=150,'角度必须在 (0,150]'),(not r.rotational,'需要旋转运动'),(not r.periodic_geometry,'须确认周期几何'),
                (cuda,'不能选择 GPU'),(r.linear_periodic,'线周期互斥'),(r.auto_grid,'自动网格互斥'),(r.plugin_factory,'插件工厂互斥'),(has('bonding'),'黏结互斥'),(r.coupling,'耦合互斥')]:
            conflict(condition,'圆柱周期边界 '+why,'cylindrical_periodic_boundary_known_issues_and_limitations')
    conflict(has('Heat Conduction') and not has('Temperature Update'),'导热需要 Temperature Update','Heat Conduction')
    if has('Bonding V2'):
        conflict('polyhedral' in r.shapes,'多面体不兼容 Bonding V2')
        conflict(not r.contact_radius_verified or r.bond_time_s is None or r.bond_time_s<0,'核对接触半径与成键时刻。模型存在不能证明成键','Bonding V2')
    if has('Tavares'):
        conflict(bool(set(r.shapes)-{'multisphere'}) or not r.fragments or not r.contact_radius_verified,'破碎需要多球、接触半径及碎片族','Tavares UFRJ')
        warnings.append('核对 2024.0 阻尼选项及质量守恒，不要求虚拟颗粒。')
    conflict(has('Wet Mixing') and not r.experimental,'湿混属于实验功能，不能推断含水率','Wet Mixing')
    if len(set(r.shapes))>1:warnings.append('混合粒形仍须实测模型组合')
    budget=None
    if r.total_time_s is not None:
        duration=r.total_time_s-initial
        require(duration>0 and r.interval_s and r.step_s and r.step_s<=r.interval_s<=duration,'绝对终止时间、保存间隔和时间步不符')
        steps=math.ceil(duration/r.step_s);frames=math.ceil(duration/r.interval_s)
        estimate=source_bytes+frames*r.bytes_per_frame if r.bytes_per_frame else None
        budget=dict(additional_s=duration,steps=steps,new_frames_upper=frames,estimate_bytes=estimate,source_bytes=source_bytes,
                    peak_three_copies_bytes=3*estimate if estimate else None,wall_s=steps*r.seconds_per_step if r.seconds_per_step else None,
                    free_bytes=shutil.disk_usage(WORK).free,basis='用户给定每帧字节和每步耗时。无基准留空。三份按暂存、发布、未压缩归档估算',
                    sensitivity=[dict(step_s=r.step_s/2,interval_s=r.interval_s),dict(step_s=r.step_s,interval_s=r.interval_s/2)])
        if estimate:conflict(3*estimate>budget['free_bytes'],'输出盘空间不足','disk')
    return dict(engine=r.engine,conflicts=errors,requirements=matrix,warnings=warnings,budget=budget,
                missing_fields=sorted({f for row in matrix for f in row['missing']}),started=False,ready_for_solver=False,
                next_step='按文档冲突逐项修正并核实保存设置、许可、签名和资源。此预检不会切换引擎或授权启动。')
def edem_preflight(request:Request,path:str='')->dict:
    """按目标反查字段和 2024.0 兼容性。支持 CPU、CUDA 和多卡冲突检查。saved_fields 为声明值，时间为绝对终点。"""
    if not path:return evaluate(request)
    p=source(path);fp=fingerprint(p)
    d=bridge('inspect',p,timeout=480);t=bridge('timeline',p,timeout=480)
    request=request.model_copy(deep=True)
    request.models=sorted(set(request.models)|{v for seq in d['models'].values() for v in (seq or [])})
    request.shapes=sorted(set(request.shapes)|set(t['shapes']))
    request.dynamic_domain|=t['dynamic_domain'];request.linear_periodic|=t['linear_periodic']
    request.rotational|=t.get('has_rotation',False)
    if t['cylindrical'] and request.cylindrical_deg is None:request.cylindrical_deg=t['angle_deg']
    result=evaluate(request,d['end_s'],sum(x.stat().st_size for x in files(p)))
    require(fp==fingerprint(p),'源发生变化')
    result.update(timeline=t,models=request.models,shapes=request.shapes,fingerprint=digest(fp),references=d['reference_flags'])
    if t.get('missing_mass'):result['conflicts'].append(dict(reason='控制器缺少质量 '+str(t['missing_mass']),source='GeometryGroups'))
    if request.dynamic_domain and t.get('controls'):result['conflicts'].append(dict(reason='动态域不支持受力控制器',source='GeometryGroups'))
    obs=t.get('observed',{})
    for row in result['requirements']:
        evidence={}
        for field in row['required']:
            owner='geometry' if field.startswith('geometry.') or field=='CoM' else 'particle'
            count=obs.get('field_counts',{}).get(field,0)
            total=obs.get('nonempty_object_frames',{}).get(owner,0)
            if count:evidence[field]=dict(present=count,nonempty=total,all_nonempty=count==total)
        row.update(observed=evidence,unconfirmed=sorted(set(row['required'])-set(k for k,d in evidence.items() if d['all_nonempty'])))
    result['warnings'].append('observed 仅核对已有非空对象帧的数据集形状，不能证明未来保存选项。未证实项另列，不以声明覆盖。')
    if not t['last_full']:result['warnings'].append('末帧非完整帧或未核实，不能据此续算')
    if d['frames']==1:result['warnings'].append('单帧不能验证轨迹、混匀时刻或稳定性')
    return result

def edem_size_distribution(particle:str,law:Literal['fixed','uniform','normal','lognormal'],unit:Literal['m','mm','μm','um'],
                           reference_diameter:float,lower:float,upper:float,center:float|None=None,spread:float|None=None,
                           bins:int=16,basis:Literal['radius','volume']='radius',sample_path:str='',sample_frame:int|None=None)->dict:
    """将指定直径的质量分布转换成用户定义离散表。正态传均值、标准差，对数正态传中位径、几何标准差。截断范围与基准直径同单位。"""
    from statistics import NormalDist
    require(particle.strip() and all(math.isfinite(x) and x>0 for x in (reference_diameter,lower,upper)),'基准与截断直径须为正')
    require(1<=bins<=500 and lower<=upper,'分级数量或边界不合法')
    params=dict(particle=particle,law=law,unit=unit,reference_diameter=reference_diameter,lower=lower,upper=upper,center=center,spread=spread,bins=bins,basis=basis)
    if law in ('fixed','uniform'):
        require(center is None and spread is None,'固定或均匀仅指定上下限')
    if law=='fixed':
        require(upper==lower,'固定粒径上下限应相同')
        diameters=[lower];retained=1.
        def quantile(p):return lower
    else:
        require(upper>lower and bins>=2,'需有宽度的区间及至少两级')
        if law=='uniform':
            retained=1.
            def quantile(p):return lower+(upper-lower)*p
        else:
            require(all(v is not None and math.isfinite(v) and v>0 for v in (center,spread)),'分布参数不完整或非正')
            log=law=='lognormal'
            require(not log or spread>1,'对数正态的几何标准差须大于 1')
            trans=math.log if log else lambda x:x
            model=NormalDist(trans(center),trans(spread))
            left=model.cdf(trans(lower));retained=model.cdf(trans(upper))-left
            require(retained>1e-10,'截断后有效质量过小')
            def quantile(p):
                x=model.inv_cdf(left+retained*p)
                return math.exp(x) if log else x
        diameters=[quantile((i+.5)/bins) for i in range(bins)]
    weights=[100./len(diameters)]*len(diameters)
    dist=Distribution(particle=particle,basis=basis,scales=[(d/reference_diameter)**(1 if basis=='radius' else 3) for d in diameters],mass_pct=weights)
    sample=None
    if sample_path:
        from .analytics import Query,extract,lines
        require(sample_frame is not None and sample_frame>=0,'请指定实际保存帧')
        folder,meta,_=extract(sample_path,Query(frame=sample_frame,names=[particle],columns=['scale','mass']))
        require(0<meta['rows']<=1000000,'粒径比较需要非空且不超过百万颗的帧')
        observed=[]
        for row in lines(folder/'data.jsonl'):
            require(row['scale'] and row['scale']>0 and row['mass'] and row['mass']>0,'样本粒径或质量未保存')
            observed.append((row['scale']*reference_diameter,row['mass']))
        observed.sort();total=math.fsum(v for _,v in observed)
        by={}
        for method in ('mass','number'):
            cumulative=0.;q={};denom=total if method=='mass' else len(observed)
            for value,weight in observed:
                cumulative+=weight if method=='mass' else 1.
                for k in (10,50,90):
                    if cumulative>=denom*k/100 and k not in q:q[k]=dict(diameter=value,error=value-quantile(k/100))
            by[method]={'D'+str(k):v for k,v in q.items()}
        sample=dict(frame=sample_frame,count=len(observed),mass_kg=total,quantiles=by,outside_truncation=sum(not lower<=x<=upper for x,_ in observed),
                    reference=str(folder/'manifest.json'),basis='按保存的线性 scale 和用户基准直径。当前帧存量不代表全部历史生成量，目标按质量定义。')
    else:require(sample_frame is None,'缺少样本工程')
    return dict(sample=sample,distribution=dist.model_dump(),input=params,representatives=convert(diameters,unit,'length'),retained_mass_fraction=retained,
                target_quantiles={f'D{i}':quantile(i/100) for i in (10,50,90)},quantile_unit=unit,actual_backend='截断质量分布等概率中点离散',
                warnings=['输出为可写的用户定义质量表。固定值也使用质量工厂。连续目标的分位点、离散表与实际生成的分布需分开核对。'])
