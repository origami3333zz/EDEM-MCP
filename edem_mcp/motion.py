"""EDEM 2024.0 时间线、控制器受限公式与建模前的参数编译。"""
import ast,math,re,itertools
from typing import Literal,Annotated
import numpy as np
from pydantic import Field,model_validator
from .configure import Item,Vec,IDs,Name,unique
from .core import require

# 不使用 eval、脚本、属性、下标或任意名称解析。时间 t 始终为仿真绝对秒。
FUNCS={k:(getattr(math,k),1) for k in 'acos asin atan ceil cos exp floor log sin sqrt tan'.split()}
FUNCS.update(abs=(abs,1),atan2=(math.atan2,2),pow=(math.pow,2),min=(min,0),max=(max,0),round=(lambda x:math.floor(x+.5),1))
def formula(s):
    require(isinstance(s,str) and 0<len(s)<=180 and re.fullmatch(r'[0-9a-zA-Z. ,()+*/-]+',s) and not re.search(r'0[xXbBoO]',s) and '//' not in s and '**' not in s,'不支持的公式字符或运算')
    try:tree=ast.parse(s.strip(),mode='eval')
    except (SyntaxError,RecursionError) as ex:raise ValueError('公式语法错误') from ex
    require(sum(1 for _ in ast.walk(tree))<=90,'公式过长')
    def build(n):
        if isinstance(n,ast.Constant) and type(n.value) in (int,float):
            v=float(n.value);require(math.isfinite(v),'非有限常量')
            return lambda t:v
        if isinstance(n,ast.Name) and n.id=='t':return lambda t:t
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.UAdd,ast.USub)):
            a=build(n.operand);return (lambda t:-a(t)) if isinstance(n.op,ast.USub) else a
        if isinstance(n,ast.BinOp):
            a,b=build(n.left),build(n.right)
            if isinstance(n.op,ast.Add):return lambda t:a(t)+b(t)
            if isinstance(n.op,ast.Sub):return lambda t:a(t)-b(t)
            if isinstance(n.op,ast.Mult):return lambda t:a(t)*b(t)
            if isinstance(n.op,ast.Div):return lambda t:a(t)/b(t)
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in FUNCS and not n.keywords:
            fn,count=FUNCS[n.func.id]
            require(len(n.args)==count if count else 2<=len(n.args)<=12,'公式参数数量无效')
            args=[build(x) for x in n.args]
            return lambda t:fn(*(v(t) for v in args))
        raise ValueError('公式只支持 t、有限数、四则运算及允许的确定性数学函数')
    f=build(tree.body)
    def run(t):
        try:value=float(f(t))
        except (ArithmeticError,ValueError) as ex:raise ValueError('公式计算失败，t='+str(t)) from ex
        require(math.isfinite(value),'公式结果非有限')
        return value
    return run
P=Annotated[float,Field(gt=0)]
Triple=Annotated[list[str|float],Field(min_length=3,max_length=3)]
class Loop(Item):
    every_s:P
    until_s:P
class Oscillation(Item):
    amplitude:P=Field(description='平移 m 或旋转 rad')
    frequency_hz:P
    phase_deg:float=Field(default=0,ge=-360,le=360)
class Force(Item):
    equations_N:Triple
    initial_m_s:Vec
    axes:list[Vec]=Field(default=[],max_length=2)
    speed_cap_m_s:P|None=None
    gravity:bool=False
class Torque(Item):
    equations_Nm:Triple
    initial_rad_s:Vec
    constrained:bool=True
    damping_per_s:float=Field(default=0,ge=0)
    limits_rad:list[float]|None=Field(default=None,min_length=2,max_length=2)
    speed_cap_rad_s:P|None=None
    gravity:bool=False
class Knot(Item):
    time_s:float=Field(ge=0)
    speed:float=Field(description='平移 m/s 或旋转 rpm')
