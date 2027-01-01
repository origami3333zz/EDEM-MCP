"""完整装配的候选筛选、初始多球检查与本地三维选择。"""
from pathlib import Path
import json,struct,math,itertools
import numpy as np
from pydantic import Field
from .core import require,fingerprint,source,bridge,write,digest,ident,WORK,safe,read,sha
from . import timeline,crossings
from .motion import Motion
from . import solid_contact
from .configure import Item,Vec,Box,check_box
from .analytics import output,table
class Sphere(Item):
    center_m:Vec
    radius_m:float=Field(gt=0)
class Body(Item):
    particle_id:int
    world_spheres:list[Sphere]=Field(min_length=1,max_length=100)
def circle(points):
    # 候选方向取主轴，投影后最小二乘拟合圆。夹持件及固定壳体只供人工核对。
    if len(points)<12:return None
    center=points.mean(0);s=points-center
    basis=np.linalg.eigh(s.T@s)[1];best=None
    for j in range(3):
        normal=basis[:,j];B=np.delete(basis,j,axis=1);z=s@B
        xy=np.column_stack((2*z,np.ones(len(s))))
        fit,_,rank,_=np.linalg.lstsq(xy,(z*z).sum(1),rcond=None)
        if rank!=3:continue
        rr=np.linalg.norm(z-fit[:2],axis=1);radius=rr.mean()
        if radius<=1e-10 or np.ptp(s@normal)<.05*radius:continue
        err=float(rr.std()/radius)
        if len(np.unique(np.round((z-fit[:2])/radius,4),axis=0))<8:continue
        if err<=.08 and (not best or err<best['relative_rms']):
            best=dict(point_m=(center+B@fit[:2]).tolist(),axis=normal.tolist(),radius_m=float(radius),relative_rms=err)
    return best
def rotating_groups(parts,axes,edges,graph):
    """几何同轴即使吻合也不能证明传动。按明确的继承关系生成试选组。"""
    graph_ids=set(graph)
    roots={i for i,series in graph.items() if any(m.kind in ('Linear Rotation','Sinusoidal Rotation') for m in series)}
    candidates={v['id']:v for v in axes}
    groups=[]
    for i in sorted(roots):
        members=[];blocked=[]
        for child in sorted(parts):
            k=child
            for _ in range(len(graph_ids)+1):
                if k==i:members.append(child);break
                if k not in edges:break
                parent,spin=edges[k]
                if not spin or k in roots:
                    if parent==i:blocked.append(child)
                    break
                k=parent
        if not members:continue
        candidates_here=set(members)&candidates.keys()
        geometry_only=sorted({idx for idx in candidates_here for idx in candidates[idx]['coaxial']}-set(members))
        groups.append(dict(axis_owner=i,members=members,coaxial_without_inheritance=geometry_only,
                           independent_or_not_inherited=blocked,fit_ids=sorted(candidates_here),confirmed=False))
    for candidate in axes:
        i=candidate['id']
        candidate['rotation_groups']=[g['axis_owner'] for g in groups if i in g['members']]
        candidate['selection']='候选，须核对传动和壳体' if candidate['rotation_groups'] else '无明确转动关系，排除自动选取'
    return groups

def projection_distances(point,tri):
    a,b,c=tri.transpose(1,0,2)
    def dot(x,y):return (x*y).sum(1)
    normal=np.cross(b-a,c-a);norm=dot(normal,normal)
    require(np.all(norm>0),'退化面无法核查')
    delta=dot(point-a,normal)/norm
    plane=point-delta[:,None]*normal
    candidates=[];inside=np.ones(len(a),bool)
    for x,y in ((a,b),(b,c),(c,a)):
        d=y-x;inside&=dot(normal,np.cross(d,plane-x))>=0
        u=np.clip(dot(point-x,d)/dot(d,d),0,1)
        candidates.append(x+d*u[:,None])
    pts=np.concatenate([plane,*candidates])
    distances=np.linalg.norm(pts-point,axis=1)
    distances[:len(a)][~inside]=np.inf
    indices=distances.reshape(4,-1).argmin(0)*len(a)+np.arange(len(a))
    return distances[indices],pts[indices]

def nearest(point,tri):
    distances,pts=projection_distances(point,tri)
    k=int(distances.argmin())
    return float(distances[k]),pts[k],k
