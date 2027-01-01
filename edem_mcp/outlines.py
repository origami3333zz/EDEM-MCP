"""局部右手正交基、平面简单多边形与耳切三角化。"""
import numpy as np
from .core import require

def rotation(matrix):
    a=np.asarray(matrix if matrix is not None else np.eye(3),float)
    require(a.shape==(3,3) and np.allclose(a.T@a,np.eye(3),rtol=0,atol=1e-10) and np.linalg.det(a)>0,'旋转矩阵须右手正交')
    return a
def polygon(points):
    p=np.asarray(points,float)
    require(p.ndim==2 and p.shape[1]==2 and 3<=len(p)<=256,'轮廓点须为二维')
    if np.array_equal(p[0],p[-1]):p=p[:-1]
    n=len(p);require(n>=3 and len(set(map(tuple,p)))==n,'轮廓重复顶点')
    eps=1e-12*np.ptp(p,axis=0).max()**2
    def cross(a,b,c):
        x,y=p[b]-p[a];u,v=p[c]-p[a];return x*v-y*u
    edges=[(i,(i+1)%n) for i in range(n)]
    for a,b in edges:
        require(abs(cross(a,b,(b+1)%n))>eps,'相邻边共线或退化')
        for c,d in edges:
            if c<=a or len({a,b,c,d})<4:continue
            if np.any(np.maximum(p[a],p[b])<np.minimum(p[c],p[d])) or np.any(np.maximum(p[c],p[d])<np.minimum(p[a],p[b])):continue
            require(cross(a,b,c)*cross(a,b,d)>0 or cross(c,d,a)*cross(c,d,b)>0,'入口轮廓自交')
    area=sum(cross(0,i,i+1) for i in range(1,n-1))/2
    require(abs(area)>eps,'面积过小')
    idx=list(range(n));faces=[];sign=1 if area>0 else -1
    while len(idx)>3:
        for j,b in enumerate(idx):
            a,c=idx[j-1],idx[(j+1)%len(idx)]
            if sign*cross(a,b,c)<=eps:continue
            if any(min(sign*cross(a,b,k),sign*cross(b,c,k),sign*cross(c,a,k))>=-eps for k in idx if k not in {a,b,c}):continue
            faces.append([a,b,c]);idx.pop(j);break
        else:raise ValueError('无法安全三角化')
    faces.append(idx)
    return p,faces,area
def geometry(x):
    c=np.asarray(x['center_m']);R=rotation(x.get('rotation'))
    if 'size_m' in x:
        v=np.array([[-1,-1,-1],[1,-1,-1],[1,1,-1],[-1,1,-1],[-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]])*x['size_m']/2
        f=[[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]]
        a,b,h=x['size_m'];area=2*(a*b+b*h+a*h);normal=None
    else:
        p,f,area=polygon(x['outline_m']);v=np.column_stack((p,np.zeros(len(p))))
        normal=(np.sign(area)*R[:,2]).tolist()
    xyz=v@R.T+c
    return dict(name=x['name'],vertices=xyz.tolist(),faces=f,area_m2=float(abs(area)),normal=normal,
                bounds_m=[xyz.min(0).tolist(),xyz.max(0).tolist()],kind=x.get('kind','Virtual'))
