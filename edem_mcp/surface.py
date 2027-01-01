"""存盘时刻三角面和载荷交换，使用世界系，另存通用格式。"""
import csv,math,struct
from typing import Literal
import numpy as np
from .core import source,bridge,fingerprint,write,require,sha,TOOLS
from .configure import Vec
from .analytics import output,table

def save_stl(f,faces,scale):
    from .mesh_worker import stl
    scaled=np.asarray(faces,dtype=float)*scale
    require(np.isfinite(scaled).all() and np.abs(scaled).max()<np.finfo(np.float32).max,'坐标超出单精度范围')
    v=scaled.astype('<f4').astype(float)
    normal=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0]);length=np.linalg.norm(normal,axis=1)
    require(min(length)>0,'存在退化三角形，或单精度无法分辨相邻点')
    rec=np.zeros(len(v),dtype=[('normal','<f4',3),('vertices','<f4',(3,3)),('attr','<u2')])
    rec['vertices']=v;rec['normal']=normal/length[:,None]
    with f.open('xb') as stream:
        stream.write(('edem-local world '+('mm' if scale==1000 else 'm')).ljust(80).encode('ascii'))
        stream.write(struct.pack('<I',len(v)))
        rec.tofile(stream)
    points,nodes=stl(f)
    require(np.array_equal(points[nodes],v),'STL 回读不一致')
    return float(np.abs(points[nodes]/scale-faces).max())

def load_table(f,faces,ids,force,moments,ref):
    centers=faces.mean(axis=1)
    keys=['x_m','y_m','z_m','fx_N','fy_N','fz_N','mx_Nm','my_Nm','mz_Nm']
    table(f,(dict(index=i,triangle_id=int(ids[i]),**dict(zip(keys,map(float,[*p,*a,*m]))))
             for i,(p,a,m) in enumerate(zip(centers,force,moments,strict=True))))
    expected=np.r_[force.sum(axis=0),(moments+np.cross(centers-ref,force)).sum(axis=0)]
    # 从实际文件独立求和。分块处理，避免为每个面分配小数组。
    actual=np.zeros(6);pending=[];count=0
    with f.open(encoding='utf-8-sig',newline='') as stream:
        for i,row in enumerate(csv.DictReader(stream)):
            require(i==int(row['index']) and int(ids[i])==int(row['triangle_id']),'载荷行顺序或面 ID 不一致')
            pending.append([float(row[k]) for k in keys])
            count+=1
            if len(pending)>=8192 or count==len(ids):
                a=np.asarray(pending)
                actual[:3]+=a[:,3:6].sum(axis=0)
                actual[3:]+=(a[:,6:]+np.cross(a[:,:3]-ref,a[:,3:6])).sum(axis=0)
                pending.clear()
    require(count==len(ids) and np.isfinite(actual).all() and np.allclose(expected,actual,rtol=1e-9,atol=1e-8),'载荷回读残差或行数越界')
    return dict(force_N=expected[:3].tolist(),moment_Nm=expected[3:].tolist(),reference_m=ref,
                residual_N=math.hypot(*(expected[:3]-actual[:3])),residual_Nm=math.hypot(*(expected[3:]-actual[3:])))
def edem_export_surface(path:str,geometry:str,frame:int,unit:Literal['m','mm']='m',loads:bool=False,reference_m:Vec|None=None)->dict:
    """导出指定存盘帧的世界坐标二进制 STL。loads=true 同时输出 SI 逐面 CSV，须给定全局移矩参考点。独立检查导出数值，不是 CAE 原生接口。"""
    require(frame>=0 and geometry.strip() and loads==(reference_m is not None),'帧号或名称无效，导出载荷时必须指定参考点')
    require(not loads or all(map(math.isfinite,reference_m)),'参考点无效')
    p=source(path);before=fingerprint(p);dest=output();raw=dest/'surface.npz'
    stats=bridge('surface',p,dest=str(raw),geometry=geometry,frame=frame,loads=loads,timeout=600)
    require(fingerprint(p)==before,'读取过程中源变化')
    paths=[raw,dest/'surface.stl']
    with np.load(raw,allow_pickle=False) as data:
        faces=data['faces']
        stats.update(bounds_m=[faces.min(axis=(0,1)).tolist(),faces.max(axis=(0,1)).tolist()],
                     stl_unit=unit,roundtrip_max_m=save_stl(paths[1],faces,1000 if unit=='mm' else 1))
        if loads:
            paths.append(dest/'loads.csv')
            stats['loads']=load_table(paths[-1],faces,data['ids'],data['force'],data['moment'],reference_m)
    require(fingerprint(p)==before,'导出过程中源变化')
    stats.update(actual_backend='EDEMpy 及本地 STL、CSV 回读',source_unchanged=True,
        warnings=['STL 无强制单位元数据。世界坐标对应实际帧，CSV 始终使用 SI。三角面矩按面心假定，回读只验证数值传递，未验证原生参考点或外部 CAE 映射。'])
    manifest=dest/'manifest.json'
    write(manifest,dict(stats=stats,source=p,hashes=before,output={f.name:sha(f) for f in paths},tools=TOOLS))
    return dict(stats,artifacts=[str(f) for f in paths+[manifest]])
