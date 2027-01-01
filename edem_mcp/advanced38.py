"""EDEMpy 1.5 的受限写入与独立只读快照。仅初始帧。"""
import hashlib,math
import numpy as np
import h5py
from edempy import Deck,Version
from model38 import folder,audit,setup,text,vec

def scalar(a):
    if isinstance(a,bytes):return text(a)
    if isinstance(a,np.ndarray):return [scalar(v) for v in a.tolist()]
    if isinstance(a,np.generic):return scalar(a.item())
    if isinstance(a,(tuple,list)):return [scalar(v) for v in a]
    return a

def fields(obj):
    return {k:scalar(v) for k,v in obj.attrs.items()}

def snapshot(p):
    a=audit(p)
    a.update(small_meshes={},shapes={},chains={},packing={},kinematics={},rig={},work_functions={},instance_hashes={})
    with h5py.File(folder(p)/'0.h5','r') as f:
        c=f['CreatorData/0']
        a['work_functions']={text(x['name']):float(x['workFunction']) for x in c['Materials'][()]}
        a['periodic']={k:bool(c['Domain'].attrs['domain '+k+'Periodic']) for k in 'xyz'}
        a['dynamic_domain']=bool(dict(c['Domain'].attrs).get('dd enabled',False))
        a['cylindrical']=bool(dict(c['Domain'].attrs).get('domian cpbc enable',False))
        for key,pt in c['ParticleTypes'].items():
            x=fields(pt);n=x['name']
            if n in a['shapes']:raise ValueError('重复粒型 '+n)
            if 'spheres' in pt:
                x['spheres']=[dict(center_m=r['pos'].tolist(),radius_m=float(r['physicalRadius']),contact_m=float(r['contactRadius'])) for r in pt['spheres'][()]]
            if 'coords' in pt:
                coords=pt['coords'][()]
                x['extent_m']=np.ptp(coords,axis=0).tolist()
                tri=pt['triangle nodes'][()]
                if tri.ndim==2 and tri.shape[1]==3 and tri.dtype.kind in 'iu' and len(tri) and tri.min()>=0 and tri.max()<len(coords):
                    x['mesh_volume_m3']=float(abs(np.linalg.det(coords[tri]-coords.mean(axis=0)).sum()/6))
                x['vertices']=len(coords);x['faces']=len(pt['triangle nodes'])
                x['mesh_digest']=hashlib.sha256(coords.tobytes()+pt['triangle nodes'][()].tobytes()).hexdigest()
            if n in c.get('SizeDistributions',{}):
                v=c['SizeDistributions'][n]
                x['distribution']=fields(v)
                if 'data' in v:x['distribution']['rows']=scalar(v['data'][()])
            a['shapes'][n]=x
            g=f['TimestepData/0/ParticleTypes'][key] if key in f['TimestepData/0/ParticleTypes'].keys() else None
            if g is not None:
                a['instance_hashes'][n]={k:hashlib.sha256(g[k][()].tobytes()).hexdigest() for k in
                    ('ids','orientation','scale','velocity','angular velocity','position') if k in g}
        for k,g in c['PhysicsModels'].items():
            chain=[]
            for name in g['order'][()]:
                name=text(name)
                if name not in g:raise ValueError('模型引用丢失 '+name)
                model=g[name]
                params={}
                for field,node in model.items():
                    if not isinstance(node,h5py.Dataset) or node.size>100000:raise ValueError('模型含未识别子结构，保留原始链 '+name)
                    params[field]=dict(columns=list(node.dtype.names or []),rows=scalar(node[()]))
                chain.append(dict(name=name,attrs=fields(model),params=params))
            a['chains'][k]=chain
        for idx,g in c['GeometryGroups'].items():
            n=text(g.attrs['name'])
            attrs=fields(g)
            t=f['TimestepData/0/GeometryGroups'][idx]
            mesh=hashlib.sha256()
            for k in ('coords','triangle nodes','triangle ids','vertex ids'):
                if k in g:mesh.update(g[k][()].tobytes())
            a['rig'][str(attrs['unique id'])]=dict(name=n,mass_kg=attrs.get('mass'),center_m=attrs.get('centre of mass'),
                 user_transform=scalar(g['user transform'][()]) if 'user transform' in g else None,
                 simulation_transform=scalar(t['simulation transform'][()]) if 'simulation transform' in t else None,
                 parent=attrs.get('parent',''),inherit_rotation=attrs.get('inherit rotation'),mesh_sha256=mesh.hexdigest(),
                 inertia=scalar(g['moment of inertia'][()]) if 'moment of inertia' in g else [],
                 transform=scalar(t['global transform'][()]) if 'global transform' in t else None)
            if 'coords' in g and len(g['coords']) and 'global transform' in t:
                h=t['global transform'][()]
                xyz=g['coords'][()]@h[:3,:3].T+h[:3,3]
                if len(xyz)<=256:
                    a['small_meshes'][str(attrs['unique id'])]=xyz.tolist()
                a.setdefault('vertex_bounds',{})[str(attrs['unique id'])]=[xyz.min(0).tolist(),xyz.max(0).tolist()]
            if 'volume packing' in g:
                v=g['volume packing']
                a['packing'][n]=dict(settings=fields(v),materials=fields(v['bulk materials']))
            for j in sorted(g.get('Kinematics',{}),key=int):
                v=g['Kinematics'][j];x=fields(v)
                if 'local transform' in v:x['local transform']=scalar(v['local transform'][()])
                for k in ('start point','end point','point of action','first axis','second axis','initial velocity','initial angular velocity','ang velocity delta','velocity delta','displacement'):
                    if k in v:x[k]=vec(v[k])
                label=str(g.attrs['unique id'])+'/'+x['name']
                if label in a['kinematics']:raise ValueError('同一几何运动重名')
                a['kinematics'][label]=x
    return a

