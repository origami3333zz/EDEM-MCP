"""离线三角网格检查。共面投影按分离轴判定，非共面比较两平面的截线区间。"""
import numpy as np

def section(face,distance,axis,eps):
    values=face@axis
    keep=list(values[abs(distance)<=eps])
    for i in range(3):
        j=(i+1)%3
        if (distance[i]>eps and distance[j]<-eps) or (distance[i]<-eps and distance[j]>eps):
            t=distance[i]/(distance[i]-distance[j])
            keep.append(values[i]+t*(values[j]-values[i]))
    return (min(keep),max(keep)) if keep else None

def classify(a,b,na,nb,eps):
    a=a-b[0];b=b-b[0]
    da=a@nb;db=(b-a[0])@na
    if min(da)>eps or max(da)<-eps or min(db)>eps or max(db)<-eps:return None
    axis=np.cross(na,nb);size=float(np.linalg.norm(axis))
    shared=np.any(np.all(a[:,None,:]==b[None,:,:],axis=2))
    if max(np.max(abs(da)),np.max(abs(db)))<=eps:
        edges=np.concatenate((np.roll(a,1,axis=0)-a,np.roll(b,1,axis=0)-b))
        axes=np.cross(na,edges)
        axes/=np.linalg.norm(axes,axis=1)[:,None]
        pa=a@axes.T;pb=b@axes.T
        gap=float((np.minimum(pa.max(0),pb.max(0))-np.maximum(pa.min(0),pb.min(0))).min())
        if gap>eps:return 'coplanar_overlap'
        if gap>=-eps and not shared:return 'touch'
        return None
    if size<=1.e-13:return 'uncertain'
    axis/=size
    x=section(a,da,axis,eps);y=section(b,db,axis,eps)
    if x is None or y is None:return None
    overlap=min(x[1],y[1])-max(x[0],y[0])
    if overlap>eps:
        if (abs(da)<=eps).sum()==2 and (abs(db)<=eps).sum()==2:
            sa=a[abs(da)<=eps];sb=b[abs(db)<=eps]
            if np.array_equal(sa,sb) or np.array_equal(sa,sb[::-1]):return None
            return 'edge_overlap'
        return 'cross'
    if overlap>=-eps and not shared:return 'touch'
    return None

def self_check(q):
    q=np.asarray(q,dtype=float)
    if not len(q) or len(q)>5000:return dict(status='空网格或超过 5000 面自交检查预算',complete=False)
    eps=max(1e-14,float(np.ptp(q.reshape(-1,3),axis=0).max())*1e-11,np.max(abs(q))*np.finfo(float).eps*32)
    n=np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0])
    length=np.linalg.norm(n,axis=1)
    good=length>eps*np.max(np.linalg.norm(q-np.roll(q,1,axis=1),axis=2),axis=1)
    n[good]/=length[good,None]
    low=q.min(1);high=q.max(1)
    result=[];totals={};pairs=0
    for i,a in enumerate(q):
        if not good[i]:continue
        js=np.flatnonzero(good[i+1:]&((low[i+1:]<=high[i]+eps)&(high[i+1:]>=low[i]-eps)).all(1))+i+1
        if pairs+len(js)>120000:
            return dict(status='候选对超过预算，保留已发现的交叠',complete=False,pairs=pairs,examples=result,counts=totals)
        for j in js:
            pairs+=1
            reason=classify(a,q[j],n[i],n[j],eps)
            if reason:
                totals[reason]=totals.get(reason,0)+1
                if len(result)<20:result.append(dict(source_face=i,target_face=int(j),kind=reason))
    complete=bool(good.all()) and 'uncertain' not in totals
    return dict(status='发现相交或待核实接触' if result else '容差内无非邻接穿面及共面覆盖' if complete else '退化面未核实',
                complete=complete,pairs=pairs,examples=result,counts=totals,tolerance_m=float(eps),degenerate=int((~good).sum()))
