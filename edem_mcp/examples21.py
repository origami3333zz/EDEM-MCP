"""验收使用的演示值，仅验证接口与回读。"""
from copy import deepcopy

def chains(basic,packing):
    def model(name,**kw):return dict(name=name,**kw)
    def pairs(name,row,wall=False,**kw):
        names=['Sand~Steel','Clay~Steel'] if wall else ['Sand~Sand','Sand~Clay','Clay~Clay']
        return model(name,pairs={n:[row[0]*(1+i*.1)]+row[1:] for i,n in enumerate(names)},**kw)
    base=model('Hertz-Mindlin (no slip)')
    roll=model('Standard Rolling Friction')
    ss='SurfaceSurface';sg='SurfaceGeometry';ef='ExternalForces'
    flow=dict(density_kg_m3=1.2,viscosity_pa_s=.000018,scale=1.,velocity_m_s=[.1,0,0])
    a={ss:[pairs('Edinburgh Elasto-Plastic Adhesion',[-.0001,1.,.5,1.,1.,2/3]),model('Type C Rolling Friction',
         rolling=dict(stiffness=3.,damping_ratio=.3,tangent_only=True,undamped_only=True))],
       sg:[base,roll,pairs('Archard Wear',[1e-10],True)]}
    b={ss:[base,roll,pairs('Linear Cohesion V2',[1000.])],
       sg:[base,roll,pairs('Oka Wear',[.01,1.,1.],True)],ef:[model('Schiller and Naumann Drag',flow=flow)]}
    c={ss:[base,roll,pairs('Bonding V2',[1e8,0.,1e8,0.,2e5,2e5,.5],torque_feedback=False)]}
    d={ss:[base,roll,model('Heat Conduction',conductivity_W_mK={'Pair':1.,'Ball':2.})],
       ef:[model('Temperature Update',heat_capacity_J_kgK={'Pair':900.,'Ball':1000.})]}
    e={ss:[pairs('Hysteretic Spring',[.5,.85],yield_pa={'Pair':2600000.,'Ball':2600000.}),model('RVD Rolling Friction')],
       ef:[model('Electrostatics',screen_m=.005)]}
    h={ss:[pairs('Linear Spring',[.5]),model('No Rolling Friction Model')],ef:[model('Morsi and Alexander Drag',flow=flow)]}
    cases={}
    for n,chain in zip(['eepa','cohesion','bond2','heat','elastic','spring'],[a,b,c,d,e,h]):
        s=deepcopy(basic);s.update(chains=chain,provenance='模型字段回读演示，非标定参数')
        s.pop('engine',None);s.pop('goals',None);cases[n]=s
    s=deepcopy(packing);s['particles']=s['particles'][1:]
    for k in ['packing','instances','periodic','boxes']:s.pop(k,None)
    s['chains']={ss:[base,roll,model('Spinning Friction')]}
    cases['spin']=s
    return cases
