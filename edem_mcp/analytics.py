"""本地流式导出、轴载荷、三维混合、颗粒去向及出料统计。"""
from typing import Literal
from pathlib import Path
from pydantic import Field
import csv,json,math,itertools,collections
import numpy as np
from .core import WORK,uid,safe,write,read,source,bridge,fingerprint,digest,require,sha,lock,TOOLS
from .configure import Vec,Item,Box,check_box,unique
class Cylinder(Item):
    start_m:Vec
    end_m:Vec
    radius_m:float=Field(gt=0)
class Query(Item):
    kind:Literal['particle','geometry','load','contact','collision','bond']='particle'
    scope:Literal['surfSurf','surfGeom']='surfSurf'
    names:list[str]=[]
    material:str=''
    ids:list[int]=Field(default=[],max_length=10000)
    columns:list[str]=[]
    frame:int|None=Field(default=None,ge=0)
    nearest_s:float|None=Field(default=None,ge=0)
    start_s:float=Field(default=0,ge=0)
    end_s:float|None=Field(default=None,ge=0)
    stride:int=Field(default=1,ge=1)
    box_m:Box|None=None
    cylinder:Cylinder|None=None
COLS={'particle':'position velocity omega created mass scale volume force torque external_force external_torque orientation kinetic_energy',
      'geometry':'force torque pressure triangle','load':'','contact':'point normal overlap normal_force tangential_force type_ids vector1 vector2 tangential_overlap overlap_volume physical_overlap sphere',
      'collision':'point start end duration normal_energy shear_energy peak_normal peak_tangential relative_velocity first_velocity second_velocity first_omega second_omega iterations total_normal total_tangential','bond':'state break_time point normal_force tangential_force type_ids normal_torque tangential_torque sphere'}
def validate(q):
    unique(q.names);unique(q.columns)
    require(q.nearest_s is None or q.frame is None,'帧号与最近时刻只能指定一个')
    require(q.end_s is None or q.end_s>=q.start_s,'时间窗不符')
    if q.kind in ('geometry','load'):require(q.names,'需要精确几何名称')
    if q.kind!='particle':require(not q.material and not q.box_m and not q.cylinder,'非颗粒查询不接受物料和区域')
    if q.kind in ('contact','bond','collision'):require(not q.names,'记录按双方 ID 选择')
    if q.kind=='load':require(not q.ids,'载荷使用完整几何')
    if q.box_m:check_box(q.box_m)
    if q.cylinder:require(math.dist(q.cylinder.start_m,q.cylinder.end_m)>1e-12,'圆柱轴长为零')
    allowed=COLS[q.kind].split()
    require(set(q.columns)<=set(allowed),'可选列 '+str(allowed))
    if not q.columns:q.columns=allowed[:5] if q.kind=='particle' else allowed
    return q
def output():
    folder=safe(WORK/'exports'/uid());folder.mkdir(parents=True)
    return folder
def lines(file):
    with file.open(encoding='utf8') as f:
        for row in f:yield json.loads(row)
def csv_value(x):
    if isinstance(x,(dict,list)):return json.dumps(x,ensure_ascii=False)
    if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@')):return "'"+x
    return x
def table(file,rows):
    writer=None
    with file.open('x',encoding='utf-8-sig',newline='') as f:
        for row in rows:
            if writer is None:
                writer=csv.DictWriter(f,fieldnames=list(row))
                writer.writeheader()
            writer.writerow({k:csv_value(v) for k,v in row.items()})
def extract(path,q):
    p=source(path);fp=fingerprint(p);spec=validate(q).model_dump()
    # 补丁或同版本工作区源码变化时也必须重新读取。
    readers=[sha(Path(__file__).with_name(name)) for name in ('reader38.py','worker38.py','model38.py','analytics.py')]
    key=digest([fp,str(p),spec,TOOLS,readers])
    cache=safe(WORK/'indexes'/(key+'.json'))
    with lock('query-'+key):
        if cache.is_file():
            ref=read(cache)
            from .core import ident
            folder=safe(WORK/'exports'/ident(ref['id']))
            if all(safe(folder/k).is_file() and sha(folder/k)==ref.get(k) for k in ('data.jsonl','manifest.json','data.csv')):
                require(fp==fingerprint(p),'缓存检查时源变化')
                return folder,read(folder/'manifest.json'),True
        folder=output()
        result=bridge('query',p,spec=spec,dest=str(folder/'data.jsonl'),timeout=1800)
        require(fingerprint(p)==fp,'源变化，导出已隔离')
        table(folder/'data.csv',lines(folder/'data.jsonl'))
        result.update(path=str(p),query=spec,fingerprint=digest(fp),source_unchanged=True,version=TOOLS)
        write(folder/'manifest.json',result)
        cache.parent.mkdir(exist_ok=True)
        write(cache,dict(id=folder.name,**{k:sha(folder/k) for k in ('data.jsonl','manifest.json','data.csv')}))
        return folder,result,False
