"""按本机 EDEMpy 1.5 的模型类型、作用域与原生列定义编译有序链。"""
from .configure import Item,Vec,unique
from .core import require
from pydantic import Field
from typing import Annotated

Pos=Annotated[float,Field(gt=0)]
class Flow(Item):
    density_kg_m3:Pos
    viscosity_pa_s:Pos
    velocity_m_s:Vec
    scale:Pos
class Rolling(Item):
    stiffness:Pos
    damping_ratio:float=Field(ge=0)
    tangent_only:bool
    undamped_only:bool
class Model(Item):
    name:str
    pairs:dict[str,list[float]]={}
    rolling:Rolling|None=None
    flow:Flow|None=None
    screen_m:Pos|None=None
    torque_feedback:bool|None=None
    yield_pa:dict[str,Pos]={}
    conductivity_W_mK:dict[str,Pos]={}
    wall_K:dict[str,Pos]={}
    heat_capacity_J_kgK:dict[str,Pos]={}

HM='Hertz-Mindlin (no slip)'
EEPA='Edinburgh Elasto-Plastic Adhesion'
BASE={HM:[],'Hertz-Mindlin with JKR':['value'],'Hertz-Mindlin with JKR V2':['value'],'Linear Spring':['value'],
      'Hysteretic Spring':['damping','stiffness'],
      EEPA:['constPullOffForce','surfaceEnergy','contactPlasticityRatio','slopeExponential','tensileExponential','tangentStiffMultiplier']}
ROLL={'No Rolling Friction Model','Standard Rolling Friction','Type C Rolling Friction','RVD Rolling Friction'}
SPIN={'No Spinning Friction Model','Spinning Friction'}
WEAR={'Archard Wear','Oka Wear','Relative Wear'}
EXTRAS={**{n:[] for n in ROLL|SPIN},'Relative Wear':[],'Heat Conduction':[],'Linear Cohesion V2':['value'],
        'Archard Wear':['value'],'Oka Wear':['wearConstant','vickersHardness','scalingFactor'],
        'Bonding V2':['normalStiffness','normalRange','tangStiffness','tangRange','normalStrength','shearStrength','bondDiskScale']}
DRAG={'Schiller and Naumann Drag','Morsi and Alexander Drag'}
BODY=DRAG|{'Temperature Update','Electrostatics'}
def pair(k):return tuple(sorted(k.split('~')))

