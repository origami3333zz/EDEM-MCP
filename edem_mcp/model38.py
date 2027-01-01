"""仅读写 EDEM 2024。写操作仅由隔离副本工作进程调用。"""
from pathlib import Path
import math, hashlib
import numpy as np
import h5py
from edempy import Deck

def text(v):
    return v.decode('utf8') if isinstance(v,bytes) else str(v)

def vec(v):
    a=v[()]
    return np.asarray(a[0] if a.dtype.names else a,float).reshape(3).tolist()

def folder(p):
    return p.parent/(p.stem+'_data')

def audit(p):
    with h5py.File(folder(p)/'0.h5','r') as f:
        c=f['CreatorData/0']
        parts=[];warnings=[];factories=[];motions=[];balls={}
        legacy='Domain' not in c and 'domain' in c and int(c.attrs['file version'])==1966091
        if legacy:
            domain=c['domain'][()]
            lo,hi=domain['min'],domain['max']
            warnings.append('旧版坐标仅作存盘检查，几何类型及未记录的运动选项保留未知，编辑前须另行转换。')
        else:
            domain=c['Domain'].attrs
            lo,hi=[domain['domain '+s] for s in ('min','max')]
        for pt in c['ParticleTypes'].values():
            if 'spheres' in pt:
                balls[text(pt.attrs['name'])]=[float(x['physicalRadius']) for x in pt['spheres'][()]]
        for g in c['GeometryGroups'].values():
            a=g.attrs
            idx=int(a['unique id']);name=text(a['name'])
            box=g['bounding box'][()]
            h=hashlib.sha256()
            for key in (('imported coords','triangle nodes') if legacy else ('coords','triangle nodes','user transform','simulation transform')):
                if key in g:h.update(g[key][()].tobytes())
            part=dict(id=idx,display_index=int(g.name.rsplit('/',1)[-1]),name=name,material=text(a['material name']),kind=None if legacy else int(a['geometry type']),
                      triangles=len(g['triangle nodes']),bounds_m=box.tolist(),mesh_sha256=h.hexdigest())
            parts.append(part)
            if np.any(box[0]<lo-1e-9) or np.any(box[1]>hi+1e-9):warnings.append('初始包围盒越过计算域 '+name)
            for k in g.get('Kinematics',{}).values():
                b=dict(k.attrs)
                m=dict(id=idx,name=text(b['name']),type=text(b['type']),start_s=b['start time'],end_s=b['end time'],enabled=bool(b['enabled']) if 'enabled' in b else None)
                if m['type']=='Linear Rotation':
                    m.update(rpm=float(b['initial angular velocity'])*30/math.pi,
                             start_m=vec(k['start point']),end_m=vec(k['end point']),
                             poa_m=vec(k['point of action']) if 'point of action' in k else None,
                             poa_mode=int(b['active point of action']) if 'active point of action' in b else None)
                    axis=np.subtract(m['end_m'],m['start_m'])
                    if np.linalg.norm(axis)<1e-12:warnings.append('转轴长度为零 '+name)
                    elif m['poa_mode']==1 and m['poa_m'] is not None:
                        m['offset_m']=float(np.linalg.norm(np.cross(axis,np.subtract(m['poa_m'],m['start_m'])))/np.linalg.norm(axis))
                        if m['offset_m']>1e-8:warnings.append('作用点偏离轴线 '+name)
                    else:warnings.append('需要复核旋转作用点模式 '+name)
                motions.append(m)
            for n,v in g.get('Factories',{}).items():
                b=dict(v.attrs)
                item=dict(id=idx,name=n,start_s=b.get('creation time'),enabled=bool(b.get('enabled')),
                          unlimited=bool(b.get('unlimited')),mass_total=bool(b.get('is mass creation')),
                          mass_rate=bool(b.get('is mass generation')),rate=b.get('creation rate'),
                          count=b.get('num to create'),mass_kg=b.get('mass to create'))
                if 'FactVelocity/velocity' in v and text(v['FactVelocity'].attrs['type'])=='fixed':
                    item['velocity_m_s']=vec(v['FactVelocity/velocity'])
                if 'FactType/type names' in v:item['particle']=text(v['FactType/type names'][()])
                for group,key in [('FactVelocity','velocity_range_m_s'),('FactAngVel','omega_range_rad_s')]:
                    if group in v and text(v[group].attrs['type'])=='random':
                        item[key]=[float(v[group].attrs[k]) for k in ('min','max')]
                if 'FactAngVel/value' in v and 'omega_range_rad_s' not in item:
                    data=v['FactAngVel/value'][()]
                    item['omega_rad_s']=np.asarray(data[0] if data.dtype.names else data).reshape(-1).tolist()
                if 'FactOrientation' in v:
                    item['orientation_type']=text(v['FactOrientation'].attrs['type'])
                    if item['orientation_type']=='fixed' and 'value' in v['FactOrientation']:
                        data=v['FactOrientation/value'][()]
                        w,x,y,z=np.asarray(data[0] if data.dtype.names else data).reshape(-1)
                        item['orientation']=[[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                                             [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                                             [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]]
                factories.append(item)
        parts.sort(key=lambda x:x['id'])
        names=[text(x['name']) for x in c['Materials'][()]]
        missing=[x['id'] for x in parts if x['kind']==1 and x['material'] not in names]
        if missing:warnings.append('%d 个实体未关联有效材料'%len(missing))
        if not len(c['ParticleTypes']):warnings.append('未定义颗粒类型')
        if not any(x['enabled'] for x in factories) and not any(int(v.attrs['size']) for v in f['TimestepData/0/ParticleTypes'].values()):
            warnings.append('未发现启用的几何工厂或初始颗粒，请核实颗粒来源')
        return dict(parts=parts,triangles=sum(x['triangles'] for x in parts),missing_material_ids=missing,
                    materials=names,bulk=[text(x['name']) for x in c['Materials'][()] if int(x['type'])==1],gravity=c.attrs['gravity'],domain_m=[lo.tolist(),hi.tolist()],
                    radii_m=balls,motions=motions,factories=factories,warnings=warnings)

def setup(p,spec):
    if p.parent.parent.name!='staging':raise ValueError('仅允许写入暂存副本')
    # EDEMpy 1.5 对既有几何体缺少材料 setter。保留属性的 HDF5 字符串类型并调整长度。
    assign={i:a['material'] for a in spec['assignments'] for i in a['ids']}
    if assign:
        from edempy import Version
        if Version.getFileVersion(str(p))!=Version.MAXIMUM_VERSION:raise ValueError('赋材仅接受 2024.0 当前格式')
        with h5py.File(folder(p)/'0.h5','r') as f:
            parts=[v for v in f['CreatorData/0/GeometryGroups'].values() if int(v.attrs['unique id']) in assign]
            if len(parts)!=len(assign) or any(int(v.attrs['geometry type'])!=1 or v.attrs.get_id('material name').dtype.kind!='S' for v in parts):
                raise ValueError('既有实体材料字段或编号不符')
        with h5py.File(folder(p)/'0.h5','r+') as f:
            for v in f['CreatorData/0/GeometryGroups'].values():
                idx=int(v.attrs['unique id'])
                if idx not in assign:continue
                raw=assign[idx].encode('ascii')
                name='material name'
                t=v.attrs.get_id(name).get_type().copy()
                t.set_size(len(raw)+1)
                del v.attrs[name]
                attr=h5py.h5a.create(v.id,name.encode(),t,h5py.h5s.create(h5py.h5s.SCALAR))
                attr.write(np.array(raw,dtype='S%d'%(len(raw)+1)),mtype=t)
                attr.close()
    current=audit(p)
    names={x['id']:x['name'] for x in current['parts']}
    with Deck(str(p),mode='w',updateDeckVersion=False) as d:
        for x in spec['materials']:
            d.createMaterial(x['name'],x['poisson'],x['shear_pa'],x['density_kg_m3'],x.get('work_function',0.),x['bulk'])
        for x in spec['contacts']:
            d.createInteraction(x['a'],x['b'],x['restitution'],x['static'],x['rolling'])
        for x in spec['spheres']:
            n=x['name'];r=x['radius_m']
            d.createMultisphereParticleType(x['material'],n)
            for j in (2,1):d.deleteSphere(n,j)
            d.setMultisphereSpherePosition(n,0,[0.,0.,0.])
            d.setMultispherePhysicalRadius(n,0,r)
            d.setMultisphereContactRadius(n,0,r)
            d.setAutoCalculateParticleProperties(n,True)
        for x in spec['feeds']:
            n=x['name']
            if not x['existing']:
                a=np.array(x['center_m']);u=np.array(x['half_u_m']);v=np.array(x['half_v_m'])
                d.createGeometry(n,'',np.array([a-u-v,a+u-v,a+u+v,a-u+v]),np.array([[0,1,2],[0,2,3]],np.int32),'Virtual')
                d.createFactory(n,n+'Gen',x['material'],fixed_velocity=x['velocity_m_s'],start_time=x['start_s'],
                                total_to_create=x['count'],creation_rate=x['rate_s'])
            else:
                d.setFactoryStartTime(n,x['start_s'])
                d.setFactoryTotalNumber(n,x['count'])
                d.setFactoryTargetNumber(n,x['rate_s'])
                d.setFactoryFixedVelocity(n,x['velocity_m_s'])
        for x in spec['rotations']:
            for i in x['ids']:
                n=names[i];m=x['existing'] or 'Spin'+str(i)
                a,b=x['start_m'],x['end_m'];w=x['rpm']*math.pi/30
                if not x['existing']:
                    d.createKinematic(n,m,'Linear Rotation',start_time=x['start_s'],end_time=x['end_s'],
                        rotation_init_angular_velocity_value=w,rotation_active_poa=[False,True,False],
                        rotation_poa=a,rotation_start_point=a,rotation_end_point=b)
                else:
                    d.setKinematicStartTime(n,m,x['start_s'])
                    d.setKinematicEndTime(n,m,x['end_s'])
                    d.setKinematicRotationInitAngularVelocityValue(n,m,w)
                    d.setKinematicRotationStartPoint(n,m,a)
                    d.setKinematicRotationEndPoint(n,m,b)
                    d.setKinematicRotationActivePoA(n,m,False,True,False)
                    d.setKinematicRotationPoA(n,m,a)
        if spec['domain_m']:
            d.setDomainMax(spec['domain_m'][1]);d.setDomainMin(spec['domain_m'][0])
        if spec['gravity'] is not None:d.setGravity(spec['gravity'])
    return dict(saved=True)

def frames(p,start,end):
    paths=list(folder(p).glob('*.h5'))
    if not all(v.stem.isdigit() for v in paths):raise ValueError('存在非序号的 h5，请先核对数据目录')
    prev=-1.
    for path in sorted(paths,key=lambda v:int(v.stem)):
        with h5py.File(path,'r') as f:
            for t in sorted(f['TimestepData'].values(),key=lambda v:float(v.attrs['time'])):
                tm=float(t.attrs['time'])
                if not math.isfinite(tm) or tm<=prev:raise ValueError('时刻重复或乱序')
                prev=tm
                if start-1e-10<=tm<=end+1e-10:yield tm,t

def axis_history(p,start,end,idx):
    with h5py.File(folder(p)/'0.h5','r') as f:
        group=f['CreatorData/0/GeometryGroups']
        keys=[k for k,v in group.items() if int(v.attrs['unique id'])==idx]
        if len(keys)!=1:raise ValueError('几何编号不唯一或不存在')
        key=keys[0];g=group[key]
        if len(g['Kinematics'])!=1 or text(g.attrs['parent']):raise ValueError('仅支持无父节点的单一轴转动')
        kin=next(iter(g['Kinematics'].values()))
        if text(kin.attrs['type'])!='Linear Rotation' or not kin.attrs['enabled']:raise ValueError('需要已启用的线性旋转')
        center=np.array(vec(kin['start point']))
        axis=np.subtract(vec(kin['end point']),center)
        if np.linalg.norm(axis)<1e-12:raise ValueError('轴线长度为零')
        axis/=np.linalg.norm(axis)
        initial=f['TimestepData/0/GeometryGroups/'+key+'/global transform'][()]
        inv=np.linalg.inv(initial)
        rpm=float(kin.attrs['initial angular velocity'])*30/math.pi
    rows=[]
    for tm,t in frames(p,start,end):
        v=t['GeometryGroups'][key]
        transform=v['global transform'][()]@inv
        if not np.isfinite(transform).all():raise ValueError('无效变换矩阵')
        drift=np.linalg.norm(transform[:3,:3]@center+transform[:3,3]-center)
        direction=np.linalg.norm(transform[:3,:3]@axis-axis)
        data=v['angvelandposlist'][()]
        speed=None
        if len(data)==1:speed=float(np.dot(data[0][0],axis))*30/math.pi
        rows.append(dict(time_s=tm,axis_point_drift_m=float(drift),axis_direction_error=float(direction),projected_rpm=speed))
    speeds=[r['projected_rpm'] for r in rows if r['projected_rpm'] is not None]
    return dict(rows=rows,initial_rpm=rpm,recorded_speed_frames=len(speeds),
                min_rpm=min(speeds,default=None),max_rpm=max(speeds,default=None),
                max_drift_m=max((v['axis_point_drift_m'] for v in rows),default=None),
                max_direction_error=max((v['axis_direction_error'] for v in rows),default=None))

def history(p,mode,start,end,particle='',ids=None,box=None,idx=None):
    if mode=='axis':return axis_history(p,start,end,idx)
    with h5py.File(folder(p)/'0.h5','r') as f:
        names=[text(v.attrs['name']) for v in f['CreatorData/0/ParticleTypes'].values()]
    if particle and names.count(particle)!=1:raise ValueError('颗粒类型不唯一或不存在 '+str(names[:25]))
    if not names:raise ValueError('未找到颗粒类型')
    prior=set();seen=set();last_seen={};reappeared=set()
    rows=[];tracks=[];wanted=set(ids or [])
    volume=float(np.prod(np.subtract(*box[::-1]))) if box else None
    for tm,t in frames(p,start,end):
        if len(rows)>=50000:raise ValueError('请缩短时间区间')
        current=set();n=0;total=0.;mass=0.;speed=0.;maximum=0.
        for pt in t['ParticleTypes'].values():
            label=text(pt.attrs['name'])
            if particle and label!=particle:continue
            if int(pt.attrs['size'])==0 and 'ids' not in pt:continue
            numbers=pt['ids'][()]
            if len(numbers)!=int(pt.attrs['size']) or numbers.ndim!=1:raise ValueError('颗粒 ID 维数或数量错误')
            if not len(numbers):continue
            if mode=='tracks':
                keys=set(numbers.tolist())
                if len(keys)!=len(numbers) or not keys.isdisjoint(current):raise ValueError('同帧 ID 重复，请限定颗粒类型')
                current.update(keys)
                if not wanted.intersection(keys):continue
                mask=np.isin(numbers,list(wanted))
            else:mask=np.ones(len(numbers),bool)
            pos=pt['position'][()];vel=pt['velocity'][()]
            if pos.shape!=(len(numbers),3) or vel.shape!=pos.shape or not np.isfinite(pos).all() or not np.isfinite(vel).all():raise ValueError('位置或速度数据异常')
            if mode=='tracks':
                for j in np.flatnonzero(mask):
                    xyz=pos[j];v=vel[j]
                    tracks.append(dict(time_s=tm,id=int(numbers[j]),particle=label,x_m=xyz[0],y_m=xyz[1],z_m=xyz[2],
                                       vx_m_s=v[0],vy_m_s=v[1],vz_m_s=v[2],speed_m_s=float(np.linalg.norm(v))))
                if len(tracks)>200000:raise ValueError('轨迹超过二十万行，请缩短区间')
            else:
                mask=np.all((pos>=box[0])&(pos<box[1]),axis=1)
                if not mask.any():continue
                scales=pt['scale'][()][mask]
                if not np.isfinite(scales).all() or np.min(scales)<=0:raise ValueError('粒径比例异常')
                factor=float(np.sum(scales**3))
                raw=[float(pt.attrs[k]) for k in ('raw volume','raw mass')]
                if not all(math.isfinite(x) and x>0 for x in raw):raise ValueError('缺少有效的颗粒体积或质量')
                total+=factor*raw[0];mass+=factor*raw[1]
                speeds=np.linalg.norm(vel[mask],axis=1)
                speed+=float(speeds.sum());maximum=max(maximum,float(speeds.max()));n+=len(speeds)
        if mode=='tracks':
            fresh=current-seen
            back=(current-prior)-fresh
            reappeared.update(back)
            for k in prior-current:last_seen[k]=rows[-1]['time_s']
            rows.append(dict(time_s=tm,count=len(current),first_observed=len(fresh),no_longer_observed=len(prior-current),reappeared=len(back)))
            seen.update(current);prior=current
            if len(seen)>2000000:raise ValueError('请按颗粒类型或时间缩小查询范围')
        else:
            rows.append(dict(time_s=tm,count=n,mass_kg=mass,solid_volume_m3=total,center_fraction=total/volume,
                             mean_speed_m_s=speed/n if n else None,max_speed_m_s=maximum if n else None))
    if mode=='tracks':
        missing=sorted(seen-prior)
        if len(missing)>200000:raise ValueError('缺失清单过大，请缩短区间')
        return dict(rows=rows,unique=len(seen),tracks=tracks,unobserved_ids=sorted(wanted-{r['id'] for r in tracks}),
                    missing=[dict(id=k,last_seen_s=last_seen[k]) for k in missing],reappeared_ids=len(reappeared))
    return dict(rows=rows,region_volume_m3=volume)

def mesh_write(p,mesh,parts):
    if p.parent.parent.name!='staging':raise ValueError('仅允许写入暂存副本')
    lo=np.full(3,np.inf);hi=-lo
    # EDEMpy 创建实体时强制要求设备材料。借用仅存在于暂存区的占位材料，完成后还原空白材料表。
    with h5py.File(folder(p)/'0.h5','r') as f:
        c=f['CreatorData/0']
        if len(c['Materials']) or len(c['Interactions']):raise ValueError('模板须为空')
    with np.load(mesh,allow_pickle=False) as data,Deck(str(p),mode='w',updateDeckVersion=False) as d:
        d.createMaterial('TempCAD',.25,1e7,1000.,0.,False)
        for part in parts:
            k=str(part['index']);x=data['x'+k];t=data['t'+k]
            lo=np.minimum(lo,x.min(axis=0));hi=np.maximum(hi,x.max(axis=0))
            d.createGeometry(part['name'],'TempCAD',x,t,'Physical')
        margin=max(float(np.max(hi-lo))*.05,1e-6)
        d.setDomainMax((hi+margin).tolist());d.setDomainMin((lo-margin).tolist())
    with h5py.File(folder(p)/'0.h5','r+') as f:
        c=f['CreatorData/0']
        if len(c['Materials'])!=1 or len(c['Interactions']):raise ValueError('异常材料数据')
        for g in c['GeometryGroups'].values():g.attrs.modify('material name',np.bytes_(''))
        dtype=c['Materials'].dtype
        del c['Materials']
        c.create_dataset('Materials',shape=(0,),dtype=dtype)
    return dict(saved=True)

def mesh_verify(p,mesh,parts):
    count=0
    with np.load(mesh,allow_pickle=False) as data,h5py.File(folder(p)/'0.h5','r') as f:
        groups=f['CreatorData/0/GeometryGroups']
        if len(groups)!=len(parts):raise ValueError('几何数量错误')
        for i,part in enumerate(parts):
            g=groups[str(i)];k=str(part['index'])
            if text(g.attrs['name'])!=part['name'] or not np.array_equal(data['x'+k],g['coords'][()]) or not np.array_equal(data['t'+k],g['triangle nodes'][()]):raise ValueError('网格不一致 '+part['name'])
            count+=len(g['triangle nodes'])
    return dict(verified=len(parts),triangles=count)

def stability(p):
    """提取最小球半径、固定缩放、已保存颗粒比例以及接触参数。"""
    with h5py.File(folder(p)/'0.h5','r') as f:
        c=f['CreatorData/0'];particles=[];unknown=[];contact={}
        for k in ('SurfaceSurface','SurfaceGeometry'):
            group=c['PhysicsModels'][k]
            contact[k]={}
            for name in group:
                if name=='order':continue
                g=group[name]
                if 'data' in g and g['data'].dtype.names==('name1','name2','value'):
                    contact[k][name]={text(x['name1'])+'~'+text(x['name2']):float(x['value']) for x in g['data'][()].reshape(-1)}
        if len(c.get('PluginFactories',{})):unknown.append('插件工厂')
        for g in c['GeometryGroups'].values():
            for n,factory in g.get('Factories',{}).items():
                if 'FactSize' not in factory or any(text(v.attrs['type']) not in ('fixed','user defined') for v in factory['FactSize'].values()):
                    unknown.append('工厂缩放未核实 '+n)
        for k,v in c['ParticleTypes'].items():
            name=text(v.attrs['name']);mat=text(v.attrs['material name'])
            if 'particle type' not in v.attrs or int(v.attrs['particle type'])!=0 or 'spheres' not in v or not len(v['spheres']):
                unknown.append('未支持的粒形 '+name);continue
            radius=min(float(r['physicalRadius']) for r in v['spheres'][()])
            dist=c.get('SizeDistributions',{})
            if name not in dist:unknown.append('未知粒径分布 '+name);continue
            a=dist[name].attrs;kind=text(a['type'])
            if kind=='fixed':scale=float(a['value'])
            elif kind=='user defined' and 'data' in dist[name]:
                rows=dist[name]['data'][()];cum=rows['second']
                if not len(rows) or not np.isfinite(cum).all() or (np.diff(cum)<=0).any() or not np.isclose(cum[-1],100):
                    unknown.append('无效分布 '+name);continue
                scale=float(np.min(rows['first']))
            else:unknown.append('分布下限未核实 '+name);continue
            if scale<=0:raise ValueError('粒径比例非正')
            if not a['radius scaling']:scale=scale**(1./3.)
            init=f['TimestepData/0/ParticleTypes']
            if k in init and 'scale' in init[k] and len(init[k]['scale']):scale=min(scale,float(np.min(init[k]['scale'][()])))
            particles.append(dict(name=name,material=mat,radius_m=radius,scale=scale))
        return dict(particles=particles,unknown=unknown,contact=contact)

def physics(p,models):
    if p.parent.parent.name!='staging':raise ValueError('仅允许写入暂存区')
    # 保留原滚动摩擦的属性，替换基模型后恢复其顺序。
    with h5py.File(folder(p)/'0.h5','r') as f:
        groups=f['CreatorData/0/PhysicsModels']
        roll={k:dict(groups[k]['Standard Rolling Friction'].attrs) for k in models if 'Standard Rolling Friction' in groups[k]}
    with Deck(str(p),mode='w',updateDeckVersion=False) as d:
        for k,v in models.items():
            key={'SurfaceSurface':'SurfSurf','SurfaceGeometry':'SurfGeom'}[k]
            delete=getattr(d,'deletePhysicsModel'+key)
            create=getattr(d,'createPhysicsModel'+key)
            if k in roll:delete('Standard Rolling Friction')
            delete(v['old'])
            param=None
            if v['pairs']:
                arr=np.array([(a.encode('utf8'),b.encode('utf8'),value) for pair,value in v['pairs'].items() for a,b in [pair.split('~')]],
                             dtype=[('name1','S256'),('name2','S256'),('value','<f8')])
                param={'data':arr}
            create(v['new'],param)
            if k in roll:create('Standard Rolling Friction',{'attrs':roll[k]})
    return dict(saved=True)

def samples(p,start,end,stride,particle,box,dest,max_frames=500):
    """历史帧按 ID、实际保存时间导出。盒区域按中心左闭右开。"""
    with h5py.File(folder(p)/'0.h5','r') as f:
        c=f['CreatorData/0']
        names=[text(v.attrs['name']) for v in c['ParticleTypes'].values()]
        if particle and names.count(particle)!=1:raise ValueError('未知或重复的颗粒类型')
        if box is None:
            box=[c['Domain'].attrs['domain '+k].tolist() for k in ['min','max']]
    lower,upper=np.asarray(box,float)
    if not np.isfinite(box).all() or not np.all(lower<upper):raise ValueError('统计范围无效')
    if dest and Path(dest).name!='frames':raise ValueError('临时目录不符')
    result=[];total=0
    for i,(tm,t) in enumerate(frames(p,start,end)):
        if i%stride:continue
        if len(result)>=max_frames:raise ValueError('帧数过多，请缩短区间或增大 stride')
        parts=[]
        for pt in t['ParticleTypes'].values():
            label=text(pt.attrs['name'])
            if particle and label!=particle:continue
            n=int(pt.attrs['size'])
            if n==0:continue
            ids=pt['ids'][()].reshape(-1);pos=pt['position'][()];vel=pt['velocity'][()]
            scale=pt['scale'][()].reshape(-1)
            if len(ids)!=n or len(scale)!=n or pos.shape!=(n,3) or vel.shape!=pos.shape:raise ValueError('颗粒数量与数据不一致')
            if not all(np.isfinite(x).all() for x in [pos,vel,scale]) or scale.min()<=0:raise ValueError('无效颗粒数据')
            mask=((pos>=lower)&(pos<upper)).all(axis=1)
            v=float(pt.attrs['raw volume']);m=float(pt.attrs['raw mass'])
            if not v>0 or not m>0 or not math.isfinite(v+m):raise ValueError('颗粒质量或体积缺失')
            parts.append((ids[mask],pos[mask],vel[mask],v*scale[mask]**3,m*scale[mask]**3))
        if parts:
            ids,pos,vel,vol,mass=[np.concatenate(a) for a in zip(*parts)]
        else:ids=np.empty(0,np.int64);pos=vel=np.empty((0,3));vol=mass=np.empty(0)
        n=len(ids);total+=n
        if n and len(np.unique(ids))!=n:raise ValueError('单帧存在重复 ID，请指定颗粒类型')
        if dest:
            if total>15000000:raise ValueError('采样点超过 1500 万，请增加 stride 或缩小区域')
            np.savez(str(Path(dest)/('%05d.npz'%len(result))),ids=ids,pos=pos,vel=vel,vol=vol)
        speed=np.linalg.norm(vel,axis=1)
        row=dict(time_s=tm,count=n,mass_kg=float(mass.sum()),volume_m3=float(vol.sum()),
                 mean_speed_m_s=float(speed.mean()) if n else None,max_speed_m_s=float(speed.max()) if n else None,
                 solid_fraction=float(vol.sum()/np.prod(upper-lower)))
        for j,axis in enumerate('xyz'):
            row['mean_'+axis+'_m']=float(pos[:,j].mean()) if n else None
            row['mean_v'+axis+'_m_s']=float(vel[:,j].mean()) if n else None
        result.append(row)
    if not result or result[-1]['time_s']<=0:raise ValueError('需要已保存的非零时刻结果，未发起求解')
    return dict(rows=result,box_m=box,particle=particle,particle_types=names)
