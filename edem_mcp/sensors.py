"""从存盘帧独立计算区域统计和转鼓自由表面角。"""
import itertools,math
from typing import Literal
from pydantic import Field
import numpy as np
from .configure import Item,Box,check_box,unique
from .core import require,write,source,bridge,digest,fingerprint,sha
from .analytics import Cylinder,Query,extract,lines,output,table,unit

class Region(Item):
    name:str=Field(min_length=1,max_length=100)
    box_m:Box|None=None
    cylinder:Cylinder|None=None
    geometry_id:int|None=Field(default=None,ge=0)
    direction:Literal['X','Y','Z']='Z'

def region_spec(r):
    require((r.box_m is None)!=(r.cylinder is None),'每个区域须指定盒体或圆柱之一')
    if r.box_m:
        check_box(r.box_m)
        lo,hi=np.array(r.box_m,float)
        i='XYZ'.index(r.direction)
        return lo,np.eye(3)[i],float(hi[i]-lo[i]),float(np.prod(hi-lo))
    c=r.cylinder
    span=np.subtract(c.end_m,c.start_m)
    length=math.hypot(*span)
    return np.array(c.start_m),unit(span),length,math.pi*c.radius_m**2*length

def profile(region,records,bins,component,min_count,time):
    origin,u,length,volume=region_spec(region)
    require(math.isfinite(volume) and volume>0,'区域体积无效')
    pos=np.asarray([a['position'] for a in records],float).reshape(-1,3)
    require(np.isfinite(pos).all() and len(pos)==len(records),'区域统计缺少有限三维坐标')
    rel=pos-origin
    dist=rel@u
    if region.box_m:
        mask=((pos>=origin)&(pos<region.box_m[1])).all(axis=1)
    else:
        mask=(dist>=0)&(dist<length)&(np.linalg.norm(rel-dist[:,None]*u,axis=1)<region.cylinder.radius_m)
    selected=[records[j] for j in np.flatnonzero(mask)]
    z=dist[mask]
    w=np.asarray([a['mass'] for a in selected],float)
    require(np.isfinite(w).all() and (w>0).all(),'颗粒质量缺失或非正')
    velocity=np.asarray([a['velocity'] for a in selected],float).reshape(-1,3)
    require(np.isfinite(velocity).all(),'缺少速度')
    axial=velocity@u
    tags=np.asarray([a['type']==component for a in selected],bool)
    scaled=(z/length)*bins
    nearest=np.rint(scaled)
    # Preserve half-open bins when an internal boundary rounds down.
    scaled=np.where(np.abs(scaled-nearest)<=4*np.spacing(scaled),nearest,scaled)
    k=np.minimum(np.floor(scaled).astype(int),bins-1)
    total=float(w.sum())
    require(math.isfinite(total),'区域总质量超出数值范围')
    fraction=float(w[tags].sum()/total) if total and component else None
    rows=[];valid=[]
    for j in range(bins):
        ix=k==j
        n=int(ix.sum())
        m=float(w[ix].sum())
        frac=float(w[ix&tags].sum()/m) if component and m else None
        if n>=min_count and frac is not None:valid.append((m,frac))
        rows.append(dict(region=region.name,time_s=time,bin=j,start_m=length*j/bins,end_m=length*(j+1)/bins,
                         count=n,mass_kg=m,density_kg_m3=m*bins/volume,component_mass_fraction=frac,
                         mean_axial_m_s=float(np.average(axial[ix],weights=w[ix])) if n else None))
    coverage=variance=segregation=None
    if valid:
        wt=sum(a for a,b in valid)
        coverage=wt/total
        avg=sum(a*b for a,b in valid)/wt
        if len(valid)>1 and 0<avg<1:
            variance=sum(a*(b-avg)**2 for a,b in valid)/wt
            segregation=variance/(avg*(1-avg))
    summary=dict(region=region.name,time_s=time,count=len(selected),volume_m3=volume,mass_kg=total,
                 density_kg_m3=total/volume,component_mass_fraction=fraction,segregation=segregation,
                 fraction_variance=variance,valid_bins=len(valid),coverage=coverage,axis=u.tolist(),
                 surface_p95_m=float(np.quantile(z,.95)) if len(z) else None,
                 mean_axial_m_s=float(np.average(axial,weights=w)) if len(z) else None)
    return summary,rows

def frame_groups(root,times):
    groups=iter(itertools.groupby(lines(root/'data.jsonl'),lambda x:x['time_s']))
    current=next(groups,None)
    for t in times:
        if current and current[0]==t:
            yield t,list(current[1])
            current=next(groups,None)
        else:yield t,[]
    require(current is None,'输入帧和清单不符')

def local_particles(records,H,V):
    # x=R q+p，沿随体轴的相对速度为 Rᵀ (v-R' q-p')。
    R=H[:3,:3]
    result=[]
    for row in records:
        q=R.T@(np.asarray(row['position'])-H[:3,3])
        v=R.T@(np.asarray(row['velocity'])-V[:3,:3]@q-V[:3,3])
        result.append(row|dict(position=q.tolist(),velocity=v.tolist()))
    return result

