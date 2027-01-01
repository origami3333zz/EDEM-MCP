"""只读 EDEMpy 1.5 查询。每次一个进程，按时间步写入 JSONL。"""
from pathlib import Path
import math,sys,json
import h5py,numpy as np
from edempy import Deck
from model38 import folder,frames,text
from __main__ import count_at,plain,total_torque
def timeline(p,dest=None):
    stream=Path(dest).open('x',encoding='utf8') if dest else None
    counts={};samples={'particle':0,'geometry':0};controls=[];motion_types={};missing_mass=[];has_rotation=False
    first=None;partial=[];unknown=[];full=[];n=0;shapes=set();missing=[]
    with h5py.File(folder(p)/'0.h5','r') as f:
        c=f['CreatorData/0']
        domain=dict(c['Domain' if 'Domain' in c else 'domain'].attrs)
        linear=any(domain.get('domain '+k+'Periodic',0) for k in 'xyz')
        if 'Domain' not in c and 'domain' in c and int(c.attrs['file version'])==1966091:
            old=c['domain'][()]
            linear=any(old['period'+k] for k in 'xyz')
        env=dict(dynamic_domain=bool(domain.get('dd enabled',0)),linear_periodic=linear,
            cylindrical=bool(domain.get('domian cpbc enable',0)),angle_deg=float(domain.get('domain cpbc angle',0)))
        for g in c['GeometryGroups'].values():
            for m in g.get('Kinematics',{}).values():
                if not dict(m.attrs).get('enabled',1):continue
                kind=text(m.attrs['type']);motion_types[kind]=motion_types.get(kind,0)+1
                if 'Rotation' in kind and 'Conveyor' not in kind:has_rotation=True
                if kind.endswith('Controller'):
                    label=str(g.attrs['unique id'])+'/'+text(m.attrs['name']);controls.append(label)
                    if not dict(g.attrs).get('mass',0)>0:missing_mass.append(label)
        for v in c['ParticleTypes'].values():
            default=0 if 'spheres' in v and len(v['spheres'])>0 else -1
            shapes.add({0:'multisphere',1:'polyhedral',2:'spherocylinder'}.get(int(dict(v.attrs).get('particle type',default)),'unknown'))
    for tm,t in frames(p,-1.,float('inf')):
        if first is None:first=tm
        ok=True
        if 'ParticleTypes' not in t or 'GeometryGroups' not in t:ok=False
        else:
            for v in t['ParticleTypes'].values():
                size=int(dict(v.attrs).get('size',-1))
                if size>0:
                    samples['particle']+=1
                    for native,label in [('ids','IDs'),('position','position'),('velocity','velocity'),('creation time','creationTime'),('angular velocity','angularVelocity.particle'),('scale','scale')]:
                        if native in v and len(v[native])==size:counts[label]=counts.get(label,0)+1
                if size<0 or (size>0 and ('ids' not in v or len(v['ids'])!=size)):ok=False
            for g in t['GeometryGroups'].values():
                if int(dict(g.attrs).get('size',0))<=0:continue
                samples['geometry']+=1
                if 'force torque' in g and g['force torque'].shape==(int(g.attrs['size']),7):
                    for name in ['geometry.force','geometry.torque']:counts[name]=counts.get(name,0)+1
                if 'global transform' in g and g['global transform'].shape==(4,4):counts['geometry.transform']=counts.get('geometry.transform',0)+1
                if 'centre of mass' in g.attrs:counts['CoM']=counts.get('CoM',0)+1
        if not ok:missing.append(n)
        flag=dict(t.attrs).get('full timestep')
        if flag is None:unknown.append(n)
        elif bool(flag) and ok:full.append(dict(frame=n,time_s=tm))
        else:partial.append(n)
        if stream:
            fields={}
            def record(name,obj):
                if isinstance(obj,h5py.Dataset):fields[name]=list(obj.shape)
            t.visititems(record)
            absent=[]
            for key,v in t.get('ParticleTypes',{}).items():
                size=int(dict(v.attrs).get('size',-1))
                if size>0:
                    for label in ['ids','position','velocity','scale','creation time','angular velocity']:
                        allowed=[(size,3)] if label in ('position','velocity','angular velocity') else [(size,),(size,1)]
                        if label not in v or v[label].shape not in allowed:absent.append(key+'/'+label)
                if size<0:absent.append(key+'/size')
            status='invalid' if not ok else 'unknown' if flag is None else 'full' if bool(flag) else 'partial'
            row=dict(frame=n,time_s=tm,state=status,full_flag=None if flag is None else bool(flag),fields=fields,
                missing_or_wrong_size=absent,restart='需原生复核' if status=='full' else '不可确认',
                geometry_sizes={k:int(dict(v.attrs).get('size',-1)) for k,v in t.get('GeometryGroups',{}).items()},
                particles={k:int(v.attrs['size']) if 'size' in v.attrs else None for k,v in t.get('ParticleTypes',{}).items()})
            stream.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n')
        n+=1
    if stream:stream.close()
    if not n:raise ValueError('缺少时间步')
    env.update(motion_types=motion_types,controls=controls[:100],missing_mass=missing_mass[:100],has_rotation=has_rotation,
        observed=dict(nonempty_object_frames=samples,field_counts=counts))
    return dict(env,frames=n,start_s=first,end_s=tm,shapes=sorted(shapes),full_count=len(full),last_complete=full[-1] if full else None,
        last_full=bool(full and full[-1]['frame']==n-1),partial_count=len(partial),partial=partial[:50],unknown_count=len(unknown),invalid=missing[:50])
