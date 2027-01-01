"""存盘同轴试验的位移、压缩、剪切及外部驱动做功。"""
import math,itertools
from typing import Literal
import numpy as np
from .configure import Vec,unique
from .analytics import Query,extract,unit,moment,lines,table,output
from .core import require,write,sha

def response(groups,geometries,axis,origin,cap,area,height,annulus):
    u=unit(axis);p=np.asarray(origin,float)
    require(0<=cap<math.inf and np.isfinite(p).all(),'转速界和轴点必须有限')
    require((area is None or 0<area<math.inf) and (height is None or 0<height<math.inf),'面积和初始高度须为正有限值')
    factor=None
    if annulus is not None:
        require(len(annulus)==2 and 0<=annulus[0]<annulus[1]<math.inf and area is None,'圆环给出内、外半径，不能再指定面积')
        a,b=annulus;area=math.pi*(b*b-a*a);factor=2*math.pi*(b**3-a**3)/3
    previous={};rows=[];theta=z=wr=wa=duration=0.
    for t,group in groups:
        items=list(group)
        require(sorted(r['name'] for r in items)==sorted(geometries),'每帧每个目标必须出现一次')
        f=M=0.;delta=None;dt=t-rows[-1]['time_s'] if rows else None
        if dt is not None:require(dt>0 and cap*dt<30.,'时序无效或相邻帧可能转过半圈，不能解卷角度')
        for r in items:
            for k in ('transform','moment_c','center','force'):
                require(r.get(k) is not None and np.isfinite(r[k]).all(),'第 '+str(r['frame'])+' 帧缺少 '+k)
            H=np.asarray(r['transform']);R=H[:3,:3]
            require(H.shape==(4,4) and np.allclose(H[3],[0,0,0,1]) and np.allclose(R.T@R,np.eye(3),atol=1e-8)
                    and np.linalg.det(R)>0,'位姿非刚体')
            f-=float(u@r['force']);M-=moment(r['center'],p,u,r['force'],r['moment_c'])
            if rows:
                B=previous[r['name']];D=R@B[:3,:3].T
                move=D@(p-B[:3,3])+H[:3,3]-p
                dz=float(move@u)
                require(np.linalg.norm(move-u*dz)<1e-7 and np.linalg.norm(D@u-u)<1e-7,'检测到非同轴运动，请重新核实轴线和测量窗口')
                s=np.array([D[2,1]-D[1,2],D[0,2]-D[2,0],D[1,0]-D[0,1]])*.5
                dtheta=math.atan2(float(s@u),float((np.trace(D)-1)*.5))
                require(abs(dtheta)<=cap*math.pi*dt/30+1.e-8,'相邻帧转角超过声明上限')
                if delta is not None:require(np.allclose(delta,[dz,dtheta],rtol=0,atol=1e-8),'不同刚体需分别计算')
                delta=dz,dtheta
            previous[r['name']]=H
        power=None
        if rows:
            z+=dz;theta+=dtheta
            dwr=.5*(rows[-1]['reaction_Nm']+M)*dtheta;dwa=.5*(rows[-1]['reaction_N']+f)*dz
            wr+=dwr;wa+=dwa;power=(dwr+dwa)/dt
            duration+=dt
        rows.append(dict(time_s=t,travel_m=z,angle_rad=theta,reaction_N=f,reaction_Nm=M,axial_J=wa,rotary_J=wr,
            work_J=wa+wr,interval_W=power,normal_Pa=f/area if area else None,strain=z/height if height else None,
            uniform_shear_Pa=M/factor if factor else None))
    require(len(rows)>=2,'至少两帧才可积分')
    def mean(k):
        return sum(.5*(a[k]+b[k])*(b['time_s']-a['time_s']) for a,b in itertools.pairwise(rows))/duration
    summary=dict(frames=len(rows),duration_s=duration,first=rows[0],last=rows[-1],mean_W=(wa+wr)/duration,
        max_abs_N=max(abs(r['reaction_N']) for r in rows),max_abs_Nm=max(abs(r['reaction_Nm']) for r in rows),
        max_travel_m=max(r['travel_m'] for r in rows)-min(r['travel_m'] for r in rows),
        mean_shear_Pa=mean('uniform_shear_Pa') if factor else None,mean_normal_Pa=mean('normal_Pa') if area else None,
        angular_range_rad=max(r['angle_rad'] for r in rows)-min(r['angle_rad'] for r in rows))
    return rows,summary

def edem_test_response(path:str,geometries:list[str],axis:Vec,point_m:Vec,max_abs_rpm:float,provenance:str,
                       mode:Literal['load','penetration','compression','annular_shear','blade_work']='load',
                       start_s:float=0.,end_s:float|None=None,area_m2:float|None=None,height_m:float|None=None,
                       annulus_m:list[float]|None=None)->dict:
    """按真实位姿增量积分同轴反力和反矩。支持锥入、压缩、均匀环剪、叶片双向做功。轴正方向取压入方向。必须给独立转速上界及来源。"""
    require(geometries and provenance.strip(),'请给出部件和测量、试验参数来源')
    unique(geometries)
    require((mode=='annular_shear')==(annulus_m is not None),'仅环剪模式需要内外半径')
    if mode=='compression':require(height_m is not None and area_m2 is not None,'压缩需要截面积和窗口起点试样高度')
    root,meta,_=extract(path,Query(kind='load',names=geometries,start_s=start_s,end_s=end_s))
    groups=itertools.groupby(lines(root/'data.jsonl'),key=lambda r:r['time_s'])
    rows,result=response(groups,geometries,axis,point_m,max_abs_rpm,area_m2,height_m,annulus_m)
    require([r['time_s'] for r in rows]==meta['times'],'时间窗存在缺帧')
    if mode in ('compression','penetration'):
        require(result['max_travel_m']>1e-10 and result['angular_range_rad']<1e-7,'需要非零轴向行程且不可旋转')
    if mode in ('annular_shear','blade_work'):require(result['angular_range_rad']>1e-8,'所选时段无可测旋转')
    dest=output();f=dest/'response.csv';table(f,rows)
    result.update(mode=mode,axis=unit(axis).tolist(),point_m=point_m,geometries=geometries,area_m2=area_m2,height_m=height_m,annulus_m=annulus_m,
        provenance=provenance,max_abs_rpm=max_abs_rpm,sha256=sha(f),source_manifest=str(root/'manifest.json'),
        actual_backend='存盘载荷与刚体姿态独立积分',solver_started=False,
        warnings=['以首个命中帧为零位。按右手定则对负接触载荷沿位移和转角作有符号梯形积分，不含空载、惯性与传动损失。',
                  '依赖逐面矩参考点、相邻帧单轴运动及给定转速界。未重建采样间的换向与冲击。环剪假设剪应力均匀。未经仪器和原生对照，不能直接认定为 FT4 标准值。'])
    write(dest/'summary.json',result)
    result['artifacts']=[str(f),str(dest/'summary.json'),result['source_manifest']]
    return result