def edem_sensors(path:str,regions:list[Region],component:str='',bins:int=10,min_count:int=2,
                 start_s:float=0,end_s:float|None=None,compare_bins:list[int]|None=None,native_compare:bool=False)->dict:
    """geometry_id 指定随体坐标和相对速度，compare_bins 比较分层敏感性。多盒体和圆柱体按质心测质量、堆积密度、分层轴向速度、偏析和轴向位置 P95。圆柱沿自身轴，盒体用 direction。"""
    require(1<=len(regions)<=16 and 1<=bins<=200 and min_count>0,'区域、分层或最小颗数不符')
    unique([x.name for x in regions])
    for r in regions:region_spec(r)
    root,meta,_=extract(path,Query(columns=['position','velocity','mass'],start_s=start_s,end_s=end_s))
    levels=[bins]+(compare_bins or [])
    unique(levels)
    require(len(levels)<=6 and all(1<=i<=200 for i in levels),'分层比较最多 6 组，每组 1 至 200 层')
    require(meta['frames']*len(regions)*sum(levels)<=2000000,'请分窗导出，单次至多两百万个区域分层')
    require(not {'getPositions','getVelocities','getMass'}.intersection(meta['missing_fields']),'缺少必需字段')
    dest=output();summary=[];types=set();sensitivity=[]
    ids=sorted({r.geometry_id for r in regions if r.geometry_id is not None})
    tracked={};extra=[]
    if ids:
        times=meta['times'];p=source(path)
        require(2<=len(times) and len(times)*len(ids)<=250000,'随体统计需要至少两帧且受控的数据量')
        f=dest/'poses.npy'
        tracked=bridge('tracks',p,ids=ids,times=times,dest=str(f),timeout=900)
        require(digest(fingerprint(p))==meta['fingerprint'],'源工程变化，随体统计已隔离')
        H=np.load(f,allow_pickle=False)
        require(H.shape==(len(times),len(ids),4,4),'姿态尺寸不符')
        V=np.gradient(H,np.asarray(times),axis=0,edge_order=2 if len(times)>2 else 1)
        # 去掉有限差分造成的对称应变分量，刚体角速度矩阵应为反对称。
        R=H[:,:,:3,:3];W=V[:,:,:3,:3]@R.swapaxes(-2,-1)
        V[:,:,:3,:3]=.5*(W-W.swapaxes(-2,-1))@R
        tracked.update(ids=ids,sha256=sha(f),times_s=times);extra.append(str(f))
    def generate():
        for index,(t,records) in enumerate(frame_groups(root,meta['times'])):
            types.update(x['type'] for x in records)
            for r in regions:
                selected=records
                if r.geometry_id is not None:
                    j=ids.index(r.geometry_id)
                    selected=local_particles(records,H[index,j],V[index,j])
                for count in levels:
                    row,detail=profile(r,selected,count,component,min_count,t)
                    row.update(bins=count,geometry_id=r.geometry_id)
                    if count==bins:
                        summary.append(row)
                        yield from detail
                    if len(levels)>1:sensitivity.append(row)
    table(dest/'profile.csv',generate())
    require(not component or (component in types and len(types)>1),'无法区分目标组分和其他组分')
    comparison=None
    if native_compare:
        require(not ids,'官方分箱对照暂限固定区域')
        p=source(path)
        comparison=bridge('bincheck',p,regions=[r.model_dump() for r in regions],at=meta['times'][-1],timeout=480)
        require(digest(fingerprint(p))==meta['fingerprint'],'对照期间工程变化')
        counts=[x['count'] for x in summary[-len(regions):]]
        comparison.update(independent=counts,match=counts==comparison['counts'],note='实际末帧，同一质心。EDEMpy 边界全闭，本地左闭右开，边界点可导致差异。')
        write(dest/'bins_compare.json',comparison);extra.append(str(dest/'bins_compare.json'))
    table(dest/'regions.csv',summary)
    if sensitivity:
        table(dest/'sensitivity.csv',sensitivity);extra.append(str(dest/'sensitivity.csv'))
    write(dest/'parameters.json',dict(tracked=tracked,levels=levels,regions=[r.model_dump() for r in regions],bins=bins,component=component,min_count=min_count,source=root/'manifest.json'))
    return dict(native_comparison=comparison,frames=meta['frames'],last=summary[-len(regions):],actual_backend='存盘颗粒独立计算',
        artifacts=[str(dest/k) for k in ('regions.csv','profile.csv','parameters.json')]+extra+[str(root/'manifest.json')],
        warnings=(['随体区域轴以局部坐标给出。相对速度由存盘矩阵差分估计，转动采样过疏会失真。'] if ids else [])+['按质心、左闭右开计算，体积不扣除内部设备。区域可重叠，禁止直接相加。P95 从起点沿轴计，不代表最高液面。',
        '组分按粒型和质量计算。偏析指标为有效层质量加权方差除以 p(1-p)，p 是有效层目标质量分数。小样本和纯组分留空。'])