class Stroke(Item):
    travel:float=Field(description='有符号的目标行程 m 或转角 rad')
    max_rate:P=Field(description='速度绝对上限 m/s 或 rad/s')
    max_acceleration:P=Field(description='加速度绝对上限 m/s² 或 rad/s²')

class Motion(Item):
    ids:IDs
    kind:Literal['Linear Rotation','Linear Translation','Sinusoidal Rotation','Sinusoidal Translation','Conveyor Translation','Conveyor Rotation','Force Translation','Torque Rotation']
    name:Name
    start_s:float=Field(ge=0)
    end_s:P
    start_m:Vec|None=None
    end_m:Vec|None=None
    speed:float|None=Field(default=None,description='旋转 rpm，平移 m/s')
    acceleration:float=Field(default=0,description='rad/s² 或 m/s²')
    body:bool=False
    coordinate:Literal['world','local']='world'
    point_m:Vec|None=None
    pivot:Literal['manual','center','axis_start']='manual'
    loop:Loop|None=None
    oscillation:Oscillation|None=None
    force:Force|None=None
    torque:Torque|None=None
    stroke:Stroke|None=None
    curve:list[Knot]=Field(default=[],max_length=101)
    @model_validator(mode='after')
    def validate_motion(self):
        unique(self.ids)
        require(self.end_s>self.start_s,'运动时间窗无效')
        if self.loop:
            require(self.loop.every_s>=self.end_s-self.start_s-1e-12 and self.loop.until_s>=self.end_s+self.loop.every_s-1e-12,'循环重叠或不足两次完整周期')
            n=(self.loop.until_s-self.end_s)/self.loop.every_s
            require(math.isfinite(n) and n<=9999 and abs(n-round(n))<1e-8,'为避免末段歧义，循环须在末次结束时截止且不超过 10000 次')
        rot=self.kind.endswith('Rotation')
        require(rot or (self.point_m is None and self.pivot=='manual'),'仅旋转有作用点')
        require(self.pivot=='manual' or self.point_m is None,'自动作用点不能同时手填')
        require(bool(self.force)==self.kind.startswith('Force') and bool(self.torque)==self.kind.startswith('Torque') and
                bool(self.oscillation)==self.kind.startswith('Sinusoidal'),'运动类型和控制参数不匹配')
        if self.force:
            require(self.start_m is None and self.end_m is None and not self.body,'力控制器用 axes，不接受随体和轴端点')
            for a in self.force.axes:require(abs(math.hypot(*a)-1)<1e-8,'约束轴应为单位向量')
            if len(self.force.axes)==2:require(abs(np.dot(*self.force.axes))<1e-8,'两个约束轴须正交')
            if self.force.axes:
                A=np.asarray(self.force.axes)
                # Compare the residual in m/s, not a percentage of each component.
                # Orthogonalize accepted rounded directions before projecting.
                basis,_=np.linalg.qr(A.T,mode='reduced')
                v=np.asarray(self.force.initial_m_s)
                magnitude=math.hypot(*v)
                require(math.isfinite(magnitude),'初速度模长超出可表示范围')
                tol=max(1e-10,16*math.ulp(magnitude))
                require(math.hypot(*(basis@(basis.T@v)-v))<=tol,'初速度不在允许方向内')
            if self.force.speed_cap_m_s:require(math.hypot(*self.force.initial_m_s)<=self.force.speed_cap_m_s,'初速度超限')
        else:require(self.start_m is not None and self.end_m is not None and math.dist(self.start_m,self.end_m)>1e-10,'轴线或方向无效')
        if self.torque:
            t=self.torque
            if t.constrained:
                axis=direction(self)
                magnitude=math.hypot(*t.initial_rad_s)
                require(math.isfinite(magnitude),'初始角速度模长超出可表示范围')
                require(math.hypot(*np.cross(axis,t.initial_rad_s))<max(1e-9,16*math.ulp(magnitude)),'初始角速度必须平行于约束轴')
            if t.limits_rad:require(t.constrained and t.limits_rad[0]<=0<=t.limits_rad[1] and t.limits_rad[0]<t.limits_rad[1],'位移限值须跨越初始零位并启用旋转轴约束')
            if t.speed_cap_rad_s:require(math.hypot(*t.initial_rad_s)<=t.speed_cap_rad_s,'初始角速度超限')
        if self.stroke:
            require(not(self.force or self.torque or self.oscillation or self.curve or self.acceleration) and self.speed is None,'行程规划与其余速度定义互斥')
            stroke_curve(self)
        elif self.force or self.torque or self.oscillation:
            require(self.speed is None and not self.acceleration and not self.curve,'控制器和正弦运动不能混用线性速度')
        elif self.curve:
            require(self.speed is None and not self.acceleration and not self.loop and len(self.curve)>=2 and
                    self.curve[0].time_s==self.start_s and self.curve[-1].time_s==self.end_s and
                    all(b.time_s>a.time_s for a,b in itertools.pairwise(self.curve)),'速度节点必须严格递增、匹配首尾，不能混用循环或固定速度')
        else:require(self.speed is not None,'需要明确速度或速度曲线')
        if self.force or self.torque:
            require(self.coordinate=='world','控制器方程分量须显式使用世界系')
            for s in equations(self):
                fn=formula(s)
                for t in np.linspace(self.start_s,self.loop.until_s if self.loop else self.end_s,33):fn(float(t))
        return self
