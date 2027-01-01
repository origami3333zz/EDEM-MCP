"""2.1 中公式、时间线、位姿和力学量的独立解析对照。"""
import math
import numpy as np
import pytest
from edem_mcp.motion import Motion,formula,world,segments,plan,compile_one,from_record,Edit,placement,Placement
from edem_mcp.timeline import state,compose,rotation,hierarchy,Parent,matrices,refine,speed_bound
from edem_mcp.controllers import integrate
from edem_mcp.sensors import local_particles
from edem_mcp.chains import verify_chains
from edem_mcp.engineering import Recipe

L=dict(ids=[1],name='Slide',kind='Linear Translation',start_s=0.,end_s=1.,start_m=[0,0,0],end_m=[1,0,0],speed=1.)
R=L|dict(kind='Linear Rotation',end_m=[0,0,1],speed=60.)
T=R|dict(kind='Torque Rotation',speed=None,torque=dict(equations_Nm=[0,0,2],initial_rad_s=[0,0,0]))
F=dict(ids=[1],name='Go',kind='Force Translation',start_s=0.,end_s=1.,force=dict(equations_N=[2,0,0],initial_m_s=[0,0,0]))
rig=dict(parent='',name='G',inherit_rotation=True,transform=np.eye(4).tolist(),user_transform=np.eye(4).tolist(),simulation_transform=np.eye(4).tolist(),mass_kg=2.,inertia=[1,2,3])
A=dict(parts=[dict(id=1,name='G',kind=1)],rig={'1':rig},kinematics={},factories=[])
def motion(s):return Motion.model_validate(s)

@pytest.mark.parametrize('expr',['eval(1)','foo(t)','os.system(t)','1/0','pow(30,3000)','2**3','2//3','-1e500','sqrt(-1)','x','t[0]','random()','()','t if t else 1','abs()','pow(t)','1+','t,1','atan2(3)','min(0)','__class__','1e309','t=1','t>0','[1]'])
def test_invalid_formula(expr):
    with pytest.raises(ValueError):formula(expr)(1.)

@pytest.mark.parametrize('expr,value',[('atan2(1,1)',math.pi/4),('sin(t)+cos(t)',math.sin(.2)+math.cos(.2)),('abs(-2.5)',2.5),('pow(t,2)*25',1.),('1e-2 + 2*(t-.1)',.21),('min(5,6,7)',5)])
def test_formula(expr,value):
    assert abs(formula(expr)(.2)-value)<1e-12

@pytest.mark.parametrize('spec',[L|dict(ids=[1,1]),L|dict(speed=None),L|dict(end_s=0.),R|dict(start_m=[0,0,1]),L|dict(point_m=[0,0,0]),L|dict(body=1),
    L|dict(loop=dict(every_s=.9,until_s=1.9)),L|dict(loop=dict(every_s=1.,until_s=2.5)),L|dict(loop=dict(every_s=1.,until_s=10001.)),
    L|dict(speed=float('nan')),R|dict(speed=None,curve=[dict(time_s=0,speed=1)]),L|dict(kind='Force Translation'),
    T|dict(torque=T['torque']|dict(limits_rad=[.1,.2])),T|dict(torque=T['torque']|dict(initial_rad_s=[1,0,0])),
    T|dict(torque=T['torque']|dict(equations_Nm=['1/(t-.5)',0,0])),
    F|dict(force=F['force']|dict(axes=[[1,0,0],[1,0,0]])),F|dict(force=F['force']|dict(axes=[[0,1,0]],initial_m_s=[1,0,0])),
    F|dict(force=F['force']|dict(axes=[[0,2,0]])),F|dict(coordinate='local'),R|dict(pivot='center',point_m=[1,2,3])])
def test_invalid_motion(spec):
    with pytest.raises(ValueError):motion(spec)

@pytest.mark.parametrize('t,distance,speed',[(0.,0.,1.),(.5,.5,1.),(1.,1.,0.),(1.5,1.,0.),(2.,1.,1.),(4.5,2.5,1.),(5.,3.,0.),(12.,3.,0.)])
def test_loop(t,distance,speed):
    assert state(motion(L|dict(loop=dict(every_s=2.,until_s=5.))),t)==(distance,speed,bool(speed))

def test_signed_speed_and_reversal():
    m=motion(R|dict(speed=None,curve=[dict(time_s=t,speed=v) for t,v in [(0,0),(.5,60),(1,-60)]]))
    a,b=segments(m)
    assert math.isclose(a.acceleration,4*math.pi) and math.isclose(b.acceleration,-8*math.pi)
    assert math.isclose(sum(state(x,1.)[0] for x in [a,b]),math.pi/2)
    assert state(b,.75)[1]==0.

