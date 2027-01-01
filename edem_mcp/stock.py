"""从已核对全帧提取存量、投料观测、中心轨迹和场内停留。"""
import math,itertools
from typing import Literal
from statistics import NormalDist
import numpy as np
from pydantic import Field
from .core import require,bridge,digest,source,fingerprint
from .configure import Item,Vec,Box,check_box
from .analytics import Query,extract,lines,unit
from .drives import Pos,Nonneg

class Zone(Item):
    name:str=Field(min_length=1)
    kind:Literal['box','sphere','cylinder']
    center_m:Vec
    size_m:Vec|None=None
    radius_m:Pos|None=None
    axis:Vec|None=None
    length_m:Pos|None=None
    particle:str=''

def crossing(z,p,q):
    """相邻帧直线段在静止体内的参数长度，含边界。"""
    a=np.subtract(p,z.center_m);b=np.subtract(q,p)
    lo=0.;hi=1.
    def slab(x,d,r):
        nonlocal lo,hi
        if d==0:
            if abs(x)>r:hi=-1.
        else:
            left,right=sorted(((-r-x)/d,(r-x)/d))
            lo=max(lo,left);hi=min(hi,right)
    if z.kind=='box':
        for x,d,r in zip(a,b,z.size_m):slab(x,d,r/2)
    else:
        if z.axis:
            u=unit(z.axis);h=a@u;v=b@u
            slab(h,v,z.length_m/2)
            a=a-h*u;b=b-v*u
        length=math.hypot(*b)
        if length==0:
            if math.hypot(*a)>z.radius_m:return None
        else:
            direction=b/length
            center=-float(a@direction)
            distance=math.hypot(*(a+center*direction))
            if distance>=z.radius_m:return None
            half=math.sqrt(z.radius_m-distance)*math.sqrt(z.radius_m+distance)
            lo=max(lo,(center-half)/length);hi=min(hi,(center+half)/length)
    return (float(lo),float(hi)) if hi>lo else None

def fraction(z,p,q):
    seg=crossing(z,p,q)
    return seg[1]-seg[0] if seg else 0.

def exposure(records,zone,particle,key,prev,pos,start,end):
    row=records.setdefault((zone.name,particle,key),dict(zone=zone.name,particle=particle,id=key,inside_s=0.,
        observed_s=0.,entries=0,exits=0,intervals=0,first_inside_s=None,last_inside_s=None,first_observed_s=start,last_observed_s=None,gaps=0))
    if row['last_observed_s'] is not None and start!=row['last_observed_s']:row['gaps']+=1
    row['observed_s']+=end-start
    row['last_observed_s']=end
    hit=crossing(zone,prev,pos)
    if hit is None:return
    a,b=hit
    t0=start+a*(end-start) if a else start
    t1=start+b*(end-start) if b!=1 else end
    row['inside_s']+=t1-t0
    if row['last_inside_s']!=t0:row['intervals']+=1
    if row['first_inside_s'] is None:row['first_inside_s']=t0
    row['last_inside_s']=t1
    row['entries']+=int(a>0)
    row['exits']+=int(b<1)

def counters(before,after,observed,dt):
    # 不把未读到的工厂计数或计数回退当成零。汇总不能证明单个颗粒来源。
    require(type(dt) in (int,float) and math.isfinite(dt) and dt>0,'工厂统计时间窗须为有限正秒数')
    require(type(observed) is int and observed>=0,'可见出生数应为非负整数')
    diff={};unknown={};rates={}
    def rate(count):
        if count is None:return None
        value=count/dt
        require(math.isfinite(value),'工厂产率超出可表示范围')
        return value
    for k in sorted(set(before)|set(after)):
        a,b=before.get(k),after.get(k)
        if a is None or b is None:unknown[k]='missing_counter'
        elif type(a) is not int or type(b) is not int or min(a,b)<0:unknown[k]='invalid_counter'
        elif b<a:unknown[k]='counter_decreased'
        diff[k]=None if k in unknown else b-a
        rates[k]=rate(diff[k])
    total=sum(diff.values()) if diff and None not in diff.values() else None
    return dict(factory_delta=diff,recorded_births=total,recorded_rate_s=rate(total),
                interval_s=dt,factory_rates_per_s=rates,unconfirmed_factories=unknown,
                observed_births=observed,difference=None if total is None else total-observed)


