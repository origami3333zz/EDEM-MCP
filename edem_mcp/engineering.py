"""强类型组合建模。保留原有 setup，用同一事务提交新增对象。"""
from typing import Literal,Annotated
from pydantic import Field,model_validator
import math,itertools,csv,io
import numpy as np
from . import decks,configure
from .configure import Item,Vec,IDs,Name,Setup,unique
from .core import require,source,fingerprint,bridge,digest
Positive=Annotated[float,Field(gt=0)]
Nonneg=Annotated[float,Field(ge=0)]
class Ball(Item):
    center_m:Vec
    radius_m:Positive
    contact_m:Positive|None=None
from .outlines import geometry as outline_mesh,rotation
class Manual(Item):
    mass_kg:Positive
    volume_m3:Positive
    inertia_kg_m2:Vec
    @model_validator(mode='after')
    def physical(self):
        i=self.inertia_kg_m2
        require(min(i)>0 and 2*max(i)<sum(i),'三轴主惯量应为正且满足三角不等式')
        return self
class Particle(Item):
    manual:Manual|None=None
    sides:int|None=Field(default=None,ge=3,le=64)
    height_m:Positive|None=None
    name:Name
    material:str
    shape:Literal['multisphere','spherocylinder','cuboid','custom','prism','pyramid']
    spheres:list[Ball]=Field(default=[],max_length=100)
    radius_m:Positive|None=None
    contact_m:Positive|None=None
    length_m:Positive|None=None
    size_m:Vec|None=None
    vertices_m:list[Vec]=Field(default=[],max_length=5000)
    triangles:list[list[int]]=Field(default=[],max_length=10000)
    @model_validator(mode='after')
    def validate_shape(self):
        keys={'prism':{'length_m','radius_m','sides'},'pyramid':{'height_m','radius_m'},'multisphere':{'spheres'},'cuboid':{'size_m'},'spherocylinder':{'radius_m','contact_m','length_m'},'custom':{'vertices_m','triangles'}}
        require(self.model_fields_set<=keys[self.shape]|{'material','name','shape'} or not any(getattr(self,k) for k in set.union(*keys.values())-keys[self.shape]),'粒形含不适用参数')
        if self.shape=='multisphere':
            require(self.spheres and all((s.contact_m or s.radius_m)>=s.radius_m for s in self.spheres),'接触半径不得小于物理半径')
            unique([tuple(s.center_m) for s in self.spheres])
        elif self.shape=='spherocylinder':
            require(self.radius_m and self.length_m and self.length_m>2*self.radius_m and (self.contact_m or self.radius_m)>=self.radius_m,'球柱总长须大于直径，核实接触半径')
        elif self.shape in ('prism','pyramid'):require(all(getattr(self,k) for k in keys[self.shape]),'粒形参数不全')
        elif self.shape=='cuboid':require(self.size_m and min(self.size_m)>0,'需要正的宽、长、高')
        else:
            vertices=np.asarray(self.vertices_m);tris=self.triangles
            require(len(vertices)>=4 and len(tris)>=4 and all(len(t)==len(set(t))==3 and min(t)>=0 and max(t)<len(vertices) for t in tris),'三角面索引或点数不符')
            edges=[(i,j) for t in tris for i,j in zip(t,t[1:]+t[:1])]
            unique(edges);require(set(edges)=={(j,i) for i,j in edges},'非封闭或法向不一致')
            require(set(i for i,j in edges)==set(range(len(vertices))) and np.linalg.matrix_rank(vertices-vertices[0])==3,'孤点或平面网格')
            for t in tris:
                a,b,c=vertices[t];n=np.cross(b-a,c-a)
                require(np.linalg.norm(n)>0 and np.max((vertices-a)@n)<=1e-10*np.linalg.norm(n),'要求凸多面体、外法向、无退化面')
        return self
class Distribution(Item):
    particle:str
    basis:Literal['radius','volume']
    scales:list[Positive]=Field(min_length=1,max_length=500)
    mass_pct:list[Positive]
    @model_validator(mode='after')
    def validate_scale(self):
        require(len(self.scales)==len(self.mass_pct) and all(a<b for a,b in itertools.pairwise(self.scales)) and math.isclose(sum(self.mass_pct),100,abs_tol=1e-8),'粒径倍率须递增，分级质量百分比之和须为 100%')
        return self
class Contour(Item):
    name:Name
    center_m:Vec
    rotation:list[Vec]
    outline_m:list[list[float]]=Field(min_length=3,max_length=256)
class Box(Item):
    rotation:list[Vec]|None=None
    name:Name
    kind:Literal['Virtual','Physical']
    center_m:Vec
    size_m:Vec
    material:str=''
class Inlet(Item):
    name:Name
    center_m:Vec
    half_u_m:Vec
    half_v_m:Vec
class Factory(Item):
    name:Name
    geometry:str
    material:str
    basis:Literal['mass','number']
    total:Positive|None=None
    rate_per_s:Positive
    velocity_m_s:Vec|None=None
    velocity_range_m_s:list[float]|None=None
    omega_rad_s:Vec|None=None
    omega_range_rad_s:list[float]|None=None
    orientation:list[Vec]|None=None
    unlimited:bool=False
    start_s:Nonneg
    @model_validator(mode='after')
    def check_factory(self):
        require(self.unlimited==(self.total is None),'无限创建不能给总量，有限创建必须给总量')
        require((self.velocity_m_s is None)!=(self.velocity_range_m_s is None),'线速度固定或随机二选一')
        require(not(self.omega_rad_s and self.omega_range_rad_s),'角速度固定或随机二选一')
        for pair in [self.velocity_range_m_s,self.omega_range_rad_s]:
            if pair is not None:require(len(pair)==2 and pair[0]<pair[1],'随机上下限须递增')
        rotation(self.orientation)
        return self