def equations(m):
    return [str(s).strip() for s in (m.force.equations_N if m.force else m.torque.equations_Nm)]
def direction(m):
    require(m.start_m is not None and m.end_m is not None,'运动轴须指定起点和终点')
    v=[end-start for start,end in zip(m.start_m,m.end_m)]
    length=math.hypot(*v)
    require(math.isfinite(length) and length>0,'运动轴长度必须有限且非零')
    return np.asarray(v)/length
def order(k):
    return 2 if k.startswith('Conveyor') else int('Rotat' in k or 'Torque' in k)
def intervals(start,end,loop):
    n=round((loop.until_s-end)/loop.every_s)+1 if loop else 1
    step=loop.every_s if loop else 0.
    return [(start+i*step,end+i*step) for i in range(n)]
def overlaps(a,b):
    i=j=0
    while i<len(a) and j<len(b):
        if max(a[i][0],b[j][0])<min(a[i][1],b[j][1])-1e-12:return True
        if a[i][1]<=b[j][1]:i+=1
        else:j+=1
    return False
def world(m,rig):
    if m.coordinate=='world':return m
    mat=np.asarray(rig['transform'],float)
    require(mat.shape==(4,4) and np.allclose(mat[3],[0,0,0,1]) and np.allclose(mat[:3,:3].T@mat[:3,:3],np.eye(3),atol=1e-8) and np.linalg.det(mat[:3,:3])>0,'缺少合法刚体变换')
    args={key:(mat@np.r_[getattr(m,key),1])[:3].tolist() for key in ('start_m','end_m','point_m') if getattr(m,key) is not None}
    return m.model_copy(update=dict(args,coordinate='world'))
def stroke_curve(m):
    s=m.stroke;T=m.end_s-m.start_s;d=abs(s.travel)
    require(d>0,'目标位移不能为零')
    ramp=min(.5*T,T-d/s.max_rate)
    require(ramp>1.e-10 and T-ramp>1.e-10,'给定时间与速度上限不足以完成行程')
    v=s.travel/(T-ramp);a=abs(v)/ramp
    require(a<=s.max_acceleration*(1+1e-12),'加速度不足，至少需要 '+str(a)+' SI')
    if m.kind.endswith('Rotation'):v*=30/math.pi
    knots=[Knot(time_s=m.start_s,speed=0.),Knot(time_s=m.start_s+ramp,speed=v)]
    if T-2*ramp>1.e-12*T:knots.append(Knot(time_s=m.end_s-ramp,speed=v))
    knots.append(Knot(time_s=m.end_s,speed=0.))
    require(all(b.time_s>a.time_s for a,b in itertools.pairwise(knots)),'时间分辨率不足')
    return knots

