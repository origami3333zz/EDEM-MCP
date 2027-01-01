"""控制器单独受载的离线响应。无颗粒反馈模型，无联机端点。"""
import math,itertools
from typing import Literal
import numpy as np
from .motion import from_record,formula,equations,direction
from .timeline import rotation
from .configure import Vec
from .core import source,fingerprint,bridge,write,sha,require
from .analytics import output,table

def integrate(m,r,gravity,times,feedback,inertia,damping,dt,arm):
    torque=bool(m.torque);q=m.torque or m.force
    mass=r['mass_kg']
    require(mass and mass>0,'缺少存盘质量')
    g=np.asarray(gravity,float)*mass if q.gravity else np.zeros(3)
    require(g.shape==(3,) and np.isfinite(g).all(),'缺少有效重力向量')
    if torque:
        require(q.constrained and not m.body and inertia and 0<inertia<math.inf,'需要固定约束轴和明确的绕轴有效惯量')
        require(damping is None,'力矩直接使用存盘阻尼')
        u=direction(m);A=np.array([u]);divisor=inertia;cap=q.speed_cap_rad_s
        v=A@q.initial_rad_s;drag=q.damping_per_s
        need_arm=math.hypot(*np.cross(u,g))>1e-14
        require(not need_arm or arm is not None,'重力产生轴矩，请给出作用点至质心的初始世界系向量')
        lever=np.asarray(arm if arm is not None else [0.,0.,0.])
        def load(x):return np.cross(rotation(u,x[0])@lever,g) if need_arm else np.zeros(3)
    else:
        require(inertia is None and arm is None,'平移不接受惯量和力臂')
        A=np.asarray(q.axes or np.eye(3));divisor=mass;cap=q.speed_cap_m_s
        v=A@q.initial_m_s;drag=damping or 0.
        def load(x):return g
    require(0<=drag<math.inf,'阻尼须为非负有限值')
    x=np.zeros_like(v);f=[formula(s) for s in equations(m)]
    def applied(t):return np.array([fn(t) for fn in f])
    rows=[];steps=0
    def record(t,external,clipped,stopped):
        cmd=applied(t);net=cmd+external+load(x)
        rate=(A@net)/divisor-drag*v
        row=dict(time_s=t,command=cmd.tolist(),external=external.tolist(),unconstrained_load=net.tolist(),
                 speed_limited_in_interval=clipped,travel_limited_in_interval=stopped)
        if torque:row.update(omega_rad_s=float(v[0]),rpm=float(v[0])*30/math.pi,angle_rad=float(x[0]),free_alpha_rad_s2=float(rate[0]))
        else:row.update(velocity_m_s=(A.T@v).tolist(),offset_m=(A.T@x).tolist(),free_accel_m_s2=(A.T@rate).tolist())
        rows.append(row)
    record(times[0],feedback[0],False,False)
    for k,(a,b) in enumerate(itertools.pairwise(times)):
        n=math.ceil((b-a)/dt);steps+=n;h=(b-a)/n
        require(steps<=100000,'内部步数超过 100000，请分段或调整步幅')
        gain=-math.expm1(-drag*h)/drag if drag else h
        clipped=stopped=False
        for j in range(n):
            ratio=(j+.5)/n;t=a+(j+.5)*h
            external=feedback[k]*(1-ratio)+feedback[k+1]*ratio
            acc=(A@(applied(t)+external+load(x+.5*h*v)))/divisor
            nxt=math.exp(-drag*h)*v+gain*acc
            speed=math.hypot(*nxt)
            if cap and speed>cap:nxt*=cap/speed;clipped=True
            x=x+.5*(v+nxt)*h;v=nxt
            if torque and q.limits_rad:
                low,high=q.limits_rad
                if x[0]>=high or x[0]<=low:
                    v[0]=min(v[0],0.) if x[0]>=high else max(v[0],0.)
                    x[0]=min(max(x[0],low),high);stopped=True
        record(b,feedback[k+1],clipped,stopped)
    return rows,steps