def overlap(bodies,tri):
    balls=[(b.particle_id,i,np.array(s.center_m),s.radius_m) for b in bodies for i,s in enumerate(b.world_spheres)]
    require(len({b.particle_id for b in bodies})==len(bodies) and len(balls)<=2000 and len(balls)*sum(len(x) for x in tri.values())<=10000000,'粒子重复或检查规模超限')
    evidence=[]
    for j,(pid,i,center,r) in enumerate(balls):
        def hit(dist,q,label,k,target):
            if dist>=target:return
            require(len(evidence)<50000,'交叠记录过多，请拆分')
            evidence.append(dict(particle=pid,sub_sphere=i,other=label,index=k,point_m=q.tolist(),
                                 depth_m=target-dist,direction=((center-q)/dist).tolist() if dist>1e-14 else None))
        for other,k,q,rr in balls[:j]:
            if other!=pid:hit(float(np.linalg.norm(center-q)),q,'particle/'+str(other),k,r+rr)
        for idx,faces in tri.items():
            lo=faces.min(1);hi=faces.max(1)
            mask=np.flatnonzero(((lo<=center+r)&(hi>=center-r)).all(1))
            if not len(mask):continue
            d,q,k=nearest(center,faces[mask]);hit(d,q,'geometry/'+str(idx),int(mask[k]),r)
    return evidence

def screen(parts,tri,poses,times,speed,known,margin):
    bounds={};results=[];n=0
    require(len(parts)*(len(parts)-1)*len(times)<=6000000,'零件对与采样时间积超限，请减少采样')
    for i in parts:
        points=np.unique(tri[i].reshape(-1,3),axis=0)
        bounds[i]=[]
        for h in poses:
            m=h[i];v=points@m[:3,:3].T+m[:3,3]
            bounds[i].append([v.min(0),v.max(0)])
        bounds[i]=np.array(bounds[i])
    step=max(np.diff(times),default=0.)
    for i,j in itertools.combinations(sorted(parts),2):
        a,b=bounds[i],bounds[j]
        sep=np.maximum(np.maximum(a[:,0]-b[:,1],b[:,0]-a[:,1]),0)
        gap=np.linalg.norm(sep,axis=1);k=int(gap.argmin())
        lower=max(0.,float(gap[k]-(speed[i]+speed[j])*step/2))
        record=dict(pair=[i,j],at_s=times[k],bbox_m=float(gap[k]),lower_bound_m=lower,
                    known_fit=(i,j) in known,possible=lower<=margin,witness=None)
        cost=len(tri[i])*len(tri[j])
        if not gap[k] and n+cost<=12000000:
            moved={}
            for idx in (i,j):
                h=poses[k][idx];moved[idx]=tri[idx]@h[:3,:3].T+h[:3,3]
            n+=cost
            record['witness']=next(itertools.chain(crossings.intersections(i,j,moved),crossings.intersections(j,i,moved)),None)
        results.append(record)
    return sorted(results,key=lambda v:(v['known_fit'],not v['possible'],not bool(v['witness']),v['lower_bound_m'],v['at_s']))
def _check_parent_replay(previous,current):
    require(previous['order']==current['order'],'装配对象 ID 或层级顺序改变')
    for label,message in [('child','子件 ID'),('parent','父件 ID'),('rotation','旋转继承')]:
        require([r[label] for r in previous['effective']]==[r[label] for r in current['effective']],
                message+' 与保存的离线装配不符')
    require(current==previous,'层级或顺序与保存的离线装配不符')


def _check_pose_replay(binding,replay,pose):
    """Compare world deltas and parent-relative deltas, never native poses."""
    order=binding['order']
    times=pose['times_s']
    require(replay['order']==order==pose['order'] and replay['times_s']==times,
            '重放时刻或运动顺序不符')
    before,after=(np.asarray(p['world_delta_matrices'],dtype=float) for p in (replay,pose))
    require(before.shape==after.shape==(len(times),len(order),4,4) and
            np.isfinite(before).all() and np.isfinite(after).all(),'装配矩阵形状或数值异常')
    index={part:i for i,part in enumerate(order)}
    require(len(index)==len(order),'装配 ID 重复')
    checked=0
    for edge in binding['effective']:
        parent,child=edge['parent'],edge['child']
        require(parent in index and child in index and parent!=child,'装配引用无效')
        def relative(frames):
            return np.linalg.solve(frames[:,index[parent]],frames[:,index[child]])
        try:
            old,new=relative(before),relative(after)
        except np.linalg.LinAlgError:
            require(False,'父件变换不可逆')
        delta=np.abs(old-new)
        mismatch=np.flatnonzero(~np.isfinite(delta).all(axis=(1,2)) | (delta>1e-11).any(axis=(1,2)))
        if mismatch.size:
            require(False,f'父件 {parent} 子件 {child} 在 {times[mismatch[0]]} s 相对变换不符')
        checked+=len(times)
    require(np.allclose(before,after,atol=1e-11,rtol=0),'轨迹重算或运动顺序不符')
    return dict(relative_delta_checks=checked,native_readback_verified=False)


