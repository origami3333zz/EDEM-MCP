"""参数化建模及独立回读。所有长度为米，质量为千克。"""
import math
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from . import decks
from .core import bridge,require,fingerprint,source

class Item(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,strict=True)

Name=Annotated[str,Field(pattern=r'^[A-Za-z][A-Za-z0-9_]{0,47}$')]
Vec=Annotated[list[float],Field(min_length=3,max_length=3)]
IDs=Annotated[list[StrictInt],Field(min_length=1,max_length=500)]
Box=Annotated[list[Vec],Field(min_length=2,max_length=2)]
class Material(Item):
    name:Name
    bulk:bool
    poisson:float=Field(ge=0,lt=.5)
    density_kg_m3:float=Field(gt=0)
    shear_pa:float=Field(gt=0)
    work_function:float=Field(default=0,ge=0)
class Contact(Item):
    a:Name
    b:Name
    restitution:float=Field(ge=0,le=1)
    static:float=Field(ge=0)
    rolling:float=Field(ge=0)
class Assignment(Item):
    ids:IDs
    material:Name
class Sphere(Item):
    name:Name
    material:Name
    radius_m:float=Field(gt=0)
class Feed(Item):
    name:Name
    existing:bool=False
    material:Name|None=None
    center_m:Vec|None=None
    half_u_m:Vec|None=None
    half_v_m:Vec|None=None
    velocity_m_s:Vec
    count:int=Field(gt=0,le=2147483647)
    rate_s:float=Field(gt=0)
    start_s:float=Field(default=1e-12,ge=0)
class Rotation(Item):
    ids:IDs
    existing:str=''
    start_m:Vec
    end_m:Vec
    rpm:float
    start_s:float=Field(default=0,ge=0)
    end_s:float=Field(gt=0)
class Setup(Item):
    materials:list[Material]=[]
    contacts:list[Contact]=[]
    assignments:list[Assignment]=[]
    spheres:list[Sphere]=[]
    feeds:list[Feed]=[]
    rotations:list[Rotation]=[]
    domain_m:Box|None=None
    gravity:Vec|None=None

def check_box(box):
    require(all(a<b for a,b in zip(*box)),'计算域或区域下限必须逐轴小于上限')

def unique(values):
    require(len(values)==len(set(values)),'名称、材料对或目标编号重复')

def validate(s,a,d):
    require(any(s.model_dump().values()),'没有指定操作')
    require(d['reader']=='EDEMpy' and d['frames']==1 and d['start_s']==0 and d['file_version']==d['max_version'],'仅支持当前格式的初始单帧工程')
    names=[x['name'] for x in a['parts']]
    ids=[x['id'] for x in a['parts'] if x['kind']==1]
    unique(names);unique(ids)
    box=s.domain_m or a['domain_m'];check_box(box)
    unique(a['materials']+[x.name for x in s.materials])
    bulk={x.name for x in s.materials if x.bulk}|set(a['bulk'])
    wall=set(a['materials'])|{x.name for x in s.materials}
    wall-=bulk
    particles=[x['name'] for x in d['particles']]+[x.name for x in s.spheres]
    unique(particles)
    for x in s.spheres:require(x.material in bulk,'颗粒需要散体材料')
    for group in [s.assignments,s.rotations]:
        targets=[i for x in group for i in x.ids]
        unique(targets)
        require(set(targets)<=set(ids),'只能选择列出的实体编号')
    for x in s.assignments:require(x.material in wall,'实体需要设备材料')
    pairs=[tuple(sorted(k.split('~'))) for k in d['restitution']]
    for x in s.contacts:
        require({x.a,x.b}<=bulk|wall and {x.a,x.b}&bulk,'接触材料缺失或不含散体')
        pairs.append(tuple(sorted((x.a,x.b))))
    unique(pairs)
    if s.materials or s.spheres or s.assignments:
        need={tuple(sorted((b,m))) for b in bulk for m in bulk|wall}
        require(not need-set(pairs),'缺少接触参数 '+str(sorted(need-set(pairs))))
    for x in s.rotations:
        require(math.dist(x.start_m,x.end_m)>1e-10 and x.end_s>x.start_s,'转轴两点或时间范围无效')
        for i in x.ids:
            current=[v for v in a['motions'] if v['id']==i]
            if x.existing:
                require(len([v for v in current if v['name']==x.existing and v['type']=='Linear Rotation'])==1,'找不到指定线性旋转')
            else:require(not current,'已有运动，请用 existing 指定已有旋转名称')
    unique([x.name for x in s.feeds])
    for x in s.feeds:
        if x.existing:
            require(all(z is None for z in [x.material,x.center_m,x.half_u_m,x.half_v_m]),'调整已有工厂时不改变材料和入口面')
            matches=[f for f in a['factories'] if f['name']==x.name]
            require(len(matches)==1 and 'velocity_m_s' in matches[0] and not any(matches[0][k] for k in ('mass_total','mass_rate','unlimited')),'仅能更新名称唯一的定速、有限数量工厂')
            continue
        require(x.name not in names and not any(f['name']==x.name+'Gen' for f in a['factories']),'入口或工厂名称已使用')
        mats=[p['material'] for p in d['particles']]+[p.material for p in s.spheres]
        require(x.material in bulk and mats.count(x.material)==1,'入口材料必须对应唯一的颗粒类型')
        u,v=x.half_u_m,x.half_v_m
        require(u and v and x.center_m and math.hypot(*u)>0 and math.hypot(*v)>0 and abs(sum(i*j for i,j in zip(u,v)))<1e-9*math.hypot(*u)*math.hypot(*v),'入口需要中心和两个正交非零半边向量')
        for l,h,c,i,j in zip(*box,x.center_m,u,v):
            require(l<=c-abs(i)-abs(j) and c+abs(i)+abs(j)<=h,'入口超出计算域')

