"""按世界坐标独立回放已保存或预览中的强制运动。禁止从控制器输入虚构轨迹。"""
import itertools,math,os,struct,subprocess
from pathlib import Path
from typing import Literal
from pydantic import Field
import numpy as np
from .motion import Motion,Edit,plan,from_record,direction,world,order,formula,equations
from .configure import Item,Vec,IDs,unique
from .analytics import output,table
from .core import source,bridge,fingerprint,digest,write,require,sha

class Parent(Item):
    child:int=Field(ge=0)
    parent:int=Field(ge=0)
    rotation:bool=True

def state(m,t):
    """已完成周期保留终点位移。间歇不回零，活动窗左闭右开。"""
    dt=m.end_s-m.start_s
    def sample(z):
        if m.oscillation:
            osc=m.oscillation;w=2*math.pi*osc.frequency_hz;phase=math.radians(osc.phase_deg)
            return osc.amplitude*(math.sin(w*z+phase)-math.sin(phase)),osc.amplitude*w*math.cos(w*z+phase)
        v=m.speed*(math.pi/30 if m.kind.endswith('Rotation') else 1.)
        return v*z+.5*m.acceleration*z*z,v+m.acceleration*z
    if t<m.start_s:return 0.,0.,False
    tau=t-m.start_s;n=0
    if m.loop:
        repeats=round((m.loop.until_s-m.end_s)/m.loop.every_s)
        n=min(repeats,math.floor(tau/m.loop.every_s+1e-12))
        tau=max(0.,tau-n*m.loop.every_s)
    z,v=sample(min(tau,dt))
    active=tau<dt-1e-12
    return z+n*sample(dt)[0],v if active else 0.,active

def rotation(u,angle):
    x,y,z=u
    K=np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    return np.eye(3)+math.sin(angle)*K+(1.-math.cos(angle))*K@K

def transform(H,p):
    return H[:3,:3]@p+H[:3,3]
def compose(m,H,t):
    require(not(m.force or m.torque),'控制器需要真实响应时间序列，禁止按强制运动回放')
    distance,velocity,active=state(m,t);rot=m.kind.endswith('Rotation')
    u=direction(m);origin=np.array(m.point_m or m.start_m)
    if m.body:u=H[:3,:3]@u;origin=transform(H,origin)
    conveyor=m.kind.startswith('Conveyor')
    record=dict(name=m.name,kind=m.kind,active=active,axis=u.tolist(),point_m=origin.tolist(),surface_only=conveyor,
                radians=distance if rot else None,meters=None if rot else distance,rpm=velocity*30/math.pi if rot else None,
                m_s=None if rot else velocity)
    if conveyor:return H,record
    A=np.eye(4)
    if rot:
        A[:3,:3]=rotation(u,distance)
        A[:3,3]=origin-A[:3,:3]@origin
    else:A[:3,3]=distance*u
    return A@H,record

def hierarchy(a,links,selected):
    rig={int(i):r for i,r in a['rig'].items()}
    names={x['name']:i for i,x in rig.items()}
    require(len(names)==len(rig),'几何重名，父子关系无法唯一确定')
    edges={i:(names.get(r['parent'],-1),bool(r['inherit_rotation'])) for i,r in rig.items() if r['parent']}
    unique([x.child for x in links])
    for x in links:
        require(x.child in selected and x.parent in rig and x.child not in edges,'父子关系必须唯一，不能覆盖存盘关系')
        edges[x.child]=(x.parent,x.rotation)
    seen=set();active=set();sequence=[]
    def visit(i):
        if i in seen:return
        require(i in rig and i not in active and len(active)<60,'未知父件、循环依赖或超过 60 层')
        active.add(i)
        if i in edges:visit(edges[i][0])
        seen.add(i);active.remove(i);sequence.append(i)
    for i in selected:visit(i)
    return edges,sequence

def matrices(t,sequence,graphs,edges,rig):
    poses={};values=[]
    for i in sequence:
        H=np.eye(4)
        if i in edges:
            parent,spin=edges[i];P=poses[parent]
            if spin:H=P.copy()
            else:
                anchor=np.asarray(rig[str(parent)]['transform'])[:3,3]
                H[:3,3]=transform(P,anchor)-anchor
        for motion in graphs.get(i,[]):
            H,item=compose(motion,H,t)
            values.append(dict(time_s=t,id=i,**item))
        poses[i]=H
    return poses,values

