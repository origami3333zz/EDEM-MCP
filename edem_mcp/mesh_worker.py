"""独立进程解析 STEP / STL，统一成米，检查和修复三角网格。"""
import json,struct,math
from pathlib import Path
import numpy as np

def stl(path):
    buf=path.read_bytes()
    n=struct.unpack_from('<I',buf,80)[0] if len(buf)>=84 else 0
    if len(buf)==84+50*n:
        if n>1800000:raise ValueError('超过 180 万个三角面，请分件导入')
        faces=np.frombuffer(buf,dtype=[('norm','<f4',3),('v','<f4',(3,3)),('attr','<u2')],offset=84)['v'].astype(float)
    else:
        lines=buf.decode('utf-8-sig',errors='replace').splitlines()
        points=[list(map(float,line.split()[1:])) for line in lines if line.lower().split()[:1]==['vertex']]
        if len(points)!=3*sum(l.lower().split()[:1]==['endfacet'] for l in lines):raise ValueError('ASCII STL 面不完整')
        faces=np.array(points,float).reshape(-1,3,3)
    return faces.reshape(-1,3),np.arange(3*len(faces)).reshape(-1,3)

def step(path,opt):
    import gmsh as g
    g.initialize([],readConfigFiles=False)
    try:
        g.option.setNumber('General.Terminal',0)
        # 本机 IGES 首次载入无法预设 M。按 OCC 默认毫米读入，并在导出网格时统一到米。
        scale=.001 if path.suffix.lower() in ('.iges','.igs') else 1.
        if scale==1.:g.option.setString('Geometry.OCCTargetUnit','M')
        g.model.occ.importShapes(str(path),False)
        g.model.occ.synchronize()
        solids=g.model.getEntities(3)
        # 可选 CAD 缝合会改变拓扑。装配体优先保留分件，避免不同零件被意外焊合。
        if opt['heal_cad']:
            if len(solids)>1:raise ValueError('多实体装配禁止整件缝合，请先单独修复受损实体')
            g.model.occ.healShapes(tolerance=opt['tolerance_m']/scale)
            g.model.occ.synchronize()
            solids=g.model.getEntities(3)
        groups=[];used=set()
        for d,t in solids:
            faces=[f for dim,f in g.model.getBoundary([(d,t)],combined=False,oriented=False) if dim==2]
            groups.append((g.model.getEntityName(d,t).split('/')[-1],faces,g.model.occ.getMass(d,t)*scale**3))
            used.update(faces)
        other=[t for d,t in g.model.getEntities(2) if t not in used]
        if other:groups.append(('Surfaces',other,None))
        if not groups:raise ValueError('STEP 中没有可用曲面')
        box=g.model.getBoundingBox(-1,-1)
        extent=max(np.subtract(box[3:],box[:3]))
        h=opt['size_m']/scale or extent/30
        if h<extent/2500:raise ValueError('网格过密，请调大 size_m')
        for k,v in [('Mesh.MeshSizeExtendFromBoundary',0),('Mesh.MeshSizeFromPoints',0),
                    ('Mesh.MeshSizeFromCurvature',12),('Mesh.MeshSizeMax',h),('Mesh.MeshSizeMin',h/20),
                    ('Mesh.Algorithm',6),('Mesh.ElementOrder',1),('General.NumThreads',4)]:
            g.option.setNumber(k,v)
        g.model.mesh.generate(2)
        tags,xyz,_=g.model.mesh.getNodes()
        coords=np.asarray(xyz).reshape(-1,3)
        order=np.argsort(tags);sorted_tags=tags[order]
        for label,faces,volume in groups:
            blocks=[]
            for f in faces:
                types,_,nodes=g.model.mesh.getElements(2,f)
                if list(types)!=[2]:raise ValueError('存在未网格化或非三角形曲面 '+str(f))
                blocks.append(nodes[0])
            tri=order[np.searchsorted(sorted_tags,np.concatenate(blocks))].reshape(-1,3)
            idx,inv=np.unique(tri.reshape(-1),return_inverse=True)
            yield label,coords[idx]*scale,inv.reshape(-1,3),volume
    finally:g.finalize()