class FactoryEdit(Item):
    unlimited:bool|None=None
    total_count:int|None=Field(default=None,gt=0,le=2147483647)
    total_mass_kg:Positive|None=None
    rate_basis:Literal['mass','number']|None=None
    velocity_range_m_s:list[float]|None=None
    omega_range_rad_s:list[float]|None=None
    orientation:list[Vec]|None=None
    random_orientation:bool|None=None
    @model_validator(mode='after')
    def validate_edit(self):
        finite=int(self.total_count is not None)+int(self.total_mass_kg is not None)
        require(finite<=1 and (self.unlimited is None or finite==int(not self.unlimited)),'持续生成与有限总量互斥，转为有限时须明确总数或总质量')
        require(self.rate_basis is None or self.rate_per_s is not None,'声明速率基准须提供速率')
        for pair,fixed in [(self.velocity_range_m_s,self.velocity_m_s),(self.omega_range_rad_s,self.omega_rad_s)]:
            if pair is not None:require(fixed is None and len(pair)==2 and pair[0]<pair[1],'固定与随机速度互斥，区间必须递增')
        if self.orientation is not None:rotation(self.orientation)
        require(self.random_orientation is None or self.random_orientation==(self.orientation is None),'随机姿态不能同时指定矩阵，固定姿态须给矩阵')
        return self
    geometry_id:int
    name:str=Field(min_length=1)
    start_s:Nonneg|None=None
    rate_per_s:Positive|None=None
    velocity_m_s:Vec|None=None
    omega_rad_s:Vec|None=None

class Packing(Item):
    remove_iteration_pct:int|None=Field(default=None,ge=0,le=100)
    overlap_pct:float|None=Field(default=None,ge=0,le=100)
    shrink:bool|None=None
    environment:dict[Literal['x','y','z'],bool]={}
    envelope_m:list[Vec]|None=Field(default=None,min_length=2,max_length=2)
    geometry:str
    start_s:Nonneg
    solid_fraction:float=Field(gt=0,lt=1)
    material_pct:dict[str,Positive]
    iterations:int|None=Field(default=None,ge=1,le=1000000)
from . import motion
from .motion import Motion
class Instances(Item):
    particle:str
    positions:list[Vec]=Field(min_length=1,max_length=5000)
    velocities:list[Vec]|None=None
    ang_velocities:list[Vec]|None=None
    orientations:list[list[float]]|None=None
    scales:list[Positive]|None=None
from .chains import Model,verify_chains,pair,BASE,EXTRAS
class Property(Item):
    scope:Literal['particle','geometry','simulation','contact']
    name:Name
    initial:list[float]=Field(min_length=1,max_length=32)
    unit:str=Field(min_length=1,max_length=50,description='方案内记录的单位，不会写成原生单位')
class MeshCopy(motion.Placement):
    name:Name
    scale:Positive=1.
    kind:Literal['Physical','Virtual']
    material:str=''

class Recipe(Item):
    geometry_copies:list[MeshCopy]=Field(default=[],max_length=100)
    provenance:str=Field(min_length=1,max_length=256)
    base:Setup|None=None
    particles:list[Particle]=[]
    distributions:list[Distribution]=[]
    boxes:list[Box]=[]
    contours:list[Contour]=Field(default=[],max_length=50)
    inlets:list[Inlet]=[]
    factories:list[Factory]=[]
    factory_edits:list[FactoryEdit]=Field(default=[],max_length=200)
    packing:list[Packing]=[]
    motions:list[Motion]=[]
    placements:list[motion.Placement]=[]
    motion_edits:list[motion.Edit]=[]
    periodic:dict[Literal['x','y','z'],bool]={}
    instances:list[Instances]=[]
    custom:list[Property]=[]
    chains:dict[Literal['SurfaceSurface','SurfaceGeometry','ExternalForces'],list[Model]]={}
    goals:list[str]=[]
    engine:Literal['CPU','CUDA']|None=None
