"""读取已保存网格和粒子中心，以统一正交相机导出 SVG。无原生 GUI 依赖。"""
import math,re
from html import escape
from typing import Literal
import numpy as np
from pydantic import Field
from .configure import Item,Vec,unique
from .analytics import Query,extract,lines
from .core import bridge,require,sha,digest,fingerprint,write

class ViewExport(Item):
    geometries:list[str]=Field(default=[],max_length=16)
    particles:list[str]=Field(default=[],max_length=24)
    dfg_camera:str=''
    eye_m:Vec|None=None
    target_m:Vec|None=None
    up:Vec|None=None
    speed_range_m_s:list[float]|None=Field(default=None,min_length=2,max_length=2)
    logarithmic:bool=False
    max_error_s:float=Field(ge=0)
    trace_ids:list[int]=Field(default=[],max_length=20)

def camera(v,cameras):
    specified=[v.eye_m,v.target_m,v.up]
    if v.dfg_camera:
        require(not any(x is not None for x in specified) and v.dfg_camera in cameras,'请选择一台已保存相机或明确给定相机，不能混用')
        g=cameras[v.dfg_camera]
        require(g.get('TRACK GEOM',['INT:-1'])==['INT:-1'],'不推测跟踪相机在其他帧的位置')
        specified=[]
        for name in ('POSITION','TARGET','UP VECTOR'):
            values=g.get('CAMERA:'+name,[])
            require(len(values)==1,'相机字段缺失或不唯一')
            match=re.fullmatch(r'3D VECTOR:\(([^()]*)\)',values[0])
            require(match,'无法解释该相机格式')
            specified.append([float(x) for x in match[1].split(',')])
    require(all(x is not None and len(x)==3 and np.isfinite(x).all() for x in specified),'相机应完整、有限')
    eye,target,up=np.asarray(specified,float)
    def normalized(x):
        n=np.linalg.norm(x)
        require(np.isfinite(n) and n>1e-12,'相机零长度或上方向与视线平行')
        return x/n
    z=normalized(target-eye);u=normalized(np.cross(z,normalized(up)));y=np.cross(u,z)
    return target,np.array([u,-y,z])

def color(speed,limits,log):
    lo,hi=limits
    if log and speed<=0:return '#858585'
    require(math.isfinite(speed) and speed>=0,'速度非有限或为负')
    if speed<=lo:q=0.
    elif speed>=hi:q=1.
    elif log:
        def span(x):
            return math.log1p((x-lo)/lo) if x<=2*lo else math.log(x)-math.log(lo)
        q=span(speed)/span(hi)
    else:q=(speed-lo)/(hi-lo)
    w=min(1.,max(0.,q))
    return '#%02x%02x%02x'%(round(18+208*w),round(102+20*w),round(165-130*w))