from .streaming import Chunk,paged
def edem_query(path:str,query:Query,offset:int=0,limit:int=10,chunk:Chunk|None=None)->dict:
    """存盘帧分页和本地 CSV、JSONL。chunk 支持所有对象按帧读取、取消和续接。process_mib 限制独立进程提交内存。粒型/几何 names，按帧号、最近秒数、区域、ID 或材料筛选。碰撞、接触和黏结分别读取。SI。"""
    require(0<=offset and 1<=limit<=100,'分页越界')
    if chunk:return paged(path,query,chunk,offset,limit)
    folder,r,hit=extract(path,query)
    return dict(rows=r['rows'],frames=r['frames'],first_s=r['times'][0],last_s=r['times'][-1],missing_fields=r['missing_fields'],
                items=list(itertools.islice(lines(folder/'data.jsonl'),offset,offset+limit)),cache_hit=hit,actual_backend=r['actual_backend'],
                source_unchanged=True,artifacts=[str(folder/k) for k in ('data.csv','data.jsonl','manifest.json')],
                warnings=['区域按质心左闭右开。空数据不能用于推断零碰撞，逐帧计数不等于事件总量。'])
def edem_continuum(path:str,item:str='',mesh:str='',attribute:str='')->dict:
    """逐级发现存盘原生连续场，指定项、网格和属性后导出 NumPy 数据、坐标及三角索引。"""
    p=source(path);fp=fingerprint(p)
    require(not (mesh or attribute) or item,'请先选择连续场')
    d=bridge('fields',p,item=item,mesh=mesh,attribute=attribute,dest=str(output()/'field.npz'),timeout=900)
    require(fp==fingerprint(p),'源变化')
    if 'times' in d and len(d['times'])>100:
        f=output()/'times.json';write(f,d.pop('times'));d.setdefault('artifacts',[]).append(str(f))
    return dict(d,source_unchanged=True,actual_backend='EDEMpy 原生已保存场',warnings=['未新建场。单位和核函数以原生场定义为准。'])
def unit(axis):
    a=np.asarray(axis,float);require(a.shape==(3,) and np.isfinite(a).all() and np.linalg.norm(a)>1e-12,'轴向量无效')
    return a/np.linalg.norm(a)
def moment(center,point,axis,force,moment_c):
    m=np.asarray(moment_c)+np.cross(np.subtract(center,point),force)
    return float(m@unit(axis))