class Distribution(Item):
    particle:str
    family:Literal['Random','Normal','Lognormal']
    low:Pos
    high:Pos
    location:float|None=None
    deviation:Pos|None=None
    weighting:Literal['number','mass']

def compare(scales,s):
    require(s.high>s.low and bool(scales),'需要非空样本和有效截断区间')
    if s.family=='Random':
        require(s.location is None and s.deviation is None,'均匀分布只需上下界')
        cdf=lambda x:x
    else:
        require(s.location is not None and s.deviation is not None,'正态需位置与尺度，对数正态按自然对数输入')
        normal=NormalDist(s.location,s.deviation)
        cdf=lambda x:normal.cdf(math.log(x) if s.family=='Lognormal' else x)
    a=cdf(s.low);b=cdf(s.high)
    require(b>a,'截断后概率不足')
    weights={}
    raw=[r['mass'] if s.weighting=='mass' else 1 for r in scales]
    require(all(type(v) in (int,float) and math.isfinite(v) and v>0
                for r,w in zip(scales,raw) for v in (r['scale'],w)),'缺少有限正缩放或权重')
    largest=max(raw)
    normalized=[w/largest for w in raw]
    for r,w in zip(scales,normalized):
        weights[r['scale']]=weights.get(r['scale'],0.)+w
    total=sum(weights.values());cum=error=0.
    for x,w in sorted(weights.items()):
        target=min(1.,max(0.,(cdf(x)-a)/(b-a)))
        error=max(error,abs(target-cum),abs(target-cum-w/total));cum+=w/total
    avg=math.fsum(k*(w/total) for k,w in weights.items())
    return dict(particle=s.particle,n=len(scales),weighting=s.weighting,weighted_cdf_max_error=error,
                distinct_scales=len(weights),mean_scale=avg,std_scale=math.hypot(*(math.sqrt(w/total)*(k-avg) for k,w in weights.items())),
                effective_n=1/math.fsum((w/total)**2 for w in normalized),
                outside=sum(not s.low<=r['scale']<=s.high for r in scales),observed_range=[min(weights),max(weights)])

class Stock(Item):
    kind:Literal['inventory']
    frame:int|None=Field(default=None,ge=0,description='单帧几何与能量检查，不计算跨帧通量、创建、停留或收支')
    path:str
    start_s:Nonneg=0.
    end_s:Nonneg|None=None
    zones:list[Zone]=Field(default=[],max_length=12)
    expected:list[Distribution]=Field(default=[],max_length=12)
    packing_box_m:Box|None=None
    packing_periodic_axes:list[Literal['x','y','z']]=Field(default=[],max_length=3,description='显式假设选区按指定轴周期重复，仅用于独立体积分数和重叠分析，不改动工程边界')
    residence_max_gap_s:Pos|None=None
    packing_resolution:int=Field(default=0,ge=0,le=256)
    energy_origin_m:Vec|None=None
    delay_s:Nonneg=0
    cycles:int=Field(default=1,ge=1,le=100)
    period_s:Pos|None=None
    mass_terms_kg:dict[str,float]={}
    momentum_terms_Ns:dict[str,Vec]={}
    energy_terms_J:dict[str,float]={}

def trajectory_gap(a,b,dt,gap,domain,axes):
    # 无周回计数时，大跨度弦既可能代表穿越也可能是回绕，禁止穿过整个域虚增停留。
    if gap is not None and dt>gap+4*math.ulp(gap):return 'sampling'
    if any(abs(b[i]-a[i])>=(domain[1][i]-domain[0][i])/2 for i in axes):return 'periodic'
    return None