def edem_audit(path:str,query:str='',offset:int=0,limit:int=50)->dict:
    """检查初始几何、材料缺失、计算域、运动轴与工厂。按中文名或子串筛选零件，返回稳定 id。仅检查已保存设置，不保证可解。"""
    require(offset>=0 and 1<=limit<=100,'分页范围无效')
    p=source(path);fp=fingerprint(p)
    a=bridge('audit',p,timeout=240)
    require(fp==fingerprint(p),'读取期间源工程有变化')
    items=[x for x in a.pop('parts') if query.casefold() in x['name'].casefold()]
    for x in items:x.pop('mesh_sha256')
    return dict(a,path=str(p),matched=len(items),items=items[offset:offset+limit],offset=offset)

def edem_plan_setup(path:str,spec:Setup)->dict:
    """对初始工程预览建模。先 audit 查 id。新增材料、材料对、球、实体材料、矩形入口和定轴旋转。旋转 existing 填已有运动名，入口 existing=true 时 name 为工厂名。采用 SI 和 rpm。"""
    m=decks.build(path,'setup')
    require(not m['references'],'存在未解析外部引用')
    p=source(path)
    a=bridge('audit',p)
    require(m['source_files']==fingerprint(p),'源文件有变化')
    validate(spec,a,m['before'])
    m['before']['initial']=a
    m['changes']=[dict(field='setup',new=spec.model_dump())]
    m['recalculate']|=bool(spec.spheres)
    m['initial_warnings']=a['warnings']
    m['target_names']={str(v['id']):v['name'] for v in a['parts'] if any(v['id'] in x.ids for x in spec.rotations+spec.assignments)}
    return decks.storeplan(m)

def edem_apply_setup(plan_id:str)->dict:
    """一次性执行已核对的 setup 计划，写入独立副本并验证网格、材料、入口和转轴。不会启动求解。"""
    m=decks.fetch(plan_id,'setup')
    validate(Setup.model_validate(m['changes'][0]['new']),m['before']['initial'],m['before'])
    decks.claim(plan_id)
    return decks.publish(m)

