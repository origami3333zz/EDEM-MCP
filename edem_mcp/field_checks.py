"""破碎、起电与时空流场的输入审计。仅核对用户声明，不推断插件和模型参数。"""
import bisect,itertools,math
from typing import Literal
from pydantic import Field
from .configure import Item,Name,Vec,Box,check_box,unique
from .core import require
from .drives import Pos,Nonneg

class Family(Item):
    name:Name
    count:int=Field(gt=0)
    diameter_m:Pos
    single_mass_kg:Pos

class Tavares(Item):
    """Offline inputs from EDEM 2024 the_tavares_ufrj_breakage_model_r.htm.

    Basic physical bounds only. No defaults or native parameter conversion.
    """
    damage_gamma:float=Field(ge=0,allow_inf_nan=False)
    global_damping_pct:float=Field(ge=0,le=100,allow_inf_nan=False)
    global_damping_s:float=Field(ge=0,allow_inf_nan=False)
    e_inf_j_kg:float=Field(gt=0,allow_inf_nan=False)
    d0_mm:float=Field(gt=0,allow_inf_nan=False)
    phi:float=Field(allow_inf_nan=False)
    sigma_e:float=Field(ge=0,allow_inf_nan=False)
    a_pct:float=Field(ge=0,le=100,allow_inf_nan=False)
    b:float=Field(ge=0,allow_inf_nan=False)
    d_min_mm:float=Field(gt=0,allow_inf_nan=False)
    e_min_j:float=Field(ge=0,allow_inf_nan=False)
    ct:float=Field(ge=0,le=1,allow_inf_nan=False)
    truncation_ratio:float=Field(gt=0,allow_inf_nan=False)


class Breakage(Item):
    kind:Literal['breakage']
    parent:Name
    parent_mass_kg:Pos
    parent_diameter_m:Pos
    mass_tolerance_kg:Nonneg
    fragments:list[Family]=Field(min_length=1,max_length=10000)
    tavares:Tavares|None=None

def breakage(s):
    unique([s.parent]+[x.name for x in s.fragments])
    require(all(x.diameter_m<=s.parent_diameter_m for x in s.fragments),'子粒直径超过母粒')
    total=math.fsum(x.single_mass_kg*x.count for x in s.fragments)
    count=sum(x.count for x in s.fragments)
    require(math.isfinite(total) and total>0 and count>=2,'碎片总质量或总数无效')
    residual=s.parent_mass_kg-total
    cumulative=0.;cumulative_count=0;cuts={};by_number={}
    rows=[]
    for x in sorted(s.fragments,key=lambda x:x.diameter_m):
        m=x.count*x.single_mass_kg
        cumulative+=m
        cumulative_count+=x.count
        for percent in (10,50,90):
            if cumulative_count*100>=percent*count:by_number.setdefault('D%d_m'%percent,x.diameter_m)
            if cumulative>=percent*total/100:cuts.setdefault('D%d_m'%percent,x.diameter_m)
        rows.append(dict(family=x.name,diameter_m=x.diameter_m,count=x.count,mass_kg=m,
                         number_fraction=x.count/count,cumulative_number_fraction=cumulative_count/count,mass_fraction=m/total,cumulative_mass_fraction=cumulative/total))
    report=dict(fragment_count=count,mass_percentiles=cuts,number_percentiles=by_number,fragments_kg=total,unaccounted_kg=residual,
                     within_tolerance=abs(residual)<=s.mass_tolerance_kg,
                     basis='单位母粒、单次破碎。质量分位径按累计质量首次达到阈值取离散粒径，粒径按用户定义，未拟合或写入 Tavares。')
    if s.tavares is not None:
        params=s.tavares
        report['tavares']=dict(parameters=params.model_dump(),native_written=False,
            native_verified=False,scope='仅检查声明参数的单位和基本范围，不预测碎片分布',
            parent_below_minimum=s.parent_diameter_m<params.d_min_mm/1000)
    return rows,report

class Electrical(Item):
    material:Name
    work_function_eV:Pos
    relative_permittivity:Pos
    initial_charge_C:float
    source:str=Field(min_length=1)