def segments(m):
    if not (m.curve or m.stroke):return [m]
    knots=m.curve or stroke_curve(m)
    scale=math.pi/30 if m.kind.endswith('Rotation') else 1.
    pieces=[]
    for i,(a,b) in enumerate(itertools.pairwise(knots)):
        update=dict(name=m.name+'_%03d'%(i+1),start_s=a.time_s,end_s=b.time_s,speed=a.speed,curve=[],stroke=None,
                    acceleration=(b.speed-a.speed)*scale/(b.time_s-a.time_s))
        if m.loop:update['loop']=dict(every_s=m.loop.every_s,until_s=b.time_s+(m.loop.until_s-m.end_s))
        pieces.append(Motion.model_validate(m.model_dump()|update))
    if m.stroke:
        scale=math.pi/30 if m.kind.endswith('Rotation') else 1.
        distance=0.
        for x in pieces:
            dt=x.end_s-x.start_s;v0=x.speed*scale;v1=v0+x.acceleration*dt
            require(max(abs(v0),abs(v1))<=m.stroke.max_rate*(1+1e-8) and abs(x.acceleration)<=m.stroke.max_acceleration*(1+1e-8),'分段精度超限')
            distance+=.5*(v0+v1)*dt
        require(math.isclose(distance,m.stroke.travel,rel_tol=1e-8),'行程积分不一致')
    return pieces

def compile_one(m):
    args=dict(start_time=m.start_s,end_time=m.end_s)
    expect={'name':m.name,'type':m.kind,'enabled':1,'start time':m.start_s,'end time':m.end_s,'loop':int(bool(m.loop))}
    if m.loop:
        args.update(loop_toggled=True,loop_interval_time=m.loop.every_s,loop_until_time=m.loop.until_s)
        expect.update({'loop interval':m.loop.every_s,'loop end time':m.loop.until_s})
    rot=m.kind.endswith('Rotation')
    if not m.force:
        args['moves_with_body']=m.body
        expect.update({'moves with body':int(m.body),'start point':m.start_m,'end point':m.end_m})
        if rot:
            point=m.point_m or m.start_m
            index={'center':0,'manual':1,'axis_start':2}[m.pivot]
            args.update(rotation_start_point=m.start_m,rotation_end_point=m.end_m,rotation_active_poa=[i==index for i in range(3)])
            expect['active point of action']=index
            if index==1:
                args['rotation_poa']=point;expect['point of action']=point
        else:args.update(start_point=m.start_m,end_point=m.end_m)
    if m.force or m.torque:
        c=m.force or m.torque;prefix='force' if m.force else 'torque'
        cap=c.speed_cap_m_s if m.force else c.speed_cap_rad_s
        expect.update({'type':prefix.title()+' Controller','gravity enabled':int(c.gravity),'enable speed cap':int(cap is not None)})
        args[prefix+'_gravity_enabled']=c.gravity
        args[prefix+('_speed_limit_enabled' if m.force else '_ang_speed_limit_enabled')]=cap is not None
        if cap:
            args[prefix+('_speed_limit_value' if m.force else '_ang_speed_limit_value')]=cap
            expect['speed cap val']=cap
        for k,v in zip('xyz',equations(m)):args[prefix+'_'+k]=v;expect[k+' equation']=v
        if m.force:
            args.update(force_init_velocity=c.initial_m_s,force_axis_constrained_enabled=bool(c.axes))
            expect.update({'initial velocity':c.initial_m_s,'axes constrained':int(bool(c.axes)),'damping coeff':0.})
            if c.axes:
                args['force_num_axis_constrained']=len(c.axes);expect['num axes']=len(c.axes)
                for i,v in enumerate(c.axes):
                    args['force_constraint_axis_'+str(i+1)]=v;expect[('first axis','second axis')[i]]=v
        else:
            args.update(torque_initial_ang_velocity=c.initial_rad_s,torque_damping_coefficient=c.damping_per_s,
                        torque_rotation_axis_constrained=c.constrained,torque_displacement_limit_enabled=bool(c.limits_rad))
            expect.update({'initial angular velocity':c.initial_rad_s,'damping coeff':c.damping_per_s,'rot axis constrained':int(c.constrained),'ang disp limited':int(bool(c.limits_rad))})
            if c.limits_rad:
                args.update(torque_min_displacement=c.limits_rad[0],torque_max_displacement=c.limits_rad[1])
                expect.update({'min ang disp':c.limits_rad[0],'max ang disp':c.limits_rad[1]})
    elif m.oscillation:
        x=m.oscillation
        args.update(sinusoid_frequency=x.frequency_hz,sinusoid_offset=math.radians(x.phase_deg),sinusoid_magnitude=x.amplitude)
        expect.update({'displacement magnitude':x.amplitude,'offset':math.radians(x.phase_deg),'frequency':x.frequency_hz,
                       'displacement':(direction(m)*x.amplitude).tolist()})
    elif rot:
        args.update(rotation_init_angular_velocity_value=m.speed*math.pi/30,rotation_init_angular_acceleration_value=m.acceleration)
        expect.update({'initial angular velocity':m.speed*math.pi/30,'angular acceleration':m.acceleration})
    else:
        args.update(translation_init_velocity_value=m.speed,translation_init_acceleration_value=m.acceleration)
        expect.update({'initial velocity':m.speed,'acceleration':m.acceleration})
    return dict(name=m.name,kind=m.kind,args=args,expected=expect)


