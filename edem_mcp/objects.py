"""只读对象索引与显示文件证据。名称键只对本次源摘要有效。"""
from typing import Literal
from pydantic import Field
from .configure import Item
from .core import require,sha,bridge,write,digest
from .analytics import output,lines

class Impact(Item):
    operation:Literal['rename','copy','delete','replace']
    target:str=Field(min_length=1)
    new_name:str=''
    replacement:str=''
    expected_fingerprint:str=''
    mappings:dict[str,str]={}

def display(p):
    f=p.with_suffix('.dfg')
    if not f.is_file():return {},None
    require(f.stat().st_size<=32*2**20,'DFG 超过解析上限')
    raw=f.read_text('utf-8-sig').splitlines()
    require(raw and raw[0]=='!format=KEYPATHVALUE','DFG 格式未支持')
    groups={}
    for line in raw:
        key,sep,value=line.partition('=')
        if not sep or not key.startswith(('ANALYST:','!','SIMULATOR:')):continue
        parts=key.split(':')
        prefix=':'.join(parts[:3]) if len(parts)>3 and parts[2].isdigit() else ':'.join(parts[:-1])
        name=key[len(prefix)+1:] if prefix else key
        groups.setdefault(prefix or 'header',{}).setdefault(name,[]).append(value)
    return groups,sha(f)

def index(p,a,d,refs):
    result={}
    def add(k,name,stable=False,**data):
        require(k not in result,'对象键冲突 '+k)
        result[k]=dict(name=name,native_id=stable,inbound=[],**data)
    def link(k,src):
        if k in result:result[k]['inbound'].append(src)
    for name in a['materials']:add('material/'+name,name,bulk=name in a['bulk'])
    for name,shape in a['shapes'].items():
        add('particle/'+name,name)
        link('material/'+shape['material name'],'particle/'+name)
    for pair in d['restitution']:
        for material in set(pair.split('~')):link('material/'+material,'contact/'+pair)
    try:dfg,h=display(p)
    except (UnicodeError,ValueError):dfg,h={},None
    for x in a['parts']:
        i=str(x['id']);k='geometry/'+i
        rows=[(n,row) for n,row in dfg.items() if n.startswith('ANALYST:DISPLAY OPTIONS:') and row.get('NAME')==['QT STRING:t'+str(x['display_index'])] and row.get('TYPE')==['QT STRING:Geometry']]
        add(k,x['name'],True,kind=x['kind'],mesh=x.get('mesh_sha256'),references=refs[i],display=rows,display_unique=len(rows)==1,dfg_sha256=h)
        link('material/'+str(x['material']),k)
        for child in refs[i]['children']:link(k,'geometry/'+str(child))
        for motion in refs[i]['motions']:link(k,'motion/'+motion)
        for scope,model in refs[i]['physics']:link(k,scope+'/'+model)
        if refs[i]['packing']:link(k,'packing/'+x['name'])
    for f in a['factories']:
        key='factory/'+str(f['id'])+'/'+f['name']
        add(key,f['name'],settings=f)
        link('geometry/'+str(f['id']),key);link('particle/'+str(f['particle']),key);link('material/'+str(f['particle']),key)
    for scope,chain in a['chains'].items():
        for m in chain:
            for node in m['params'].values():
                for row in node['rows']:
                    if not isinstance(row,list):continue
                    for val in row:
                        if isinstance(val,str):
                            for typ in ['material','particle']:link(typ+'/'+val,scope+'/'+m['name'])
    for obj in result.values():obj['inbound']=sorted(set(obj['inbound']))
    return result