def edem_assembly_review(path:str,times_s:list[float]|None=None,motions:list[Motion]|None=None,parents:list[timeline.Parent]|None=None,
                         known_fits:list[list[int]]|None=None,margin_m:float=0.,initial:list[Body]|None=None,
                         sensor_boxes_m:list[Box]|None=None,solids:list[solid_contact.Solid]|None=None,
                         parent_export_id:str='',parent_sha256:str='',replay_sha256:str='')->dict:
    """parent_export_id 与 parent_sha256 可恢复同源离线父子关系。加 replay_sha256 恢复运动、时刻并逐矩阵重算比对，不改原生装配。初始世界装配，筛查所有实体对。估计圆柱候选，给出证据、配合面、三维选择页面。可核对世界坐标下多球、胶囊（双端点和半径）、外向闭合凸三角面及设备壁，方向仅供初始调整。"""
    replay=None
    if replay_sha256:
        require(parent_export_id and parent_sha256 and motions is None and times_s is None and parents is None,'恢复运动需原导出编号、父子表摘要，不能混入新时刻和运动')
        f=safe(WORK/'exports'/ident(parent_export_id)/'poses.json')
        require(f.is_file() and f.stat().st_size<=32*2**20 and sha(f)==replay_sha256,'运动轨迹摘要不符或文件过大')
        replay=read(f)
        require(sha(f)==replay_sha256 and replay['version']==1 and replay['parent_sha256']==parent_sha256,'轨迹与父子表不匹配')
        motions=[Motion.model_validate(r) for r in replay['motions']]
        times_s=replay['times_s']
    times=[0.] if times_s is None else times_s
    require(1<=len(times)<=720 and times[0]==0 and all(math.isfinite(y) and x<y for x,y in itertools.pairwise(times)) and 0<=margin_m<math.inf,'采样从零严格递增，间隙有限非负')
    for box in sensor_boxes_m or []:check_box(box)
    p=source(path);fp=fingerprint(p);d=output()
    a=bridge('snapshot',p,timeout=300)
    parts={x['id']:x for x in a['parts'] if x['kind']==1}
    count=sum(x['triangles'] for x in parts.values())
    require(0<len(parts)<=500 and count<=400000 and count*len(times)<=30000000,'实体或三角形数量超过预览预算')
    known=set()
    for pair in known_fits or []:
        require(len(pair)==len(set(pair))==2 and set(pair)<=parts.keys(),'已知配合面 ID 无效');known.add(tuple(sorted(pair)))
    require(bool(parent_export_id)==bool(parent_sha256),'离线装配须提供导出编号与摘要')
    previous=None
    if parent_export_id:
        require(parents is None,'不能同时给出父子表与导出编号')
        f=safe(WORK/'exports'/ident(parent_export_id)/'parents.json')
        require(f.is_file() and f.stat().st_size<=2**20 and sha(f)==parent_sha256,'装配摘要不符')
        previous=read(f)
        require(sha(f)==parent_sha256 and previous['version']==1 and previous['source_digest']==digest(fp),'源工程已变化')
        parents=[timeline.Parent.model_validate(r) for r in previous['links']]
    edges,seq,graph,program=timeline.assembly_graph(a,list(parts),parents or [],motions or [],[],times)
    file=d/'triangles.bin'
    bridge('clearance',p,moving=list(parts),fixed=[],axis=[1.,0.,0.],point=[0.,0.,0.],samples=len(times),dest=str(file),world=True,timeout=360)
    require(fp==fingerprint(p),'读取装配期间工程变化')
    tri={};candidates=[];speed={};display=[]
    poses=[timeline.matrices(t,seq,graph,edges,a['rig'])[0] for t in times]
    with file.open('rb') as f:
        f.seek(52)
        for _ in parts:
            _,idx,n=struct.unpack('<iii',f.read(12));require(idx in parts and n==parts[idx]['triangles'] and idx not in tri,'网格编号不一致')
            tri[idx]=np.fromfile(f,'<f8',9*n).reshape(n,3,3)
            pts,inv=np.unique(tri[idx].reshape(-1,3),axis=0,return_inverse=True)
            center=pts.mean(0)
            path_m=[(h[idx][:3,:3]@center+h[idx][:3,3]).tolist() for h in poses]
            speed[idx]=timeline.speed_bound(idx,pts,graph,edges,a['rig'])
            axis=circle(pts)
            if axis:candidates.append(dict(axis,id=idx,coaxial=[],linked=[],unconfirmed=True))
            display.append(dict(id=idx,name=parts[idx]['name'],v=pts.tolist(),f=inv.reshape(-1,3).tolist(),path=path_m,
                                box=[pts.min(0).tolist(),pts.max(0).tolist()],axis=axis))
    for x,y in itertools.permutations(candidates,2):
        if np.linalg.norm(np.cross(x['axis'],y['axis']))<.01 and np.linalg.norm(np.cross(np.subtract(x['point_m'],y['point_m']),x['axis']))<=max(margin_m,1e-6):
            x['coaxial'].append(y['id'])
        if edges.get(x['id'],(None,))[0]==y['id'] or edges.get(y['id'],(None,))[0]==x['id']:x['linked'].append(y['id'])
    groups=rotating_groups(parts,candidates,edges,graph)
    pairs=screen(parts,tri,poses,times,speed,known,margin_m)
    hits=overlap(initial or [],tri)
    if solids:hits+=solid_contact.review(solids,initial or [],tri)
    entries=[dict(id=x['id'],name=x['name'],box=x['bounds_m'],v=[],f=[],path=[],axis=None) for x in a['parts'] if x['kind']==2]
    review=dict(pairs=pairs,rotation_groups=groups,axis_candidates=candidates,unresolved=sorted(set(parts)-{x['id'] for x in candidates}),overlaps=hits,source_files=fp,times_s=times)
    binding=dict(version=1,source_digest=digest(fp),links=[r.model_dump() for r in parents or []],
        order=seq,effective=[dict(child=i,parent=edges[i][0],rotation=edges[i][1]) for i in seq if i in edges],
        native_written=False,scope='仅复用父子表。运动和时刻按当前请求重新核对。')
    if previous is not None:_check_parent_replay(previous,binding)
    require(fp==fingerprint(p),'复核时源已变化')
    write(d/'parents.json',binding)
    pose_info=None
    # 从初始世界坐标到各采样时刻的刚体变换。显式上限避免大装配耗尽内存。
    if len(seq)*len(times)<=50000:
        pose=dict(version=1,parent_sha256=sha(d/'parents.json'),times_s=times,motions=[Motion.model_validate(q.model_dump()).model_dump() for q in motions or []],
            order=seq,world_delta_matrices=[[frame[i].tolist() for i in seq] for frame in poses])
        audit=_check_pose_replay(binding,replay,pose) if replay is not None else None
        write(d/'poses.json',pose)
        pose_info=dict(path=str(d/'poses.json'),sha256=sha(d/'poses.json'),matrices=len(seq)*len(times),replayed=replay is not None,
                       convention='行主序齐次矩阵乘列向量，初始世界坐标到指定时刻世界坐标，平移 m，按采样时刻和父子顺序排列')
        if audit is not None:pose_info['offline_replay']=audit
    else:require(replay is None,'重放超过五万矩阵上限')
    review['pose_binding']=pose_info
    write(d/'review.json',review)
    data=json.dumps(dict(objects=display+entries,sensors=sensor_boxes_m or []),ensure_ascii=False,allow_nan=False).replace('<',r'\u003c')
    (d/'select.html').write_text(VIEW.replace('DATA_HERE',data),'utf8')
    return dict(rotation_groups=groups[:20],pair_count=len(pairs),possible=sum(x['possible'] for x in pairs),confirmed=sum(bool(x['witness']) for x in pairs),known_fits=len(known),
        risks=[x for x in pairs if not x['known_fit']][:10],candidates=candidates[:20],overlap_count=len(hits),overlaps=hits[:15],
        pose_binding=pose_info,parent_binding=dict(export_id=d.name,sha256=sha(d/'parents.json'),order=seq,native_written=False,reused=previous is not None),
        artifacts=[str(d/'review.json'),str(d/'select.html'),str(d/'parents.json')],source_unchanged=True,
        warnings=['轴线来自顶点圆柱拟合，未排除固定壳体，不自动选取。包围盒及速度上界用于保守筛查，零下界并非穿插。有限预算仅精查部分最近采样。初始壁面交叠按子球到最近三角面距离，不判断完全包埋或非球形原生接触。'])