def edem_shaft_load(path:str,geometries:list[str],axis:Vec,point_m:Vec,start_s:float=0,end_s:float|None=None,rpm:float|None=None,
                    input_kg:float|None=None,output_kg:float|None=None,basis:Literal['input','output']|None=None,mass_source:str='')->dict:
    """同轴零件在同一时刻移矩后求和。输入全局轴向与轴上点；rpm 仅在未保存角速度时作为明确假定值。basis 选进料或出料，质量和来源须对应同一时间窗。"""
    require(geometries and len(set(geometries))==len(geometries),'轴上的几何名称为空或重复')
    u=unit(axis);require(rpm is None or math.isfinite(rpm),'转速无效')
    base,r,_=extract(path,Query(kind='load',names=geometries,start_s=start_s,end_s=end_s))
    folder=output();series=[];missing=set(r['missing_fields'])
    for t,group in itertools.groupby(lines(base/'data.jsonl'),key=lambda x:x['time_s']):
        items=list(group);require(len(items)==len(geometries),'同帧几何不完整')
        torque=power=linear=0.;assumed=False
        for row in items:
            if any(row.get(k) is None for k in ('moment_c','center','force')):torque=power=linear=None;break
            tau=moment(row['center'],point_m,u,row['force'],row['moment_c'])
            torque+=tau
            if row['omega'] is None:
                assumed=True;omega=rpm*math.pi/30 if rpm is not None else None
            else:
                omega=float(u@row['omega'])
                require(np.linalg.norm(np.cross(u,row['omega']))<1e-6,'非共轴角速度，应分解转动后再分析')
            if omega is None:power=None
            elif power is not None:power+=tau*omega
            if row['velocity'] is None:linear=None
            elif linear is not None:linear+=float(np.dot(row['force'],row['velocity']))
        series.append(dict(time_s=t,load_Nm=torque,reaction_Nm=None if torque is None else -torque,rotational_W=power,translational_W=linear,used_assumption=assumed and rpm is not None))
    require(series and all(b['time_s']>a['time_s'] for a,b in itertools.pairwise(series)),'缺少载荷帧或时间不递增')
    table(folder/'shaft.csv',series)
    integrated=average=None
    if len(series)>1 and all(x['rotational_W'] is not None for x in series):
        integrated=sum((b['time_s']-a['time_s'])*(a['rotational_W']+b['rotational_W'])/2 for a,b in itertools.pairwise(series))
        average=integrated/(series[-1]['time_s']-series[0]['time_s'])
    for v in [input_kg,output_kg]:
        if v is not None:require(math.isfinite(v) and v>0 and mass_source.strip(),'进出质量须为正并注明来源和时间窗')
    mass={'input':input_kg,'output':output_kg,None:None}[basis]
    require(not basis or mass,'缺少归一化质量')
    powers=[row['rotational_W'] for row in series]
    energy=dict(mass_basis=basis,input_kg=input_kg,output_kg=output_kg,mass_source=mass_source,
        mass_difference_kg=input_kg-output_kg if input_kg and output_kg else None,
        peak_abs_power_W=max(map(abs,powers)) if powers and None not in powers else None,
        net_drive_work_J=-integrated if integrated is not None else None,
        net_drive_kWh_t=-integrated/(mass*3600) if mass and integrated is not None else None)
    vals=[abs(x['load_Nm']) for x in series if x['load_Nm'] is not None]
    result=dict(**energy,geometries=geometries,point_m=point_m,axis=u.tolist(),assumed_rpm=rpm,peak_abs_Nm=max(vals,default=None),energy_J=integrated,
        average_W=average,first=series[0],last=series[-1],frames=len(series),missing_fields=sorted(missing),artifacts=[str(folder/'shaft.csv'),str(base/'manifest.json')],
        warnings=['正向按右手定则，报告颗粒对设备载荷，反作用取负。假设三角面矩以面心为参考，先移至质心再到轴点，尚未与 Analyst 同帧对照。',
                  '平移功率单列，混合运动必须确认速度参考点，不能直接与轴功率相加。未计空载、传动及惯性。'])
    write(folder/'summary.json',result)
    return result

def mixing(rows,box,shape,target,weight,min_count,dead):
    lo,hi=np.asarray(box);dims=np.asarray(shape)
    buckets=collections.defaultdict(list);all_weight=0.
    for row in rows:
        v=np.asarray(row['position'])
        if not (np.all(lo<=v) and np.all(v<hi)):continue
        k=tuple(np.floor((v-lo)/(hi-lo)*dims).astype(int).tolist())
        w=row['mass'] if weight=='mass' else 1
        require(w is not None and w>0,'缺失有效质量')
        buckets[k].append((row['type']==target,w,float(np.linalg.norm(row['velocity']))))
        all_weight+=w
    bins=[]
    for k,items in buckets.items():
        if len(items)<min_count:continue
        w=sum(a[1] for a in items)
        bins.append(dict(index=k,count=len(items),weight=w,fraction=sum(a[1] for a in items if a[0])/w,
                         mean_speed=sum(a[1]*a[2] for a in items)/w))
    weight_sum=sum(a['weight'] for a in bins)
    mean=sum(a['fraction']*a['weight'] for a in bins)/weight_sum if weight_sum else None
    cv=lacey=None
    if len(bins)>1 and mean is not None and 0<mean<1:
        variance=sum(a['weight']*(a['fraction']-mean)**2 for a in bins)/weight_sum
        cv=math.sqrt(variance)/mean
        if weight=='number':
            segregated=mean*(1-mean)
            random=segregated*len(bins)/weight_sum
            if segregated>random:lacey=(segregated-variance)/(segregated-random)
    for a in bins:a.update(deviation=a['fraction']-mean,slow=a['mean_speed']<=dead if dead is not None else None)
    return dict(cv=cv,lacey=lacey,mean=mean,occupied=len(buckets),valid=len(bins),empty=math.prod(shape)-len(buckets),
                slow_bins=sum(int(v['slow']) for v in bins) if dead is not None else None,coverage=weight_sum/all_weight if all_weight else None),bins