def slope_angle(positions,box,h,v,bins):
    edges=np.linspace(box[0][h],box[1][h],bins+1)
    top=[]
    for l,r in itertools.pairwise(edges):
        y=positions[(positions[:,h]>=l)&(positions[:,h]<r),v]
        if len(y)>=3:top.append(((l+r)/2,float(np.quantile(y,.95))))
    require(len(top)>=max(6,math.ceil(.75*bins)),'有效自由表面分层不足')
    x,y=np.asarray(top).T
    a,b=np.polyfit(x,y,1)
    return dict(angle_deg=math.degrees(math.atan(a)),rms_m=math.sqrt(float(np.mean((y-a*x-b)**2))),valid_bins=len(top))

def stable_window(rows,tolerance,spread,residual,min_frames,min_duration):
    # 窗内不允许换向。候选优先持续时间，其次选较晚结束的窗口。
    best=None
    for i in range(len(rows)):
        low=high=rows[i]['rpm'];a=b=rows[i]['angle_deg']
        for j in range(i,len(rows)):
            row=rows[j]
            low=min(low,row['rpm']);high=max(high,row['rpm'])
            a=min(a,row['angle_deg']);b=max(b,row['angle_deg'])
            if row['rms_m']>residual or low*high<=0 or high-low>tolerance or b-a>spread:break
            elapsed=row['time_s']-rows[i]['time_s']
            if j-i+1>=min_frames and elapsed>=min_duration:
                if best is None or (elapsed,j)>best[:2]:best=(elapsed,j,i)
    if best is None:return None
    elapsed,j,i=best
    subset=rows[i:j+1]
    average=sum((u['angle_deg']+v['angle_deg'])*.5*(v['time_s']-u['time_s']) for u,v in itertools.pairwise(subset))/elapsed
    return dict(first_s=rows[i]['time_s'],last_s=rows[j]['time_s'],frames=j-i+1,signed_angle_deg=average,degrees=abs(average))

def edem_dynamic_repose(path:str,drum:str,box_m:Box,start_s:float,end_s:float,rpm_range:float,angle_range_deg:float,
                         rms_limit_m:float,min_duration_s:float,horizontal:Literal['X','Y','Z']='X',
                         vertical:Literal['X','Y','Z']='Z',bins:int=20,min_frames:int=4)->dict:
    """转鼓动态安息角。由实际存盘角速度和排壁截面寻找最长稳定段，竖直正向朝上。转速、坡角极差及残差阈值由用户指定。"""
    check_box(box_m)
    require(horizontal!=vertical and 8<=bins<=200 and 3<=min_frames<=1500 and 0<=start_s<end_s,'方向、窗口或箱数无效')
    require(all(math.isfinite(v) and v>0 for v in (rpm_range,angle_range_deg,rms_limit_m,min_duration_s)),'稳定阈值必须为正')
    start=dict(start_s=start_s,end_s=end_s)
    p,m,_=extract(path,Query(box_m=box_m,columns=['position'],**start))
    require(min_frames<=m['frames']<=1500 and 'getPositions' not in m['missing_fields'],'至少三帧，最多 1500 帧，须有位置')
    g,d,_=extract(path,Query(kind='load',names=[drum],**start))
    require(m['times']==d['times'] and m['fingerprint']==d['fingerprint'],'工程版本或帧变化')
    h='XYZ'.index(horizontal);v='XYZ'.index(vertical)
    axis=np.cross(np.eye(3)[h],np.eye(3)[v])
    result=[]
    for (t,particles),body in zip(frame_groups(p,m['times']),lines(g/'data.jsonl'),strict=True):
        w=body['omega']
        require(t==body['time_s'] and w is not None and np.linalg.norm(np.cross(axis,w))<1e-6,'缺角速度或转轴与截面不垂直')
        require(len(particles)>0,'区域内有空帧，请缩短窗口')
        fit=slope_angle(np.array([x['position'] for x in particles]),box_m,h,v,bins)
        result.append(dict(time_s=t,rpm=float(axis@w)*30/math.pi,**fit))
    window=stable_window(result,rpm_range,angle_range_deg,rms_limit_m,min_frames,min_duration_s)
    dest=output();table(dest/'angles.csv',result)
    write(dest/'window.json',dict(window=window,box_m=box_m,drum=drum,axis=axis.tolist(),rpm_range=rpm_range,
         angle_range_deg=angle_range_deg,rms_limit_m=rms_limit_m,min_frames=min_frames,min_duration_s=min_duration_s,bins=bins))
    return dict(stable=bool(window),window=window,actual_backend='转鼓截面独立拟合',artifacts=[str(dest/'angles.csv'),str(dest/'window.json'),str(p/'manifest.json'),str(g/'manifest.json')],
                warnings=['剔除前后端壁和弧形筒壁后再选截面。逐箱取质心高度 P95，拟合单一直线，按真实时间积分。正转方向取水平轴叉乘竖直轴。'])