def verify(m,p,d):
    a=bridge('audit',p)
    before=m['before'];orig=before['initial']
    s=Setup.model_validate(m['changes'][0]['new'])
    def eq(l,r,key):
        if isinstance(l,list):
            require(isinstance(r,list) and len(l)==len(r),'长度不一致 '+key)
            for i,j in zip(l,r):eq(i,j,key)
        elif isinstance(l,float):require(r is not None and math.isclose(l,r,rel_tol=1e-8,abs_tol=1e-14),'回读不一致 '+key+str((l,r)))
        else:require(l==r,'回读不一致 '+key+str((l,r))[:160])
    eq(before['frames'],d['frames'],'帧数')
    eq(before['models'],d['models'],'物理模型')
    eq(s.gravity or before['gravity'],d['gravity'],'重力')
    eq(s.domain_m or orig['domain_m'],a['domain_m'],'计算域')
    assigned={i:x.material for x in s.assignments for i in x.ids}
    new={x['id']:x for x in a['parts']}
    eq(len(orig['parts'])+sum(not f.existing for f in s.feeds),len(new),'几何数量')
    for x in orig['parts']:
        y=new[x['id']]
        for k in ('name','kind','triangles','mesh_sha256'):eq(x[k],y[k],k)
        eq(assigned.get(x['id'],x['material']),y['material'],'实体材料')
    for x in s.materials:eq(x.bulk,x.name in a['bulk'],'材料类别')
    for k,field in [('density','density_kg_m3'),('poisson','poisson'),('shear_pa','shear_pa')]:
        for n,v in {**before[k],**{x.name:getattr(x,field) for x in s.materials}}.items():eq(v,d[k][n],k)
    for k,field in [('restitution','restitution'),('static_friction','static'),('rolling_friction','rolling')]:
        for n,v in before[k].items():eq(v,d[k][n],k)
        for x in s.contacts:eq(getattr(x,field),d[k].get(x.a+'~'+x.b,d[k].get(x.b+'~'+x.a)),k)
    for x in s.spheres:
        eq([x.radius_m],a['radii_m'][x.name],'半径')
        part=next(z for z in d['particles'] if z['name']==x.name)
        eq(x.material,part['material'],'颗粒材料')
        eq(True,part['auto_properties'],'颗粒自动计算')
    for pt in before['particles']:
        eq(pt,next(z for z in d['particles'] if z['name']==pt['name']),'原有颗粒属性')
    eq(len(orig['motions'])+sum(len(x.ids) for x in s.rotations if not x.existing),len(a['motions']),'运动总数')
    eq(len(orig['factories'])+sum(not x.existing for x in s.feeds),len(a['factories']),'工厂总数')
    for z in orig['motions']:
        if not any(z['name']==x.existing and z['id'] in x.ids for x in s.rotations):
            require(z in a['motions'],'未指定的运动被修改')
    for z in orig['factories']:
        if not any(x.existing and z['name']==x.name for x in s.feeds):
            require(z in a['factories'],'未指定的工厂被修改')
    for x in s.feeds:
        n=x.name if x.existing else x.name+'Gen'
        y=next(z for z in a['factories'] if z['name']==n)
        for k,v in [('rate',x.rate_s),('count',x.count),('start_s',x.start_s),('velocity_m_s',x.velocity_m_s)]:eq(v,y[k],k)
        if not x.existing:
            require(y['enabled'] and not (y['unlimited'] or y['mass_rate'] or y['mass_total']),'新工厂模式与请求不符')
            eq(next(z['name'] for z in d['particles'] if z['material']==x.material),y['particle'],'入口颗粒')
            eq(x.name,new[y['id']]['name'],'入口面')
            eq(2,new[y['id']]['kind'],'虚拟面')
            eq([[c+sign*(abs(i)+abs(j)) for c,i,j in zip(x.center_m,x.half_u_m,x.half_v_m)] for sign in (-1,1)],new[y['id']]['bounds_m'],'入口包围盒')
    for x in s.rotations:
        for i in x.ids:
            y=next(z for z in a['motions'] if z['id']==i and z['name']==(x.existing or 'Spin'+str(i)))
            for k in ('rpm','start_s','end_s','start_m','end_m'):eq(getattr(x,k),y[k],k)
            if not x.existing:require(y['enabled'],'新增运动未启用')
            eq(x.start_m,y['poa_m'],'作用点');eq(1,y['poa_mode'],'作用点模式')
    m['warnings']+=a['warnings']
    return dict(verified_meshes=len(orig['parts']),triangles=a['triangles'],motions=len(a['motions']),factories=len(a['factories']),missing_material_ids=a['missing_material_ids'])