def render(p,v,cameras,queue,dest):
    unique(v.geometries);unique(v.particles);unique(v.trace_ids)
    require((v.geometries or v.particles) and all(x.strip() for x in v.geometries+v.particles),'须明确选择几何或粒型名称')
    require(0<len(queue)<=32 and len(v.geometries)*len(queue)<=64,'限 32 个时刻、64 组网格')
    require(all(type(q['frame']) is int and q['frame']>=0 and math.isfinite(q['actual_s'])
                and q['actual_s']>=0 for q in queue) and
            all(b['actual_s']>a['actual_s'] for a,b in zip(queue,queue[1:])),'存盘帧时间异常或未严格递增')
    require(all(abs(q['error_s'])<=v.max_error_s and q['state']=='full' for q in queue),'缺完整帧或时间偏差超限')
    require(all(b['frame']==a['frame']+1 if v.trace_ids else b['frame']>a['frame'] for a,b in zip(queue,queue[1:])),'帧号应递增，轨迹要求相邻帧')
    if v.trace_ids:require(len(v.particles)==1 and len(queue)>=2,'轨迹需单一粒型与多个相邻时刻')
    if v.particles:
        require(v.speed_range_m_s and 0<=v.speed_range_m_s[0]<v.speed_range_m_s[1] and
                (not v.logarithmic or v.speed_range_m_s[0]>0),'粒子着色需要递增的非负速度范围，对数标尺下界须为正')
    else:require(v.speed_range_m_s is None and not v.logarithmic,'只有颗粒使用速度色标')
    target,R=camera(v,cameras)
    def project(x):
        v=(np.asarray(x,float)-target)@R.T
        require(np.isfinite(v).all(),'投影数据异常')
        return v
    records=[];bounds=[];total=0;fp=digest(fingerprint(p))
    for q in queue:
        frame=q['frame'];meshes=[];points=[];inputs=[]
        for i,name in enumerate(v.geometries):
            raw=dest/f'geometry_{frame}_{i}.npz'
            bridge('surface',p,dest=str(raw),geometry=name,frame=frame,loads=False,timeout=240)
            with np.load(raw,allow_pickle=False) as source:
                total+=len(source['faces'])
                require(total<=300000,'网格和颗粒总量超过 30 万')
                faces=project(source['faces'])
            meshes.append((name,faces))
            bounds.append(faces.reshape(-1,3)[:,:2])
            inputs.append(dict(geometry=name,sha256=sha(raw),triangles=len(faces)))
        if v.particles:
            src,m,_=extract(str(p),Query(frame=frame,names=v.particles,columns=['position','velocity']))
            require(fp==m['fingerprint'] and m['times']==[q['actual_s']],'来源或时间发生变化')
            total+=m['rows']
            require(total<=300000,'网格和颗粒总量超过 30 万')
            for item in lines(src/'data.jsonl'):
                require(item['position'] is not None and item['velocity'] is not None,'缺位置或速度，禁止以零补齐')
                pos=project(item['position']);speed=math.hypot(*item['velocity'])
                require(math.isfinite(speed),'速度无效')
                points.append((pos,item['type'],item['id'],speed))
            if points:bounds.append(np.array([x[0][:2] for x in points]))
            inputs.append(dict(query_sha256=sha(src/'data.jsonl'),particles=len(points)))
        records.append((q,meshes,points,inputs))
    require(bounds and fp==digest(fingerprint(p)),'视图为空或源工程变化')
    values=np.vstack(bounds);center=(values.max(0)+values.min(0))/2
    scale=1/max(float(np.ptp(values[:,0]))/870,float(np.ptp(values[:,1]))/480,1e-9)
    def xy(x):
        a,b=(x[:2]-center)*scale+[480,318]
        return f'{a:.3f},{b:.3f}'
    paths=[];index=[];traces={i:[] for i in v.trace_ids}
    for q,meshes,points,inputs in records:
        frame=q['frame']
        svg=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 660" width="960" height="660" font-family="Microsoft YaHei,sans-serif">',
            '<rect width="960" height="660" fill="#f7faf9"/>',
            f'<text x="34" y="36" font-size="20" fill="#193d4b">存盘帧 {frame}　{q["actual_s"]:.9g} s　·　独立正交投影</text>',
            f'<text x="34" y="61" fill="#47626d" font-size="14">{len(meshes)} 个几何　{len(points)} 个颗粒中心　每米 {scale:.6g} px</text>']
        for name,faces in meshes:
            svg.append('<g fill="none" stroke="#536d76" stroke-width=".7" opacity=".65"><title>'+escape(name)+'</title>')
            for face in faces:svg.append('<path d="M'+'L'.join(map(xy,face))+'Z"/>')
            svg.append('</g>')
        selected={key:xy(pos) for pos,_,key,_ in points if key in traces}
        for key,track in traces.items():
            if key not in selected:track.clear();continue
            track.append(selected[key])
            if len(track)>1:svg.append('<polyline fill="none" stroke="#742573" stroke-width="2" points="'+' '.join(track)+'"/>')
        for pos,name,key,speed in sorted(points,key=lambda a:-a[0][2]):
            x,y=xy(pos).split(',');c=color(speed,v.speed_range_m_s,v.logarithmic)
            svg.append(f'<circle cx="{x}" cy="{y}" r="3.4" fill="{c}" stroke="#fff" stroke-width=".5"><title>{escape(name)} #{key} · {speed:.7g} m/s</title></circle>')
        if v.particles:
            for j in range(100):
                svg.append(f'<rect x="{36+3*j}" y="582" height="11" width="3.1" fill="{color(j,[0,99],False)}"/>')
            legend='对数，灰色为零速' if v.logarithmic else '线性'
            svg.append(f'<text x="353" y="593" font-size="14">速度 {v.speed_range_m_s[0]:g} 至 {v.speed_range_m_s[1]:g} m/s · {legend} · 超界截色</text>')
        svg.append('<text x="34" y="636" fill="#47626d" font-size="14">仅显示所选对象。未做遮挡、粒径缩放、周回展开或原生截图。</text></svg>')
        f=dest/f'frame_{frame:06d}.svg'
        f.write_text('\n'.join(svg),'utf8');paths.append(str(f))
        index.append(dict(**q,file=f.name,sha256=sha(f),inputs=inputs,visible_trace_ids=sorted(selected)))
    page=dest/'gallery.html'
    page.write_text('<!doctype html><meta charset="utf-8"><title>存盘帧对照</title><style>body{background:#e2eaea;margin:2% auto;max-width:960px}img{width:100%;display:block;margin-bottom:20px}</style>'+
        ''.join(f'<a href="{x["file"]}"><img alt="帧 {x["frame"]}" src="{x["file"]}"></a>' for x in index),'utf8')
    log=dest/'projection.json'
    details=dict(source_sha256=fp,request=v.model_dump(),camera_target_m=target.tolist(),world_to_view=R.tolist(),
                 pixels_per_m=scale,center_m=center.tolist(),frames=index,native_capture=False)
    write(log,details)
    return dict(frames=len(index),pixels_per_m=scale,native_capture=False,manifest=str(log),gallery=str(page)),[str(page),str(log),*paths]