def edem_mixing_3d(path:str,component:str,box_m:Box,grid:list[int],weight:Literal['mass','number']='number',min_count:int=2,
                   max_cv:float|None=None,hold_s:float=0,slow_m_s:float|None=None,min_lacey:float|None=None,
                   max_slow_fraction:float|None=None,max_layer_range:float|None=None,layer_axis:Literal[0,1,2]=2,
                   min_coverage:float=0.,max_gap_s:float|None=None)->dict:
    """三维质心分箱，按真实粒型对其他粒型计算 CV、数量权重 Lacey、低速箱和持续达标。不会截断 Lacey。"""
    check_box(box_m);require(len(grid)==3 and min(grid)>0 and math.prod(grid)<=100000 and min_count>0 and hold_s>=0,'分箱或时间无效')
    require((slow_m_s is None or slow_m_s>=0) and (max_cv is None or max_cv>=0),'阈值无效')
    require(min_lacey is None or weight=='number' and math.isfinite(min_lacey),'Lacey 需要数量权重')
    require(max_slow_fraction is None or slow_m_s is not None and 0<=max_slow_fraction<=1,'需低速阈值及合法占比')
    require(0<=min_coverage<=1 and (max_layer_range is None or 0<=max_layer_range<=1) and (max_gap_s is None or max_gap_s>0),'分层、覆盖率或间隔要求无效')
    first=None
    base,r,_=extract(path,Query(columns=['position','mass','velocity']))
    folder=output();series=[];start=achieved=None;types=set()
    groups=iter(itertools.groupby(lines(base/'data.jsonl'),lambda x:x['time_s']));current=next(groups,None)
    with (folder/'bins.jsonl').open('x',encoding='utf8') as f:
        for t in r['times']:
            rows=[]
            if current and current[0]==t:
                rows=list(current[1]);current=next(groups,None)
            types.update(x['type'] for x in rows)
            row,bins=mixing(rows,box_m,grid,component,weight,min_count,slow_m_s)
            layers={}
            for x in bins:
                bucket=layers.setdefault(x['index'][layer_axis],[0.,0.])
                bucket[0]+=x['weight']*x['fraction'];bucket[1]+=x['weight']
            fractions={k:v/w for k,(v,w) in layers.items()}
            row.update(layer_fractions=fractions,layer_range=max(fractions.values())-min(fractions.values()) if len(fractions)>=2 else None,
                       slow_fraction=row['slow_bins']/len(bins) if bins and row['slow_bins'] is not None else None)
            if max_gap_s and series and t-series[-1]['time_s']>max_gap_s:start=None
            series.append(dict(time_s=t,**row))
            rules=[(max_cv,'cv',1),(min_lacey,'lacey',-1),(max_slow_fraction,'slow_fraction',1),(max_layer_range,'layer_range',1)]
            if row['cv'] is not None and row['coverage']>=min_coverage and any(th is not None for th,k,sign in rules) and all(th is None or row[k] is not None and sign*row[k]<=sign*th for th,k,sign in rules):
                if start is None:start=t
                if t-start>=hold_s and achieved is None:achieved=t;first=start
            else:start=None
            f.write(json.dumps(dict(time_s=t,bins=bins))+'\n')
    require(component in types and len(types)>=2,'没有可区分的实测组分，建议沿用初始 ID 示踪')
    table(folder/'mixing.csv',series)
    return dict(component=component,weight=weight,grid=grid,min_count=min_count,first_stable_s=first,first_confirmed_s=achieved,layer_axis=layer_axis,last=series[-1],
                artifacts=[str(folder/'mixing.csv'),str(folder/'bins.jsonl')],warnings=['二元组分与其余组分，按有效箱权重计算总体方差，数量随机基准 p(1-p)×有效箱数/有效颗数。低速箱仅为死区线索；左闭右开，按质心整粒归箱。'])


