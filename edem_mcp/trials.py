"""带出处的独立记录核验。不会建立连接、启动作业或载入插件。"""
import math,itertools
from typing import Literal
from pydantic import Field
import numpy as np
from .configure import Item,Vec
from .core import require
from .drives import Pos,Nonneg

class Exchange(Item):
    sequence:int=Field(ge=0)
    edem_s:Nonneg
    peer_s:Nonneg
    edem_force_N:Vec
    peer_force_N:Vec
    edem_moment_Nm:Vec
    peer_moment_Nm:Vec
    resumed_after:int|None=None

class Coupled(Item):
    kind:Literal['exchange']
    peer:Literal['CFD','MBD']
    common_frame:str=Field(min_length=1)
    origin_m:Vec
    tolerance_s:Nonneg
    tolerance_N:Nonneg
    tolerance_Nm:Nonneg
    max_interval_s:Pos
    peer_to_common:list[Vec]|None=Field(default=None,min_length=3,max_length=3)
    peer_origin_common_m:Vec|None=None
    peer_clock_offset_s:float=0.
    samples:list[Exchange]=Field(min_length=2,max_length=100000)

def exchange(s):
    rows=[];prev=None;duration=0.;intervals=0
    impulse=np.zeros(3);angular=np.zeros(3)
    require(s.common_frame.strip(),'必须提供公共力矩坐标系')
    require((s.peer_to_common is None)==(s.peer_origin_common_m is None),'需同时提供对端旋转和在公共系中的力矩参考点')
    R=np.eye(3) if s.peer_to_common is None else np.asarray(s.peer_to_common)
    require(np.allclose(R.T@R,np.eye(3),atol=1e-10,rtol=0) and np.linalg.det(R)>0,'对端坐标变换须为右手正交旋转')
    arm=np.subtract(s.peer_origin_common_m or s.origin_m,s.origin_m)
    for v in s.samples:
        require(not prev or (v.sequence>prev.sequence and v.edem_s>prev.edem_s and v.peer_s>prev.peer_s),'重复序列、时钟回退或重复提交')
        continuity=prev is None or v.sequence==prev.sequence+1 and max(v.edem_s-prev.edem_s,v.peer_s-prev.peer_s)<=s.max_interval_s
        ack=v.resumed_after is None or prev is not None and v.resumed_after==prev.sequence
        F=R@v.peer_force_N;M=R@v.peer_moment_Nm+np.cross(arm,F)
        force=math.dist(v.edem_force_N,-F)
        moment=math.dist(v.edem_moment_Nm,-M)
        dt=abs(v.edem_s-(v.peer_s+s.peer_clock_offset_s))
        rows.append(dict(sequence=v.sequence,peer_force_common_N=F.tolist(),peer_moment_common_Nm=M.tolist(),delta_s=dt,force_residual_N=force,moment_residual_Nm=moment,
            continuous=continuity,resumed_after=v.resumed_after,ack_consistent=ack,
            within=continuity and ack and dt<=s.tolerance_s and force<=s.tolerance_N and moment<=s.tolerance_Nm))
        residual=np.asarray(v.edem_force_N)+F
        moment_delta=np.asarray(v.edem_moment_Nm)+M
        if prev and rows[-1]['within'] and rows[-2]['within']:
            h=v.edem_s-prev.edem_s
            impulse+=.5*h*(last_residual+residual)
            angular+=.5*h*(last_moment+moment_delta)
            duration+=h;intervals+=1
        prev=v;last_residual=residual;last_moment=moment_delta
    return rows,dict(peer=s.peer,online=False,accepted_intervals=intervals,accepted_duration_s=duration,
                     impulse_residual_Ns=impulse.tolist() if intervals else None,
                     angular_impulse_residual_Nms=angular.tolist() if intervals else None,
                     integrated_all=intervals==len(rows)-1,issues=[v['sequence'] for v in rows if not v['within']],
                     basis='按声明的公共参考点与坐标系检查反作用量，恢复确认须指向上一次有效序号，仅对两个端点都通过的区间按 EDEM 时间梯形积分，未建立连接。')

class Trial(Item):
    kind:Literal['response']
    path:str
    time_column:str
    value_column:str
    time_unit:str
    value_unit:str
    metric:Literal['angle','force','mass','density','flow','stress','torque','displacement']
    max_sample_gap_s:Pos|None=None
    start_s:Nonneg
    end_s:Pos