VIEW=r"""<!DOCTYPE html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>EDEM · 装配选择</title><style>body{margin:0;display:grid;grid-template-columns:min(34vw,300px) 1fr;font:14px Microsoft YaHei;color:#d5e6ed;background:#102232}aside{padding:16px;overflow:auto;height:94vh}canvas{width:100%;height:100vh;background:#091522;touch-action:none}input{width:90%;padding:8px;background:#eaf5f5}button{display:block;border:0;text-align:left;width:100%;color:inherit;background:#19344a;padding:8px 5px;margin:3px}button.sel{background:#a95714}p{line-height:1.7;color:#80ccc8}</style>
<aside><h2>装配选择</h2><p>拖动旋转，滚轮缩放。点选对象高亮，重复点击取消。橙色为已选，青色为轨迹，红线为候选轴。绿色框为入口或传感区。</p><input id=q placeholder="按名称查找或输入完整 ID"><p>选中 ID</p><input readonly id=ids><section id=items></section></aside><canvas></canvas>
<script>const data=DATA_HERE,el=id=>document.getElementById(id),c=document.querySelector('canvas'),ctx=c.getContext('2d'),sel=new Set();
let yaw=.45,tilt=.32,zoom=1,drag=null,lo=[Infinity,Infinity,Infinity],hi=lo.map(x=>-x);
for(let o of data.objects)for(let p of o.box)p.forEach((v,i)=>{lo[i]=Math.min(v,lo[i]);hi[i]=Math.max(v,hi[i])});
const center=lo.map((x,i)=>(x+hi[i])/2),span=Math.hypot(...hi.map((x,i)=>x-lo[i]))||1;
function render(){c.width=c.clientWidth;c.height=c.clientHeight;let k=zoom*Math.min(c.width,c.height)/span,a=Math.cos(yaw),b=Math.sin(yaw),s=Math.sin(tilt),u=Math.cos(tilt);
function view(p){let x=p[0]-center[0],y=p[1]-center[1],z=p[2]-center[2];return [c.width/2+k*(x*a-y*b),c.height/2-k*(z*u+(x*b+y*a)*s)]}
function lines(pts,col){if(!pts.length)return;ctx.strokeStyle=col;ctx.beginPath();for(let p of pts)ctx.lineTo(...view(p));ctx.stroke()}
function box(r,col){let v=Array.from({length:8},(_,i)=>[0,1,2].map(j=>r[(i>>j)&1][j]));for(let i=0;i<8;i++)for(let j of [1,2,4])if(!(i&j))lines([v[i],v[i+j]],col)}
for(let active of [false,true])for(let o of data.objects){if(sel.has(o.id)!=active)continue;let v=o.v.map(view);ctx.strokeStyle=active?'#ffad5a':sel.size?'#25394a':'#416477';ctx.beginPath();for(let f of o.f){ctx.moveTo(...v[f[0]]);ctx.lineTo(...v[f[1]]);ctx.lineTo(...v[f[2]]);ctx.closePath()}ctx.stroke();
if(!v.length)box(o.box,'#74bf79');if(active){box(o.box,'#ffb461');lines(o.path,'#00ffe5');if(o.axis)lines([-1,1].map(h=>o.axis.point_m.map((p,j)=>p+h*span*.3*o.axis.axis[j])),'#ff5959')}}
for(let r of data.sensors)box(r,'#50df8a')}
function list(){
 const q=el('q').value.trim().toLowerCase(),exact=q.match(/^(?:id\s*[:=]?\s*|#)?([0-9]+)\s*·?$/);
 el('items').replaceChildren();
 for(let o of data.objects){
 let label=o.id+' · '+o.name;
 if(exact?String(o.id)!==exact[1]:!label.toLowerCase().includes(q))continue;
 let b=document.createElement('button');b.textContent=label;b.className=sel.has(o.id)?'sel':'';b.onclick=()=>{sel.has(o.id)?sel.delete(o.id):sel.add(o.id);el('ids').value=JSON.stringify([...sel]);list();render()};el('items').append(b)}}
c.onpointerdown=e=>{drag=[e.clientX,e.clientY];c.setPointerCapture(e.pointerId)};c.onpointermove=e=>{if(drag){yaw+=(e.clientX-drag[0])*.01;tilt+=(e.clientY-drag[1])*.01;drag=[e.clientX,e.clientY];render()}};c.onpointerup=c.onpointercancel=()=>drag=null;c.onwheel=e=>{e.preventDefault();zoom=Math.min(15,Math.max(.1,zoom*Math.exp(-e.deltaY*.001)));render()};el('q').oninput=list;onresize=render;list();render()</script></html>"""