class Edit(Item):
    action:Literal['delete','rename','copy','replace']
    geometry_id:int=Field(ge=0)
    name:str=Field(min_length=1,max_length=200)
    new_name:Name|None=None
    to_id:int|None=Field(default=None,ge=0)

def from_record(i,v,new_name=None):
    k=v['type'];rot='Rotation' in k or 'Torque' in k
    require(v.get('enabled')==1,'不重建停用运动')
    require(np.allclose(v.get('local transform',np.eye(4)),np.eye(4),atol=1e-10),'已有非平凡局部变换，不能无损重建')
    args=dict(ids=[i],name=new_name or v['name'],kind=k,start_s=v['start time'],end_s=v['end time'],body=bool(v.get('moves with body')))
    if v.get('loop'):args['loop']=dict(every_s=v['loop interval'],until_s=v['loop end time'])
    if k!='Force Controller':
        args.update(start_m=v['start point'],end_m=v['end point'])
    if rot:
        pos=v['active point of action']
        require(pos in (0,1,2),'未知作用点')
        args['pivot']=['center','manual','axis_start'][pos]
        if pos==1:args['point_m']=v['point of action']
    if k.endswith('Controller'):
        q=[v[a+' equation'] for a in 'xyz'];cap=v['speed cap val'] if v['enable speed cap'] else None
        if k=='Torque Controller':
            args.update(kind='Torque Rotation',torque=dict(equations_Nm=q,initial_rad_s=v['initial angular velocity'],
                constrained=bool(v['rot axis constrained']),gravity=bool(v['gravity enabled']),speed_cap_rad_s=cap,
                limits_rad=[v['min ang disp'],v['max ang disp']] if v['ang disp limited'] else None,damping_per_s=v['damping coeff']))
        else:
            require(not v.get('damping coeff'),'无法经该版本的力控制 API 无损重建阻尼')
            args.update(kind='Force Translation',force=dict(equations_N=q,initial_m_s=v['initial velocity'],gravity=bool(v['gravity enabled']),
                speed_cap_m_s=cap,axes=[v[k] for k in ['first axis','second axis'][:v['num axes']]] if v['axes constrained'] else []))
    elif k.startswith('Sinusoidal'):
        args.update(oscillation=dict(amplitude=v['displacement magnitude'],phase_deg=math.degrees(v['offset']),frequency_hz=v['frequency']))
    elif rot:args.update(speed=v['initial angular velocity']*30/math.pi,acceleration=v['angular acceleration'])
    else:args.update(speed=v['initial velocity'],acceleration=v['acceleration'])
    return Motion.model_validate(args)