def vertices(mesh,parts,nt):
    # 与 Gap.cs 共用同一份世界三角面，剔除重复顶点，避免旋转包围盒假越界。
    result={};work=0
    with mesh.open('rb') as f:
        f.seek(52)
        for _ in parts:
            _,i,n=struct.unpack('<iii',f.read(12))
            require(i in parts and i not in result and n==parts[i]['triangles'] and 0<n<=1800000,'网格载荷与索引不匹配')
            v=np.fromfile(f,dtype='<f8',count=n*9).reshape(n*3,3)
            result[i]=np.unique(v,axis=0)
            work+=len(result[i])*nt
            require(work<=120_000_000,'顶点采样量过大，请分组或分时段')
        require(not f.read(1),'未识别的网格块')
    return result

def gap(mesh,traces,poses,moving,fixed,folder,times):
    compiler=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    executable=folder/'Gap.exe'
    refs=[]
    with traces.open('xb') as f:
        f.write(struct.pack('<i',len(moving)))
        for pose in poses:
            ref=pose[fixed[0]]
            require(all(np.allclose(ref,pose[i],rtol=0.,atol=1e-11) for i in fixed),'参照组内部运动不一致，按共同刚体拆分检查')
            refs.append(ref)
            inv=np.linalg.inv(ref)
            for i in moving:f.write(struct.pack('<i12d',i,*(inv@pose[i])[:3].ravel()))
    run=subprocess.run([str(compiler),'/nologo','/optimize+','/platform:x64','/out:'+str(executable),str(Path(__file__).with_name('Gap.cs'))],
        stdin=subprocess.DEVNULL,capture_output=True,timeout=60,cwd=folder,creationflags=subprocess.CREATE_NO_WINDOW)
    require(run.returncode==0,run.stdout.decode('gbk','replace')[:350])
    raw=subprocess.check_output([str(executable),str(mesh),str(traces)],stdin=subprocess.DEVNULL,stderr=subprocess.PIPE,cwd=folder,
                                creationflags=subprocess.CREATE_NO_WINDOW,timeout=900)
    rows=[]
    for line in raw.decode('ascii').splitlines():
        index,i,j,d,*points=line.split(',');index=int(index)
        require(index==len(rows) and 0<=float(d)<math.inf,'三角面距离无效')
        pts=np.asarray(points,float).reshape(2,3)
        x,y=[transform(refs[index],p).tolist() for p in pts]
        require(abs(math.dist(x,y)-float(d))<1e-7,'返回点和间隙不符')
        rows.append(dict(time_s=times[index],moving_id=int(i),reference_id=int(j),gap_m=float(d),moving_m=x,reference_m=y))
    require(len(rows)==len(times),'采样帧不完整')
    table(folder/'gap.csv',rows)
    return min(rows,key=lambda row:row['gap_m'])

def assembly_graph(a,selected,links,motions,motion_edits,times_s):
    rig=a["rig"]
    edges,sequence=hierarchy(a,links,selected)
    require(all(set(x.ids)<=set(sequence) for x in motions or []),'待试运动包含未选零件')
    require(all(x.geometry_id in sequence and (x.to_id is None or x.to_id in sequence) for x in motion_edits or []),'待试编辑包含未选零件')
    program=plan(motions or [],motion_edits or [],a)
    require(len(sequence)*len(times_s)<=200000,'父子位姿过多，请分组检查')
    graph={i:[] for i in sequence}
    for k in program['retained']:
        i=int(k.split('/',1)[0])
        if i not in graph:continue
        v=a['kinematics'][k]
        if v['enabled']:
            graph[i].append(from_record(i,v,'Stored').model_copy(update={'name':v['name']}))
    for row in program['create']:graph[row['id']].append(Motion.model_validate(row['normalized']))
    for i,series in graph.items():
        for j,m in enumerate(series):
            require(not(m.force or m.torque),'控制器缺少真实反馈，不能按强制运动回放，请用 edem_controller_trace 独立估算')
            if m.pivot=='center':
                r=rig[str(i)]
                require(r['center_m'] is not None and r.get('mass_kg') and np.allclose(r['transform'],np.eye(4),atol=1e-10),'质心世界系位置不明确，请手动指定作用点')
                series[j]=m.model_copy(update=dict(pivot='manual',point_m=r['center_m']))
    require(sum(map(len,graph.values()))*len(times_s)<=150000,'时间线过大，请分段')
    return edges,sequence,graph,program