PARTICLE={'position':'getPositions','velocity':'getVelocities','omega':'getAngularVelocities','scale':'getScales','created':'getCreationTimes','mass':'getMass',
          'volume':'getVolume','orientation':'getOrientation','force':'getForce','torque':'getTorque','external_force':'getExternalForce',
          'external_torque':'getExternalTorque','kinetic_energy':'getKineticEnergy'}
GEOMETRY={'force':'getForce','torque':'getTorque','pressure':'getPressure','triangle':'getTriangleIds'}
CONTACT={'type_ids':'getTypeIDs','vector1':'getContactVector1','vector2':'getContactVector2','tangential_overlap':'getTangentialOverlap','overlap_volume':'getOverlapVolume','physical_overlap':'getPhysicalNormalOverlap','sphere':'getSphereNumber','point':'getPositions','normal':'getContactNormal','overlap':'getNormalOverlap','normal_force':'getNormalForce','tangential_force':'getTangentialForce'}
COLLISION={'relative_velocity':'getRelativeVelocity','first_velocity':'getFirstVelocity','second_velocity':'getSecondVelocity','first_omega':'getFirstAngularVelocity','second_omega':'getSecondAngularVelocity','iterations':'getNumberIterations','total_normal':'getTotalNormalForce','total_tangential':'getTotalTangentialForce','point':'getPosition','start':'getStartTime','end':'getEndTimes','normal_energy':'getNormalEnergy','shear_energy':'getShearEnergy',
           'peak_normal':'getMaxNormalForce','peak_tangential':'getMaxTangentialForce'}
BOND={'type_ids':'getTypeIDs','normal_torque':'getNormalTorque','tangential_torque':'getTangentialTorque','sphere':'getSphereNumbers','state':'getState','break_time':'getBreakTime','point':'getPositions','normal_force':'getNormalForce','tangential_force':'getTangentialForce'}
def fields(p,dest,item='',mesh='',attribute=''):
    with Deck(str(p),mode='r',updateDeckVersion=False) as d:
        items=list(d.getContinuumItemNames())
        if not item:return dict(items=items)
        if item not in items:raise ValueError('该工程无此原生连续场')
        meshes=list(d.getContinuumMeshNames(item));attrs=list(d.getContinuumAttributeNames(item))
        result=dict(items=items,meshes=meshes,attributes=attrs,times=d.getContinuumTimesteps(item))
        if mesh or attribute:
            if mesh not in meshes or attribute not in attrs:raise ValueError('网格或属性不存在')
            data=np.asarray(d.getContinuumData(item,mesh,attribute))
            coords=np.asarray(d.getContinuumCoords(item,mesh));tri=np.asarray(d.getContinuumTriangleIndices(item,mesh))
            if any(x.dtype.hasobject for x in (data,coords,tri)):raise ValueError('连续场数据类型不支持')
            np.savez_compressed(dest,values=data,coords=coords,triangle_indices=tri)
            result.update(shape=data.shape,artifacts=[dest])
        return result
