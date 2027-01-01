"""CAD 先网格化和预览，通过校验后才生成全新 EDEM 工程。"""
import sys,re,shutil
from pathlib import Path
from typing import Literal
from . import lab,decks
from .core import safe,require,sha,read,write,WORK,uid,now,TOOLS,source,bridge,inspect_deck,fingerprint,lock,digest

def input_path(path):
    p=safe(Path(path))
    require(p.is_file() and p.suffix.lower() in ('.step','.stp','.stl','.igs','.iges','.obj'),'请选择本地 STEP、IGES、OBJ 或 STL 文件的绝对路径')
    require(0<p.stat().st_size<=512*2**20,'CAD 文件为空或超过 512 MiB')
    return p

def match_names(a,b,epsilon):
    require(len(a)==len(b),'参考装配零件数不一致')
    for part in a:
        hits=[]
        for ref in b:
            error=max(abs(x-y) for v,w in zip(part['bounds_m'],ref['bounds_m']) for x,y in zip(v,w))
            if error<=epsilon:hits.append((ref,error))
        require(len(hits)==1,'不能唯一匹配 CAD 序号 '+str(part['index'])+'，请检查单位、参考装配和容差')
        ref,error=hits[0]
        part.update(name=ref['name'],reference_id=ref['id'],max_box_error_m=error)
    require(len({v['reference_id'] for v in a})==len(a),'参考零件被重复匹配')
    a.sort(key=lambda v:v['reference_id'])

def edem_plan_import(path:str,stl_unit:Literal['mm','m','cm','inch']|None=None,size_m:float=0.,
                     tolerance_m:float=1e-8,heal_cad:bool=False,allow_open:bool=False,
                     reference_path:str='',match_tolerance_m:float=.002,template_path:str='')->dict:
    """预览任意本地 STEP、IGES、OBJ 或 STL 的三角网格。STL 和 OBJ 必填单位，STEP 按文件单位。size_m 为网格目标尺寸，0 自动。自动去重、焊点、剔除退化面、修正法线。单体 STEP 可选缝合。可按已授权工程的包围盒匹配中文名称。"""
    p=input_path(path);stl=p.suffix.lower() in ('.stl','.obj')
    require(stl==bool(stl_unit),'STL/OBJ 必须指定单位，STEP 按文件单位转换')
    require(not stl or not (heal_cad or size_m),'STL 不重划分或缝合 CAD')
    require(0<=size_m<1e6 and 0<tolerance_m<=.01 and 0<match_tolerance_m<=1,'无效尺寸或容差')
    i=uid();f=decks.planpath(i);base=f.parent;base.mkdir(parents=True)
    src_hash=sha(p);local=base/('input'+p.suffix.lower())
    with p.open('rb') as a,local.open('xb') as b:shutil.copyfileobj(a,b)
    require(sha(local)==src_hash,'CAD 读取期间有变化')
    opts=dict(input=local.name,label=p.stem,size_m=size_m,tolerance_m=tolerance_m,heal_cad=heal_cad,
              scale={'m':1.,'mm':.001,'cm':.01,'inch':.0254,None:1.}[stl_unit])
    write(base/'options.json',opts)
    lab.worker(sys.executable,'mesh_worker',base,timeout=480)
    parts=read(base/'mesh.json')
    require(parts,'没有有效零件')
    warnings=[];blocking=[]
    if reference_path:
        reference=source(reference_path);ref_fp=fingerprint(reference)
        match_names(parts,bridge('audit',reference,timeout=150)['parts'],match_tolerance_m)
        require(ref_fp==fingerprint(reference),'参考工程发生变化')
    else:
        for idx,v in enumerate(parts):
            label=re.sub(r'[^\w -]','_',v['cad_label'])[:36].strip()
            v['name']='Part%04d'%(idx+1)+('_'+label if label else '')
    for v in parts:
        if v['boundary_edges']:(warnings if allow_open else blocking).append('开放边 '+v['name'])
        if v['nonmanifold_edges'] or v['orientation_conflicts']:blocking.append('非流形或方向冲突 '+v['name'])
    seed=source(template_path) if template_path else safe(lab.LAB/'Seed/Lab.dem')
    if not seed.exists():blocking.append('指定 template_path 指向授权的空白初始工程')
    m=dict(kind='cad',plan_id=i,created=now(),tools=TOOLS,source=str(p),source_hash=src_hash,
           parameters=opts,stl_unit=stl_unit,allow_open=allow_open,reference_path=reference_path,
           match_tolerance_m=match_tolerance_m,template_path=template_path,seed_hash=digest(fingerprint(seed)) if seed.exists() else None,
           mesh_hash=sha(base/'mesh.npz'),parts=parts,triangles=sum(x['triangles'] for x in parts),
           warnings=warnings,blocking=blocking)
    write(f,m);f.with_suffix('.sha256').write_text(sha(f),'ascii')
    return dict(plan_id=i,parts=len(parts),triangles=m['triangles'],warnings=warnings,blocking=blocking,
                items=parts[:60],artifacts=[str(f)],source_sha256=src_hash)