class LossLog(Item):
    particle:str=Field(min_length=1)
    id:int
    time_s:float=Field(ge=0)
    reason:Literal['domain','exit','deleted','id_change']
    new_id:int|None=None
    source:str=Field(min_length=1)

def edem_particle_fate(path:str,axis:Vec,point_m:Vec,start_s:float=0,end_s:float|None=None,particle:str='',radius_m:float|None=None,blockage_s:float|None=None,disappearance_audit:bool=False,loss_log:list[LossLog]|None=None)->dict:
    """按粒型及 ID 追踪首末见、正向出料、回流、无正穿越时段和停留分布。截面可指定圆形半径，默认无限平面，相邻帧直线插值。"""
    from .flow import crossing,analyze
    require(all(v is None or (math.isfinite(v) and v>0) for v in [radius_m,blockage_s]),'半径或停流阈值无效')
    u=unit(axis);q=Query(names=[particle] if particle else [],start_s=start_s,end_s=end_s,columns=['position','velocity','mass','created'])
    base,r,_=extract(path,q);folder=output()
    require(r['frames']>1 and r['rows'] and 'getPositions' not in r['missing_fields'],'去向分析需要多帧、颗粒和位置')
    audit_files=[];unknown=None
    require(loss_log is None or disappearance_audit and not particle and len(loss_log)<=100000,'损失日志仅适用于所有粒型的完整帧排查')
    if disappearance_audit:
        p=source(path);meta=bridge('timeline',p,timeout=480)
        require(meta['full_count']==meta['frames'] and not meta['invalid'] and digest(fingerprint(p))==r['fingerprint'],'消失排查只接受全量已核查帧')
        info=bridge('audit',p,timeout=240)
        require(digest(fingerprint(p))==r['fingerprint'],'工程发生变化')
        from .research import losses
        lost=losses(lines(base/'data.jsonl'),r['times'],info['domain_m'],point_m,u,radius_m,meta['dynamic_domain'],loss_log)
        table(folder/'losses.csv',lost)
        unknown=sum(x['reason']=='unknown' for x in lost)
        audit_files.append(str(folder/'losses.csv'))
    seen={};events=[];positive=negative=0.;mass_ok=True
    for row in lines(base/'data.jsonl'):
        key=row['type'],row['id'];s=seen.get(key)
        z=float(np.subtract(row['position'],point_m)@u)
        if s is None:
            s=seen[key]=dict(type=key[0],id=key[1],first_s=row['time_s'],created_s=row['created'],reappeared=0,crossings=0)
        elif s['frame']!=row['frame']-1:s['reappeared']+=1
        else:
            event=crossing(s,row,point_m,u,radius_m)
            if event:
                if row['mass'] is None:mass_ok=False
                elif event['direction']>0:positive+=row['mass']
                else:negative+=row['mass']
                events.append(event)
                s['crossings']+=1
        s.update(frame=row['frame'],last_s=row['time_s'],distance_m=z,position=row['position'],velocity=row['velocity'])
    for s in seen.values():s.update(missing_at_end=s['last_s']!=r['times'][-1],observed_s=s['last_s']-s['first_s'])
    table(folder/'last.csv',seen.values());table(folder/'crossings.csv',events)
    residence,flow,pauses=analyze(events,r['times'],blockage_s)
    table(folder/'flow.csv',flow)
    write(folder/'flow.json',dict(axis=u.tolist(),point_m=point_m,radius_m=radius_m,blockage_s=blockage_s,residence=residence,
        no_forward_intervals=pauses,balance=r['balance'],source=base/'manifest.json'))
    return dict(unresolved_losses=unknown,residence=residence,no_forward_intervals=len(pauses) if blockage_s else None,observed=len(seen),missing_at_end=sum(x['missing_at_end'] for x in seen.values()),reappeared=sum(x['reappeared'] for x in seen.values()),
        crossings=len(events),forward_kg=positive if mass_ok and seen else None,backflow_kg=negative if mass_ok and seen else None,
        net_kg_s=(positive-negative)/(r['times'][-1]-r['times'][0]) if mass_ok and seen else None,
        artifacts=[str(folder/'last.csv'),str(folder/'crossings.csv'),str(folder/'flow.csv'),str(folder/'flow.json'),str(base/'manifest.json')]+audit_files,missing_fields=r['missing_fields'],
        warnings=['每次穿越单独计质量，停留分布只取窗内每个粒型及 ID 首个正穿越减创建时刻，未穿越者截尾。无正向穿越仅为停流线索，稀疏采样可能漏过折返。仅在保存窗内观察，首末见和移除汇总不能证明个体出域、泄漏、破碎或停留终点。'])