def plan(motions,edits,a):
    ids={x['id']:x for x in a['parts']}
    old=a['kinematics'];rig=a.get('rig',{})
    deleted=[];created=[];retained=[];warnings=[]
    additions=list(motions)
    for edit in edits:
        i=edit.geometry_id;k=str(i)+'/'+edit.name
        require(k in old and i in ids,'运动目标不存在 '+k)
        if edit.action!='copy':
            require(k not in deleted,'不可重复编辑 '+k)
            deleted.append(k)
        if edit.action in ('copy','rename'):
            require(edit.new_name and (edit.action=='copy' or edit.to_id is None),'需指定新名称，重命名不能跨零件')
            target=i if edit.to_id is None else edit.to_id
            obj=from_record(target,old[k],edit.new_name)
            predicted=compile_one(obj)['expected']
            require(all(v==old[k].get(field) or field=='name' or isinstance(v,float) and math.isclose(v,old[k].get(field),abs_tol=1e-12) for field,v in predicted.items()),'无法无损复制既有运动')
            additions.append(obj)
        else:
            require(edit.to_id is None and edit.new_name is None,'删除或替换不应指定新名或目的对象')
            if edit.action=='replace':require(any(i in m.ids and m.name==edit.name and not (m.curve or m.stroke) for m in motions),'替换时须在 motions 提供同名完整定义')
            else:require(not any(i in m.ids and m.name==edit.name for m in motions),'同名重建请使用 replace')
    if deleted:warnings.append('只删除新副本中的指定运动。改名和替换通过末尾重建实现，需核对外部名称引用。')
    keys=set();busy={};last={}
    for key,v in old.items():
        if key in deleted:continue
        retained.append(key);keys.add(key)
        idx=int(key.split('/',1)[0]);last[idx]=order(v['type'])
        if v.get('enabled') and v['type'].endswith('Controller'):
            loop=Loop(every_s=v['loop interval'],until_s=v['loop end time']) if v.get('loop') and v.get('loop interval',0)>0 else None
            if loop:require(0<=(loop.until_s-v['end time'])/loop.every_s<=9999,'已有控制器循环范围不可核实')
            busy.setdefault((idx,v['type']),[]).extend(intervals(v['start time'],v['end time'],loop))
    for m in sorted(additions,key=lambda x:order(x.kind)):
        for i in m.ids:
            require(i in ids and ids[i]['kind']==1,'运动必须指定已有实体 ID')
            info=rig.get(str(i),{})
            if m.pivot=='center':require(info.get('center_m') is not None and (info.get('mass_kg') or 0)>0,'质心作用点需已知质量和质心')
            if m.torque or m.force:
                require(not a.get('dynamic_domain'),'动态域与力、力矩控制器不能组合')
                require((info.get('mass_kg') or 0)>0,'控制器需要已保存非零质量，禁止代填 '+str(i))
                if m.torque:require(len(info.get('inertia',[]))>=3 and min(info['inertia'][:3])>0,'力矩控制器需要有效惯量')
                warnings.append('方程按绝对时间检查有限采样点，不能排除点间奇异。受力响应依赖实际接触，不推算颗粒反馈。')
            if m.oscillation:warnings.append('正弦相位由度转弧度写入 offset，幅值按 m 或 rad，实际运动方向和相位需原生对照。')
            for x in segments(world(m,info)):
                require(len(created)<2000,'单次运动条目超过 2000')
                k=str(i)+'/'+x.name
                require(k not in keys,'重名运动 '+k)
                keys.add(k)
                require(last.get(i,-1)<=order(x.kind),'不能在已有旋转或输送带之后插入较早类别，请先重排相关运动')
                last[i]=order(x.kind)
                item=compile_one(x)
                if m.force or m.torque:
                    active=intervals(x.start_s,x.end_s,x.loop)
                    used=busy.setdefault((i,item['expected']['type']),[])
                    require(len(used)+len(active)<=50000,'单对象控制器周期过多')
                    require(not overlaps(sorted(used),active),'同类控制器存在重叠时间段 '+k)
                    used.extend(active)
                created.append(dict(item,key=k,id=i,geometry=ids[i]['name'],normalized=x.model_dump()|{'ids':[i]}))
    return dict(delete=deleted,create=created,retained=retained,warnings=list(dict.fromkeys(warnings)))