def arrival_stats(born):
    out=[]
    for name in sorted(set(x['type'] for x in born)):
        group=[x for x in born if x['type']==name]
        result=dict(particle=name,count=len(group),first_created_s=min(x['created_s'] for x in group),
                    last_created_s=max(x['created_s'] for x in group),max_observation_delay_s=max(x['observed_s']-x['created_s'] for x in group))
        for k in ('scale','mass','velocity_m_s','omega_rad_s'):
            values=[x[k] for x in group if x[k] is not None]
            array=np.asarray(values,float)
            result[k]=dict(observed=len(values),missing=len(group)-len(values),minimum=array.min(0).tolist() if values else None,
                maximum=array.max(0).tolist() if values else None,mean=array.mean(0).tolist() if values else None,
                std_population=array.std(0).tolist() if values else None)
        q=[x['orientation'] for x in group if x['orientation'] is not None and len(x['orientation'])==4 and abs(math.hypot(*x['orientation'])-1)<1e-6]
        # qqᵀ 不受四元数整体符号影响。只报告离散性，不据此宣称方向分布均匀。
        result['orientation_valid_count']=len(q)
        result['orientation_scatter_eigenvalues']=np.linalg.eigvalsh(np.asarray(q).T@q/len(q)).tolist() if q else None
        out.append(result)
    return out

def _creation_schedule(born,s,times,fp):
    require(len(born)*s.cycles<=100000,'回放计划超过预算')
    period=s.period_s or times[-1]-times[0]
    ordered=sorted(born,key=lambda x:x['created_s'])
    result=[]
    previous=None
    for i in range(s.cycles):
        for r in ordered:
            t=r['created_s']
            require(times[0]<t<=r['observed_s']<=times[-1],'创建时刻或首次观测越界')
            offset=s.delay_s+i*period+(t-times[0])
            require(math.isfinite(offset) and offset>s.delay_s,'回放延时溢出或精度不足')
            if previous is not None and previous!=(i,t):
                require(offset>result[-1]['offset_s'],'回放时刻重叠或精度不足')
            previous=i,t
            result.append(dict(cycle=i,type=r['type'],id=r['id'],source_time_s=t,source_sha256=fp,
                first_observed_s=r['observed_s'],observation_lag_s=r['observed_s']-t,
                mass_kg=r['mass'],scale=r['scale'],offset_s=offset))
    return result