def repair(x,t,tol,solid_volume_m3=None):
    if not len(t) or not np.isfinite(x).all():raise ValueError('空网格或非有限坐标')
    n,m=len(x),len(t)
    # 容差网格使用每格的首个真实顶点，合并距离不超过 tol。
    origin=x.min(axis=0)
    key=np.floor((x-origin)/(tol/math.sqrt(3))) if tol else x
    if not np.isfinite(key).all():raise ValueError('网格坐标溢出，请检查单位')
    _,keep,inv=np.unique(key,axis=0,return_index=True,return_inverse=True)
    x=x[keep];t=inv.reshape(-1)[t]
    a,b,c=x[t].transpose(1,0,2)
    t=t[np.linalg.norm(np.cross(b-a,c-a),axis=1)>tol**2]
    deg=m-len(t)
    if not len(t):raise ValueError('修复后无有效三角面')
    _,k=np.unique(np.sort(t,axis=1),axis=0,return_index=True)
    dup=len(t)-len(k);t=t[np.sort(k)]
    used,inv=np.unique(t.reshape(-1),return_inverse=True)
    x=x[used];t=inv.reshape(-1,3)
    # 共享边传播方向，闭合连通分量以有符号体积判断外法线。
    edges={}
    for j,(a,b,c) in enumerate(t.tolist()):
        for u,v in [(a,b),(b,c),(c,a)]:
            edges.setdefault((min(u,v),max(u,v)),[]).append((j,u<v))
    links=[[] for _ in t];bad=set();boundary=nonman=0
    for items in edges.values():
        if len(items)==2:
            (a,b),(c,d)=items
            links[a].append((c,b==d));links[c].append((a,b==d))
        else:
            if len(items)==1:boundary+=1
            else:nonman+=1
            bad.update(i for i,_ in items)
    flip={};count=0;conflicts=0;shells=[]
    for j in range(len(t)):
        if j in flip:continue
        count+=1;queue=[j];flip[j]=False
        for node in queue:
            for child,rev in links[node]:
                val=flip[node]^rev
                if child not in flip:flip[child]=val;queue.append(child)
                elif flip[child]!=val:conflicts+=1
        if bad.isdisjoint(queue):
            p,q,r=(x[t[queue]]-x[t[j,0]]).transpose(1,0,2)
            vol=np.einsum('ij,ij->i',p,np.cross(q,r))
            signed=float(np.sum(vol*np.array([-1 if flip[i] else 1 for i in queue])))/6
            shells.append((queue,signed))
    extra={}
    if solid_volume_m3 is not None and count>1:
        # 一个 OCC 实体可能有内腔。按整个实体核对方向，不能将每个内壁单独翻成正体积。
        if len(shells)!=count or conflicts or not math.isfinite(solid_volume_m3) or solid_volume_m3<=0:
            raise ValueError('封闭多壳实体的拓扑或基准体积无效')
        if any(flip.values()) or any(v==0 for _,v in shells):
            raise ValueError('封闭多壳的原始面方向不一致或体积退化')
        net=math.fsum(v for _,v in shells)
        if sum(v*net>0 for _,v in shells)!=1:
            raise ValueError('无法确定单个 CAD 实体的外壳与内腔')
        error=abs(abs(net)/solid_volume_m3-1)
        if not math.isfinite(error) or error>.05:
            raise ValueError('封闭实体净体积与 CAD 基准相差超过 5%，请细化网格并检查内腔')
        if net<0:flip={i:not val for i,val in flip.items()}
        extra.update(cavity_count=count-1,cad_volume_m3=solid_volume_m3,volume_relative_error=error)
    else:
        for queue,signed in shells:
            if signed<0:
                for i in queue:flip[i]=not flip[i]
    rev=[i for i,v in flip.items() if v]
    if rev:t[rev]=t[rev,::-1]
    return x,t.astype(np.int32),dict(input_faces=m,triangles=len(t),merged_vertices=n-len(keep),
        degenerate_removed=deg,duplicates_removed=dup,flipped=len(rev),boundary_edges=boundary,
        nonmanifold_edges=nonman,orientation_conflicts=conflicts//2,components=count,**extra,
        bounds_m=[x.min(axis=0).tolist(),x.max(axis=0).tolist()])

def obj(path):
    vertices=[];faces=[]
    for line in path.read_text('utf-8-sig').splitlines():
        words=line.partition('#')[0].split()
        if not words:continue
        if words[0]=='v':
            if len(words)!=4:raise ValueError('OBJ 顶点必须含三个坐标')
            vertices.append([float(x) for x in words[1:]])
        elif words[0]=='f':
            if len(words)!=4:raise ValueError('要求三角面 OBJ，请先三角化')
            values=[int(x.split('/')[0]) for x in words[1:]]
            if any(x==0 or abs(x)>len(vertices) for x in values):raise ValueError('OBJ 坏索引')
            faces.append([x-1 if x>0 else len(vertices)+x for x in values])
        elif words[0] not in ('o','g','s','vt','vn','usemtl','mtllib'):raise ValueError('不支持的 OBJ 记录 '+words[0])
    if not faces:raise ValueError('空 OBJ')
    return np.array(vertices,float),np.array(faces,np.int32)
def measures(x,t):
    a,b,c=x[t].transpose(1,0,2)
    return dict(area_m2=float(np.linalg.norm(np.cross(b-a,c-a),axis=1).sum()/2),signed_volume_m3=float(np.einsum('ij,ij->i',a,np.cross(b,c)).sum()/6))
def main():
    opt=json.loads(Path('options.json').read_text('utf8'));p=Path(opt['input'])
    if p.suffix.lower() in ('.stl','.obj'):
        x,t=(stl if p.suffix.lower()=='.stl' else obj)(p)
        groups=[(opt['label'],x*opt['scale'],t,None)]
    else:groups=step(p,opt)
    info=[];arrays={};faces=0
    for i,(name,x,t,volume) in enumerate(groups):
        faces+=len(t)
        if faces>1800000:raise ValueError('超过 180 万个三角面，请调大网格尺寸或分件导入')
        original=measures(x,t)
        x,t,stats=repair(x,t,opt['tolerance_m'],volume)
        stats.update(before=original,after=measures(x,t),volume_valid=not (stats['boundary_edges'] or stats['nonmanifold_edges'] or stats['orientation_conflicts']))
        arrays['x'+str(i)]=x;arrays['t'+str(i)]=t
        info.append(dict(index=i,cad_label=name,**stats))
    np.savez('mesh.npz',**arrays)
    Path('mesh.json').write_text(json.dumps(info,ensure_ascii=False,allow_nan=False),'utf8')

if __name__=='__main__':main()