def edem_motion_preview(path:str,moving:IDs,times_s:list[float],reference:list[int]|None=None,
                        motions:list[Motion]|None=None,motion_edits:list[Edit]|None=None,parents:list[Parent]|None=None,
                        min_particle_diameter_m:float|None=None,margin_m:float=0.,max_gap_error_m:float|None=None)->dict:
    """用初始世界网格和存盘强制运动计算位姿、转速、包络及双运动组间隙。可叠加未写入的方案和父子关系。reference 组内须为同一刚体。max_gap_error_m 按速度上界自动加密，限 720 帧。"""
    ref=reference or [];links=parents or []
    selected=moving+ref;unique(selected)
    require(bool(moving) and len(selected)<=500 and 2<=len(times_s)<=720 and all(math.isfinite(t) and t>=0 for t in times_s)
            and all(t1<t2 for t1,t2 in itertools.pairwise(times_s)),'需 2 至 720 个非负递增实际采样时刻')
    require(math.isfinite(margin_m) and margin_m>=0 and (min_particle_diameter_m is None or 0<min_particle_diameter_m<math.inf),'边距和粒径无效')
    p=source(path);fp=fingerprint(p)
    a=bridge('snapshot',p,timeout=240);rig=a['rig']
    edges,sequence,graph,program=assembly_graph(a,selected,links,motions,motion_edits,times_s)
    require(any(graph.values()),'未选择带运动的零件')
    folder=output();mesh=folder/'triangles.bin'
    data=bridge('clearance',p,moving=moving,fixed=ref,axis=[1.,0.,0.],point=[0.,0.,0.],samples=len(times_s),dest=str(mesh),world=True,timeout=360)
    require(fp==fingerprint(p),'读取网格时源发生变化')
    parts={x['id']:x for x in data['parts']}
    corners=vertices(mesh,parts,len(times_s))
    require(max_gap_error_m is None or ref,'无参照组不能指定间隙容差')
    speeds={i:speed_bound(i,corners[i],graph,edges,rig) for i in selected}
    relative=max(speeds[i] for i in moving)+max((speeds[i] for i in ref),default=0.)
    requested=len(times_s)
    times_s=refine(times_s,relative,max_gap_error_m)
    require(sum(map(len,graph.values()))*len(times_s)<=150000 and sum(map(len,corners.values()))*len(times_s)<=120000000,'加密工作量过大，请按时间分段')
    if requested!=len(times_s):
        with mesh.open('r+b') as f:
            f.seek(48);f.write(struct.pack('<i',len(times_s)))
    require(len(sequence)*len(times_s)<=200000,'加密后父子位姿过多')
    poses=[];history=[];curves=[];outside=[];lo,hi=map(np.array,a['domain_m'])
    for t in times_s:
        hs,stats=matrices(t,sequence,graph,edges,rig)
        poses.append(hs);curves.extend(stats)
        for i in selected:
            h=hs[i];c=corners[i]@h[:3,:3].T+h[:3,3]
            lower=c.min(0);upper=c.max(0)
            if (lower<lo-1e-10).any() or (upper>hi+1e-10).any():outside.append(dict(id=i,time_s=t,excess_m=np.maximum(0,np.maximum(lo-lower,upper-hi)).tolist()))
            initial=np.asarray(rig[str(i)]['transform'],float)
            require(initial.shape==(4,4),'工程缺全局变换')
            history.append(dict(id=i,time_s=t,delta=h.tolist(),world=(h@initial).tolist(),min_m=lower.tolist(),max_m=upper.tolist()))
    lower=np.min([x['min_m'] for x in history],axis=0);upper=np.max([x['max_m'] for x in history],axis=0)
    table(folder/'pose.csv',history);table(folder/'motion.csv',curves)
    files=['pose.csv','motion.csv']
    best=None
    if ref:
        best=gap(mesh,folder/'poses.bin',poses,moving,ref,folder,times_s)
        files.append('gap.csv')
        if best['gap_m']<=1.e-10:
            from .crossings import diagnose
            best['intersection']=diagnose(mesh,best['moving_id'],best['reference_id'],poses[times_s.index(best['time_s'])])
        best['angles_rad']=[dict(id=x['id'],name=x['name'],rad=x['radians']) for x in curves if x['time_s']==best['time_s'] and x['radians'] is not None][:50]
        if min_particle_diameter_m:best['gap_over_diameter']=best['gap_m']/min_particle_diameter_m
    dt=max(u-t for t,u in itertools.pairwise(times_s))
    if best:
        err=relative*dt/2
        best.update(sampling_error_bound_m=err,continuous_lower_bound_m=max(0.,best['gap_m']-err),
                    continuous_upper_bound_m=best['gap_m'],relative_speed_bound_m_s=relative)
    angular=linear=0.
    for series in graph.values():
        for x in series:
            if x.kind.startswith('Conveyor'):continue
            rot=x.kind.endswith('Rotation')
            if x.oscillation:peak=x.oscillation.amplitude*2*math.pi*x.oscillation.frequency_hz
            else:
                v=x.speed*(math.pi/30 if rot else 1.)
                peak=max(abs(v),abs(v+x.acceleration*(x.end_s-x.start_s)))
            if rot:angular=max(angular,peak*dt)
            else:linear=max(linear,peak*dt)
    warn=['强制运动独立计算。包络取采样时刻的全部面片顶点。间隙按实际三角面离散检测，采样间、网格以外及未选部件可能漏检。',
          '间隙时间离散误差按两组最大顶点速度之和乘最长步幅的一半估计，仅适用于本回放的连续刚体模型，不含网格或原生运动差异。输送带只改变接触表面相对速度，不移动网格。',
          '每次正弦从初始位置计相对位移，循环间保留末位置。父子、随体和相位语义尚需原生运动对照。']
    if links:warn.append('指定父子关系仅用于独立回放，未写入原生层级。只继承平移时取父件局部原点的位移。')
    if outside:warn.append('实际面片顶点越过计算域，请核实边距和运动参数。')
    result=dict(requested_samples=requested,samples=len(times_s),maximum_interval_s=dt,max_component_step_rad=angular,max_component_step_m=linear,minimum=best,
         outside_samples=len(outside),outside_preview=outside[:15],envelope_m=[lower.tolist(),upper.tolist()],
         suggested_domain_m=[(np.minimum(lower,lo)-margin_m).tolist(),(np.maximum(upper,hi)+margin_m).tolist()],
         first=history[0],last=history[-len(selected)],program_count=sum(map(len,graph.values())),modified=False,solver_started=False,
         source_unchanged=fp==fingerprint(p),warnings=warn,actual_backend='独立齐次变换与三角面 BVH')
    require(result['source_unchanged'],'源工程已改变')
    write(folder/'manifest.json',dict(summary=result,source=p,source_files=fp,graph={i:[m.model_dump() for m in g] for i,g in graph.items()},
              edges=edges,times=times_s,parts=data['parts'],moving=moving,reference=ref,sha256={f:sha(folder/f) for f in files}))
    result['artifacts']=[str(folder/k) for k in files+['manifest.json']]
    return result