def inventory(s):
    from .research import Balance,balance
    require(len(set(z.name for z in s.zones))==len(s.zones),'传感区重名')
    for z in s.zones:
        require(bool(z.size_m)==(z.kind=='box') and bool(z.radius_m)==(z.kind!='box') and bool(z.axis)==bool(z.length_m)==(z.kind=='cylinder'),'区域参数不符')
        if z.axis:unit(z.axis)
        if z.size_m:require(min(z.size_m)>0,'盒体尺寸必须为正')
    if s.packing_box_m:check_box(s.packing_box_m)
    if s.packing_resolution:require(s.packing_box_m is not None and s.packing_resolution>=4,'填充核对需盒体和至少 4 格')
    p=source(s.path);fp=digest(fingerprint(p));meta=bridge('timeline',p,timeout=480)
    require(meta['frames']==meta['full_count'] and not meta['invalid'],'需全量已核查帧')
    require(not s.packing_periodic_axes or s.packing_resolution and len(set(s.packing_periodic_axes))==len(s.packing_periodic_axes),'周期方向不得重复，必须提供 packing_resolution')
    require(not s.residence_max_gap_s or s.zones,'停留时间间隔限制需要分析区')
    detail=s.packing_resolution or s.energy_origin_m is not None
    axis_ids=[];domain=None;skipped=dict(periodic=0,sampling=0)
    if s.zones and meta['linear_periodic']:
        ref=bridge('snapshot',p,timeout=240)
        domain=ref['domain_m'];axis_ids=[i for i,k in enumerate('xyz') if ref['periodic'][k]]
        require(axis_ids and not meta['dynamic_domain'],'无法核实固定周期长度')
    require(not s.zones or not meta['cylindrical'],'当前不支持圆柱周期跨界线段，请按展开后的轨迹另验')
    if detail:
        from .packing import stored_properties
        snapshot=bridge('snapshot',p,timeout=240)
    single=s.frame is not None
    if single:
        require(s.frame<meta['frames'] and not (s.start_s or s.end_s is not None or s.period_s or s.delay_s or s.cycles!=1
            or s.zones or s.expected or s.energy_terms_J or s.mass_terms_kg or s.momentum_terms_Ns),'单帧核对与时间窗、投料、停留和收支互斥')
    q=Query(frame=s.frame,start_s=s.start_s,end_s=s.end_s,columns=['position','velocity','scale','mass','volume','created','orientation','omega'])
    src,m,_=extract(s.path,q)
    require(m['fingerprint']==fp and (m['frames']==1 if single else m['frames']>=2) and m['rows'] and m['rows']*max(1,len(s.zones))<=3000000,'请选择非空单帧，或至少两帧且有颗粒的时间窗，并核对预算')
    if detail:require(m['frames']<=128 and m['rows']<=25000 and m['frames']*s.packing_resolution**2<=600000,'逐帧几何计算超出预算')
    times=m['times'];window=times[-1]-times[0]
    require(single or window>0 and (s.cycles==1 or s.period_s and s.period_s>=window),'回放周期不能短于观测窗')
    groups=iter(itertools.groupby(lines(src/'data.jsonl'),key=lambda r:r['time_s']));g=next(groups,None)
    previous={};arrivals=[];seen=set();duration={};rows=[];missing=m['missing_fields']
    require(len(m['balance'])==len(times),'工厂帧索引不完整')
    for i,(t,factory) in enumerate(zip(times,m['balance'])):
        current={};begin=len(arrivals)
        require(t==factory['time_s'] and (not i or t>times[i-1]),'帧次序无效')
        if g and g[0]==t:
            for r in g[1]:
                k=r['type'],r['id'];require(k not in current,'重复颗粒')
                current[k]=r
                if i and k not in seen:
                    created=r['created']
                    arrivals.append(dict(type=k[0],id=k[1],observed_s=t,created_s=created,
                        within_interval=created is not None and times[i-1]<created<=t,mass=r['mass'],scale=r['scale'],
                        velocity_m_s=r['velocity'],omega_rad_s=r['omega'],orientation=r['orientation'],position_m=r['position']))
                seen.add(k)
                if k in previous and s.zones:
                    prev=previous[k]['position'];pos=r['position']
                    require(prev is not None and pos is not None,'缺少位置')
                    gap=trajectory_gap(prev,pos,t-times[i-1],s.residence_max_gap_s,domain,axis_ids)
                    if gap:
                        skipped[gap]+=1
                        continue
                    for z in s.zones:
                        if z.particle and z.particle!=k[0]:continue
                        require(previous[k]['position'] is not None and r['position'] is not None,'缺少位置')
                        exposure(duration,z,*k,previous[k]['position'],r['position'],times[i-1],t)
            g=next(groups,None)
        particles=list(current.values())
        mass=math.fsum(x['mass'] for x in particles) if all(x['mass'] is not None for x in particles) else None
        momentum=energy=packing=None
        if mass is not None and all(x['velocity'] is not None for x in particles):
            momentum=[math.fsum(x['mass']*x['velocity'][j] for x in particles) for j in range(3)]
            energy=math.fsum(.5*x['mass']*sum(u*u for u in x['velocity']) for x in particles)
        if s.packing_box_m and all(x['volume'] is not None and x['position'] is not None for x in particles):
            low,high=np.asarray(s.packing_box_m)
            packing=float(sum(x['volume'] for x in particles if np.all(x['position']>=low) and np.all(x['position']<=high))/np.prod(high-low))
        rows.append(dict(time_s=t,frame=factory['frame'],count=len(particles),mass_kg=mass,momentum_Ns=momentum,energy_J=energy,
            center_volume_fraction=packing,newly_visible=len(current.keys()-previous.keys()) if i else None,
            absent=len(previous.keys()-current.keys()) if i else None,removed=factory['removed'],factory_counts=factory['factory_counts']))
        if i:
            rows[-1]['production']=counters(rows[-2]['factory_counts'],factory['factory_counts'],
                sum(x['within_interval'] for x in arrivals[begin:]),t-times[i-1])
        else:rows[-1]['production']=None
        if detail:
            rows[-1].update(stored_properties(particles,snapshot,s.energy_origin_m,s.packing_box_m,s.packing_resolution,s.packing_periodic_axes))
            if s.energy_origin_m is not None:
                values=[rows[-1][key] for key in ('energy_J','potential_J','rotational_J')]
                rows[-1]['mechanical_J']=math.fsum(values) if None not in values else None
        if i:
            diff={}
            for field in ('mass_kg','momentum_Ns','energy_J','mechanical_J','angular_momentum_kg_m2_s'):
                before,after=rows[-2].get(field),rows[-1].get(field)
                diff[field]=np.subtract(after,before).tolist() if before is not None and after is not None else None
            visible=[x['mass'] for x in arrivals[begin:] if x['within_interval']]
            diff['new_visible_kg']=math.fsum(visible) if None not in visible else None
            diff['unattributed_kg']=diff['mass_kg']-diff['new_visible_kg'] if None not in [diff['mass_kg'],diff['new_visible_kg']] else None
            rows[-1]['change']=diff
        else:rows[-1]['change']=None
        previous=current
    require(g is None and fp==digest(fingerprint(p)),'源文件或时序变化')
    values={}
    for key,terms in [('mass_kg',s.mass_terms_kg),('momentum_Ns',s.momentum_terms_Ns),('energy_J',s.energy_terms_J)]:
        require(not terms.keys()&{'initial','final'},'不可覆盖存盘端点')
        values[key]=dict(terms)
        for label,r in [('initial',rows[0]),('final',rows[-1])]:
            if r[key] is not None:values[key][label]=r[key]
    if single:b,info=None,dict(basis='只核对一帧，不能推断时间窗收支或颗粒生成')
    else:b,info=balance(Balance(kind='balance',boundary='全域颗粒，能量仅平动动能',start_s=times[0],end_s=times[-1],**values))
    born=[r for r in arrivals if r['within_interval']]
    replay=_creation_schedule(born,s,times,fp)
    require(fp==digest(fingerprint(p)),'计算后源文件已变化')
    return rows,dict(sha256=fp,missing=missing,arrival_statistics=arrival_stats(born),
        residence_exclusions=skipped,residence_periodic_axes=['xyz'[j] for j in axis_ids],
        change_basis='各相邻保存时刻的存量变化，扣除有创建时间证据的首次可见质量。未归因差值可能含未保存的创建、删除、破碎或越域。角动量参考点与势能零点相同，未作外力闭合。',
        
        extra_basis='clipped_union 使用完整多球姿态和物理半径，选区周期轴为显式假设，不代表原生设置。势能以 energy_origin_m 为零点，转动能按实存各向同性主惯量及五次缩放计算。机械能不含接触储能和耗散，balance 仍仅平动。' if detail else None,balance=b,control=info,first_seen=arrivals,replay=replay,
        observed_births=None if single else len(born),observed_birth_rate_s=None if single else len(born)/window,observed_mass_kg=sum(x['mass'] for x in born) if born and all(x['mass'] is not None for x in born) else None,
        distribution=[compare([x for x in born if x['type']==spec.particle],spec) for spec in s.expected],
        residence=list(duration.values()),
        observations='entries/exits 只计相邻帧连线内部穿越。排除超出指定间隔或周期轴位移达到半周期的相邻记录。短于半周期的位移仍不能排除多次回绕。不推断观测端点及缺帧期间的穿越。production 仅比较已读工厂计数增量与可见创建记录，不反推来源。',
        basis='静止区域、连续帧中心直线插值。体积分数按中心归属，不裁切边界或扣除重叠。初见速度和姿态可能已改变。出生只取区间内有创建时间且首次可见的颗粒，不能代替工厂历史。未记录通量未知。')