def recipe(p,spec):
    if p.parent.parent.name!='staging' or Version.getFileVersion(str(p))!=Version.MAXIMUM_VERSION:raise ValueError('要求当前格式暂存副本')
    with Deck(str(p),mode='r',updateDeckVersion=False) as d:
        if d.numTimesteps!=1 or d.timestepValues[0]!=0:raise ValueError('要求初始帧')
    # 1.5 重新保存已有随机线速度时可能交换 min/max。原值来自只读 audit，绝不排序纠错。
    ranges={f['name']:f['velocity_range_m_s'] for f in audit(p)['factories'] if 'velocity_range_m_s' in f}
    def preserve(deck):
        for n,pair in ranges.items():
            if len(pair)!=2 or not pair[0]<pair[1]:raise ValueError('原工厂随机速度范围异常 '+n)
            deck.setFactoryRandomVelocity(n,*pair)
    if spec['base']:setup(p,spec['base'])
    names={x['id']:x['name'] for x in audit(p)['parts']}
    derived={x['name']:copy_mesh(p,x) for x in spec.get('geometry_copies',[])}
    with Deck(str(p),mode='w',updateDeckVersion=False) as d:
        preserve(d)
        for x in spec['particles']:
            n=x['name'];mat=x['material'];shape=x['shape']
            if shape=='multisphere':
                d.createMultisphereParticleType(mat,n)
                for j in (2,1):d.deleteSphere(n,j)
                for j,b in enumerate(x['spheres']):
                    r=b['radius_m'];rc=b['contact_m'] or r
                    if j:d.addSphere(n,b['center_m'],r,rc)
                    else:
                        d.setMultisphereSpherePosition(n,j,b['center_m'])
                        d.setMultispherePhysicalRadius(n,j,r)
                        d.setMultisphereContactRadius(n,j,rc)
            elif shape=='spherocylinder':
                d.createSpherocylinderParticleType(mat,n,x['length_m'],x['radius_m'],x['contact_m'] or x['radius_m'])
            elif shape=='custom':
                d.createCustomPolyhedralParticleType(mat,n,np.asarray(x['vertices_m'],float),np.asarray(x['triangles'],np.int32))
            elif shape=='cuboid':
                d.createPolyhedralParticleType(mat,n,'cuboid')
                d.setPolyhedralCuboidDefinition(n,*x['size_m'])
            elif shape in ('prism','pyramid'):
                d.createPolyhedralParticleType(mat,n,shape)
                if shape=='prism':d.setPolyhedralPrismDefinition(n,x['length_m'],x['radius_m'],x['sides'])
                else:d.setPolyhedralPyramidDefinition(n,x['height_m'],x['radius_m'])
            else:raise ValueError('未识别粒形')
            manual=x.get('manual')
            d.setAutoCalculateParticleProperties(n,not manual)
            if manual:
                d.setParticleTypeVolume(n,manual['volume_m3'])
                d.setParticleTypeMass(n,manual['mass_kg'])
                d.setParticleTypeMoI(n,manual['inertia_kg_m2'])
        for x in spec['distributions']:
            d.setParticleUserDefinedSizeDistribution(x['particle'],np.array(x['scales'],float),np.array(x['mass_pct'],float),x['basis']=='radius')
        for x in spec.get('geometry_copies',[]):
            d.createGeometry(x['name'],x['material'],*derived[x['name']],geometry_type=x['kind'])
        for x in spec['boxes']+spec.get('contours',[]):
            if x['name'] in spec.get('outlines',{}):
                shape=spec['outlines'][x['name']]
                d.createGeometry(x['name'],x.get('material',''),np.asarray(shape['vertices'],float),np.asarray(shape['faces'],np.int32),shape['kind'])
                continue
            w,l,h=x['size_m']
            d.createBoxGeometry(x['name'],x['material'],centre=x['center_m'],width=w,length=l,height=h,geometry_type=x['kind'])
        for x in spec['inlets']:
            c,u,v=(np.asarray(x[k],float) for k in ('center_m','half_u_m','half_v_m'))
            d.createGeometry(x['name'],'',np.array([c-u-v,c+u-v,c+u+v,c-u+v]),np.array([[0,1,2],[0,2,3]],np.int32),'Virtual')
        for x in spec.get('factory_edits',[]):
            n=x['name']
            if x.get('unlimited'):d.setFactoryIsUnlimitedCreation(n)
            elif x.get('total_count') is not None:d.setFactoryTotalNumber(n,x['total_count'])
            elif x.get('total_mass_kg') is not None:d.setFactoryTotalMass(n,x['total_mass_kg'])
            if x['start_s'] is not None:d.setFactoryStartTime(n,x['start_s'])
            if x['rate_per_s'] is not None:
                fn=d.setFactoryTargetMass if x['mass_rate'] else d.setFactoryTargetNumber
                fn(n,x['rate_per_s'])
            if x['velocity_m_s'] is not None:
                d.setFactoryVelocityType(n,'fixed');d.setFactoryFixedVelocity(n,x['velocity_m_s'])
                ranges.pop(n,None)
            elif x.get('velocity_range_m_s'):
                ranges[n]=x['velocity_range_m_s']
                d.setFactoryVelocityType(n,'random');d.setFactoryRandomVelocity(n,*ranges[n])
            if x['omega_rad_s'] is not None:
                d.setFactoryAngVelType(n,'fixed');d.setFactoryFixedAngVel(n,x['omega_rad_s'])
            elif x.get('omega_range_rad_s'):
                d.setFactoryAngVelType(n,'random');d.setFactoryRandomAngVel(n,*x['omega_range_rad_s'])
            if x.get('orientation') is not None:
                d.setFactoryOrientationType(n,'fixed');d.setFactoryFixedOrientation(n,x['orientation'])
            elif x.get('random_orientation'):d.setFactoryOrientationType(n,'random')
        for x in spec['factories']:
            mass=x['basis']=='mass'
            d.createFactory(x['geometry'],x['name'],x['material'],start_time=x['start_s'],fixed_velocity=x['velocity_m_s'],
                  velocity='random' if x.get('velocity_range_m_s') else 'fixed',random_velocity=x.get('velocity_range_m_s'),
                  ang_vel='random' if x.get('omega_range_rad_s') else 'fixed',random_ang_vel=x.get('omega_range_rad_s'),fixed_ang_vel=x.get('omega_rad_s'),
                  orientation='fixed' if x.get('orientation') else 'random',fixed_orientation=x.get('orientation'),
                  is_unlimited_creation=x.get('unlimited',False),creation_rate=x['rate_per_s'],is_mass_creation=mass,is_mass_generation=mass,
                  **({} if x.get('unlimited') else dict(total_to_create=x['total'])))
        for x in spec['packing']:
            d.createVolumePacking(x['geometry'],x['start_s'],100*x['solid_fraction'],x['material_pct'])
            geom=x['geometry']
            for k,fn in [('remove_iteration_pct','RemoveParticlesIteration'),('overlap_pct','RemoveParticlesOverlap'),('shrink','ShrinkOverlappingParticles')]:
                if x.get(k) is not None:getattr(d,'setVolumePacking'+fn)(geom,x[k])
            if x.get('environment') or x.get('envelope_m'):d.setVolumePackingCustomEnvSettings(geom,True)
            for k,v in x.get('environment',{}).items():getattr(d,'setVolumePackingPeriodic'+k.upper())(geom,v)
            if x.get('envelope_m'):
                d.setVolumePackingCustomDomain(geom,True)
                d.setVolumePackingMinimumExtent(geom,x['envelope_m'][0])
                d.setVolumePackingMaximumExtent(geom,x['envelope_m'][1])
            if x['iterations'] is not None:d.setVolumePackingMaxNumberIterations(x['geometry'],x['iterations'])
        for k,v in spec['periodic'].items():getattr(d,'setDomainPeriodic'+k.upper())(v)
        for key,pose in spec.get('placement',{}).items():
            d.setGeometryTransform(names[int(key)],np.asarray(pose['user_transform'],float))
        for key in spec['program']['delete']:
            i,n=key.split('/',1)
            d.deleteKinematic(names[int(i)],n)
        for x in spec['program']['create']:
            if names[x['id']]!=x['geometry']:raise ValueError('几何名称改变')
            if d.createKinematic(x['geometry'],x['name'],x['kind'],**x['args'])!=x['name']:raise ValueError('运动名称未按请求保存')
        for x in spec['instances']:
            args={k:np.asarray(x[k],float) for k in ('velocities','ang_velocities','orientations','scales') if x[k] is not None}
            d.createParticles(x['particle'],np.asarray(x['positions'],float),**args)
    ranges.update({x['name']:x['velocity_range_m_s'] for x in spec['factories'] if x.get('velocity_range_m_s')})
    if spec['chains']:
        previous=snapshot(p)['chains']
        with Deck(str(p),mode='w',updateDeckVersion=False) as d:
            preserve(d)
            for group,models in spec['chains'].items():
                suffix={'SurfaceSurface':'SurfSurf','SurfaceGeometry':'SurfGeom','ExternalForces':'ExternalForce'}[group]
                delete=getattr(d,'deletePhysicsModel'+suffix)
                create=getattr(d,'createPhysicsModel'+suffix)
                for row in reversed(previous[group]):delete(row['name'])
                for model in models:
                    data={}
                    if model['attrs']:data['attrs']=model['attrs']
                    for field,(cols,rows) in model['tables'].items():
                        width=512 if model['name']=='Edinburgh Elasto-Plastic Adhesion' or field in ('yields','geometry data') or cols[0]=='key' else 256
                        dtype=[(k,'S'+str(width) if k in ('name','name1','name2','key') else '<f8') for k in cols]
                        data[field]=np.array([tuple(v.encode('utf8') if isinstance(v,str) else v for v in row) for row in rows],dtype=dtype)
                    create(model['name'],data or None)
    if spec.get('custom'):
        with Deck(str(p),mode='w',updateDeckVersion=False) as d:
            preserve(d)
            systems=managers(d)
            for row in spec['custom']:
                systems[row['scope']].createCustomProperty(row['name'],row['initial'])
    return dict(saved=True)