def verify_chains(s,a,bulk,wall,shapes):
    out={}
    if not s.chains:return out
    particles=set(a.get('shapes',{}))|{x.name for x in s.particles}
    geometry={x['name'] for x in a.get('parts',[]) if x['kind']==1}|{v.name for v in s.boxes+s.geometry_copies if v.kind=='Physical'}
    for group,chain in s.chains.items():
        old={m['name']:m for m in a['chains'][group]}
        names=[x.name for x in chain];unique(names)
        body=group=='ExternalForces';ss=group=='SurfaceSurface'
        require(chain and (set(names)<=BODY if body else names[0] in BASE and set(names[1:])<=EXTRAS.keys()),'需给出完整受支持链，接触链首项为基模型')
        require(set(old)<=(BODY if body else set(BASE)|set(EXTRAS)) and all(not x['attrs'].get('model source') for x in old.values()),'未知模型或插件不可重建')
        require(group=='SurfaceGeometry' or not set(names)&WEAR,'磨损仅用于颗粒与设备')
        require(ss or 'Bonding V2' not in names,'成键仅适用颗粒间')
        for family in (WEAR,ROLL,SPIN,DRAG):require(len(family.intersection(names))<=1,'同类模型互斥 '+str(names))
        require(not SPIN.intersection(names) or set(shapes)=={'polyhedral'},'旋转摩擦仅限纯多面体')
        require('polyhedral' not in shapes or not set(names)&{'Bonding V2','RVD Rolling Friction','Hertz-Mindlin with JKR V2','Hysteretic Spring'},'模型与多面体不兼容')
        require(not set(names)&{'Electrostatics'} or set(shapes)=={'multisphere'},'静电仅限多球')
        require('Heat Conduction' not in names or names[0]==HM,'导热采用 Hertz-Mindlin (no slip)')
        needed={tuple(sorted((x,y))) for x in bulk for y in (bulk if ss else wall)}
        out[group]=[]
        for x in chain:
            n=x.name;cols=(BASE|EXTRAS).get(n,[])
            extras=set(k for k,v in x.model_dump().items() if v is not None and v!={})-{'pairs','name'}
            allowed={'Type C Rolling Friction':{'rolling'},'Electrostatics':{'screen_m'},'Bonding V2':{'torque_feedback'},
                'Hysteretic Spring':{'yield_pa'},'Heat Conduction':{'conductivity_W_mK'}|(set() if ss else {'wall_K'}),
                'Temperature Update':{'heat_capacity_J_kgK'}}.get(n,{'flow'} if n in DRAG else set())
            require(extras==allowed,n+' 专用参数需要 '+str(sorted(allowed)))
            require(len(x.pairs)==len({pair(k) for k in x.pairs}) and {pair(k) for k in x.pairs}==(needed if cols else set()),'模型材料对须精确覆盖 '+str(needed))
            require(not cols or needed,'模型没有可用材料对')
            for key,vals in x.pairs.items():
                require(len(vals)==len(cols),'需要参数 '+str(cols))
                require(all(len(v.encode())<256 and ' <> ' not in v for v in pair(key)),'材料名长度或分隔符不符')
                require(min(vals[1:] if n==EEPA else vals)>=0,'参数不可为负')
                if n=='Linear Spring':require(vals[0]>0,'特征速度须为正')
                if n==EEPA:require(vals[0]<=0 and vals[2]<1 and min(vals[3:])>0,'EEPA 拉脱力应非正，塑性比 <1，指数和倍率须为正')
                if n=='Oka Wear':require(min(vals[1:])>0,'维氏硬度和缩放须为正')
                if n=='Hysteretic Spring':require(vals[1]>0,'刚度因子须为正')
                if n=='Bonding V2':require(min(vals[i] for i in (0,2,4,5,6))>0 and vals[1]<=vals[0] and vals[3]<=vals[2],'键合强度、刚度、半径倍率或波动范围无效')
            attrs=old.get(n,{}).get('attrs',{}).copy()
            if n in ('Linear Spring',) and 'data' in attrs:raise ValueError('旧版全局弹簧速度不可直接重建为成对字段')
            if n in WEAR-{'Relative Wear'}:
                tag='deformation' if n=='Archard Wear' else 'oka deformation'
                require(not attrs.get(tag),'不重建已启用变形的磨损模型')
                attrs[tag]=0
            if x.rolling:
                v=x.rolling
                attrs.update({'coefficient of rolling stiffness':v.stiffness,'rolling viscous damping ratio':v.damping_ratio,
                    'tangential rotation only':int(v.tangent_only),'undamped force only':int(v.undamped_only)})
                attrs.setdefault('poly to poly friction model',0)
            if x.torque_feedback is not None:attrs['torque feedback']=int(x.torque_feedback)
            if x.flow:
                v=x.flow
                attrs.update({'density':v.density_kg_m3,'field scale':v.scale,'steady flow velocity':v.velocity_m_s,'using steady flow':1,'viscosity':v.viscosity_pa_s})
            if x.screen_m:attrs['data']=x.screen_m
            tables={}
            if x.pairs:
                if n=='Bonding V2':tables['data']=[['key']+cols,[[' <> '.join(k.split('~'))]+v for k,v in x.pairs.items()]]
                else:tables['interactions' if x.yield_pa else 'data']=[['name1','name2']+cols,[k.split('~')+v for k,v in x.pairs.items()]]
            if x.yield_pa or x.heat_capacity_J_kgK or x.conductivity_W_mK:
                values=x.yield_pa or x.heat_capacity_J_kgK or x.conductivity_W_mK
                require(particles and set(values)==particles|(geometry if x.wall_K else set()),'需覆盖所有对应粒型和实体名称')
                require(all(len(k.encode())<256 for k in values),'粒型或几何名称过长')
                tables['yields' if x.yield_pa else 'particle data']=[['name','value'],[[k,values[k]] for k in sorted(particles)]]
                if x.wall_K:
                    require(set(x.wall_K)==geometry and not geometry&particles,'须指定各实体温度，几何和粒型不能重名')
                    tables['geometry data']=[['name','first','second'],[[k,values[k],x.wall_K[k]] for k in sorted(geometry)]]
            out[group].append(dict(name=n,pairs=x.pairs,columns=cols,attrs=attrs,tables=tables))
    final=a['chains']|out
    thermal={m['name'] for g in final.values() for m in g}&{'Temperature Update','Heat Conduction'}
    require(len(thermal)!=1,'导热与温度更新必须同时存在')
    return out

