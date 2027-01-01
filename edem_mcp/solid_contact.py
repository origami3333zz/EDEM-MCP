"""凸多面体、胶囊、子球与三角壁的初始干涉。世界坐标，米。"""
import numpy as np
from pydantic import Field
from .configure import Item,Vec
from .core import require

class Solid(Item):
    particle_id:int
    vertices_m:list[Vec]=Field(min_length=2,max_length=96)
    faces:list[list[int]]=Field(default=[],max_length=192)
    radius_m:float=Field(default=0,ge=0)

def body(label,x,f=(),r=0.,wall=False):
    v=np.asarray(x,float)
    require(np.isfinite(v).all() and len(np.unique(v,axis=0))==len(v),'顶点重复或无效')
    normal=[];edges=set()
    if not f:
        require(r>0 and len(v)<=2,'胶囊须有两端点和正半径')
        if len(v)==2:edges.add((0,1))
    else:
        require(not r and (wall or len(v)>=4),'多面体不接受圆角')
        if not wall:require(np.linalg.matrix_rank(v-v.mean(0))==3,'多面体共面')
        directed=set()
        for i,j,k in f:
            require(len({i,j,k})==3 and min(i,j,k)>=0 and max(i,j,k)<len(v),'面索引无效')
            n=np.cross(v[j]-v[i],v[k]-v[i]);l=np.linalg.norm(n)
            require(l>1e-20,'零面积三角形')
            n=n/l
            require(wall or max((v-v[i])@n)<=1e-11,'只接受凸体且法向朝外')
            normal.append(n)
            for a,b in [(i,j),(j,k),(k,i)]:
                require((a,b) not in directed,'有向边重复')
                directed.add((a,b));edges.add(tuple(sorted((a,b))))
        require(wall or ({(b,a) for a,b in directed}==directed and len(f)-len(edges)+len(v)==2 and len({i for i,j in directed})==len(v)),'多面体应闭合且连通')
    seg=v[list(sorted(edges))] if edges else np.empty((0,2,3))
    return label,v,np.array(normal).reshape(-1,3),seg,r,v.min(0)-r,v.max(0)+r

def contact(a,b):
    if np.any(a[5]>=b[6]) or np.any(b[5]>=a[6]):return
    _,x,n,e,r,*_=a;_,y,m,g,s,*_=b
    u=e[:,1]-e[:,0];w=g[:,1]-g[:,0]
    axes=[n,m,np.cross(u[:,None,:],w[None,:,:]).reshape(-1,3)]
    # 球与线段的最近特征可能是边或顶点，补充投影方向。
    if r or s:
        axes.append((x[:,None,:]-y[None,:,:]).reshape(-1,3))
        for p,q,d in [(x,g,w),(y,e,u)]:
            delta=p[:,None,:]-q[None,:,0]
            axes.append((delta-((delta*d).sum(2)/(d*d).sum(1))[:,:,None]*d).reshape(-1,3))
    axes=np.concatenate(axes)
    lengths=np.linalg.norm(axes,axis=1);valid=lengths>1e-20
    if not valid.any():
        return dict(depth_m=r+s,point_m=x[0].tolist(),direction=None)
    normals=axes[valid]/lengths[valid,None]
    best=float('inf')
    for start in range(0,len(normals),1024):
        z=normals[start:start+1024];p=z@x.T;q=z@y.T
        plus=q.max(1)-p.min(1)+r+s;minus=p.max(1)-q.min(1)+r+s
        gaps=np.minimum(plus,minus);i=gaps.argmin()
        if gaps[i]<=1e-12:return
        if gaps[i]<best:
            best=float(gaps[i]);axis=z[i] if plus[i]<=minus[i] else -z[i]
    # 最小分离轴上的支撑特征，位置仅作定位，非求解接触点。
    support=x[(x@axis)<=(x@axis).min()+1e-12].mean(0)-r*axis
    return dict(depth_m=best,point_m=support.tolist(),direction=axis.tolist())

def review(solids,balls,walls):
    require(len(solids)<=100 and len(set([x.particle_id for x in solids+balls]))==len(solids+balls),'粒子编号重复或规模超限')
    previous=[body('particle/%s/%s'%(b.particle_id,i),[s.center_m],r=s.radius_m) for b in balls for i,s in enumerate(b.world_spheres)]
    out=[];work=0
    require(len(solids)*sum(map(len,walls.values()))<=10000000,'壁面检查规模超限')
    for v in solids:
        a=body('particle/'+str(v.particle_id),v.vertices_m,v.faces,v.radius_m)
        def compare(b,index=None):
            nonlocal work
            if np.any(a[5]>=b[6]) or np.any(b[5]>=a[6]):return
            work+=(1+len(a[3]))*(1+len(b[3]))
            require(work<=3000000,'候选边对过多，请分区')
            hit=contact(a,b)
            if hit:out.append(dict(particle=v.particle_id,other=b[0],index=index,sub_sphere=None,location='最小分离轴支撑特征',**hit))
        for b in previous:compare(b)
        for k,t in walls.items():
            mask=np.flatnonzero(((t.min(1)<a[6])&(t.max(1)>a[5])).all(1))
            for i in mask:compare(body('geometry/'+str(k),t[i],[(0,1,2)],wall=True),int(i))
        previous.append(a)
    return out