def test_swing_and_belt():
    m=motion(L|dict(kind='Sinusoidal Translation',speed=None,oscillation=dict(amplitude=.2,frequency_hz=2.)))
    assert math.isclose(state(m,.125)[0],.2)
    H,row=compose(motion(R|dict(kind='Conveyor Rotation')),np.eye(4),.25)
    assert row['surface_only'] and np.allclose(H,np.eye(4)) and math.isclose(row['radians'],math.pi/2)

def test_body_and_world():
    H,_=compose(motion(R),np.eye(4),.25)
    a,_=compose(motion(L|dict(body=True)),H,.25);b,_=compose(motion(L),H,.25)
    assert np.allclose(a[:3,3],[0,.25,0]) and np.allclose(b[:3,3],[.25,0,0])
    x=world(motion(L|dict(coordinate='local')),dict(transform=H))
    assert np.allclose(x.end_m,[0,1,0])
    with pytest.raises(ValueError):world(motion(L|dict(coordinate='local')),dict(transform=-H))
    result=placement(A,[Placement(ids=[1],axis=[0,0,1],angle_deg=90.,pivot_m=[1,0,0])])
    assert np.allclose(np.asarray(result['1']['transform'])[:3,3],[1,-1,0])

def test_hierarchy():
    a=dict(rig={'1':rig,'2':rig|dict(name='B')})
    edges,seq=hierarchy(a,[Parent(child=2,parent=1)],[2])
    poses,_=matrices(.25,seq,{1:[motion(R)],2:[motion(L|dict(body=True))]},edges,a['rig'])
    assert np.allclose(poses[2][:3,3],[0,.25,0])
    with pytest.raises(ValueError):hierarchy(a,[Parent(child=2,parent=1),Parent(child=1,parent=2)],[1,2])

def test_time_bound():
    b=speed_bound(1,np.array([[1.,0.,1.],[2.,0.,1.]]),{1:[motion(R)]},{},{})
    assert math.isclose(b,4*math.pi)
    samples=refine([0.,.5,1.],b,.1)
    assert max(np.diff(samples))*b/2<=.1000001
    with pytest.raises(ValueError):refine([0.,1.],b,1e-8)

@pytest.mark.parametrize('s',[R,L,T,F,R|dict(pivot='axis_start'),R|dict(pivot='center'),L|dict(kind='Conveyor Translation')])
def test_roundtrip(s):
    m=motion(s);e=compile_one(m)['expected']
    assert compile_one(from_record(1,e))['expected']==e

def test_guard():
    with pytest.raises(ValueError):plan([motion(F),motion(F|dict(name='Other'))],[],A)
    with pytest.raises(ValueError):plan([motion(F)],[],A|dict(dynamic_domain=True))
    with pytest.raises(ValueError):plan([motion(T)],[],A|dict(rig={'1':rig|dict(mass_kg=None)}))
    assert len(plan([motion(F),motion(F|dict(name='Other',start_s=1.,end_s=2.))],[],A)['create'])==2
    with pytest.raises(ValueError):plan([], [Edit(action='delete',geometry_id=1,name='A')],A)

def calc(spec,ext=None,arm=None):
    return integrate(motion(spec),rig,[0.,0.,-9.81],[0.,1.],np.zeros((2,3)) if ext is None else np.asarray(ext),2. if spec.get('torque') else None,None,.001,arm)[0][-1]
def test_force_response():
    x=calc(F)
    assert np.allclose(x['offset_m'],[.5,0,0]) and np.allclose(x['velocity_m_s'],[1,0,0])
    x=calc(F,[[0,0,0],[2,0,0]])
    assert abs(x['offset_m'][0]-2/3)<1e-6
    x=calc(F|dict(force=F['force']|dict(axes=[[0,0,1]],gravity=True)))
    assert np.allclose(x['offset_m'],[0,0,-4.905])
def test_torque_response():
    x=calc(T)
    assert math.isclose(x['angle_rad'],.5) and math.isclose(x['omega_rad_s'],1.)
    x=calc(T|dict(torque=T['torque']|dict(damping_per_s=1.)))
    assert abs(x['angle_rad']-math.exp(-1))<1e-6
    x=calc(T|dict(torque=T['torque']|dict(limits_rad=[-.1,.1],speed_cap_rad_s=.2)))
    assert x['angle_rad']==.1 and x['omega_rad_s']==0 and x['travel_limited_in_interval'] and x['speed_limited_in_interval']
    with pytest.raises(ValueError):calc(T|dict(end_m=[1,0,0],torque=T['torque']|dict(gravity=True)))