def edem_clearance(path:str,moving:list[int],fixed:list[int],axis:Vec,point_m:Vec,samples:int=36)->dict:
    """取初始三角网格，将一组实体绕世界轴采样完整一圈，与另一组静止实体做表面间隙检查。输出误差界和最近点，近零时复核代表对象的穿面交点。"""
    import subprocess,os
    unique(moving+fixed)
    require(moving and fixed and 4<=samples<=720 and len(moving+fixed)<=2000,'需两组不相交实体，4 至 720 个角度')
    p=source(path);fp=fingerprint(p);folder=output()
    u=unit(axis)
    mesh=folder/'triangles.bin'
    data=bridge('clearance',p,moving=moving,fixed=fixed,axis=u.tolist(),point=point_m,samples=samples,dest=str(mesh),timeout=240)
    require(fp==fingerprint(p),'工程变化')
    compiler=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    exe=folder/'Gap.exe'
    args=[str(compiler),'/nologo','/optimize+','/platform:x64','/out:'+str(exe),str(Path(__file__).with_name('Gap.cs'))]
    proc=subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=45,cwd=folder)
    require(proc.returncode==0,proc.stdout.decode('gbk','replace')[:450])
    raw=subprocess.check_output([str(exe),str(mesh)],stdin=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=840,creationflags=subprocess.CREATE_NO_WINDOW,cwd=folder)
    rows=[]
    for line in raw.decode('ascii').splitlines():
        a,i,j,d,*points=line.split(',')
        rows.append(dict(angle_deg=float(a),moving_id=int(i),fixed_id=int(j),distance_m=float(d),moving_point_m=list(map(float,points[:3])),fixed_point_m=list(map(float,points[3:]))))
    require(len(rows)==samples and all(math.isfinite(x['distance_m']) for x in rows),'间隙计算不完整')
    table(folder/'clearance.csv',rows)
    best=min(rows,key=lambda v:v['distance_m'])
    error=2*data['max_radius_m']*math.sin(math.pi/(2*samples))
    res=dict(minimum=best,angular_step_deg=360/samples,sampling_bound_m=error,lower_bound_m=max(0,best['distance_m']-error),
             axis=u.tolist(),point_m=point_m,samples=samples,source_unchanged=fingerprint(p)==fp,actual_backend='独立三角面 BVH，双精度相交和最近距离',
             artifacts=[str(folder/'clearance.csv'),str(folder/'manifest.json')],warnings=['只检查指定两组初始三角面，不含 CAD 逼近误差、其他运动或变形。采样间可能漏检，零距离含接触与穿插。'])
    if best['distance_m']<=1.e-10:
        from .crossings import diagnose
        from .timeline import rotation
        H=np.eye(4);H[:3,:3]=rotation(u,math.radians(best['angle_deg']))
        H[:3,3]=point_m-H[:3,:3]@point_m
        i,j=best['moving_id'],best['fixed_id']
        res['intersection']=diagnose(mesh,i,j,{i:H,j:np.eye(4)})
        res['warnings'].append('精查限最小值对应角度与零件对。面序从零起，最多列八条交点证据。未找到严格穿面仍可能有相交或包含。')
    require(res['source_unchanged'] and fingerprint(p)==fp,'计算时源发生变化')
    write(folder/'manifest.json',dict(res,source=str(p),fingerprint=digest(fp),mesh=data))
    return res