def prepare(s,a,d):
    base=s.base or Setup()
    if s.base:
        require(not (base.spheres or base.feeds or base.rotations),'组合方案请分别使用 particles、factories、motions')
        configure.validate(base,a,d)
    require(d['reader']=='EDEMpy' and d['frames']==1 and d['start_s']==0 and d['file_version']==d['max_version'],'要求 2024.0 当前格式初始帧。旧格式请先显式规划转换')
    bulk=set(a['bulk'])|{m.name for m in base.materials if m.bulk}
    wall=(set(a['materials'])|{m.name for m in base.materials})-bulk
    typed={x['name']:x['material'] for x in d['particles']}
    unique(list(typed)+[x.name for x in s.particles])
    require(all(x.material in bulk for x in s.particles),'需要已定义散体材料')
    typed.update({x.name:x.material for x in s.particles})
    if s.particles or s.chains or s.factories:
        need={tuple(sorted((b,m))) for b in bulk for m in bulk|wall}
        missing=need-{pair(k) for k in d['restitution']}-{tuple(sorted((v.a,v.b))) for v in base.contacts}
        require(not missing,'材料对缺项 '+str(missing))
    ids={v['id']:v for v in a['parts']}
    unique([v['name'].casefold() for v in a['parts']]+[x.name.casefold() for x in s.boxes+s.inlets+s.contours+s.geometry_copies])
    total=0
    for x in s.geometry_copies:
        unique(x.ids)
        require(all(i in ids and ids[i]['kind']==1 for i in x.ids),'网格副本必须引用已有实体')
        total+=sum(ids[i]['triangles'] for i in x.ids)
        require(abs(math.hypot(*x.axis)-1)<1e-9 and total<=1800000,'旋转轴非单位向量或面数过多')
        require((x.kind=='Virtual' and not x.material) or (x.kind=='Physical' and x.material in wall),'实体副本必须指定设备材料，虚拟面材料须空')
        require(x.kind=='Virtual' or math.hypot(*x.translate_m)>0 or x.angle_deg%360 or x.scale!=1.,'不生成完全重合的实体')
        require(not any(set(x.ids)&set(y.ids) for y in s.placements),'同一方案中不得变换复制源')

    virtual={v['name'] for v in a['parts'] if v['kind']==2}|{x.name for x in s.inlets}|{x.name for x in s.boxes if x.kind=='Virtual'}
    virtual.update(x.name for x in s.geometry_copies if x.kind=='Virtual')
    domain=np.array(base.domain_m or a['domain_m'])
    virtual.update(x.name for x in s.contours)
    density=d['density']|{v.name:v.density_kg_m3 for v in base.materials}
    for pt in s.particles:
        if pt.manual:
            require(math.isclose(density[pt.material]*pt.manual.volume_m3,pt.manual.mass_kg,rel_tol=1e-7),'手动质量与材料真密度及体积不符')
    outlines={x.name:outline_mesh(x.model_dump()) for x in s.contours+s.boxes if x.rotation is not None}
    for ob in outlines.values():
        lo,hi=np.asarray(ob['bounds_m'])
        require(np.all(lo>=domain[0]) and np.all(hi<=domain[1]),'旋转几何越域')
    for x in s.boxes+s.inlets:
        if isinstance(x,Box):
            require(min(x.size_m)>0 and (x.material in wall if x.kind=='Physical' else not x.material),'盒体尺寸或材料不符')
            half=abs(rotation(x.rotation))@(np.array(x.size_m)/2)
        else:
            u,v=np.array(x.half_u_m),np.array(x.half_v_m)
            require(np.linalg.norm(np.cross(u,v))>1e-15 and abs(u@v)<1e-9*np.linalg.norm(u)*np.linalg.norm(v),'入口半边应非零且正交')
            half=abs(u)+abs(v)
        require(np.all(x.center_m-half>=domain[0]) and np.all(x.center_m+half<=domain[1]),'新增几何越域 '+x.name)
    unique([x.particle for x in s.distributions])
    dist={n for n,v in a['shapes'].items() if v.get('distribution',{}).get('type')=='user defined'}
    for x in s.distributions:
        require(x.particle in typed,'粒型不存在')
        require(not any(v.get('particle')==x.particle for v in a['factories']),'已有工厂依赖粒型，请独立派生后配置')
        dist.add(x.particle)
    unique([x['name'] for x in a['factories']]+[x.name for x in s.factories])
    schedule=[]
    for x in s.factories:
        names=[n for n,m in typed.items() if m==x.material]
        require(x.geometry in virtual and len(names)==1,'虚拟入口和每个散体唯一粒型必填')
        if x.basis=='number':
            require(names[0] not in dist,'用户定义质量分布禁止按颗数或颗数速率投料')
            require(x.unlimited or x.total.is_integer() and x.total<=2147483647,'总颗数应为正整数')
        schedule.append(dict(factory=x.name,particle=names[0],expected_end_s=None if x.unlimited else x.start_s+x.total/x.rate_per_s,actual=None))
    unique([x.geometry for x in s.packing])
    for x in s.packing:
        if x.envelope_m:
            lo,hi=np.asarray(x.envelope_m)
            require(np.all(hi>lo) and np.all(lo>=domain[0]) and np.all(hi<=domain[1]),'填充包络无效或越域')
            box=next((v for v in s.boxes if v.name==x.geometry),None)
            require(box is not None,'填充几何缺失')
            aabb=outline_mesh(box.model_dump())['bounds_m']
            require(np.all(lo<=aabb[0]) and np.all(hi>=aabb[1]),'包络须覆盖填充几何')
        require(x.geometry in {v.name for v in s.boxes if v.kind=='Virtual'} and not any(v.geometry==x.geometry for v in s.factories),'填充限本方案独立闭合虚拟盒')
        require(set(x.material_pct)<=set(typed.values()) and math.isclose(sum(x.material_pct.values()),100),'填充材料比例须合计 100%')
    placement=motion.placement(a,s.placements)
    updated=a if not placement else a|dict(rig={i:r|placement.get(i,{}) for i,r in a['rig'].items()})
    prog=motion.plan(s.motions,s.motion_edits,updated)
    if placement:prog['warnings'].append('按世界系先绕指定点旋转再平移。新运动的局部坐标按变换后姿态换算。请对副本检查边界和间隙。')
    unique([x.particle for x in s.instances])
    for x in s.instances:
        require(x.particle in {v.name for v in s.particles},'实例仅可加入本次新粒型')
        require(all(v is None or len(v)==len(x.positions) for v in [x.velocities,x.ang_velocities,x.scales,x.orientations]),'可选数组长度不符，厂商会忽略')
        require(all(len(q)==4 and abs(math.hypot(*q)-1)<1e-7 for q in x.orientations or []),'姿态应为单位四元数')
        unique([tuple(r) for r in x.positions])
        require(np.all(x.positions>=domain[0]) and np.all(x.positions<=domain[1]),'实例中心越域')
    shapes={ {0:'multisphere',1:'polyhedral',2:'spherocylinder'}[x['particle type']] for x in a['shapes'].values()}
    shapes|={x.shape if x.shape in ('multisphere','spherocylinder') else 'polyhedral' for x in s.particles}
    spec=s.model_dump()
    spec['chains']=verify_chains(s,a,bulk,wall,shapes)
    require(any(spec[k] for k in spec.keys()-{'provenance','goals','engine'}),'方案无写入目标')
    unique([x.name for x in s.factory_edits])
    for row,x in zip(spec['factory_edits'],s.factory_edits):
        match=[v for v in a['factories'] if v['name']==x.name]
        require(len(match)==1 and match[0]['id']==x.geometry_id and match[0]['enabled'],'原工厂或宿主 ID 不唯一、未启用')
        before=match[0]
        require(any(getattr(x,k) is not None for k in ('start_s','rate_per_s','velocity_m_s','omega_rad_s','velocity_range_m_s','omega_range_rad_s','orientation','random_orientation','total_count','total_mass_kg','unlimited')),'空工厂编辑')
        mass_rate=before['mass_rate'] if x.rate_basis is None else x.rate_basis=='mass'
        if x.total_count is not None or x.total_mass_kg is not None:
            require(mass_rate==(x.total_mass_kg is not None),'总量与速率基准必须一致，切换时同时指定 rate_basis 与 rate_per_s')
        else:require(mass_rate==before['mass_rate'],'速率基准与存盘工厂不符')
        row['mass_rate']=mass_rate
    spec['outlines']=outlines
    spec['program']=prog;spec['placement']=placement
    return spec,schedule,sorted(shapes)