def impact(records,s):
    k=s.target
    require(k in records,'未找到精确对象键')
    x=records[k];op=s.operation;typ=k.split('/')[0]+'/'
    require(bool(s.new_name.strip())==(op in ('rename','copy')) and bool(s.replacement)==(op=='replace'),'改名/复制需新名，替换需不同的同类键')
    issues=[]
    def matches(name):
        if not name or not name.strip():return []
        return sorted(t for t,r in records.items() if t.startswith(typ) and r.get('name')
                      and r['name'].strip().casefold()==name.strip().casefold())
    names=matches(x.get('name'))
    collisions=matches(s.new_name) if s.new_name else []
    if collisions:issues.append('同类重名')
    if len(names)>1:issues.append('源对象同名，不能按名称追踪引用')
    if op=='rename' and x['inbound']:issues.append('改名需逐项核对现有引用')
    if op=='copy' and x['inbound']:issues.append('复制不会自动证明原有引用已迁移')
    if op=='delete' and x['inbound']:issues.append('删除将产生悬空引用')
    delta={}
    if op=='replace':
        require(s.replacement!=k and s.replacement in records and s.replacement.startswith(typ),'替换对象无效')
        y=records[s.replacement]
        if len(matches(y.get('name')))>1:issues.append('替代对象同名，不能按名称确认重定向')
        if not y.get('native_id') and typ!='geometry/':issues.append('替代对象无可证实的原生 ID')
        for field in ('kind','bulk','mesh','settings','references','display'):
            if x.get(field)!=y.get(field):delta[field]=dict(before=x.get(field),after=y.get(field))
        if delta:issues.append('逐条确认替换差异及引用映射')
    if not x['native_id']:issues.append('无可证实稳定的原生 ID，仅按本快照精确键定位')
    if not x.get('display_unique'):issues.append('显示关联未证明')
    require(not s.mappings or op=='replace','映射仅适用于替换')
    require(set(s.mappings)<=set(x['inbound']),'引用映射含未知来源')
    require(all(v==s.replacement for v in s.mappings.values()),'引用映射必须指向预览的替代对象')
    seen={k};queue=[k];indirect=[]
    for current in queue:
        for dependent in records[current]['inbound']:
            if dependent in seen:continue
            seen.add(dependent)
            if current!=k and dependent not in x['inbound']:indirect.append(dependent)
            if dependent in records:queue.append(dependent)
    if op=='replace' and s.replacement in seen:issues.append('替代对象依赖被替换对象，可能形成循环引用')
    unresolved=sorted(set(x['inbound'])-set(s.mappings)) if op=='replace' else []
    if unresolved:issues.append('存在未确认重新指向的引用')
    if op=='replace' and typ=='geometry/':
        if not y.get('native_id'):
            issues.append('替代几何缺少可证实的原生 ID')
        old_rows=x.get('display') or []
        new_rows=y.get('display') or []
        if x.get('display_unique') and len(old_rows)!=1:
            issues.append('原几何显示关联与记录数不一致')
        if not new_rows:
            issues.append('替代几何缺少显示关联')
        elif len(new_rows)!=1 or not y.get('display_unique'):
            issues.append('替代几何显示关联不唯一或未证明')
        elif len(old_rows)==1 and old_rows[0][0]==new_rows[0][0]:
            issues.append('两几何共用同一显示记录，无法区分绑定')
        for name in ('material','parent_id','factories','motions','packing','children','physics'):
            if x['references'].get(name)!=y['references'].get(name):issues.append('几何引用需核对 '+name)
    actions=[]
    if op=='replace':
        for dep in x['inbound']:
            actions.append(dict(source=dep,before=k,after=s.mappings.get(dep),already_refers_to_target=dep in y['inbound'],
                status='未指定' if dep not in s.mappings else '已指向两者，需核重' if dep in y['inbound'] else '待原生验证'))
        if typ=='geometry/' and x.get('kind')!=y.get('kind'):issues.append('实体与虚拟面不兼容，禁止自动转移工厂或运动')
        if typ=='material/' and x.get('bulk')!=y.get('bulk'):issues.append('散体与设备材料类型不同，禁止自动替换')
        if any(z['already_refers_to_target'] for z in actions):issues.append('存在同时引用两对象的依赖，自动合并可能造成重复或自引用')
    unexpanded=sorted(seen-records.keys())
    if unexpanded:issues.append('部分引用来源无快照记录，无法穷尽间接影响')
    return dict(operation=op,target=k,reference_changes=actions,unmapped=unresolved,bindings=s.mappings,indirect=sorted(indirect),affected=x['inbound'],differences=delta,issues=issues,publishable=False,
                source_name_matches=names,new_name_conflicts=collisions,unexpanded_sources=unexpanded,
                cross_version_identity_verified=False,
                limitation='未验证外部引用或原生事务，所有动作仅预览')

