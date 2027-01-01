"""从只读工程复制材料、粒型，或用完整保存帧重建独立的初始颗粒状态。"""
import itertools,math
from typing import Literal
from pydantic import Field
from .configure import Item,Name,unique
from .core import source,bridge,inspect_deck,digest,fingerprint,require
from .analytics import extract,Query,lines,output
from .decks import deny_writers,check_refs

class Transfer(Item):
    source_path:str
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    mode:Literal['library','initial_particles']
    frame:int|None=Field(default=None,ge=0)
    # 键是来源工程中的名称，值是新工程名称，防止按显示顺序猜测。
    material_names:dict[str,Name]=Field(default={},max_length=64)
    shape_names:dict[str,Name]=Field(default={},max_length=64)
    reset:Literal['time_factories_rng_custom_ids_contacts']|None=None

def material_specs(snapshot,deck,names):
    unique([x.casefold() for x in names.values()])
    require(names and set(names)<=set(snapshot['materials']),'来源材料不存在')
    materials=[];contacts=[]
    for k,name in names.items():
        materials.append(dict(name=name,bulk=k in snapshot['bulk'],density_kg_m3=deck['density'][k],
            poisson=deck['poisson'][k],shear_pa=deck['shear_pa'][k],work_function=snapshot['work_functions'][k]))
    pairs={}
    for field in ['restitution','static_friction','rolling_friction']:
        pairs[field]={}
        for key,v in deck[field].items():
            pair=tuple(sorted(key.split('~')))
            require(len(pair)==2 and pair not in pairs[field],'接触对歧义')
            pairs[field][pair]=v
    for x,y in itertools.combinations_with_replacement(names,2):
        if x not in snapshot['bulk'] and y not in snapshot['bulk']:continue
        key=tuple(sorted((x,y)))
        require(all(key in d for d in pairs.values()),'源工程接触对不完整 '+str(key))
        contacts.append(dict(a=names[x],b=names[y],restitution=pairs['restitution'][key],
                      static=pairs['static_friction'][key],rolling=pairs['rolling_friction'][key]))
    return dict(materials=materials,contacts=contacts)

def selected_frame(p,t,fp):
    folder=output()
    meta=bridge('timeline',p,dest=str(folder/'timeline.jsonl'),timeout=480)
    require(not meta['invalid'] and t.frame<meta['frames'],'帧序列损坏或所选帧不存在')
    row=next(x for x in lines(folder/'timeline.jsonl') if x['frame']==t.frame)
    require(row['state']=='full' and not row['missing_or_wrong_size'],'需有完整保存标记且数据齐全')
    require(all(n is not None and n>=0 for n in row['particles'].values()),'存盘数未知')
    count=sum(row['particles'].values())
    require(0<count<=5000,'需 1 到 5000 个已存颗粒')
    columns=['position','velocity','omega','orientation','scale','mass']
    root,m,_=extract(str(p),Query(frame=t.frame,columns=columns))
    require(m['fingerprint']==fp and m['frames']==1 and m['rows']==count,'帧摘要或颗粒数不符')
    records=list(lines(root/'data.jsonl'))
    require(len(records)==count and all(x['frame']==t.frame and x['time_s']==row['time_s'] and
        all(x[k] is not None for k in columns+['id']) for x in records),'时间或状态字段缺失')
    unique([(x['type'],x['id']) for x in records])
    return row,records

def build_transfer(p,t,spec,target,scene):
    from .engineering import Recipe
    require(scene is None and not any(v for k,v in spec.model_dump().items() if k!='provenance'),'工程转入须单独预览，spec 只填 provenance')
    donor=source(t.source_path)
    require(donor!=p,'来源工程不能等于目标模板')
    is_frame=t.mode=='initial_particles'
    require((t.frame is not None)==is_frame and (t.reset is not None)==is_frame,'初始颗粒重建必须指定帧并明确重置时间、工厂、随机状态、自定义属性、ID 和接触历史。库复制不接受帧或重置策略')
    require(not target['materials'] and not target['shapes'] and not target['factories'] and not target['parts']
            and not target['kinematics'] and not target['dynamic_domain'] and not target['cylindrical'] and not any(target['periodic'].values()),'请选择无材料、粒形、几何、工厂和特殊边界的单帧空模板')
    data=dict(source_path=str(donor),source_sha256=t.source_sha256,mode=t.mode,frame=t.frame,
              restart_verified=False,native_restart=False,exclusions=['设备和边界模型','运动','工厂','随机状态','历史时间','原 ID','自定义属性','接触历史','模型链','粒径分布','原生数据库标识和标定认证'])
    with deny_writers(donor):
        require(digest(fingerprint(donor))==t.source_sha256,'来源工程摘要过期')
        deck=inspect_deck(donor)
        require(deck['reader']=='EDEMpy' and not deck.get('reference_flags') and not check_refs(donor),'来源有外部引用或版本不支持')
        a=bridge('snapshot',donor,timeout=240)
        ma,pa=t.material_names,t.shape_names
        rows=[];instances=[]
        if is_frame:
            require(not (a['dynamic_domain'] or a['cylindrical'] or any(a['periodic'].values())),'不可把周期或动态域移入普通初始工程')
            frame,rows=selected_frame(donor,t,t.source_sha256)
            types=sorted({r['type'] for r in rows})
            pa=pa or {x:x for x in types}
            require(set(pa)==set(types) and set(pa)<=set(a['shapes']),'须完整映射选定帧全部非空粒型')
            needed={a['shapes'][k]['material name'] for k in pa}
            ma=ma or {x:x for x in sorted(needed)}
            require(needed==set(ma),'须精确指定选定帧的散体材料')
            data.update(time_s=frame['time_s'],frame_digest=digest(frame),reset=t.reset,particle_count=len(rows),source_ids={})
        unique([v.casefold() for v in pa.values()])
        require(len(pa)<=64 and len(ma)<=64,'材料或粒型过多')
        base=material_specs(a,deck,ma)
        if is_frame:base.update(domain_m=a['domain_m'],gravity=a['gravity'])
        shapes=[];expected={}
        for name,dest in pa.items():
            s=a['shapes'].get(name,{})
            require(s.get('particle type')==0 and s.get('spheres') and s['material name'] in ma,'要求已选材料的球形或多球粒型')
            require(not s.get('fixed velocities'),'不复制固定速度粒型')
            target_name=ma[s['material name']]
            props=dict(mass_kg=s['raw mass'],volume_m3=s['raw volume'],inertia_kg_m2=s['raw inertia'])
            expected[dest]=props
            shapes.append(dict(name=dest,material=target_name,shape='multisphere',spheres=s['spheres'],
                               manual=None if s['auto properties'] else props))
            if is_frame:
                group=[r for r in rows if r['type']==name]
                require(all(r['material']==s['material name'] and r['scale']>0 and math.isclose(
                    r['mass'],s['raw mass']*r['scale']**3,rel_tol=1e-6) for r in group),'保存质量、倍率或材料与源模板不匹配')
                data['source_ids'][dest]=[r['id'] for r in group]
                instances.append(dict(particle=dest,positions=[r['position'] for r in group],velocities=[r['velocity'] for r in group],
                    ang_velocities=[r['omega'] for r in group],orientations=[r['orientation'] for r in group],scales=[r['scale'] for r in group]))
        require(digest(fingerprint(donor))==t.source_sha256,'读入时来源变更')
    data.update(material_names=ma,shape_names=pa,expected=expected,contact_pairs=len(base['contacts']))
    return Recipe(provenance=spec.provenance,base=base,particles=shapes,instances=instances),data