from .guidance import Scene,bind_scene
from .transfer import Transfer,build_transfer
from .static_fill import StaticFill

def edem_plan_recipe(path:str,spec:Recipe,scene:Scene|None=None,transfer:Transfer|None=None,static_fill:StaticFill|None=None)->dict:
    """初始工程建模预览。static_fill 在空域内按种子生成无重叠初始单球，可选固定、均匀、截断正态和对数正态倍率，不创建原生工厂。transfer 可将来源材料及粒型复制到空模板，或仅用完整存盘帧重建初始颗粒状态。显式重置所有历史，不作断点续算。scene 可将料斗、转鼓、螺旋输送、搅拌、排种模板绑定到指定实体及分析方法。支持棱柱、三角棱锥、手动物性、局部轮廓、旋转盒体、随机及持续投料和工厂编辑，已有工厂用 unlimited、total_count 或 total_mass_kg 切换生成目标，切换基准须同步提供 rate_basis 和速率，速度/角速度可在固定与随机间切换，支持姿态矩阵或 random_orientation。按 SI 设置姿态、复制拼接、定程加减速、多粒形、质量分布、同入口分工厂、填充、复合运动、正弦、输送带、力与力矩控制、按 ID 编辑运动、周期边界和作用链。预览不执行求解。"""
    p=source(path);m=decks.build(path,'recipe')
    require(not m['references'],'存在未解析外部引用')
    a=bridge('snapshot',p,timeout=240)
    if static_fill is not None:
        from .static_fill import generate
        require(scene is None and transfer is None,'静态布置不能与工程转入或教学装配合用')
        spec,m['static_fill']=generate(static_fill,spec,a)
    if transfer is not None:
        spec,m['transfer']=build_transfer(p,transfer,spec,a,scene)
        m['warnings'].append('跨工程只复制清单字段。初始颗粒按存盘顺序重建，不继承工厂、几何、运动、模型链、粒径分布、自定义属性和历史状态，不可作为续算。')
    if scene:spec,m['scene']=bind_scene(scene,spec,a,p)
    r,schedule,shapes=prepare(spec,a,m['before'])
    if spec.geometry_copies:
        m['derived_meshes']=bridge('meshes',p,requests=r['geometry_copies'],timeout=360)
        lo,hi=np.array((spec.base.domain_m if spec.base else None) or a['domain_m'])
        for n,v in m['derived_meshes'].items():
            low,high=np.asarray(v['bounds_m'])
            require(np.all(low>=lo-1e-9) and np.all(high<=hi+1e-9),'复制几何越域 '+n)
        m['warnings'].append('按源面片拼接，不做布尔并集，不继承工厂、控制器、质量、属性和父子关系。请另查干涉。')
    if spec.instances:
        m['instance_check']=instance_guard(spec,np.array((spec.base.domain_m if spec.base else None) or a['domain_m']))
    if spec.custom:
        meta=bridge('custom',p)['metadata']
        m['custom_before']=meta
        unique([(x.scope,x.name) for x in spec.custom])
        for x in spec.custom:
            keys=('surfSurf','surfGeom') if x.scope=='contact' else [x.scope]
            require(all(x.name not in meta[k] for k in keys),'已有同名属性，不覆盖')
        for x in r['custom']:
            if x['scope']=='contact':x['scope']='surfSurf'
        m['warnings'].append('本机接触属性定义由 surfSurf 和 surfGeom 共享。原生单位未开放，单位保留在计划中。')
    require(fingerprint(p)==m['source_files'],'源工程变化')
    changes=[]
    prog=r['program']
    m['warnings']+=prog['warnings']
    for key in prog['delete']:
        changes.append(dict(field='kinematics',target=key,old=a['kinematics'][key],new=None,unit='SI',origin=spec.provenance))
    for step in prog['create']:
        changes.append(dict(field='kinematics',target=step['key'],old=None,new=step['expected'],unit='SI',origin=spec.provenance))
    for k,rows in r.items():
        if not rows or k in ('engine','goals','provenance','motions','motion_edits','placements','program'):continue
        for i,row in (rows.items() if isinstance(rows,dict) else enumerate(rows)):
            label=(row.get('name') or row.get('particle') or row.get('geometry')) if isinstance(row,dict) else None
            old=a[k].get(i) if k in ('chains','periodic') else None
            if k=='placement':old={field:a['rig'][i][field] for field in row}
            if k=='factory_edits':old=next(v for v in a['factories'] if v['name']==label)
            if k=='distributions':old=a['shapes'].get(label,{}).get('distribution')
            if k=='base':
                if i=='assignments':old={v['id']:v['material'] for v in a['parts'] if any(v['id'] in g['ids'] for g in row)}
                elif i in ('gravity','domain_m'):old=a[i]
                elif not row:continue
            changes.append(dict(field=k,target=str(label or i),old=old,new=row,unit='SI；旋转速度 rpm；分布 %',origin=spec.provenance))
    m.update(original_spec=spec.model_dump(),recipe=r,snapshot=a,changes=changes,schedule=schedule,shapes=shapes,copy_bytes=sum(f.stat().st_size for f in decks.files(p)))
    manual=any(x.get('manual') for x in r['particles'])
    m['recalculate']|=bool(r['particles']) and not manual
    if manual:
        require(not m['recalculate'],'上游要求全局重算物性，拒绝覆盖手动属性')
        m['warnings'].append('存在手动质量和惯量，不请求全局物性重算。请核对标定来源。')
    if spec.engine:
        from .planning import evaluate,Request
        m['preflight']=evaluate(Request(engine=spec.engine,goals=spec.goals,shapes=shapes,models=[v['name'] for seq in (a['chains']|r['chains']).values() for v in seq]))
        require(not m['preflight']['conflicts'],str(m['preflight']['conflicts']))
    m['warnings']+=['投料结束时间是理论值，未验证堵塞、初始接触、填充残余重叠或装配干涉。','求解及输出要求仅作预检，不会写入 CLI 设置。']
    return decks.storeplan(m)