def test_relative_sensor_velocity():
    H=np.eye(4);H[:3,3]=[1,0,0];D=np.zeros((4,4));D[1,0]=1.;D[0,1]=-1.;D[0,3]=2.
    x=local_particles([dict(position=[3,0,0],velocity=[2,2,0])],H,D)[0]
    assert np.allclose(x['position'],[2,0,0]) and np.allclose(x['velocity'],[0,0,0])

@pytest.mark.parametrize('name,vals',[('Edinburgh Elasto-Plastic Adhesion',[.1,1,.7,1,1,1]),('Linear Spring',[0.]),('Linear Cohesion V2',[-1]),('Spinning Friction',[]),('Oka Wear',[1,1,1]),('Heat Conduction',[])])
def test_invalid_model(name,vals):
    chain=[dict(name=name,pairs={'A~A':vals} if vals else {})]
    if name not in ['Linear Spring','Edinburgh Elasto-Plastic Adhesion']:chain.insert(0,dict(name='Hertz-Mindlin (no slip)'))
    s=Recipe(provenance='测试',chains={'SurfaceSurface':chain})
    with pytest.raises(ValueError):verify_chains(s,{'chains':{'SurfaceSurface':[]}}, {'A'},{'B'},['multisphere'])


@pytest.mark.parametrize('kind,target,limit,acc,n',[(L,1.,2.,5.,2),(L,-.1,.15,1.,3),(R,-2*math.pi,10.,30.,3),(R,math.pi,10.,20.,2)])
def test_stroke(kind,target,limit,acc,n):
    m=motion(kind|dict(speed=None,stroke=dict(travel=target,max_rate=limit,max_acceleration=acc),loop=dict(every_s=2,until_s=5)))
    sections=segments(m)
    assert len(sections)==n
    for t,j in [(0,0),(1.1,1),(2.,1),(3.,2),(5.,3)]:
        assert math.isclose(sum(state(x,t)[0] for x in sections),target*j,abs_tol=1.e-10)

@pytest.mark.parametrize('target,rate,acc',[(1,1,100),(1,3,3),(0,2,2)])
def test_infeasible(target,rate,acc):
    with pytest.raises(ValueError):motion(L|dict(speed=None,stroke=dict(travel=target,max_rate=rate,max_acceleration=acc)))

def test_response():
    from edem_mcp.response import response
    def group():
        for t in [0.,.25,.5,1.]:
            H=np.eye(4);H[:3,3]=[0.,0.,.03*t];H[:3,:3]=rotation([0,0,1],t*math.pi/2)
            yield t,[dict(frame=t,name='Blade',center=[0,0,0],moment_c=[0,0,-2],force=[0,0,-3],transform=H)]
    args=[['Blade'],[0,0,1],[0,0,0]]
    rows,s=response(group(),*args,20.,None,None,[.1,.2])
    assert abs(s['last']['work_J']-(math.pi+.09))<1e-12 and abs(s['last']['rotary_J']-math.pi)<1e-12
    assert abs(s['mean_shear_Pa']-3/(math.pi*.007))<1e-9
    with pytest.raises(ValueError):response(group(),*args,100.,None,None,None)
    with pytest.raises(ValueError):response(group(),*args,1.,None,None,None)
    with pytest.raises(ValueError):response(group(),['Blade'],[0,1,0],[0,0,0],20.,None,None,None)

def test_permit_target_lookup_without_issuing():
    from edem_mcp.server import edem_authorize
    result=edem_authorize('edem_queue',{'identifier':'0'*32,'action':'status'},'SOLVE')
    assert not result['ok'] and result['error']['code']=='INVALID_INPUT' and '无需' in result['error']['message']

def test_four_kinds_unrelated_rejected():
    for spec in [F|dict(speed=1.),T|dict(force=F['force']),L|dict(pivot='center'),L|dict(kind='Sinusoidal Translation')]:
        with pytest.raises(ValueError):motion(spec)


@pytest.mark.parametrize('height,expected',[(1.,True),(2.,False),(3.,False)])
def test_strict_intersection(tmp_path,height,expected):
    from edem_mcp.crossings import diagnose
    import struct
    mesh=tmp_path/'query.bin'
    faces=[[[.2,.2,-2.],[.2,.2,1.],[.4,.3,1.]],[[0,0,0],[1,0,0],[0,1,0]]]
    with mesh.open('xb') as f:
        f.write(bytes(52))
        for i,v in enumerate(faces):
            f.write(struct.pack('<iii',1-i,i,1));f.write(np.array(v,'<f8').tobytes())
    h=np.eye(4);h[2,3]=height
    result=diagnose(mesh,0,1,{0:h,1:np.eye(4)})
    assert result['confirmed'] is expected
    if expected:assert np.allclose(result['witnesses'][0]['point_m'],[.2,.2,0])

