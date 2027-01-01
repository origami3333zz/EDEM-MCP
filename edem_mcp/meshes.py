"""STL 诊断和多球近似。仅统计估计，不修改输入。"""
import numpy as np
from . import mesh_worker,cad
from .mesh_contact import self_check
from .analytics import output
from .core import require,sha,write
from typing import Literal

def _split_fans(edges,edge_ids,counts):
    """Count disconnected triangle fans at each welded vertex."""
    # Each endpoint of each unique edge is one link-graph node.
    # Connect the two nodes at every corner of every triangle.
    start=2*edge_ids.reshape(-1)+(edges[:,0]>edges[:,1])
    end=start^1
    a=start
    b=np.roll(end.reshape(3,-1),1,axis=0).reshape(-1)
    parent=np.arange(2*len(counts))
    while len(a):
        left,right=parent[a],parent[b]
        mask=left!=right
        if not np.any(mask):break
        left,right=left[mask],right[mask]
        np.minimum.at(parent,np.maximum(left,right),np.minimum(left,right))
        while not np.array_equal(parent,parent[parent]):
            parent=parent[parent]
        a,b=left,right
    _,first=np.unique(parent[start],return_index=True)
    vertex,n=np.unique(edges[first,0],return_counts=True)
    return vertex[n>1]


def topology(x,t):
    q=x[t];_,ids=np.unique(x,axis=0,return_inverse=True);indices=ids.reshape(-1)[t]
    edges=np.concatenate([indices[:,[i,(i+1)%3]] for i in range(3)])
    _,edge_ids,counts=np.unique(np.sort(edges,axis=1),axis=0,return_inverse=True,return_counts=True)
    split=_split_fans(edges,edge_ids,counts)
    ordered,freq=np.unique(edges,axis=0,return_counts=True)
    areas=np.linalg.norm(np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]),axis=1)
    longest=((q-np.roll(q,1,axis=1))**2).sum(axis=2).max(axis=1)
    _,original=np.unique(ids.reshape(-1),return_index=True)
    return dict(mesh_worker.measures(x,t),faces=len(t),vertices=len(original),boundary=int((counts==1).sum()),
                split_fan_vertices=len(split),split_fan_vertex_indices=original[split[:100]].tolist(),
                nonmanifold=int((counts>2).sum()),same_direction_edges=int((freq>1).sum()),thin_faces=np.flatnonzero(longest>50*areas)[:100].tolist(),
                duplicates=len(t)-len(np.unique(np.sort(indices,axis=1),axis=0)),degenerate=int((areas<=1e-18).sum()))
def fit(x,t,n,res,error):
    # 沿一个非轴向射线计数。使用固定网格的体积分数与主惯量做对照。
    q=x[t];lo=x.min(0);length=np.ptp(x,axis=0);step=length.max()/res
    dims=np.maximum(1,np.ceil(length/step).astype(int));spacing=length/dims
    require(min(length)>0 and dims.prod()*len(t)<=30000000,'退化网格或体素与面数乘积超过预算，请降低分辨率')
    pts=lo+(np.indices(dims).reshape(3,-1).T+.5)*spacing
    count=np.zeros(len(pts),int);direction=np.array([1.,.13789237,.039478238])
    for a,b,c in q:
        u=b-a;v=c-a;h=np.cross(direction,v);det=u@h
        if abs(det)<=1e-14*np.linalg.norm(u)*np.linalg.norm(v):continue
        s=pts-a;alpha=np.einsum('ij,j->i',s,h)/det
        z=np.cross(s,u);beta=np.einsum('ij,j->i',z,direction)/det
        count+=((alpha>=0)&(beta>=0)&(alpha+beta<=1)&(np.einsum('ij,j->i',z,v)/det>0))
    inside=count%2==1;matter=pts[inside]
    require(len(matter)>=8,'实体体素不足')
    # 实体内逐轮选距已覆盖区和外部最远的采样中心。半径为离散网格近似。
    boundary=inside.reshape(tuple(dims))
    padded=np.pad(boundary,1)
    shell=np.zeros_like(padded)
    for axis in range(3):
        for shift in (-1,1):shell|=np.roll(padded,shift,axis=axis)
    void=lo+(np.argwhere(shell&~padded)-.5)*spacing
    require(len(void)*len(matter)<=120000000,'体素边界过大')
    distance=np.concatenate([np.sqrt(((matter[i:i+128,None,:]-void)**2).sum(axis=2).min(axis=1)) for i in range(0,len(matter),128)])-.5*np.linalg.norm(spacing)
    approx=np.full(len(pts),np.inf);balls=[]
    for _ in range(n):
        sizes=np.minimum(distance,approx[inside]);k=int(np.argmax(sizes));r=float(sizes[k])
        if r<=0:break
        center=matter[k]
        approx=np.minimum(approx,np.linalg.norm(pts-center,axis=1)-r)
        balls.append(dict(center_m=center.tolist(),radius_m=r))
        if error is not None and (approx[inside]>0).sum()/len(matter)<=error:break
    require(balls,'分辨率不足，未拟合球')
    occupied=approx<=0;cell=float(spacing.prod())
    def props(points):
        rel=points-points.mean(0);cov=rel.T@rel*cell
        return dict(volume_m3=len(points)*cell,centroid_m=points.mean(0).tolist(),principal_inertia_per_density_m5=np.linalg.eigvalsh(np.trace(cov)*np.eye(3)-cov).tolist())
    samples=np.vstack([x,q.mean(1)])
    surface=np.min([np.linalg.norm(samples-b['center_m'],axis=1)-b['radius_m'] for b in balls],axis=0)
    mismatch=float(np.sum(occupied!=inside)/len(matter))
    return dict(spheres=balls,original=props(matter),approximation=props(pts[occupied]),grid=dims.tolist(),
        relative_symmetric_difference=mismatch,meets_error=mismatch<=error if error is not None else None,
        surface_sample_max_radial_residual_m=float(abs(surface).max()),surface_sample_rms_m=float(np.sqrt(np.mean(surface**2))),
        method='体素奇偶射线、贪心近似内切球，单位密度，惯量按体素质心。表面在顶点和面心取样，非连续误差保证。')