class Charge(Item):
    kind:Literal['charge']
    required_materials:list[Name]=Field(min_length=1,max_length=256)
    properties:list[Electrical]=Field(min_length=1,max_length=256)

def charge(s):
    unique(s.required_materials)
    unique([x.material for x in s.properties])
    require(all(x.source.strip() and x.material in s.required_materials for x in s.properties),'属性来源为空或材料不在目标范围')
    props={x.material:x for x in s.properties}
    rows=[dict(material=k,present=k in props,work_function_J=props[k].work_function_eV*1.602176634e-19 if k in props else None,
               relative_permittivity=props[k].relative_permittivity if k in props else None,
               initial_charge_C=props[k].initial_charge_C if k in props else None) for k in s.required_materials]
    return rows,dict(missing_materials=sorted(set(s.required_materials)-props.keys()),
                     basis='仅检查指定材料属性。每个对象的初始电荷允许有符号，未假定接触起电量。')

class Node(Item):
    time_s:Nonneg
    position_m:Vec
    velocity_m_s:Vec

class FieldAudit(Item):
    kind:Literal['flow_field']
    tetrahedra:list[list[int]]|None=Field(default=None,min_length=1,max_length=50000)
    frame:Literal['world']
    domain_m:Box
    times_s:list[Nonneg]=Field(min_length=1,max_length=10000)
    max_gap_s:Pos
    probes_m:list[Vec]=Field(default=[],max_length=256)
    points:list[Node]=Field(min_length=1,max_length=30000)

def _gap_ok(lo,hi,limit):
    if lo is None or hi is None:return False
    return hi-lo<=limit+min(2*math.ulp(hi),limit*1e-9)


def flow_field(s):
    check_box(s.domain_m)
    require(all(t<u for t,u in itertools.pairwise(s.times_s)),'请求时刻须严格递增')
    grids={}
    for p in s.points:
        g=grids.setdefault(p.time_s,set())
        key=tuple(p.position_m)
        require(key not in g,'时空节点重复')
        g.add(key)
    ts=sorted(grids)
    template=grids[ts[0]]
    require(all(g==template for g in grids.values()),'每个时刻须具有相同的空间网格')
    if s.tetrahedra:return tetra_field(s,ts,template)
    axes=[sorted(set(a)) for a in zip(*template)]
    require(min(map(len,axes))>=2 and math.prod(map(len,axes))==len(template),'只支持完整的三维直角网格')
    covered=all(a[0]<=lo and a[-1]>=hi for a,lo,hi in zip(axes,*s.domain_m))
    require(len(s.probes_m)*len(s.times_s)<=100000,'探针请求超限')
    data={(p.time_s,tuple(p.position_m)):p.velocity_m_s for p in s.points}
    def interpolate(t,point):
        choices=[]
        for ax,x in zip(axes,point):
            require(ax[0]<=x<=ax[-1],'探针越出场网格')
            i=max(1,bisect.bisect_left(ax,x));weight=(x-ax[i-1])/(ax[i]-ax[i-1])
            choices.append([(ax[i-1],1-weight),(ax[i],weight)])
        out=[0.,0.,0.]
        for triple in itertools.product(*choices):
            pos,weights=zip(*triple);velocity=data[t,pos]
            for j,v in enumerate(velocity):out[j]+=math.prod(weights)*v
        return out
    rows=[]
    for t in s.times_s:
        i=bisect.bisect_left(ts,t)
        exact=i<len(ts) and ts[i]==t
        lo=t if exact else ts[i-1] if i else None
        hi=ts[i] if i<len(ts) else None
        ready=_gap_ok(lo,hi,s.max_gap_s)
        velocities=None
        if ready and s.probes_m:
            k=0. if exact else (t-lo)/(hi-lo)
            velocities=[[(1-k)*a+k*b for a,b in zip(interpolate(lo,p),interpolate(hi,p))] for p in s.probes_m]
        rows.append(dict(probe_velocity_m_s=velocities,t_s=t,left_s=lo,right_s=hi,exact=exact,covered=ready and covered,
                         right_weight=(0. if exact else (t-lo)/(hi-lo)) if ready else None))
    return rows,dict(domain_covered=covered,grid_shape=list(map(len,axes)),bounds_m=[[a[0] for a in axes],[a[-1] for a in axes]],
                     max_speed_m_s=max(math.hypot(*p.velocity_m_s) for p in s.points),
                     unmapped=sum(not r['covered'] for r in rows),basis='非等距直角网格三线性空间插值及线性时间映射，不外推，不代表已导入原生流场。')

