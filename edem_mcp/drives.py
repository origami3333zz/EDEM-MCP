"""独立的转速轨迹与控制回放。曲线拟合输出沿用 Motion.curve 的秒和 rpm。"""
import math,itertools
from typing import Literal,Annotated
from pydantic import Field
from .configure import Item
from .core import require,write
from .analytics import output,table
from .quantities import normalize,convert
from .tables import read_table
Pos=Annotated[float,Field(gt=0)]
Nonneg=Annotated[float,Field(ge=0)]

class SCurve(Item):
    mode:Literal['s_curve']
    angle_rad:float
    max_rpm:Pos
    max_accel_rad_s2:Pos
    max_jerk_rad_s3:Pos
    subdivisions:int=Field(default=10,ge=1,le=14)
class Axis(Item):
    name:str=Field(min_length=1,max_length=80)
    ratio:Pos
    direction:Literal[-1,1]
    phase_deg:float
class Sync(Item):
    mode:Literal['sync']
    master_rpm:float
    duration_s:Pos
    axes:list[Axis]=Field(min_length=1,max_length=30)
    samples_per_cycle:int=Field(default=36,ge=4,le=720)
class Measured(Item):
    mode:Literal['table']
    path:str
    columns:dict[Literal['time','speed','angle','displacement'],str]
    units:dict[Literal['time','speed','angle','displacement'],str]
    max_gap_s:Pos|None=None
class Load(Item):
    time_s:Nonneg
    torque_Nm:float
class Overload(Item):
    mode:Literal['overload']
    load:list[Load]=Field(min_length=2,max_length=50000)
    trip_Nm:Pos
    reset_Nm:Nonneg
    delay_s:Nonneg
    stop_s:Nonneg
    reverse_s:Nonneg
    run_rpm:float
class Gains(Item):
    kp:Nonneg
    ki:Nonneg
    kd:Nonneg=0.
    anti_windup:bool=True
class PID(Item):
    mode:Literal['pid']
    load:list[Load]=Field(min_length=2,max_length=50000)
    gains:list[Gains]=Field(min_length=1,max_length=30)
    inertia_kg_m2:Pos
    target_rpm:float
    initial_rpm:float=0.
    limit_Nm:Pos
    step_s:Pos
    band_rpm:Pos
Drive=Annotated[SCurve|Sync|Measured|Overload|PID,Field(discriminator='mode')]

def scurve(s):
    d=abs(s.angle_rad);sign=math.copysign(1,s.angle_rad)
    require(d>0,'转角不可为零')
    v=s.max_rpm*math.pi/30;a=s.max_accel_rad_s2;j=s.max_jerk_rad_s3
    # 速度先达到上限时没有匀加速平台，直接置零以免舍入产生几乎零长的伪段。
    require(math.isfinite(v) and v>0 and v/j>0 and a/j>0,'参数超出可表示的运动精度')
    tv=math.sqrt(v/j)
    if tv<=a/j:tj=tv;ta=0.
    else:tj=a/j;ta=max(0.,v/a-tj)
    tc=d/v-2*tj-ta
    if tc<0:
        tc=0.
        if d<=2*j*tj**3:
            tj=math.cbrt(d/(2*j));ta=0.
        else:ta=(math.sqrt(tj**2+4*d/a)-3*tj)/2
    require(math.isfinite(tj+ta+tc) and tj>0,'持续时间溢出或低于可表示精度')
    precision=math.ulp(4*tj+2*ta+tc)*2
    if ta<precision:ta=0.
    if tc<precision:tc=0.
    t=x=w=acc=ix=max_err=max_v=0.
    sections=[];rows=[dict(time_s=0.,angle_rad=0.,rpm=0.,accel_rad_s2=0.,fit_angle_rad=0.)]
    for length,k in zip([tj,ta,tj,tc,tj,ta,tj],[1,0,-1,0,-1,0,1]):
        if length<=0:continue
        q=sign*k*j
        sections.append(dict(start_s=t,end_s=t+length,angle_rad=x,speed_rad_s=w,accel_rad_s2=acc,jerk_rad_s3=q))
        steps=s.subdivisions if k else 1
        max_v=max(max_v,abs(q)*(length/steps)**2/8)
        for i in range(1,steps+1):
            u=length*i/steps;ww=w+acc*u+q*u*u/2
            xx=x+w*u+acc*u*u/2+q*u**3/6
            ix+=(ww+rows[-1]['rpm']*math.pi/30)*length/(2*steps)
            require(t+u>rows[-1]['time_s'],'时间精度不足')
            max_err=max(max_err,abs(ix-xx))
            rows.append(dict(time_s=t+u,angle_rad=xx,rpm=ww*30/math.pi,accel_rad_s2=acc+q*u,fit_angle_rad=ix))
        t+=length;x=xx;w=ww;acc+=q*length
    require(math.isclose(x,s.angle_rad,rel_tol=1e-9,abs_tol=1e-13) and math.isclose(ix,x,rel_tol=1e-9,abs_tol=1e-13),'轨迹积分误差超限')
    peaks=dict(rpm=max(abs(r['rpm']) for r in rows),accel_rad_s2=max(abs(r['accel_rad_s2']) for r in rows),jerk_rad_s3=j)
    require(peaks['rpm']<=s.max_rpm*(1+1e-9) and peaks['accel_rad_s2']<=a*(1+1e-9),'峰值超出限制')
    return rows,dict(duration_s=t,sections=sections,peaks=peaks,fit_max_angle_error_rad=max_err,
        fit_max_speed_error_rad_s=max_v,final_error_rad=ix-s.angle_rad,
        curve=[dict(time_s=r['time_s'],speed=r['rpm']) for r in rows],
        warnings=['解析段满足加加速度约束。EDEM 线性速度拟合在段交界有加速度跳变，不能保证加加速度上限。'])