def managers(d):
    return dict(particle=d.particleCustomProperties,geometry=d.geometryCustomProperties,simulation=d.simulationCustomProperties,
                surfSurf=d.contactCustomProperties.surfSurf,surfGeom=d.contactCustomProperties.surfGeom)

def custom(p,scope='',name='',frame=0,object_name='',dest=None):
    with Deck(str(p),mode='r',updateDeckVersion=False) as d:
        if frame>=d.numTimesteps or frame<0:raise ValueError('自定义属性帧号越界')
        s=d.timestep[frame];systems=managers(d)
        metadata={}
        for k,manager in systems.items():
            if scope and scope!=k:continue
            rows={}
            for label in manager.customPropertyNames:
                item=manager.propertyMetaData[label]
                rows[label]=dict(index=int(item.getIndex()),components=int(item.getNumberOfElements()),
                   initial=np.asarray(item.getInitialValues(),float).reshape(-1).tolist(),unit=None)
            metadata[k]=rows
        result=dict(metadata=metadata,frame=frame,time_s=d.timestepValues[frame],actual_backend='EDEMpy CustomProperties')
        if name:
            if scope not in metadata or name not in metadata[scope]:raise ValueError('找不到指定作用域和属性')
            obj=systems[scope]
            if scope in ('particle','geometry'):
                labels=list(s.particleNames if scope=='particle' else s.geometryNames)
                if labels.count(object_name)!=1:raise ValueError('需要唯一的粒型或几何名称')
                values=obj.getData(name,frame,labels.index(object_name))
            elif scope=='simulation' and frame==0:
                result.update(missing_fields=['simulation.data at t=0'],warnings=['仿真属性在初始帧仅有默认定义，未推算实测值。'])
                return result
            else:values=obj.getData(name,frame)
            if values is None:raise ValueError('未记录此属性')
            a=np.asarray(values,float)
            count=metadata[scope][name]['components']
            if a.size%count or not np.isfinite(a).all():raise ValueError('自定义属性长度或数值无效')
            a=a.reshape(-1,count)
            np.savetxt(dest,a,delimiter=',',header=','.join('component_'+str(j) for j in range(count)),comments='')
            result.update(rows=len(a),preview=a[:10].tolist(),artifacts=[str(dest)])
        return result