def query(p,spec,dest,array_mib=None):
    q=spec;kind=q['kind'];cols=q['columns'];issues=set();rows=0;selections=[];balance=[]
    def warn(key):issues.add(str(key)[:140])
    def vector(obj,name,count):
        try:
            x=np.asarray(getattr(obj,name)())
            if x.ndim==0 or len(x)!=count or not np.isfinite(x).all():raise ValueError()
            return x
        except Exception:warn(name);return None
    def add(row):
        nonlocal rows
        f.write(json.dumps(row,default=plain,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n');rows+=1
    with Deck(str(p),mode='r',updateDeckVersion=False) as d,Path(dest).open('x',encoding='utf8') as f:
        times=np.asarray(d.timestepValues,float)
        if not np.isfinite(times).all() or (np.diff(times)<=0).any():raise ValueError('非法时间轴')
        ix=[i for i,t in enumerate(times) if t>=q['start_s'] and (q['end_s'] is None or t<=q['end_s'])][::q['stride']]
        if q['frame'] is not None:ix=[q['frame']] if q['frame'] in ix else []
        if q['nearest_s'] is not None and ix:ix=[min(ix,key=lambda i:abs(times[i]-q['nearest_s']))]
        if not ix or len(ix)>5000:raise ValueError('时间窗无结果或超过 5000 帧')
        for i in ix:
            s=d.timestep[i];tm=float(times[i]);base=dict(frame=i,time_s=tm);selections.append(tm)
            if kind=='particle':
                if set(q['names'])-set(s.particleNames):raise ValueError('未找到粒型')
                if q['material'] and q['material'] not in s.materialNames:raise ValueError('未找到材料')
                try:removed=s.getRemovedParticles()
                except Exception:removed=None;warn('removed')
                counts={}
                for j,n in enumerate(s.geometryNames):
                    g=s.geometry[j]
                    try:
                        for name in g.getFactoryNames():counts[n+'/'+name]=g.getFactoryCreationCount(name)
                    except Exception:warn('factory counters')
                balance.append(dict(base,removed=removed,factory_counts=counts))
                for j,n in enumerate(s.particleNames):
                    if q['names'] and n not in q['names']:continue
                    a=s.particle[j];mat=a.getMaterial()
                    if q['material'] and q['material']!=mat:continue
                    count=count_at(s,j)
                    if count is None:raise ValueError('缺失颗粒数量字段 '+n)
                    if count==0:continue
                    if array_mib and count*(512+128*len(cols))>array_mib*2**20:
                        raise ValueError('粒子数组估计量超出分帧上限')
                    ids=vector(a,'getIds',count)
                    if ids is None or len(np.unique(ids))!=count:raise ValueError('缺失或重复 ID')
                    mask=np.isin(ids,q['ids']) if q['ids'] else np.ones(count,bool)
                    values={k:vector(a,PARTICLE[k],count) for k in cols}
                    if q['box_m'] or q['cylinder']:
                        xyz=values.get('position')
                        if xyz is None:xyz=vector(a,'getPositions',count)
                        if xyz is None:raise ValueError('空间筛选缺位置')
                        if q['box_m']:
                            lo,hi=q['box_m'];mask&=((xyz>=lo)&(xyz<hi)).all(axis=1)
                        if q['cylinder']:
                            cy=q['cylinder'];u=np.subtract(cy['end_m'],cy['start_m']);length=np.linalg.norm(u);u/=length
                            rel=xyz-cy['start_m'];z=rel@u
                            mask&=(z>=0)&(z<length)&(np.linalg.norm(rel-z[:,None]*u,axis=1)<cy['radius_m'])
                    for k in np.flatnonzero(mask):
                        add(dict(base,type=n,material=mat,id=int(ids[k]),**{key:(arr[k] if arr is not None else None) for key,arr in values.items()}))
            elif kind in ('geometry','load'):
                for n in q['names']:
                    if list(s.geometryNames).count(n)!=1:raise ValueError('找不到唯一几何 '+n)
                    g=s.geometry[list(s.geometryNames).index(n)]
                    if kind=='geometry':
                        ids=np.asarray(g.getTriangleIds()).reshape(-1)
                        if array_mib and len(ids)*(512+128*len(cols))>array_mib*2**20:raise ValueError('几何数组预算超限')
                        values={k:vector(g,GEOMETRY[k],len(ids)) for k in cols}
                        for j,num in enumerate(ids):
                            if not q['ids'] or int(num) in q['ids']:add(dict(base,name=n,id=int(num),**{k:(x[j] if x is not None else None) for k,x in values.items()}))
                        continue
                    row=dict(base,name=n)
                    for k,fn in [('center','getCoM'),('omega','getAngularVelocity'),('velocity','getVelocity'),('transform','getTransformMatrix')]:
                        try:
                            v=np.asarray(getattr(g,fn)(),float)
                            if v.shape!=((4,4) if k=='transform' else (3,)) or not np.isfinite(v).all():raise ValueError()
                            row[k]=v
                        except Exception:row[k]=None;warn(k)
                    try:
                        forces=np.asarray(g.getForce(),float);torques=np.asarray(g.getTorque(),float)
                        if forces.ndim!=2 or not len(forces) or forces.shape[1]!=3 or not np.isfinite(forces).all():raise ValueError()
                        row['force']=forces.sum(axis=0)
                        row['moment_c']=total_torque(forces,torques,g)
                    except Exception:row['moment_c']=None;warn('三角面力或矩或变换')
                    add(row)
            else:
                obj=s.bond if kind=='bond' else getattr(getattr(s,kind),q['scope'])
                schema={'bond':BOND,'contact':CONTACT,'collision':COLLISION}[kind]
                try:ids=np.asarray(obj.getIds())
                except Exception:warn(kind+'.ids');continue
                if not ids.size:continue
                if array_mib and len(ids)*(512+128*len(cols))>array_mib*2**20:raise ValueError('事件数组预算超限')
                vals={k:vector(obj,schema[k],len(ids)) for k in cols if k!='duration'}
                if 'duration' in cols:
                    a=vals.get('start') if 'start' in vals else vector(obj,schema['start'],len(ids))
                    b=vals.get('end') if 'end' in vals else vector(obj,schema['end'],len(ids))
                    vals['duration']=None
                    if a is not None and b is not None and b.shape==a.shape and np.all(b>=a):vals['duration']=b-a
                    else:warn('duration')
                for j,pair in enumerate(ids):
                    if q['ids'] and not np.isin(pair,q['ids']).any():continue
                    add(dict(base,ids=np.atleast_1d(pair).tolist(),**{k:(v[j] if v is not None else None) for k,v in vals.items()}))
    if not rows and kind!='particle':warn('无可读记录，不能证明物理量为零')
    return dict(frames=len(selections),times=selections,rows=rows,missing_fields=sorted(issues),balance=balance,actual_backend='EDEMpy 1.5')


def clearance(p,moving,fixed,axis,point,samples,dest,world=False):
    import struct
    axis=np.asarray(axis);origin=np.asarray(point);maxr=0.;parts=[]
    with h5py.File(folder(p)/'0.h5','r') as f,Path(dest).open('xb') as out:
        out.write(struct.pack('<6di',*point,*axis,samples))
        for key,g in f['CreatorData/0/GeometryGroups'].items():
            idx=int(g.attrs['unique id'])
            if idx not in moving+fixed:continue
            if int(g.attrs['geometry type'])!=1 or (not world and text(g.attrs['parent'])):raise ValueError('仅限无父节点实体')
            if not world and any(k in g and not np.allclose(g[k][()],np.eye(4),atol=1e-12) for k in ('user transform','simulation transform')):
                raise ValueError('已有非平凡变换，须先核对世界坐标')
            xyz=g['coords'][()];tri=g['triangle nodes'][()]
            if not len(tri) or tri.min()<0 or tri.max()>=len(xyz) or not np.isfinite(xyz).all():raise ValueError('非法网格')
            if world:
                mat=f['TimestepData/0/GeometryGroups'][key]['global transform'][()]
                if not np.allclose(mat[3],[0,0,0,1]) or not np.allclose(mat[:3,:3].T@mat[:3,:3],np.eye(3),atol=1e-8):raise ValueError('非法变换')
                xyz=xyz@mat[:3,:3].T+mat[:3,3]
            elif not np.allclose([xyz.min(axis=0),xyz.max(axis=0)],g['bounding box'][()],atol=1e-7):raise ValueError('世界坐标与包围盒不符')
            if idx in moving:maxr=max(maxr,float(np.linalg.norm(np.cross(xyz-origin,axis),axis=1).max()))
            out.write(struct.pack('<3i',int(idx in moving),idx,len(tri)));out.write(np.asarray(xyz[tri],'<f8').tobytes())
            parts.append(dict(id=idx,name=text(g.attrs['name']),triangles=len(tri),bounds_m=[xyz.min(axis=0).tolist(),xyz.max(axis=0).tolist()]))
    if sorted(v['id'] for v in parts)!=sorted(moving+fixed):raise ValueError('零件编号不存在或重复')
    return dict(parts=parts,max_radius_m=maxr)

def surface(p,dest,geometry,frame,loads):
    # 固定读取实际时刻的几何，拒绝未核实变换和索引异常。
    with Deck(str(p),mode='r',updateDeckVersion=False) as d:
        if frame<0 or frame>=int(d.numTimesteps):raise ValueError('帧号越界')
        s=d.timestep[frame]
        names=list(s.geometryNames)
        if names.count(geometry)!=1:raise ValueError('几何名称不存在或重名')
        g=s.geometry[names.index(geometry)]
        origin='EDEMpy.getCoords'
        try:
            model=g._Geometry__creatorData.geometry[g._Geometry__index]
            options=set(model.options)
            # 旧 CAD 文件的 options 可能属于另一几何。仅按初始命名唯一定位实际数据集。
            if frame==0 or g._Geometry__fileVersion<2621957:
                with h5py.File(folder(p)/'0.h5','r') as check:
                    groups=[entry for entry in check['CreatorData/0/GeometryGroups'].values()
                            if text(entry.attrs['name'])==geometry]
                    if len(groups)!=1:raise ValueError('无法唯一定位几何坐标')
                    options=set(groups[0].keys())
            available={'coords','imported coords'} & options
            if len(available)==1:
                # 1.5 的 Creator.getCoords 仅对 KeyError/ValueError 回退。
                # 仅在该对象的可选键确实不存在时适配；坐标与变换仍由 EDEMpy 计算。
                original=model.getProperty
                def optional(key,*args,**kwargs):
                    if key in ('coords','imported coords') and key not in available:raise KeyError(key)
                    return original(key,*args,**kwargs)
                model.getProperty=optional
                try:xyz=np.asarray(g.getCoords(),float)
                finally:del model.getProperty
                origin='EDEMpy.getCoords / 已核实 Creator 仅有 '+next(iter(available))
            else:xyz=np.asarray(g.getCoords(),float)
        except RuntimeError as e:
            if 'H5Oopen' not in str(e) or getattr(g,'_Geometry__fileVersion',0)<2621964:raise
            raw=np.asarray(g._Geometry__creatorData.geometry[g._Geometry__index].getProperty('coords'),float)
            matrix=np.asarray(g.getTransformMatrix(),float)
            if matrix.shape!=(4,4) or not np.allclose(matrix[3],[0,0,0,1]):raise ValueError('变换矩阵无效')
            xyz=(matrix@np.c_[raw,np.ones(len(raw))].T).T[:,:3]
            origin='EDEMpy 控制点及存盘齐次变换'
        ids=np.asarray(g.getTriangleIds()).reshape(-1)
        nodes=np.asarray(g.getTriangleNodes())
        if not 0<len(nodes)<=1800000 or nodes.shape!=(len(ids),3) or len(np.unique(ids))!=len(ids) or nodes.min()<0 or nodes.max()>=len(xyz):
            raise ValueError('三角面或索引不匹配')
        if xyz.ndim!=2 or xyz.shape[1]!=3 or not np.isfinite(xyz).all():raise ValueError('缺少三维坐标')
        data=dict(faces=xyz[nodes],ids=ids)
        if loads:
            force=np.asarray(g.getForce(),float);moment=np.asarray(g.getTorque(),float)
            if force.shape!=nodes.shape or moment.shape!=nodes.shape or not np.isfinite(force).all() or not np.isfinite(moment).all():
                raise ValueError('需逐三角面载荷，未保存力或矩')
            data.update(force=force,moment=moment)
        np.savez(dest,**data)
        return dict(geometry=geometry,frame=frame,time_s=float(d.timestepValues[frame]),triangles=len(nodes),origin=origin)


def tracks(p,ids,times,dest):
    # 仅从逐帧的 global transform 取姿态，不以 Creator 初始姿态补帧。
    with h5py.File(folder(p)/'0.h5','r') as f:
        groups=f['CreatorData/0/GeometryGroups']
        found=[(int(g.attrs['unique id']),k,text(g.attrs['name'])) for k,g in groups.items() if int(g.attrs['unique id']) in ids]
    if sorted(i for i,k,n in found)!=sorted(ids):raise ValueError('几何 ID 缺失或重复')
    selected={v:i for i,v in enumerate(times)}
    result=np.empty((len(times),len(ids),4,4));seen=set()
    for tm,t in frames(p,times[0],times[-1]):
        if tm not in selected:continue
        seen.add(tm)
        for i,k,n in found:
            g=t['GeometryGroups'][k]
            H=g['global transform'][()]
            if H.shape!=(4,4) or not np.isfinite(H).all() or not np.allclose(H[3],[0,0,0,1]) or not np.allclose(H[:3,:3].T@H[:3,:3],np.eye(3),atol=1e-8) or np.linalg.det(H[:3,:3])<0:
                raise ValueError('非刚体变换，不能作为随体坐标')
            result[selected[tm],ids.index(i)]=H
    if len(seen)!=len(times):raise ValueError('几何时间轴和颗粒时间轴不一致')
    np.save(dest,result,allow_pickle=False)
    return dict(names={str(i):n for i,k,n in found},frames=len(seen))


def bincheck(p,regions,at):
    from edempy.Binning import BoxBin,CylinderBin
    boxes=[]
    for r in regions:
        if r['box_m']:
            lo,hi=np.array(r['box_m'],float)
            boxes.append(BoxBin((lo+hi)*.5,*(hi-lo)))
        else:
            c=r['cylinder'];boxes.append(CylinderBin(c['start_m'],c['end_m'],c['radius_m']))
    found=[[] for b in boxes]
    with Deck(str(p),mode='r',updateDeckVersion=False) as d:
        i=list(d.timestepValues).index(at);s=d.timestep[i]
        for j,n in enumerate(s.particleNames):
            count=count_at(s,j)
            if count is None:raise ValueError('颗粒数量未核实')
            if not count:continue
            a=s.particle[j];pos=np.asarray(a.getPositions());ids=np.asarray(a.getIds()).reshape(-1)
            if len(pos)!=len(ids) or len(pos)!=count or not np.isfinite(pos).all():raise ValueError('位置和 ID 不完整')
            for k,b in enumerate(boxes):
                found[k].extend((n,int(v)) for v in b.getBinnedObjects(ids,pos))
    return dict(frame=i,time_s=at,counts=[len(v) for v in found],backend='EDEMpy.Binning',closed_boundary=True)