def edem_mesh_review(path:str,unit:Literal['m','mm','cm','inch'],weld_m:float=0.,balls:int=0,resolution:int=16,max_error:float|None=None,refine_faces:list[int]|None=None,simplify_planar:bool=False,remesh_planar:bool=False)->dict:
    """STL 开口、重复、长细、法向与严格穿面检查。按需先局部加密，再简化平面内点、优化共面对角线，可选多球颗粒近似，输出独立修复网格、估计偏差。"""
    require(0<=weld_m<=.001 and 0<=balls<=100 and 6<=resolution<=36 and (max_error is None or 0<=max_error<1),'网格参数越界')
    p=cad.input_path(path);require(p.suffix.lower()=='.stl' and p.stat().st_size<=32*2**20,'只接受 32 MiB 内 STL')
    fp=sha(p);x,t=mesh_worker.stl(p);x*={'m':1.,'mm':.001,'cm':.01,'inch':.0254}[unit]
    require(len(t) and len(t)<=200000 and np.isfinite(x).all(),'网格为空、非有限或超过 20 万面')
    before=topology(x,t);u,v,changes=mesh_worker.repair(x,t,weld_m);after=topology(u,v);cross=self_check(u[v])
    report=dict(before=before,after=after,repair=changes,intersections=cross,source_sha256=fp,unit=unit)
    current=after
    if refine_faces is not None:
        require(not (after['nonmanifold'] or after['split_fan_vertices'] or after['degenerate'] or after['duplicates']),'需先修复拓扑')
        u,v=refine(u,v,refine_faces)
        current=topology(u,v)
        require(not (current['degenerate'] or current['nonmanifold'] or current['split_fan_vertices'] or current['duplicates']),'加密产生无效面')
        cross=self_check(u[v])
        report['refined_intersections']=cross
        report.update(refined=current,refine_faces=refine_faces,backend='独立平面细分，编号从修复后网格 0 开始')
    if simplify_planar or remesh_planar:
        require(cross.get('complete') and not cross.get('examples'),'编辑前须完成穿面检查')
        u,v,edited=planar_edit(u,v,simplify_planar,remesh_planar)
        scanned=self_check(u[v])
        current=topology(u,v)
        cross=scanned
        require(scanned.get('complete') and not scanned.get('examples'),'编辑后穿面检查未通过')
        report.update(planar=edited,edited_intersections=scanned,backend='独立共面网格编辑，无原生 CAD 转换')
    if balls or max_error is not None:
        require(not any(current[k] for k in ('boundary','nonmanifold','split_fan_vertices','duplicates','degenerate','same_direction_edges'))
                and not changes['orientation_conflicts'] and changes['components']==1
                and cross.get('complete') and cross.get('examples')==[],'多球要求单体封闭且无已发现穿面')
        report['fit']=fit(u,v,balls or 100,resolution,max_error)
    require(fp==sha(p),'文件变化')
    out=output();np.savez(out/'mesh.npz',vertices_m=u,faces=v);write(out/'mesh.json',report)
    return dict(report,artifacts=[str(out/'mesh.npz'),str(out/'mesh.json')],source_unchanged=True)
 