def edem_apply_recipe(plan_id:str)->dict:
    """执行组合方案，进程退出后独立重开，比对目标、原有几何和未修改的对象，失败保留 invalid。"""
    m=decks.fetch(plan_id,'recipe');decks.claim(plan_id)
    return decks.publish(m)
def dependencies(a):
    result={}
    names={v['name']:i for i,v in a['rig'].items()}
    for i,r in a['rig'].items():
        key=r['name']
        children=[j for j,x in a['rig'].items() if x['parent']==key]
        motions=[n for n in a['kinematics'] if n.startswith(i+'/')]
        feeds=[x['name'] for x in a['factories'] if str(x['id'])==i]
        physics=[]
        for scope,models in a['chains'].items():
            for model in models:
                rows=model['params'].get('geometry data',{}).get('rows',[])
                if any(row[0]==key for row in rows):physics.append([scope,model['name']])
        result[i]=dict(name=key,parent=r['parent'],parent_id=names.get(r['parent']),children=children,
            motions=motions,factories=feeds,packing=key in a['packing'],physics=physics,
            material=next(v['material'] for v in a['parts'] if str(v['id'])==i),
            external_and_display_checked=False)
    return result

from .objects import Impact

from .view_export import ViewExport

def edem_read_objects(path:str,collection:Literal['dependencies','rig','shapes','chains','kinematics','packing','parts','factories','work_functions','periodic','references','views'],key:str='',offset:int=0,limit:int=20,impact:Impact|None=None,times_s:list[float]|None=None,compare_views_path:str='',view_export:ViewExport|None=None)->dict:
    """初始帧对象分页。references 逐项检查替换、删除等引用，compare_views_path 可逐字段比较两份磁盘显示设置。views 导出伴随 DFG 与指定时刻的最近保存帧计划。view_export 可导出独立正交 SVG 视图和速度色标，需选定摄像机、对象及时间误差。dependencies 按 ID 列出内部父子、运动、工厂、材料、热属性引用。几何按 id 或名称，运动用 id/名称，模型按完整链名称。"""
    p=source(path);fp=fingerprint(p);a=None if collection=='views' else bridge('snapshot',p,timeout=240)
    from . import objects
    from .core import inspect_deck
    extra={}
    require(impact is None or collection=='references','影响预览仅适用于 references')
    require(times_s is None or collection=='views' and len(times_s)<=500,'时刻仅适用于 views，最多 500 帧')
    require(view_export is None or collection=='views','投影仅适用于 views')
    require(not compare_views_path or collection=='views','对照工程只适用于 views')
    if collection=='references':
        a=objects.index(p,a,inspect_deck(p),dependencies(a))
        if impact:
            require(not impact.expected_fingerprint or impact.expected_fingerprint==digest(fp),'引用预览源 fingerprint 已过期')
            extra['impact']=objects.impact(a,impact)
    elif collection=='views':a,extra=objects.views(p,times_s or [],compare_views_path,view_export)
    else:a=dependencies(a) if collection=='dependencies' else a[collection]
    rows=[dict(key=k,value=v) for k,v in a.items()] if isinstance(a,dict) else [dict(key=str(v.get('id')),value=v) for v in a]
    if key:rows=[v for v in rows if key==v['key'] or isinstance(v['value'],dict) and key==v['value'].get('name')]
    require(fp==fingerprint(p) and offset>=0 and 1<=limit<=100,'工程变化或分页越界')
    return dict(total=len(rows),items=rows[offset:offset+limit],fingerprint=digest(fp),actual_backend='EDEMpy + 2024.0 初始帧只读结构核对',**extra)


def eq(a,b,key):
    if isinstance(a,(list,dict)) and type(a)==type(b):
        require(len(a)==len(b),key+' 长度不符')
        for k in (a if isinstance(a,dict) else range(len(a))):eq(a[k],b[k],key+'/'+str(k))
    elif type(a) in (float,int) and type(b) in (float,int):require(math.isclose(a,b,rel_tol=1e-7,abs_tol=1e-12),key+str((a,b)))
    else:require(a==b,key+' 不符 '+str((a,b))[:160])
