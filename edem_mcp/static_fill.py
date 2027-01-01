"""以明确种子在空盒内布置初始单球，写入走既有 EDEMpy 颗粒实例事务。"""
from collections import defaultdict
from typing import Literal
from statistics import NormalDist
from pydantic import Field
import itertools,math
import numpy as np
from .configure import Item,Box,Name,Vec,check_box
from .core import require,digest

class StaticFill(Item):
    particle:Name
    box_m:Box
    count:int=Field(ge=1,le=5000)
    attempts_per_particle:int=Field(ge=1,le=5000,default=200)
    seed:int=Field(ge=0,le=4294967295)
    velocity_m_s:Vec
    omega_rad_s:Vec
    family:Literal['Fixed','Random','Normal','Lognormal']
    min_scale:float=Field(gt=0)
    max_scale:float=Field(gt=0)
    location:float|None=None
    deviation:float|None=Field(default=None,gt=0)

def scales(r,rng):
    lo,hi=r.min_scale,r.max_scale
    require((r.family=='Fixed' and lo==hi) or (r.family!='Fixed' and lo<hi),'缩放范围与分布不符')
    if r.family in ('Fixed','Random'):
        require(r.location is None and r.deviation is None,'固定和均匀分布不接受额外参数')
        return [lo]*r.count if lo==hi else rng.uniform(lo,hi,r.count).tolist()
    require(r.location is not None and r.deviation is not None,'正态参数缺失，对数正态参数按自然对数')
    norm=NormalDist(r.location,r.deviation)
    log=r.family=='Lognormal'
    a,b=(norm.cdf(math.log(x) if log else x) for x in (lo,hi))
    require(b-a>1e-12,'截断概率不足')
    out=[]
    for u in rng.uniform(a,b,r.count):
        x=norm.inv_cdf(min(math.nextafter(1.,0.),max(math.nextafter(0.,1.),float(u))))
        v=math.exp(x) if log else x
        require(lo<=v<=hi,'反函数精度不足，调整截断区间')
        out.append(v)
    return out

def generate(r,spec,snapshot):
    from .engineering import Instances
    check_box(r.box_m)
    require(r.count*r.attempts_per_particle<=1000000,'总尝试次数预算超过一百万')
    require(not snapshot['parts'] and not snapshot['shapes'] and not snapshot['factories'] and
            not snapshot['dynamic_domain'] and not snapshot['cylindrical'] and not any(snapshot['periodic'].values()) and
            not any(spec.periodic.values()) and not any([spec.instances,spec.packing,spec.inlets,spec.contours,spec.boxes,spec.factories]),
            '静态生成只支持无既有粒型、几何和周期设置的空域，避免未核实壁面与实例相交')
    domain=np.asarray((spec.base.domain_m if spec.base else None) or snapshot['domain_m'])
    low,high=np.asarray(r.box_m)
    require(np.all(low>=domain[0]) and np.all(high<=domain[1]),'静态区域越域')
    proto=next((x for x in spec.particles if x.name==r.particle),None)
    require(proto and proto.shape=='multisphere' and len(proto.spheres)==1 and not any(proto.spheres[0].center_m),'静态生成仅支持指定的居中单球')
    ball=proto.spheres[0];base=ball.contact_m or ball.radius_m
    rng=np.random.Generator(np.random.PCG64(r.seed))
    values=scales(r,rng)
    radius=base*max(values)
    require(math.isfinite(radius) and radius>0 and np.all(high-low>=2*radius),'单球接触包络大于区域')
    cells=defaultdict(list);positions=[None]*r.count;attempts=checks=0
    # 所有半径先抽取，再按从大到小投放。无可行位置时不丢弃难放的大颗粒。
    for i in sorted(range(r.count),key=values.__getitem__,reverse=True):
        size=values[i]*base
        for _ in range(r.attempts_per_particle):
            attempts+=1;point=rng.uniform(low+size,high-size)
            key=tuple(math.floor(x/(2*radius)) for x in point-low)
            clear=True
            for delta in itertools.product((-1,0,1),repeat=3):
                near=tuple(a+b for a,b in zip(key,delta))
                for other,limit in cells.get(near,()):
                    checks+=1
                    require(checks<=3000000,'局部搜索比较量超出预算')
                    if math.dist(other,point)<limit+size:clear=False;break
                if not clear:break
            if clear:
                positions[i]=point.tolist();cells[key].append((point,size));break
        else:raise ValueError('静态布置达到尝试上限，未生成任何工程。请减小数量或放宽区域')
    instance=Instances(particle=r.particle,positions=positions,velocities=[r.velocity_m_s]*r.count,
        ang_velocities=[r.omega_rad_s]*r.count,orientations=[[1.,0.,0.,0.]]*r.count,scales=values)
    spec=spec.model_copy(deep=True)
    spec.instances=[instance]
    report=dict(parameters=r.model_dump(),generator='NumPy PCG64',numpy=np.__version__,attempts=attempts,comparison_count=checks,
        sample_sha256=digest(instance.model_dump()),actual_range=[min(values),max(values)],count=len(values),
        mean_scale=math.fsum(values)/r.count,native_factory=False,native_distribution=False,
        basis='以数量权重一次抽样，使用接触半径排斥。姿态为单位四元数。仅写时刻零的实例，无原生工厂、持续生成或求解。')
    return spec,report