def measured(s):
    data,h=read_table(s.path)
    require('time' in s.columns and len(set(s.columns.values()))==len(s.columns)>=2 and s.columns.keys()==s.units.keys(),'列和单位须一一对应')
    require(len(data)>=3 and set(s.columns.values())<=data[0].keys(),'至少三行数据且表头需匹配')
    names={'time':('time_s','s'),'speed':('rpm','rpm'),'angle':('angle_rad','rad'),'displacement':('position_m','m')}
    rows=[]
    for line,d in enumerate(data,2):
        row={}
        for k,c in s.columns.items():
            key,u=names[k];row[key]=convert(str(float(d[c]))+' '+s.units[k],u)[0]
        require(row['time_s']>=0 and (not rows or row['time_s']>rows[-1]['time_s']),'时刻重复、负值或乱序，行 '+str(line))
        rows.append(row)
    gap=max(b['time_s']-a['time_s'] for a,b in itertools.pairwise(rows))
    require(not s.max_gap_s or gap<=s.max_gap_s*(1+1e-12),'时间间隔超限')
    errors={}
    for k in rows[0].keys()-{'time_s'}:
        e=[b[k]-a[k]-(c[k]-a[k])*(b['time_s']-a['time_s'])/(c['time_s']-a['time_s']) for a,b,c in zip(rows,rows[1:],rows[2:])]
        errors[k]=dict(max_abs=max(map(abs,e)),rmse=math.sqrt(sum(x*x for x in e)/len(e)))
    out=dict(source_sha256=h,max_gap_s=gap,leave_one_out=errors,units=s.units)
    if 'rpm' in rows[0] and len(rows)<=101:out['curve']=[dict(time_s=r['time_s'],speed=r['rpm']) for r in rows]
    return rows,out
def sync(s):
    require(s.master_rpm!=0 and len({a.name for a in s.axes})==len(s.axes),'主轴为零或从轴重名')
    period=60/abs(s.master_rpm);n=math.ceil(s.duration_s/period*s.samples_per_cycle)
    require((n+1)*len(s.axes)<=150000,'时间表超过 15 万行')
    rows=[];errors=[]
    for ax in s.axes:
        ratio=ax.ratio*ax.direction;rpm=s.master_rpm*ratio;angle=ax.phase_deg;prev=0.
        for i in range(n+1):
            t=i*period/s.samples_per_cycle if i<n else s.duration_s
            angle+=rpm*6*(t-prev);prev=t
            master=t*s.master_rpm*6
            row=dict(name=ax.name,time_s=t,rpm=rpm,master_deg=master,angle_deg=angle,phase_error_deg=angle-(master*ratio+ax.phase_deg))
            rows.append(row)
            if i and (i%s.samples_per_cycle==0 or i==n):errors.append(row)
    return rows,dict(period_s=period,checkpoints=len(errors),cycles=errors[:20],max_error_deg=max(abs(x['phase_error_deg']) for x in errors),reference='对比速度积分与理论速比，未测设备相位')