def verify(m,p,d):
    a=bridge('snapshot',p,timeout=240);b=m['snapshot'];s=m['recipe'];orig=m['before']
    base=s['base'] or {}
    eq(1,d['frames'],'frames');eq(0,d['end_s'],'initial')
    eq(base.get('domain_m') or b['domain_m'],a['domain_m'],'domain')
    eq(base.get('gravity') or b['gravity'],d['gravity'],'gravity')
    eq(b['periodic']|s['periodic'],a['periodic'],'periodic')
    assigned={i:g['material'] for g in base.get('assignments',[]) for i in g['ids']}
    parts={v['id']:v for v in a['parts']}
    eq(len(b['parts'])+len(s['boxes'])+len(s['inlets'])+len(s.get('contours',[]))+len(s['geometry_copies']),len(parts),'parts')
    for x in b['parts']:
        old=dict(x,material=assigned.get(x['id'],x['material']));new=parts[x['id']].copy()
        if str(x['id']) in s['placement']:
            # 旧摘要含用户变换。原始面片摘要、目标变换在 motion.verify 独立比对。
            old.pop('mesh_sha256');new.pop('mesh_sha256')
            old['bounds_m']=a['vertex_bounds'][str(x['id'])]
        eq(old,new,'原零件')
    if s['geometry_copies']:
        expected=m['derived_meshes']
        eq(expected,bridge('meshes',p,names=list(expected),timeout=360),'面片签名和边界')
        for x in s['geometry_copies']:
            y=next(z for z in a['parts'] if z['name']==x['name'])
            eq(1 if x['kind']=='Physical' else 2,y['kind'],'面类型');eq(x['material'],y['material'],'复制材料')
            eq(expected[x['name']]['bounds_m'],y['bounds_m'],'新网格边界')
    for x in s['boxes']+s['inlets']+s.get('contours',[]):
        y=next(z for z in a['parts'] if z['name']==x['name'])
        eq(2 if x.get('kind','Virtual')=='Virtual' else 1,y['kind'],'geometry type')
        eq(x.get('material',''),y['material'],'material')
        if x['name'] in s.get('outlines',{}):
            geo=s['outlines'][x['name']]
            eq(geo['bounds_m'],a['vertex_bounds'][str(y['id'])],'几何顶点边界')
            expected_xyz=np.array(geo['vertices'])
            actual_xyz=np.array(a['small_meshes'][str(y['id'])])
            require(len(actual_xyz)==len(expected_xyz) and all(np.min(np.linalg.norm(actual_xyz-point,axis=1))<1e-9 for point in expected_xyz),'重开世界坐标不符')
            eq(len(geo['faces']),y['triangles'],'面数')
            continue
        half=np.array(x['size_m'])/2 if 'size_m' in x else np.abs(x['half_u_m'])+np.abs(x['half_v_m'])
        eq([list(x['center_m']-half),list(x['center_m']+half)],y['bounds_m'],'bounds')
    for key,attr in [('density','density_kg_m3'),('poisson','poisson'),('shear_pa','shear_pa'),('work_functions','work_function')]:
        old,new=(b,a) if key=='work_functions' else (orig,d)
        eq(old[key]|{x['name']:x[attr] for x in base.get('materials',[])},new[key],key)
    for key,attr in [('static_friction','static'),('rolling_friction','rolling'),('restitution','restitution')]:
        expected={pair(k):v for k,v in orig[key].items()}
        for x in base.get('contacts',[]):expected[tuple(sorted([x['a'],x['b']]))]=x[attr]
        eq(expected,{pair(k):v for k,v in d[key].items()},key)
    for k,x in b['shapes'].items():
        y=a['shapes'][k]
        if any(z['particle']==k for z in s['distributions']):x=dict(x,distribution=y['distribution'])
        eq(x,y,'原粒型 '+k)
    for k,v in b['instance_hashes'].items():eq(v,a['instance_hashes'][k],'原实例')
    eq(len(b['shapes'])+len(s['particles']),len(a['shapes']),'粒型数')
    for x in s['particles']:
        y=a['shapes'][x['name']]
        eq(x['material'],y['material name'],'粒型赋材')
        if x.get('manual'):
            for prop,field in [('volume','volume_m3'),('mass','mass_kg'),('inertia','inertia_kg_m2')]:
                eq(x['manual'][field],y['raw '+prop],field)
        require(bool(y['auto properties'])==(not x.get('manual')) and y['raw volume']>0 and min(y['raw inertia'])>0,'自动物性无效')
        eq(y['raw volume']*d['density'][x['material']],y['raw mass'],'质量')
        if x['shape']=='multisphere':
            eq(len(x['spheres']),len(y['spheres']),'子球数')
            for i,(u,v) in enumerate(zip(x['spheres'],y['spheres'])):
                eq(u['radius_m'],v['radius_m'],'子球半径');eq(u['contact_m'] or u['radius_m'],v['contact_m'],'子球接触半径')
                for j in range(i):
                    require(abs(math.dist(u['center_m'],x['spheres'][j]['center_m'])-math.dist(v['center_m'],y['spheres'][j]['center_m']))<1e-8,'自动居中后子球间距不符')
        elif x['shape']=='spherocylinder':
            eq(x['radius_m'],y['physicalRadius'],'球柱半径');eq(x['contact_m'] or x['radius_m'],y['contactRadius'],'接触半径')
            eq(x['length_m'],2*(y['halfLength']+y['physicalRadius']),'球柱总长')
        elif x['shape'] in ('prism','pyramid'):
            prism=x['shape']=='prism';n=x['sides'] if prism else 3
            eq(x['radius_m'],y['radius' if prism else 'base radius'],'底面外接半径')
            eq(x['length_m'] if prism else x['height_m'],y['length' if prism else 'height'],'轴向尺寸')
            if prism:eq(n,y['sides'],'底面边数')
            eq(2*n if prism else 4,y['vertices'],'顶点数')
            eq(4*n-4 if prism else 4,y['faces'],'三角面数')
            expected=n*math.sin(2*math.pi/n)*x['radius_m']**2/2*(x['length_m'] if prism else x['height_m']/3)
            eq(expected,y['mesh_volume_m3'],'真实网格体积')
            if not x.get('manual'):eq(expected,y['raw volume'],'自动物性体积')
        elif x['shape']=='cuboid':eq(sorted(x['size_m']),sorted(y['extent_m']),'多面体尺寸')
        else:
            eq(len(x['vertices_m']),y['vertices'],'顶点数');eq(len(x['triangles']),y['faces'],'面数')
            v=np.array(x['vertices_m'])[x['triangles']]
            eq(float(np.linalg.det(v).sum()/6),y['raw volume'],'多面体体积')
    for x in s['distributions']:
        v=a['shapes'][x['particle']]['distribution']
        eq(int(x['basis']=='radius'),v['radius scaling'],'分布基准')
        eq(np.column_stack((x['scales'],np.cumsum(x['mass_pct']))).tolist(),v['rows'],'分布累计质量')
    edits={x['name']:x for x in s.get('factory_edits',[])}
    for x in b['factories']:
        r=edits.get(x['name'],{})
        expected=x.copy()
        if r.get('unlimited'):expected['unlimited']=True
        if r.get('total_count') is not None:expected.update(unlimited=False,mass_total=False,count=r['total_count'])
        if r.get('total_mass_kg') is not None:expected.update(unlimited=False,mass_total=True,mass_kg=r['total_mass_kg'])
        if r.get('rate_basis') is not None:expected['mass_rate']=r['rate_basis']=='mass'
        for fixed,ranged in [('velocity_m_s','velocity_range_m_s'),('omega_rad_s','omega_range_rad_s')]:
            if r.get(fixed) is not None:expected.pop(ranged,None)
            if r.get(ranged) is not None:expected.pop(fixed,None)
        if r.get('orientation') is not None:expected.update(orientation_type='fixed',orientation=r['orientation'])
        if r.get('random_orientation'):
            expected['orientation_type']='random'
            expected.pop('orientation',None)
        for key in ('start_s','rate_per_s','velocity_m_s','omega_rad_s','velocity_range_m_s','omega_range_rad_s'):
            if r.get(key) is not None:expected['rate' if key=='rate_per_s' else key]=r[key]
        candidates=[y for y in a['factories'] if y['id']==x['id'] and y['name']==x['name']]
        require(len(candidates)==1,'原工厂引用丢失或重复')
        eq(expected,candidates[0],'原工厂 '+x['name'])
    eq(len(b['factories'])+len(s['factories']),len(a['factories']),'工厂数')
    for x,expected in zip(s['factories'],m['schedule']):
        y=next(v for v in a['factories'] if v['name']==x['name'])
        mass=x['basis']=='mass'
        eq(x['geometry'],parts[y['id']]['name'],'工厂位置')
        eq(expected['particle'],y['particle'],'工厂粒型')
        require(y['enabled'] and y['unlimited']==x.get('unlimited',False) and y['mass_rate']==mass and (y['unlimited'] or y['mass_total']==mass),'工厂模式不符')
        if not y['unlimited']:eq(x['total'],y['mass_kg' if mass else 'count'],'投料量')
        for k,j in [('rate_per_s','rate'),('velocity_m_s','velocity_m_s'),('start_s','start_s'),('velocity_range_m_s','velocity_range_m_s'),('omega_range_rad_s','omega_range_rad_s'),('omega_rad_s','omega_rad_s')]:
            if x.get(k) is not None:eq(x[k],y[j],k)
        if x.get('orientation') is not None:eq(x['orientation'],y['orientation'],'固定姿态')
        else:require(y['orientation_type']=='random','姿态应随机')
    for k in ['packing']:
        for n,v in b[k].items():eq(v,a[k][n],k)
    for x in s['packing']:
        v=a['packing'][x['geometry']];attrs=v['settings']
        eq(x['material_pct'],v['materials'],'填充配比');eq(x['solid_fraction'],attrs['imposed solid fraction'],'固相率')
        eq(x['start_s'],attrs['start time'],'填充时刻')
        for key,attr in [('remove_iteration_pct','filter step global percent'),('overlap_pct','filter overlap'),('shrink','filter remove overlap')]:
            if x.get(key) is not None:eq(x[key]/100 if key=='overlap_pct' else int(x[key]),attrs[attr],key)
        if x.get('environment') or x.get('envelope_m'):require(attrs['custom environment settings'],'自定义环境未保存')
        for axis,enabled in x.get('environment',{}).items():eq(int(enabled),attrs['periodic '+axis],'填充周期')
        if x.get('envelope_m'):
            require(attrs['user defined domain'],'填充包络未保存')
            eq(x['envelope_m'],[attrs['domain point minimum'],attrs['domain point maximum']],'填充包络')
        if x['iterations']:eq(x['iterations'],attrs['maximum global iterations'],'迭代数')
    motion.verify(s['program'],b,a,eq,s['placement'])
    for x in s['instances']:
        name=x['particle']
        eq(len(x['positions']),next(y['count'] for y in d['particles'] if y['name']==name),'实例数')
        for k,j in [('positions','position'),('velocities','velocity'),('ang_velocities','angular velocity'),('orientations','orientation'),('scales','scale')]:
            if x[k] is not None:
                import hashlib
                eq(hashlib.sha256(np.asarray(x[k],'<f8').tobytes()).hexdigest(),a['instance_hashes'][name][j],k)
    for group,old in b['chains'].items():
        chain=a['chains'][group]
        if group not in s['chains']:eq(old,chain,group);continue
        eq([v['name'] for v in s['chains'][group]],[v['name'] for v in chain],group)
        for x,y in zip(s['chains'][group],chain):
            for k,v in x['attrs'].items():eq(v,y['attrs'][k],k)
            eq(sorted(x['tables']),sorted(y['params']),group+' 模型数据集')
            for field,(columns,rows) in x['tables'].items():
                data=y['params'][field]
                eq(columns,data['columns'],'模型列')
                def canonical(entries):
                    if columns[0]=='name1':return sorted([sorted(row[:2])+row[2:] for row in entries])
                    if columns[0]=='key':return sorted([sorted(row[0].split(' <> '))+row[1:] for row in entries])
                    return sorted(entries)
                eq(canonical(rows),canonical(data['rows']),group+'/'+field)
    if s.get('custom'):
        after=bridge('custom',p)['metadata']
        for k,old in m['custom_before'].items():
            for n,v in old.items():eq(v,after[k][n],'原属性')
        for x in s['custom']:
            for key in (['surfSurf','surfGeom'] if x['scope']=='surfSurf' else [x['scope']]):
                rec=after[key][x['name']]
                eq(x['initial'],rec['initial'],x['name'])
                eq(len(x['initial']),rec['components'],x['name'])
    if m.get('transfer'):
        for proto in s['particles']:
            eq(proto['spheres'],a['shapes'][proto['name']]['spheres'],'跨工程子球局部坐标、半径与排列')
        for name,props in m['transfer']['expected'].items():
            for col,field in [('mass_kg','raw mass'),('volume_m3','raw volume'),('inertia_kg_m2','raw inertia')]:
                eq(props[col],a['shapes'][name][field],'跨工程物性 '+name+' '+field)
        require(not a['factories'] and not a['kinematics'],'意外保留运行历史')
    return dict(derived_ids={v['name']:v['id'] for v in a['parts'] if v['name'] in m.get('derived_meshes',{})},verified_meshes=len(b['parts']),triangles=a['triangles'],shapes=list(a['shapes']),models=d['models'],factories=a['factories'][:20],
                packing=list(a['packing']),motions=len(a['kinematics']),missing_material_ids=a['missing_material_ids'],independent_readback=True)