def response(s):
    from .quantities import convert
    from .tables import read_table
    data,h=read_table(s.path)
    require(len(data)>=2,'试验响应至少需要两个样本')
    unit=dict(angle='rad',force='N',mass='kg',density='kg/m3',flow='kg/s',stress='Pa',torque='Nm',displacement='m')[s.metric]
    require(s.time_column!=s.value_column and {s.time_column,s.value_column}<=data[0].keys(),'时间及响应列未匹配')
    times=[convert(x[s.time_column]+' '+s.time_unit,'s')[0] for x in data]
    values=[convert(x[s.value_column]+' '+s.value_unit,unit)[0] for x in data]
    require(times[0]<=s.start_s<s.end_s<=times[-1] and all(a<b for a,b in itertools.pairwise(times)),'试验时间重复、乱序或窗口越界')
    gaps=[(b-a,a,b) for a,b in itertools.pairwise(times) if a<s.end_s and b>s.start_s]
    widest=max(gaps)
    if s.max_sample_gap_s is not None:
        for dt,a,b in gaps:
            tol=min(2*max(math.ulp(a),math.ulp(b)),s.max_sample_gap_s*1e-9)
            require(dt<=s.max_sample_gap_s+tol,f'试验采样断档 {a:g} 至 {b:g} s')
    t=[s.start_s]+[x for x in times if s.start_s<x<s.end_s]+[s.end_s]
    rows=[dict(time_s=k,value_si=float(v)) for k,v in zip(t,np.interp(t,times,values))]
    integ=math.fsum((b['time_s']-a['time_s'])*(a['value_si']+b['value_si'])/2 for a,b in itertools.pairwise(rows))
    # 分段线性函数平方的解析积分，不能直接对端点平方做梯形积分。
    squared=math.fsum((b['time_s']-a['time_s'])*(a['value_si']**2+a['value_si']*b['value_si']+b['value_si']**2)/3 for a,b in itertools.pairwise(rows))
    return rows,dict(source_sha256=h,metric=s.metric,unit=unit,rms=math.sqrt(squared/(s.end_s-s.start_s)),
           max_source_gap_s=widest[0],gap_checked=s.max_sample_gap_s is not None,
           interpolated_boundaries_s=[t for t in (s.start_s,s.end_s) if t not in times],
           first_peak_s=rows[max(range(len(rows)),key=lambda i:rows[i]['value_si'])]['time_s'],time_mean=integ/(s.end_s-s.start_s),integral_si_s=integ,
           peak=max(x['value_si'] for x in rows),minimum=min(x['value_si'] for x in rows),native_cal=False,
           basis='按线性插值截窗，梯形时间积分。原始表及声明单位单独保留，不推定实测或 Cal 工程来源。')

class BondEvent(Item):
    bond_id:str=Field(min_length=1)
    created_s:Nonneg
    broken_s:Nonneg|None=None
class Bonds(Item):
    kind:Literal['bond_history']
    start_s:Nonneg
    end_s:Pos
    complete_population:Literal[True]
    bonds:list[BondEvent]=Field(min_length=1,max_length=100000)
def bonds(s):
    require(s.start_s<s.end_s and len({x.bond_id for x in s.bonds})==len(s.bonds),'时间窗或键标识不唯一')
    rows=[]
    for v in s.bonds:
        require(v.broken_s is None or v.broken_s>=v.created_s,'断裂早于创建')
        if v.created_s>=s.end_s or v.broken_s is not None and v.broken_s<=s.start_s:continue
        end=min(v.broken_s if v.broken_s is not None else s.end_s,s.end_s)
        rows.append(dict(id=v.bond_id,exposure_s=end-max(s.start_s,v.created_s),broken=v.broken_s is not None and v.broken_s<=s.end_s))
    require(rows,'窗内无在险键')
    exposure=math.fsum(x['exposure_s'] for x in rows);n=sum(x['broken'] for x in rows)
    return rows,dict(population=len(rows),broken=n,fraction=n/len(rows),per_bond_second=n/exposure if exposure else None,
        basis='基于声明的完整逐键生成与断裂史，分母为区间内存活过的独立键。按左开右闭统计断裂，不从接触快照推断。')

class Rigid(Item):
    kind:Literal['rigid']
    mass_kg:Pos
    inertia_kg_m2:list[Vec]=Field(min_length=3,max_length=3)
    center_m:Vec
    force_point_m:Vec
    force_N:Vec
    torque_Nm:Vec
    gravity_m_s2:Vec
    omega_rad_s:Vec
    velocity_m_s:Vec
    linear_damping_per_s:Nonneg
    angular_damping_per_s:Nonneg
    axis:Vec|None=None
    gravity_point_m:Vec|None=None
    times_s:list[Nonneg]|None=Field(default=None,min_length=2,max_length=500)
    max_step_s:Pos=.001

