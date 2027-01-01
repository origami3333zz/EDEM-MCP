"""在出现近零间隙的代表采样上验证严格的边穿面证据。"""
import math,struct,itertools
import numpy as np
from .core import require

def intersections(i,j,tri):
    t=tri[j];lower=t.min(1);upper=t.max(1)
    # 先求候选三角形包围盒，再用有符号面距和重心坐标排除端点/切触。
    for k,face in enumerate(tri[i]):
        choices=np.flatnonzero(((lower<=face.max(0))&(upper>=face.min(0))).all(1))
        if not len(choices):continue
        A,B,C=np.moveaxis(t[choices],1,0)
        e1=B-A;e2=C-A;n=np.cross(e1,e2);area=np.linalg.norm(n,axis=1)
        valid=area>1.e-16
        n=n/np.where(valid,area,1.)[:,None]
        def dot(a,b):return np.einsum('ij,ij->i',a,b)
        for edge,(p,q) in enumerate(zip(face,np.roll(face,-1,axis=0))):
            d=dot(p-A,n);z=dot(q-A,n)
            mask=(d*z<0)&valid&(np.minimum(abs(d),abs(z))>1.e-8)
            if not mask.any():continue
            fraction=d/np.where(mask,d-z,1.)
            point=p+(q-p)*fraction[:,None]
            u=dot(np.cross(point-A,e2),n)/np.where(valid,area,1.)
            v=dot(np.cross(e1,point-A),n)/np.where(valid,area,1.)
            for h in np.flatnonzero(mask&(u>1e-7)&(v>1e-7)&(u+v<1.-1e-7)):
                yield dict(edge_part=i,source_face=k,edge=edge,opposite_part=j,target_face=int(choices[h]),
                    plane_distance_p_m=float(d[h]),plane_distance_q_m=float(z[h]),fraction=float(fraction[h]),
                    barycentric=[float(1-u[h]-v[h]),float(u[h]),float(v[h])],point_m=point[h].tolist())

def diagnose(file,i,j,poses):
    """只判断首次最小值的对象对，不把无交点证明当成无干涉。"""
    result=dict(pair=[i,j],confirmed=False,tolerance_m=1e-8,classification='接触或穿插待区分',witnesses=[])
    counts={};tri={}
    with file.open('rb') as f:
        f.seek(52)
        while len(head:=f.read(12)):
            _,idx,n=struct.unpack('<3i',head)
            require(n>0,'无效面数')
            if idx in (i,j):
                counts[idx]=(n,f.tell())
            f.seek(n*72,1)
        require(set(counts)=={i,j},'间隙对象对和网格不匹配')
        if counts[i][0]*counts[j][0]>80000000 or max(a for a,b in counts.values())>100000:
            result.update(classification='对象对超出精查规模，零间隙需分区复查')
            return result
        for idx,(n,pos) in counts.items():
            f.seek(pos);xyz=np.fromfile(f,dtype='<f8',count=9*n).reshape(n,3,3)
            H=poses[idx];tri[idx]=xyz@H[:3,:3].T+H[:3,3]
    for row in itertools.islice(itertools.chain(intersections(i,j,tri),intersections(j,i,tri)),8):
        tri1=tri[row['edge_part']][row['source_face']];e=row['edge'];r=row['fraction']
        tri2=tri[row['opposite_part']][row['target_face']]
        require(math.dist((1-r)*tri1[e]+r*tri1[(e+1)%3],np.array(row['barycentric'])@tri2)<1.e-9,'交点双向重建不一致')
        result['witnesses'].append(row)
    if result['witnesses']:result.update(confirmed=True,classification='已证实网格边穿过对方面片内部')
    return result