def edem_controller_trace(path:str,geometry_id:int,name:str,times_s:list[float],feedback:list[Vec]|None=None,
                          inertia_kg_m2:float|None=None,lever_m:Vec|None=None,force_damping_per_s:float|None=None,
                          max_step_s:float=.001,provenance:str='',feedback_unit:Literal['N','Nm']|None=None)->dict:
    """按存盘控制器计算首个活动段的独立响应，附步长减半差。times_s 从开始时刻起，带单位反馈须指定 feedback_unit 为 N 或 Nm 并与存盘控制器相符。反馈为逐时刻世界系 N 或关于作用点的 N·m。力矩需指定有效惯量。额外参数须给来源。"""
    require(2<=len(times_s)<=5001 and all(math.isfinite(t) for t in times_s) and all(b>a for a,b in itertools.pairwise(times_s)),'需要 2 至 5001 个递增时刻')
    require(0<max_step_s<math.inf and (times_s[-1]-times_s[0])/max_step_s<=50000,'步长无效或步数过多')
    if any(v is not None for v in (inertia_kg_m2,feedback,lever_m,force_damping_per_s)):require(provenance.strip(),'请说明外载、惯量、力臂或阻尼来源')
    p=source(path);fp=fingerprint(p);a=bridge('snapshot',p,timeout=240)
    key=str(geometry_id)+'/'+name;raw=a['kinematics'].get(key)
    require(raw and raw['type'] in ('Force Controller','Torque Controller'),'需唯一的存盘控制器')
    if feedback_unit is not None:
        require(feedback is not None and feedback_unit==('N' if raw['type']=='Force Controller' else 'Nm'),'反馈量纲与存盘控制器类型不符')
    r=a['rig'][str(geometry_id)]
    require(not r['parent'],'不把运动父件当作惯性参考系')
    data=dict(raw)
    if raw['type']=='Force Controller':
        if force_damping_per_s is None:force_damping_per_s=raw.get('damping coeff',0.)
        data['damping coeff']=0.
    m=from_record(geometry_id,data,'Stored')
    require(times_s[0]==m.start_s and times_s[-1]<=m.end_s,'只接受自首次起点至首个活动段结束的时间序列')
    ext=np.asarray(feedback,float) if feedback is not None else np.zeros((len(times_s),3))
    require(ext.shape==(len(times_s),3) and np.isfinite(ext).all(),'外载向量须与时间逐行对齐')
    rows=[]
    for h in [max_step_s,.5*max_step_s]:
        with np.errstate(all='raise'):
            result,steps=integrate(m,r,a['gravity'],times_s,ext,inertia_kg_m2,force_damping_per_s,h,lever_m)
        rows.append(result)
    changes={}
    for k in (['angle_rad','omega_rad_s'] if m.torque else ['offset_m','velocity_m_s']):
        changes[k]=float(np.max(np.abs(np.subtract(*[[x[k] for x in group] for group in rows]))))
    require(fp==fingerprint(p),'读取过程中源工程变化')
    folder=output();file=folder/'response.csv';table(file,result)
    summary=dict(controller=key,steps=steps,max_step_s=max_step_s/2,halving_max_abs_difference=changes,
        mass_kg=r['mass_kg'],inertia_kg_m2=inertia_kg_m2,lever_m=lever_m,force_damping_per_s=force_damping_per_s,
        speed_limited_intervals=sum(x['speed_limited_in_interval'] for x in result),
        travel_limited_intervals=sum(x['travel_limited_in_interval'] for x in result),initial=result[0],final=result[-1],
        units='N·m, rad, s' if m.torque else 'N, m, s',feedback='指定向量线性插值' if feedback is not None else '零外载假设',
        provenance=provenance,solver_started=False,modified=False,source_unchanged=True,actual_backend='独立受载积分',
        warnings=['忽略其他运动、接触求解和控制器耦合。阻尼按速度比例，限位截断并消除向外速度。free 加速度不含限位反力。步长差仅供收敛检查。'])
    write(folder/'manifest.json',dict(source=p,source_files=fp,raw=raw,gravity=a['gravity'],summary=summary,sha256=sha(file)))
    summary['artifacts']=[str(file),str(folder/'manifest.json')]
    return summary