def peak(m):
    if m.oscillation:return m.oscillation.amplitude*2*math.pi*m.oscillation.frequency_hz
    v=m.speed*(math.pi/30 if m.kind.endswith('Rotation') else 1.)
    return max(abs(v),abs(v+m.acceleration*(m.end_s-m.start_s)))

def speed_bound(i,points,graph,edges,rig):
    # 按实际作用于点的顺序展开 H。随体运动右乘，世界运动左乘。
    def factors(idx):
        factors_list=[]
        if idx in edges:
            parent,spin=edges[idx]
            if spin:factors_list=factors(parent)
            else:factors_list=[parent]
        for motion in graph[idx]:
            if motion.kind.startswith('Conveyor'):continue
            if motion.body:factors_list.insert(0,motion)
            else:factors_list.append(motion)
        return factors_list
    def evaluate(idx,xyz):
        speed=travel=0.
        for m in factors(idx):
            if isinstance(m,int):
                origin=np.asarray(rig[str(m)]['transform'])[:3,3]
                v,d=evaluate(m,origin[None,:])
            else:
                repeats=1+round((m.loop.until_s-m.end_s)/m.loop.every_s) if m.loop else 1
                v=peak(m);d=v*(m.end_s-m.start_s)*repeats
                if m.kind.endswith('Rotation'):
                    radius=float(np.linalg.norm(np.cross(xyz-(m.point_m or m.start_m),direction(m)),axis=1).max())+travel
                    v*=radius;d=min(d,2.)*radius
            speed+=v;travel+=d
        return speed,travel
    value=evaluate(i,points)[0]
    require(math.isfinite(value),'无法建立有限速度界')
    return value

def refine(times,speed,error):
    if error is None:return times
    require(0<error<math.inf,'时间离散容差须为正的有限米值')
    out=[times[0]]
    for a,b in itertools.pairwise(times):
        n=max(1,math.ceil((b-a)*speed/(2*error)))
        require(len(out)+n<=720,'达到时间离散容差需要超过 720 帧，请分段或放宽容差')
        out.extend(a+(b-a)*k/n for k in range(1,n));out.append(b)
    require(all(b>a for a,b in itertools.pairwise(out)),'采样时刻超出可分辨精度')
    return out