def tetra_field(s,ts,template):
    """按首时刻出现次序编号；其他时刻按坐标匹配。无单元覆盖处保留空值。"""
    import numpy as np
    nodes=[tuple(p.position_m) for p in s.points if p.time_s==ts[0]]
    xyz=np.asarray(nodes)
    cells=s.tetrahedra
    require(len(s.times_s)*len(s.probes_m)<=100000 and len(cells)*len(s.probes_m)<=1000000,'探针或单元预算超限')
    require(len(nodes)==len(template) and len({tuple(sorted(c)) for c in cells})==len(cells),'四面体重复')
    require(s.probes_m and all(len(c)==len(set(c))==4 and min(c)>=0 and max(c)<len(nodes) for c in cells),'须给出探针和不重复的四个合法顶点编号')
    t=np.asarray(cells)
    mats=xyz[t[:,1:]]-xyz[t[:,0,None]]
    require(np.all(np.linalg.cond(mats)<1e10),'退化或病态四面体')
    inv=np.linalg.inv(mats)
    samples={p.time_s:{} for p in s.points}
    for p in s.points:samples[p.time_s][tuple(p.position_m)]=p.velocity_m_s
    lut=[]
    for point in s.probes_m:
        w=np.einsum('ij,ijk->ik',np.asarray(point)-xyz[t[:,0]],inv)
        w=np.column_stack([1-w.sum(axis=1),w])
        inside=np.flatnonzero(w.min(axis=1)>=-1e-11)
        if not len(inside):
            lut.append(None);continue
        i=int(inside[0])
        def support(j):return {int(k):float(q) for k,q in zip(t[j],w[j]) if q>1e-11}
        a=support(i)
        for j in inside[1:]:
            b=support(j)
            require(a.keys()==b.keys() and all(abs(a[k]-b[k])<1e-9 for k in a),'探针位于重叠或不相容的单元中')
        lut.append((i,t[i],w[i]))
    def interp(time,inds,bary):
        return bary@np.asarray([samples[time][nodes[idx]] for idx in inds])
    rows=[]
    for tm in s.times_s:
        j=bisect.bisect_left(ts,tm)
        exact=j<len(ts) and ts[j]==tm
        lo=tm if exact else ts[j-1] if j else None
        hi=ts[j] if j<len(ts) else None
        ready=_gap_ok(lo,hi,s.max_gap_s)
        f=(0. if exact else (tm-lo)/(hi-lo)) if ready else None
        values=[]
        for item in lut:
            if item is None or not ready:values.append(None);continue
            _,inds,bary=item
            values.append(((1-f)*interp(lo,inds,bary)+f*interp(hi,inds,bary)).tolist())
        rows.append(dict(t_s=tm,left_s=lo,right_s=hi,exact=exact,covered=ready and bool(values) and all(v is not None for v in values),
                        right_weight=f,probe_velocity_m_s=values))
    return rows,dict(domain_covered=None,unmapped=sum(not r['covered'] for r in rows),nodes=len(nodes),elements=len(cells),
        probe_cells=[z[0] if z else None for z in lut],outside_domain=[i for i,x in enumerate(s.probes_m)
            if not all(lo<=v<=hi for lo,v,hi in zip(s.domain_m[0],x,s.domain_m[1]))],
        max_speed_m_s=max(math.hypot(*p.velocity_m_s) for p in s.points),
        basis='首时刻节点按输入顺序从 0 编号。四面体重心插值与时间线性插值，不外推。只验探针覆盖，不证明全域填满。')