def views(p,times,compare_path='',view_export=None):
    groups,h=display(p)
    require(h,'DFG_MISSING 未发现伴随文件')
    dest=output();file=dest/'frames.jsonl'
    timeline=bridge('timeline',p,dest=str(file),timeout=480)
    if view_export is not None and view_export.trace_ids:
        require(not (timeline['linear_periodic'] or timeline['cylindrical']),'周期域轨迹缺周回计数，禁止连接跨界线段')
    frames=list(lines(file));queue=[]
    for t in times:
        row=min(frames,key=lambda f:abs(f['time_s']-t))
        require(frames[0]['time_s']<=t<=frames[-1]['time_s'] and row['state']!='invalid','请求时刻越界或帧无效')
        queue.append(dict(request_s=t,frame=row['frame'],actual_s=row['time_s'],error_s=row['time_s']-t,state=row['state']))
    out=dest/'views.json';copy=dest/p.with_suffix('.dfg').name
    with copy.open('xb') as f:f.write(p.with_suffix('.dfg').read_bytes())
    require(sha(copy)==h,'DFG 副本摘要不符')
    metadata=dict(source=str(p),dfg_sha256=h,frame_plan=queue,windows='unknown',unsaved='unknown',gui_capture=False,import_verified=False)
    cameras={k:{n:v for n,v in g.items() if n.startswith('CAMERA:') or n in ('FOV','Name','PROJECTION','TRACK GEOM')}
             for k,g in groups.items() if k.startswith('ANALYST:VIEWS:')}
    layers={k:{n:v for n,v in g.items() if n in ('TYPE','NAME','TRANSPARENCY','ACTIVE','ATTR NAME','USE LOGARITHMIC SCALING') or
                n.startswith(('COLOUR:RANGE:MIN','COLOUR:RANGE:MAX','COLOUR:CHART:ENABLED'))}
            for k,g in groups.items() if k.startswith('ANALYST:DISPLAY OPTIONS:')}
    compare=None
    if compare_path:
        from .core import source,fingerprint
        other=source(compare_path);before=fingerprint(other);after,bhash=display(other)
        require(bhash and fingerprint(other)==before,'对照 DFG 缺失或源变化')
        changes=[]
        for name in sorted(set(groups)|set(after)):
            left=groups.get(name,{});right=after.get(name,{})
            for fld in sorted(set(left)|set(right)):
                if left.get(fld)!=right.get(fld):changes.append(dict(group=name,field=fld,before=left.get(fld),after=right.get(fld)))
        compare=dict(target_sha256=bhash,target_digest=digest(before),count=len(changes),changes=changes,
                     basis='逐个 DFG 路径比对，同一编号不证明是同名几何。原生未保存状态未知。')
    metadata.update(cameras=len(cameras),display_layers=len(layers),difference_count=None if compare is None else compare['count'],
                    unconfirmed=['未保存窗口','截图','原生导入','查询执行'])
    paths=list(map(str,[copy,file,out]))
    if view_export is not None:
        from .view_export import render
        metadata['independent_projection'],outputs=render(p,view_export,cameras,queue,dest)
        paths+=outputs
    write(out,dict(metadata,settings=groups,camera_settings=cameras,layer_settings=layers,comparison=compare))
    return groups,dict(metadata,artifacts=paths)