def verify(program,before,after,eq,poses=None):
    a=after['kinematics'];b=before['kinematics']
    byid={}
    for k in program['retained']:
        eq(b[k],a[k],'原运动 '+k)
        byid.setdefault(k.split('/',1)[0],[]).append(k)
    for item in program['create']:
        key=item['key'];x=a[key]
        byid.setdefault(str(item['id']),[]).append(key)
        for k,v in item['expected'].items():eq(v,x[k],key+'/'+k)
    eq(sum(len(x) for x in byid.values()),len(a),'运动总数')
    for i,keys in byid.items():eq(keys,[k for k in a if k.startswith(i+'/')],'运动顺序 '+i)
    for i,v in before['rig'].items():eq(v|((poses or {}).get(i,{})),after['rig'][i],'原几何质量、变换与网格 '+i)


class Placement(Item):
    ids:IDs
    axis:Vec=Field(default=[0.,0.,1.])
    angle_deg:float=0.
    pivot_m:Vec=Field(default=[0.,0.,0.])
    translate_m:Vec=Field(default=[0.,0.,0.])

def placement(a,changes):
    from .timeline import rotation
    out={};parts={v['id']:v for v in a['parts']}
    for c in changes:
        require(abs(math.hypot(*c.axis)-1)<1e-9,'初始姿态轴须为世界系单位向量')
        R=rotation(c.axis,math.radians(c.angle_deg))
        M=np.eye(4);M[:3,:3]=R;M[:3,3]=np.asarray(c.translate_m)+c.pivot_m-R@c.pivot_m
        require(not np.allclose(M,np.eye(4),atol=1e-13,rtol=0),'初始变换为空')
        for i in c.ids:
            j=str(i);r=a['rig'].get(j)
            require(j not in out and r and parts[i]['kind']==1,'几何变换目标重复或不是实体')
            require(not r['parent'] and not any(x['parent']==r['name'] for x in a['rig'].values()),'不改变已有父子装配的初始姿态')
            require(not any(k.startswith(j+'/') for k in a['kinematics']) and not any(x['id']==i for x in a['factories']),'先明确已有运动轴或工厂如何联动，再变换初始姿态')
            H=np.asarray(r['transform'],float)
            require(H.shape==(4,4) and np.allclose(H,np.asarray(r['user_transform'],float),atol=1e-10,rtol=0)
                and np.allclose(np.asarray(r['simulation_transform'],float),np.eye(4),atol=1e-10,rtol=0)
                and np.allclose(H[3],[0,0,0,1]) and np.allclose(H[:3,:3].T@H[:3,:3],np.eye(3),atol=1e-9)
                and np.linalg.det(H[:3,:3])>0,'不能无损转换该初始变换')
            v=(M@H).tolist()
            out[j]=dict(transform=v,user_transform=v)
    return out