def rigid(s):
    J=np.array(s.inertia_kg_m2)
    require(np.allclose(J,J.T,atol=1e-14,rtol=1e-10),'惯量矩阵不对称')
    d=np.linalg.eigvalsh(J)
    require(d.min()>0 and d.max()*2<d.sum(),'主惯量须为正并符合三角不等式')
    w=np.asarray(s.omega_rad_s);v=np.asarray(s.velocity_m_s)
    a=np.asarray(s.force_N)/s.mass_kg+s.gravity_m_s2-s.linear_damping_per_s*v
    external=np.asarray(s.torque_Nm)+np.cross(np.subtract(s.force_point_m,s.center_m),s.force_N)
    if s.gravity_point_m is not None:
        external+=np.cross(np.subtract(s.gravity_point_m,s.center_m),s.mass_kg*np.asarray(s.gravity_m_s2))
    rhs=external-np.cross(w,J@w)-s.angular_damping_per_s*(J@w)
    if s.axis:
        from .analytics import unit
        u=unit(s.axis)
        require(np.linalg.norm(np.cross(u,w))<1e-9,'角速度与固定轴不平行')
        alpha=u*(u@rhs)/(u@J@u)
    else:alpha=np.linalg.solve(J,rhs)
    if s.times_s is not None:return rigid_path(s,J)
    return [dict(acceleration_m_s2=a.tolist(),angular_acceleration_rad_s2=alpha.tolist(),torque_about_com_Nm=external.tolist())],dict(
        principal_kg_m2=d.tolist(),basis='质心处世界惯量张量，重力默认作用于质心，可指定等效作用点。按速度比例阻尼，仅计算当前瞬时加速度，固定轴穿质心，未写入原生控制器。')

def rigid_path(s,J):
    """固定世界外力；用户给的初始作用点随刚体旋转。四元数表世界增量姿态。"""
    from .analytics import unit
    times=s.times_s
    require(2<=len(times)<=500 and times[0]==0 and all(b>a for a,b in itertools.pairwise(times)),'从零开始，时间严格递增')
    axis=unit(s.axis) if s.axis else None
    mass=s.mass_kg;force=np.array(s.force_N);gravity=mass*np.array(s.gravity_m_s2)
    arm=np.subtract(s.force_point_m,s.center_m)
    offset=np.subtract(s.gravity_point_m if s.gravity_point_m is not None else s.center_m,s.center_m)
    def rotation(q):
        w,x,y,z=q/np.linalg.norm(q)
        return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                        [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                        [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
    def rhs(state):
        v,w,q=state[3:6],state[6:9],state[9:]
        R=rotation(q);M=R@J@R.T;L=M@w
        tau=s.torque_Nm+np.cross(R@arm,force)+np.cross(R@offset,gravity)-np.cross(w,L)-s.angular_damping_per_s*L
        dw=np.linalg.solve(M,tau) if axis is None else axis*(axis@tau)/(axis@M@axis)
        dq=np.concatenate(([-w@q[1:]],q[0]*w+np.cross(w,q[1:])))*.5
        return np.concatenate((v,(force+gravity)/mass-s.linear_damping_per_s*v,dw,dq))
    def step(dt):
        state=np.array([*s.center_m,*s.velocity_m_s,*s.omega_rad_s,1.,0.,0.,0.])
        values=[state.copy()]
        for a,b in itertools.pairwise(times):
            n=math.ceil((b-a)/dt)
            h=(b-a)/n
            for _ in range(n):
                first=rhs(state);second=rhs(state+h/2*first);third=rhs(state+h/2*second);fourth=rhs(state+h*third)
                state+=h/6*(first+2*second+2*third+fourth)
                require(np.isfinite(state).all() and np.linalg.norm(state[9:])>.8 and np.linalg.norm(state[6:9])*h<.4,'积分步长过大或状态发散')
                state[9:]/=np.linalg.norm(state[9:])
            values.append(state.copy())
        return np.asarray(values)
    require(times[-1]/s.max_step_s<=3000,'独立积分超过 3000 步预算')
    with np.errstate(all='raise'):
        coarse=step(s.max_step_s);fine=step(s.max_step_s/2)
    rows=[]
    for t,r in zip(times,fine):
        R=rotation(r[9:]);L=R@J@R.T@r[6:9];a=rhs(r)
        rows.append(dict(time_s=t,center_m=r[:3].tolist(),velocity_m_s=r[3:6].tolist(),omega_rad_s=r[6:9].tolist(),
            rotation_wxyz=r[9:].tolist(),angular_momentum_kg_m2_s=L.tolist(),rotational_J=float(.5*(r[6:9]@L)),
            acceleration_m_s2=a[3:6].tolist(),angular_acceleration_rad_s2=a[6:9].tolist()))
    return rows,dict(halving_max_center_m=float(abs(fine[:,:3]-coarse[:,:3]).max()),
        halving_max_omega_rad_s=float(abs(fine[:,6:9]-coarse[:,6:9]).max()),step_s=s.max_step_s/2,
        principal_kg_m2=np.linalg.eigvalsh(J).tolist(),online=False,
        basis='质心自由平移，绕质心自由转动或限制为指定世界轴。惯量为初始世界系，作用点随体，外力和力偶为恒定世界向量。均匀重力默认过质心，偏置仅作等效载荷。四阶 RK 与半步复算，不含接触。')