def instance_guard(spec,domain):
    """单球按实体半径精查。其他形状按保守包围球给出需复核的相邻对象。"""
    import collections
    proto={x.name:x for x in spec.particles}
    rows=[];edge=[];adjacent=[];potential=compares=0
    for instance in spec.instances:
        x=proto[instance.particle]
        sphere=x.shape=='multisphere' and len(x.spheres)==1 and math.hypot(*x.spheres[0].center_m)==0
        if x.shape=='multisphere':
            radius=max(math.hypot(*v.center_m)+v.radius_m for v in x.spheres)*(1 if sphere else 2)
        elif x.shape in ('prism','pyramid'):radius=math.hypot(x.radius_m,x.length_m or x.height_m)
        elif x.shape=='cuboid':radius=math.hypot(*x.size_m)/2
        elif x.shape=='spherocylinder':radius=x.length_m/2+x.radius_m
        else:radius=math.hypot(*np.ptp(np.asarray(x.vertices_m),axis=0))
        for i,p in enumerate(instance.positions):
            r=radius*(instance.scales[i] if instance.scales else 1.)
            require(math.isfinite(r) and r>0,'实例包络无效')
            name=x.name+'#'+str(i)
            if np.any(np.subtract(p,r)<domain[0]) or np.any(np.add(p,r)>domain[1]):
                require(not sphere,'单球表面越域 '+name)
                edge.append(name)
            rows.append((name,p,r,sphere))
    if not rows:return {}
    spacing=2*max(row[2] for row in rows)
    cells=collections.defaultdict(list)
    for name,p,r,exact in rows:
        cell=tuple(math.floor(v/spacing) for v in p)
        for offset in itertools.product((-1,0,1),repeat=3):
            key=tuple(a+b for a,b in zip(cell,offset))
            for n,q,s,other in cells.get(key,()):
                compares+=1
                require(compares<=3000000,'实例局部过密，需分区检查')
                dist=math.dist(p,q)
                require(dist>0,'实例中心重合 '+name+' '+n)
                if dist<(r+s)*(1-1e-12):
                    require(not(exact and other),'初始球体重叠 '+name+' '+n)
                    potential+=1
                    if len(adjacent)<15:adjacent.append([name,n])
        cells[cell].append((name,p,r,exact))
    return dict(new_instances=len(rows),sphere_count=sum(x[3] for x in rows),possible_pairs=potential,examples=adjacent,
                possible_boundary=len(edge),boundary_examples=edge[:15],limitations='仅本次新增实例。多球、球柱及多面体只查包络，未核对已有颗粒、周期镜像和壁面。')