def overload(s):
    require(s.trip_Nm>s.reset_Nm and s.run_rpm!=0,'滞回或转速无效')
    state='run';rows=[];changes=[];due=None;v=0.
    def switch(t,new,deadline=None):
        nonlocal state,due
        state=new;due=deadline;changes.append(dict(time_s=t,state=new,torque_Nm=v))
    def advance(t):
        while due is not None and due<=t:
            at=due
            if state=='pending':switch(at,'stop',at+s.stop_s)
            elif state=='stop' and s.reverse_s:switch(at,'reverse',at+s.reverse_s)
            else:switch(at,'latched')
            if state=='latched' and abs(v)<=s.reset_Nm:switch(at,'run')
    for r in s.load:
        t=r.time_s;advance(t);v=r.torque_Nm
        if state=='run' and abs(v)>=s.trip_Nm:switch(t,'pending',t+s.delay_s)
        elif abs(v)<=s.reset_Nm and state in ('pending','latched'):switch(t,'run')
        advance(t)
        rows.append(dict(time_s=t,torque_Nm=v,state=state,rpm=s.run_rpm if state in ('run','pending') else -s.run_rpm if state=='reverse' else 0.))
    return rows,dict(transitions=changes,final_state=state,assumption='载荷零阶保持，定时到期先于同刻采样，反转结束后低于复位阈值再正转')
def pid(s):
    load=s.load;span=load[-1].time_s-load[0].time_s
    require(math.ceil(span/s.step_s)*len(s.gains)+len(load)*len(s.gains)<=200000,'积分预算超过 20 万步')
    rows=[];scores=[];target=s.target_rpm*math.pi/30
    require(s.initial_rpm!=s.target_rpm,'初始转速须不同于目标')
    sign=1 if s.target_rpm>s.initial_rpm else -1
    for k,g in enumerate(s.gains):
        w=s.initial_rpm*math.pi/30;before=target-w;integ=sat=overshoot=peak=0.;stable=None;last_dt=None
        for a,b in itertools.pairwise(load):
            n=math.ceil((b.time_s-a.time_s)/s.step_s);dt=(b.time_s-a.time_s)/n
            for i in range(n):
                err=target-w;raw=g.kp*err+g.ki*(integ+dt*err)+g.kd*(err-before)/(last_dt or dt)
                u=max(-s.limit_Nm,min(s.limit_Nm,raw))
                if not math.isfinite(raw):raise ValueError('PID 发散')
                if raw!=u:sat+=dt
                if not g.anti_windup or (raw-u)*err<=0:integ+=err*dt
                peak=max(peak,abs(integ));before=err;last_dt=dt
                w+=dt*(u-a.torque_Nm)/s.inertia_kg_m2
                rpm=w*30/math.pi;overshoot=max(overshoot,sign*(rpm-s.target_rpm));t=a.time_s+dt*(i+1)
                if abs(rpm-s.target_rpm)>s.band_rpm:stable=None
                elif stable is None:stable=t-load[0].time_s
                rows.append(dict(index=k,time_s=t,rpm=rpm,command_Nm=u,integral_rad=integ))
        scores.append(dict(index=k,gains=g.model_dump(),overshoot_rpm=overshoot,settling_s=stable if stable is not None and stable<span else None,
                           saturated_s=sat,peak_integral_rad=peak,final_integral_rad=integ,final_rpm=rpm))
    return rows,dict(comparison=scores,assumption='单惯量，带符号外载按前值保持，显式欧拉，稳定为进入容差带后至记录结束均未离开')

def edem_drive_study(spec:Drive)->dict:
    """离线运动设计。s_curve 为解析七段，table 为实测 CSV/XLSX，sync 为多轴，overload 和 pid 使用显式带符号载荷。绝不联机。"""
    if isinstance(spec,(PID,Overload)):
        require(all(a.time_s<b.time_s for a,b in itertools.pairwise(spec.load)),'载荷时刻须递增')
    rows,meta={'s_curve':scurve,'table':measured,'sync':sync,'overload':overload,'pid':pid}[spec.mode](spec)
    dest=output();table(dest/'trace.csv',rows)
    write(dest/'study.json',dict(spec=spec.model_dump(),result=meta))
    if len(meta.get('transitions',[]))>100:meta.update(transition_count=len(meta['transitions']),transitions=meta['transitions'][:100])
    return dict(meta,rows=len(rows),sample=rows[:3],actual_backend='独立离线计算',online=False,artifacts=[str(dest/'trace.csv'),str(dest/'study.json')])