def edem_apply_import(plan_id:str)->dict:
    """把已核实的 CAD 网格写入空白模板的独立副本。逐件验证名称、坐标和三角索引。实体材料待 setup 分配，不启动求解。"""
    f=decks.planpath(plan_id);m=read(f);mesh=f.parent/'mesh.npz'
    require(sha(f)==safe(f.with_suffix('.sha256')).read_text('ascii') and m['tools']==TOOLS
            and m['kind']=='cad' and m['plan_id']==plan_id,'计划已变更或失效')
    require(not m['blocking'],'修复阻断项后重新预览')
    src=input_path(m['source']);seed=source(m['template_path']) if m.get('template_path') else safe(lab.LAB/'Seed/Lab.dem')
    require(sha(src)==m['source_hash'] and sha(mesh)==m['mesh_hash'] and digest(fingerprint(seed))==m['seed_hash'],'源文件、网格或模板已变更')
    d=inspect_deck(seed)
    require(d['frames']==1 and d['file_version']==d['max_version'] and not d['geometries'] and not d['particles'] and not d['reference_flags'],'需要无外部引用的空白模板')
    stage=safe(WORK/'staging'/plan_id);dest=safe(WORK/'cases'/plan_id)
    with lock('cad-'+plan_id):
        decks.claim(plan_id)
        stage.mkdir(parents=True)
        for item in decks.files(seed):
            target=safe(stage/item.relative_to(seed.parent));target.parent.mkdir(exist_ok=True,parents=True)
            with item.open('rb') as input_file,target.open('xb') as output_file:shutil.copyfileobj(input_file,output_file)
        p=stage/seed.name
        require(digest(fingerprint(p))==m['seed_hash'],'模板副本不一致')
        names=[dict(index=x['index'],name=x['name']) for x in m['parts']]
        bridge('mesh_write',p,mesh=str(mesh),parts=names,timeout=360)
        check=bridge('mesh_verify',p,mesh=str(mesh),parts=names,timeout=180)
        after=inspect_deck(p)
        require(after['geometries']==[x['name'] for x in names] and check['triangles']==m['triangles'],'几何回读不一致')
        require(sha(src)==m['source_hash'] and sha(mesh)==m['mesh_hash'] and digest(fingerprint(seed))==m['seed_hash'],'源文件或网格有变化')
        write(stage/'manifest.json',dict(m,state='published',output=dest/p.name,output_files=fingerprint(p),
              after=after,verification=check,source_unchanged=True,completed=now()))
        dest.parent.mkdir(exist_ok=True);stage.rename(dest)
    return dict(path=str(dest/p.name),verification=check,source_unchanged=True,
                warnings=m['warnings']+['新几何尚未分配材料。'],artifacts=[str(dest/'manifest.json')])