def edem_recover_recipe(plan_id:str)->dict:
    """对已隔离的失败建模副本重新预览。核对原计划与源文件摘要，从原始输入重新编译，不读取残缺副本中的工程数据，不提交更改。"""
    from .core import safe,WORK,read,lock
    m=decks.fetch(plan_id,'recipe')
    with lock('deck-'+digest(str(m['source']).casefold())):
        stage=safe(WORK/'staging'/plan_id)
        require(stage.is_dir() and not safe(WORK/'cases'/plan_id).exists() and safe(decks.planpath(plan_id).parent/'submitted').exists(),'仅支持已提交并明确失败、未发布的隔离副本')
        failure=read(stage/'manifest.json')
        require(failure.get('state')=='invalid' and failure.get('plan_id')==plan_id and failure.get('fingerprint')==m['fingerprint'],'无法确认失败副本归属')
        raw=m.get('original_spec')
        if raw is None:
            # 早期 2.1 计划只在没有改写专用参数时可逆。
            raw={k:v for k,v in m['recipe'].items() if k in Recipe.model_fields}
            require(not raw.get('custom') and all(not v.get('attrs',{}).keys()-{'model source','enable rolling friction','poly to poly friction model','deformation'} for models in raw.get('chains',{}).values() for v in models),'旧计划缺少原始参数，请重新提供完整方案')
            raw['chains']={k:[dict(name=x['name'],pairs=x['pairs']) for x in g] for k,g in raw.get('chains',{}).items()}
        spec=Recipe.model_validate(raw)
        result=edem_plan_recipe(m['source'],spec)
        require(result['plan_id']!=plan_id and result['fingerprint']==m['fingerprint'],'重新预览期间发生变化')
        result.update(failed_plan=plan_id,quarantined=True,prior_error=failure.get('error'),published=False)
        return result