def copy_mesh(p,x):
    # 仅取世界面片，复制不带走控制器、工厂、树关系及计算结果。
    coords=[];faces=[];count=0
    with h5py.File(folder(p)/'0.h5','r') as f:
        src={int(g.attrs['unique id']):(k,g) for k,g in f['CreatorData/0/GeometryGroups'].items()}
        for i in x['ids']:
            k,g=src[i];H=f['TimestepData/0/GeometryGroups'][k]['global transform'][()]
            v=g['coords'][()];tri=g['triangle nodes'][()]
            if not len(tri) or tri.min()<0 or tri.max()>=len(v):raise ValueError('原几何索引无效')
            if not np.allclose(H[3],[0,0,0,1]) or not np.allclose(H[:3,:3].T@H[:3,:3],np.eye(3)) or np.linalg.det(H[:3,:3])<=0:raise ValueError('原世界姿态需为刚体变换')
            coords.append(v@H[:3,:3].T+H[:3,3]);faces.append(tri.astype(np.int64)+count);count+=len(v)
    u=np.asarray(x['axis']);a,b,c=u
    K=np.array([[0,-c,b],[c,0,-a],[-b,a,0]])
    t=math.radians(x['angle_deg'])
    R=np.eye(3)+math.sin(t)*K+(1-math.cos(t))*(K@K)
    v=(np.vstack(coords)-x['pivot_m'])*x['scale']@R.T+x['pivot_m']+x['translate_m']
    if not np.isfinite(v).all() or np.abs(v).max()>1e6:raise ValueError('变换后几何坐标无效')
    return v,np.vstack(faces).astype(np.int32)

def mesh_stamp(v,tri):
    # 按点序和面序分别核对，保留法向绕序，不比较重分配的节点 ID。
    h=hashlib.sha256()
    for i in range(0,len(tri),10000):
        h.update(np.rint(v[tri[i:i+10000]]*1e10).astype('<i8').tobytes())
    return dict(triangles=len(tri),face_hash=h.hexdigest(),bounds_m=[v.min(0).tolist(),v.max(0).tolist()])

def meshes(p,requests=None,names=None):
    if requests:return {x['name']:mesh_stamp(*copy_mesh(p,x)) for x in requests}
    out={}
    with h5py.File(folder(p)/'0.h5','r') as f:
        for k,g in f['CreatorData/0/GeometryGroups'].items():
            n=text(g.attrs['name'])
            if n in names:
                H=f['TimestepData/0/GeometryGroups'][k]['global transform'][()]
                out[n]=mesh_stamp(g['coords'][()]@H[:3,:3].T+H[:3,3],g['triangle nodes'][()])
    return out