def refine(x,t,ids):
    """对修复后指定面三边插入共享中点。邻面沿同一边分裂，避免悬挂节点。"""
    require(ids and len(set(ids))==len(ids) and min(ids)>=0 and max(ids)<len(t),'加密面编号无效或重复')
    require(len(t)+6*len(ids)<=200000,'加密将超出面预算')
    mids={};vertices=list(x);faces=[]
    for face in t[ids]:
        for i,j in zip(face,np.roll(face,-1)):
            key=tuple(sorted((i,j)))
            if key not in mids:
                mids[key]=len(vertices)
                vertices.append((x[i]+x[j])/2)
    for i,j,k in t:
        patch=[(i,j,k)]
        for a,b in ((i,j),(j,k),(k,i)):
            m=mids.get(tuple(sorted((a,b))))
            if m is None:continue
            for q,f in enumerate(patch):
                if a in f and b in f:
                    c=next(v for v in f if v not in (a,b))
                    patch[q]=(a,m,c);patch.append((m,b,c));break
        faces+=patch
    return np.asarray(vertices),np.asarray(faces,int)

def planar_edit(x,t,simplify,remesh):
    """共面凸扇形去心、对角翻边。面法向、边界和折线受保护。"""
    from collections import defaultdict
    require(0<len(t)<=5000,'共面编辑上限 5000 面')
    x=np.asarray(x,float)
    initial=topology(x,t)
    require(not any(initial[k] for k in ('duplicates','degenerate','nonmanifold','split_fan_vertices','same_direction_edges')),'先修复拓扑')
    def score(faces,normal):
        tri=x[faces]
        a,b,c=tri.transpose(1,0,2)
        area=np.cross(b-a,c-a)@normal
        length=((tri-np.roll(tri,1,axis=1))**2).sum(axis=(1,2))
        return np.min(area/length) if np.all(length>0) else -1
    def modify(t,collapse):
        edges=defaultdict(list)
        fans=defaultdict(list)
        for fi,(i,j,k) in enumerate(t.tolist()):
            for a,b,c in ((i,j,k),(j,k,i),(k,i,j)):
                edges[tuple(sorted((a,b)))].append((fi,a,b,c))
                fans[a].append((fi,b,c))
        occupied=set(edges)
        taken=set()
        added=[]
        count=0
        for entries in (fans.values() if collapse else edges.values()):
            if collapse:
                if not 3<=len(entries)<=10:continue
                nxt={b:c for _,b,c in entries}
                if len(nxt)!=len(entries):continue
                ring=[entries[0][1]]
                for _ in entries:ring.append(nxt.get(ring[-1]))
                if ring.pop()!=ring[0] or len(set(ring))!=len(entries):continue
            else:
                if len(entries)!=2:continue
                (_,i,j,k),(_,b,a,l)=entries
                if (i,j)!=(a,b) or k==l:continue
                ring=[k,i,l,j]
            ids=[r[0] for r in entries]
            if taken.intersection(ids):continue
            a,b,c=x[t[ids[0]]]
            normal=np.cross(b-a,c-a)
            normal/=np.linalg.norm(normal)
            pts=x[t[ids]].reshape(-1,3)-a
            if np.max(np.abs(pts@normal))>np.linalg.norm(pts,axis=1).max()*1e-13:continue
            # 所有顶点均位于每条有向边的左侧，排除凹形和自绕。
            p=x[ring]
            line=np.roll(p,-1,axis=0)-p
            turn=np.cross(line[:,None],p[None]-p[:,None])@normal
            if turn.min() < -1e-14*np.sum(line*line):continue
            choices=[]
            for shift in range(len(ring) if collapse else 1):
                r=ring[shift:]+ring[:shift]
                diagonals={tuple(sorted((r[0],z))) for z in r[2:-1]}
                if occupied.intersection(diagonals):continue
                tri=[[r[0],v,w] for v,w in zip(r[1:],r[2:])]
                quality=score(tri,normal)
                if quality>1e-12 and (collapse or quality>score(t[ids],normal)+1e-10):
                    choices.append((quality,tri,diagonals))
            if not choices:continue
            _,tri,diagonals=max(choices,key=lambda item:item[0])
            occupied.update(diagonals)
            added.extend(tri)
            taken.update(ids)
            count+=1
        return np.asarray([row for i,row in enumerate(t) if i not in taken]+added,dtype=int),count
    removed=flips=0
    if simplify:t,removed=modify(t,True)
    if remesh:t,flips=modify(t,False)
    used,t=np.unique(t.reshape(-1),return_inverse=True)
    x,t=x[used],t.reshape(-1,3)
    result=topology(x,t)
    for k in ('boundary','nonmanifold','split_fan_vertices','duplicates','degenerate','same_direction_edges'):
        require(result[k]==initial[k],'编辑破坏网格拓扑')
    for k in ('area_m2','signed_volume_m3'):
        require(np.isclose(initial[k],result[k],rtol=1e-11,atol=0),'编辑改变面积或体积')
    return x,t,dict(result,removed_vertices=removed,edge_flips=flips,passes=1)

