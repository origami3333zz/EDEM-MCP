"""Isolated EDEM 2024 worker. Python 3.8 only. No protocol on stdout."""
import json, os, sys, re
from pathlib import Path
def configure_legacy_reader():
    """Limit the optional-key adapter to this disposable Python 3.8 process."""
    class OptionalKeys(h5py.File):
        def __getitem__(self,key):
            if isinstance(key,str):
                k=key.strip('/')
                if (re.fullmatch(r'TimestepData/\d+/ParticleTypes/\d+/CustomProperties',k)
                        or (re.fullmatch(r'CreatorData/\d+/Domain',k) and k[:-6]+'domain' in self)):
                    if k not in self:
                        adapters.add(k.rsplit('/',1)[-1])
                        raise KeyError(k)  # Deck's own legacy branch
            return super().__getitem__(key)
    for name in ('edempy.timestep.ParticleType','edempy.creatorData.Domain'):
        mod=sys.modules.get(name)
        if mod is not None and mod.h5py_File is h5py.File:
            mod.h5py_File=OptionalKeys
    # EDEMpy 1.5 probes an absent per-timestep ParticleTypes/<id> object in
    # getNumParticles(). HDF5 prints a full H5Oopen stack before EDEMpy catches
    # the KeyError and returns zero. Use group keys in this isolated process.
    import importlib
    mod=importlib.import_module('edempy.timestep.ParticleType')
    def quiet_num_particles(self):
        key=self._ParticleType__particlePath.strip('/')
        parent,leaf=key.rsplit('/',1) if '/' in key else ('',key)
        if not parent:return 0
        with h5py.File(self._ParticleType__fname,'r') as f:
            if parent not in f:return 0
            group=f[parent]
            if leaf not in group.keys():return 0
            node=group[leaf]
            return int(node.attrs['size'])
    mod.ParticleType.getNumParticles=quiet_num_particles

adapters=set()

def count_at(step,index):
    """Read particle counts from saved HDF5 without EDEMpy's noisy missing-group probe."""
    obj=step.particle[index]
    if not hasattr(obj,'_ParticleType__particlePath'):return None
    key=obj._ParticleType__particlePath.strip('/')
    parent,leaf=key.rsplit('/',1) if '/' in key else ('',key)
    with h5py.File(obj._ParticleType__fname,'r') as h:
        if not parent or parent not in h:return None
        group=h[parent]
        if leaf not in group.keys():
            # EDEM omits a particle-type child when the saved timestep has zero of that type.
            return 0
        node=group[leaf]
        if 'size' not in node.attrs:return None
        count=int(node.attrs['size'])
        if count<0:return None
        if 'ids' in node and len(node['ids'])!=count:return None
        if count and 'ids' not in node:return None
        return count

def plain(x):
    if type(x) in (int,float,bool,str):return x
    if isinstance(x,bytes):return x.decode('utf8','replace')
    if isinstance(x,np.ndarray):return x.tolist()
    if isinstance(x,np.generic):return plain(x.item())
    raise TypeError(str(type(x)))
def pairs(keys,vals):
    if len(keys)!=len(vals) or len(set(keys))!=len(keys):raise ValueError('ambiguous names or value count: '+repr(keys))
    return dict(zip(keys,vals))
def legacy(p,reason):
    # Only a single initial snapshot with a known 2024-readable HDF5 layout.
    folder=p.parent/(p.stem+'_data')
    if len(list(folder.glob('*.h5')))!=1: raise ValueError(reason)
    with h5py.File(folder/'0.h5','r') as h:
        c=h['CreatorData/0'];t=h['TimestepData/0'];tm=float(t.attrs['time'])
        mats=c['Materials'][:];inter=c['Interactions'][:]
        geom=[];factories=[];parts=[]
        for g in c['GeometryGroups'].values():
            name=plain(g.attrs['name']);geom.append(name)
            for n,f in g.get('Factories',{}).items():
                factories.append(dict(geometry=name,name=n,creation_time_s=f.attrs.get('creation time')))
        for i,a in c['ParticleTypes'].items():
            rows=t['ParticleTypes'][i] if i in t['ParticleTypes'] else None
            parts.append(dict(name=plain(a.attrs['name']),material=plain(a.attrs['material name']),
                              count=len(rows['ids']) if rows is not None and 'ids' in rows else None))
        return dict(reader='h5py-read-only',warnings=[reason,'旧格式只读，缺少粒子 ids 时数量未知。模型按存储组列出，未核实启用顺序。'],
            frames=1,start_s=tm,end_s=tm,gravity=c.attrs['gravity'],particles=parts,geometries=geom,factories=factories,
            models={k:[n for n in v if n!='order'] for k,v in c['PhysicsModels'].items()},
            density=pairs([plain(v) for v in mats['name']],mats['density']),
            **{k:pairs([plain(v) for v in inter['key']],inter[col]) for k,col in
               [('static_friction','staticFriction'),('rolling_friction','rollingFriction'),('restitution','restitution')]})
def inspect(p):
    ver=int(Version.getFileVersion(str(p)))
    if ver>Version.MAXIMUM_VERSION:raise ValueError('newer unsupported deck')
    try:
        with Deck(str(p),mode='r',updateDeckVersion=False) as d:
            s=d.timestep[d.numTimesteps-1];errors=[]
            def field(label,fn):
                try:return fn()
                except Exception as e:errors.append(label+': '+str(e));return None
            particles=[];factories=[]
            for i,n in enumerate(s.particleNames):
                a=s.particle[i]
                num=field(n,lambda:count_at(s,i))
                if num is None:errors.append(n+' 颗粒组或数量缺失，保留空值')
                particles.append(dict(name=n,count=num,material=field(n,a.getMaterial),
                    mass_kg=field(n,a.getRawMass),inertia_kg_m2=field(n,a.getRawInertia),
                    auto_properties=field(n,lambda:d.getAutoCalculateParticleProperties(n))))
            for i,n in enumerate(s.geometryNames):
                g=s.geometry[i]
                for fn in field(n,g.getFactoryNames) or []:
                    factories.append(dict(geometry=n,name=fn,start_s=field(fn,lambda:g.getFactoryStartTime(fn))))
            if not np.isfinite(d.timestepValues).all() or np.any(np.diff(d.timestepValues)<=0):
                raise ValueError('invalid saved times')
            obj=dict(reader='EDEMpy',frames=d.numTimesteps,start_s=d.timestepValues[0],end_s=d.timestepValues[-1],
                particles=particles,geometries=s.geometryNames,factories=factories,warnings=errors,
                models={k:field(k,getattr(s.physics,k).getContactChain) for k in ['surfSurf','surfGeom','externalForce']},
                gravity=s.getGravity(),density=pairs(s.materialNames,s.materials.getDensity()),
                poisson=pairs(s.materialNames,s.materials.getPoissonRatio()),shear_pa=pairs(s.materialNames,s.materials.getShearModulus()),
                static_friction=pairs(s.interactionPairs,s.interactions.getStaticFriction()),
                restitution=pairs(s.interactionPairs,s.interactions.getRestitution()),
                rolling_friction=pairs(s.interactionPairs,s.interactions.getRollingFriction()))
    except RuntimeError as e:
        if 'H5Oopen' not in str(e):raise
        obj=legacy(p,str(e))
    obj.update(file_version=ver,max_version=int(Version.MAXIMUM_VERSION),source='saved deck, last frame, SI')
    return obj

def patch(p,changes,upgrade):
    if p.parent.parent.name!='staging' or p.is_symlink() or p.stat().st_nlink!=1:
        raise ValueError('isolated copy required')
    with Deck(str(p),mode='w',updateDeckVersion=upgrade) as deck:
        methods={'static_friction':deck.setInteractionStaticFriction,
                 'rolling_friction':deck.setInteractionRollingFriction,
                 'restitution':deck.setInteractionRestitution}
        for c in changes:
            key=c['field'];n=c['target'];v=c['new']
            if key=='gravity':deck.setGravity(v)
            elif key=='factory_start_s':deck.setFactoryStartTime(n,v)
            elif key=='density':deck.setMaterialDensity(n,v)
            elif key=='shear_pa':deck.setMaterialShearModulus(n,v)
            elif key=='poisson':deck.setMaterialPoisson(n,v)
            else:methods[key](*n.split('~'),v)
    return {'saved':True}


def total_torque(forces,torques,geom):
    if torques.shape!=forces.shape or not np.isfinite(torques).all():raise ValueError('missing torque')
    # The shift term vanishes exactly for zero forces even with missing CAD vertices.
    if not np.any(forces):return torques.sum(axis=0)
    nodes=np.asarray(geom.getTriangleNodes())
    try:xyz=np.asarray(geom.getCoords(),float)
    except RuntimeError as e:
        if 'H5Oopen' not in str(e) or getattr(geom,'_Geometry__fileVersion',0)<2621964:raise
        # EDEMpy 1.5 probes optional imported coords, missing in several built-in meshes.
        # Select the stored vertices and apply the exact same global homogeneous transform.
        creator=geom._Geometry__creatorData.geometry[geom._Geometry__index]
        local=np.asarray(creator.getProperty('coords'),float)
        xyz=(geom.getTransformMatrix()@np.c_[local,np.ones(len(local))].T).T[:,:3]
    center=np.asarray(geom.getCoM(),float)
    if nodes.shape!=forces.shape or np.min(nodes)<0 or np.max(nodes)>=len(xyz) or center.shape!=(3,):
        raise ValueError('invalid triangle mesh or centre of mass')
    arms=xyz[nodes].mean(axis=1)-center
    return (torques+np.cross(arms,forces)).sum(axis=0)
def series(p,start,end,stride,particle,geometry,allow_initial):
    rows=[];warn=[];shapes=set()
    with Deck(str(p),mode='r',updateDeckVersion=False) as d:
        if d.numTimesteps==1 and d.timestepValues[0]==0:
            if not allow_initial:raise ValueError('only t=0; explicitly allow_initial to inspect a snapshot')
            warn.append('仅真实初始帧，不代表求解结果或时间序列。')
        if not np.isfinite(d.timestepValues).all() or np.any(np.diff(d.timestepValues)<=0):
            raise ValueError('invalid saved times')
        indices=[i for i,t in enumerate(d.timestepValues) if start<=t<=end][::stride]
        if not indices or len(indices)>5000:raise ValueError('empty selection or >5000 frames, narrow window')
        for i in indices:
            t=d.timestepValues[i];s=d.timestep[i]
            part=[(j,n) for j,n in enumerate(s.particleNames) if particle is None or particle==n]
            if particle is not None and len(part)!=1:raise ValueError('unknown/ambiguous particle: '+str(s.particleNames[:25]))
            count=0;speed=0
            for j,n in part:
                obj=s.particle[j];num=count_at(s,j)
                if num is None:
                    warn.append('unknown particle count '+str(t)+' '+n)
                    count=None;speed=None
                    break
                count+=num
                if num and speed is not None:
                    try:
                        vel=np.asarray(obj.getVelocities(),float)
                        if vel.shape!=(num,3) or not np.isfinite(vel).all():raise ValueError('missing velocity')
                        speed+=float(np.linalg.norm(vel,axis=1).sum())
                        if not np.isfinite(speed):raise ValueError('nonfinite speed')
                    except Exception as e:warn.append('velocity '+str(t)+' '+str(e));speed=None
            row=dict(time_s=t,particle_count=count,mean_speed_m_s=speed/count if count and speed is not None else None)
            if geometry is not None:
                if list(s.geometryNames).count(geometry)!=1:raise ValueError('unknown/ambiguous geometry: '+str(s.geometryNames[:25]))
                g=s.geometry[list(s.geometryNames).index(geometry)]
                for key in ['Fx_N','Fy_N','Fz_N','Tx_Nm','Ty_Nm','Tz_Nm']:row[key]=None
                try:
                    force=np.asarray(g.getForce(),float)
                    if force.ndim!=2 or force.shape[1]!=3 or not len(force) or not np.isfinite(force).all():
                        raise ValueError('missing triangle forces')
                    resultant=force.sum(axis=0)
                    if not np.isfinite(resultant).all():raise ValueError('nonfinite resultant')
                    row.update(zip(['Fx_N','Fy_N','Fz_N'],resultant))
                    torque=np.asarray(g.getTorque(),float)
                    shapes.add(str((force.shape,torque.shape)))
                    moment=total_torque(force,torque,g)
                    if not np.isfinite(moment).all():raise ValueError('missing moment')
                    row.update(zip(['Tx_Nm','Ty_Nm','Tz_Nm'],moment))
                except Exception as e:warn.append('geometry '+str(t)+' '+str(e))
            rows.append(row)
        if any(r['particle_count']==0 for r in rows):warn.append('无颗粒时平均速率未定义。')
        return dict(rows=rows,shapes=sorted(shapes)[:10],warnings=warn[:15],warning_count=len(warn),
                    frame_count=d.numTimesteps,version=int(Version.getFileVersion(str(p))))


def metadata_refs(obj,flags):
    """Read only live string fields, not unused HDF5 blocks or packed triangle indices."""
    # Avoid retaining the h5py object in a recursive closure during File.close().
    label=obj.name[:120]
    def scan(value):
        arr=np.asarray(value)
        if arr.dtype.names:
            for name in arr.dtype.names:scan(arr[name])
        elif arr.dtype.kind in 'OSU':
            for item in arr.flat:
                if not isinstance(item,(bytes,str)):continue
                text=plain(item) if isinstance(item,bytes) else item
                if re.search(r'(?i)(?:\b[a-z]:[\\/]|\\\\[\w.-]+\\|\.\.[\\/]|\.(?:dll|so|csv|bat|exe|py|stl|txt|tcl|stp|step|xlsx|h5|dem)\b)',text):
                    flags.add('external path or plugin in '+label)
                    break
    for name,v in obj.attrs.items():
        if name.lower() not in ('svn path','description','title'):scan(v)
    if isinstance(obj,h5py.Dataset) and obj.dtype.kind in 'OSUV':
        if obj.nbytes>16*1024**2:flags.add('oversize metadata: '+obj.name[:100])
        else:scan(obj[()])

def guard(p):
    # Inspect link metadata before Deck loads referenced groups. This worker never follows external storage.
    flags=set()
    for f in [p]+list((p.parent/(p.stem+'_data')).glob('*.h5')):
        with h5py.File(f,'r') as h:
            seen=set()
            def walk(g):
                addr=h5py.h5o.get_info(g.id).addr
                if addr in seen:return
                seen.add(addr)
                metadata_refs(g,flags)
                for name in g:
                    if not isinstance(g.get(name,getlink=True),h5py.HardLink):
                        raise ValueError('linked HDF5 object rejected')
                    child=g[name]
                    if isinstance(child,h5py.Group):walk(child)
                    elif isinstance(child,h5py.Dataset) and (child.is_virtual or child.external):
                        raise ValueError('external dataset rejected')
                    elif isinstance(child,h5py.Dataset):metadata_refs(child,flags)
            walk(h)
            if f==p and int(h.attrs['current file version'])>int(Version.MAXIMUM_VERSION):
                raise ValueError('newer unsupported deck')


    return sorted(flags)

def run(q):
    op=q['op'];p=Path(q['path']);a=q['args']
    if op=='doctor':
        return dict(worker_bits=8*__import__('struct').calcsize('P'),python38=sys.version.split()[0],numpy=np.__version__,h5py=h5py.__version__,
            edempy=str(Path(edempy.__file__)),wheel=[x.name for x in (root/'EDEMpy/win64').glob('*.whl')],
            max_version=int(Version.MAXIMUM_VERSION))
    if op in ('snapshot','recipe','custom','query','clearance','fields','timeline','bincheck','surface','tracks','meshes'):
        refs=guard(p)
        if op=='recipe' and refs:raise ValueError('external references')
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        if op in ('snapshot','recipe','custom','meshes'):
            import advanced38 as backend
        else:import reader38 as backend
        return getattr(backend,op)(p,**a)
    if op not in ('inspect','series','patch','audit','setup','history','mesh_write','mesh_verify','physics','stability','samples'):raise ValueError('unknown operation')
    refs=guard(p)
    if op=='inspect':return dict(inspect(p),reference_flags=refs)
    if op in ('patch','setup','mesh_write','physics') and refs:raise ValueError('unresolved external metadata: '+str(refs[:5]))
    if op in ('setup','audit','history','mesh_write','mesh_verify','physics','stability','samples'):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import model38
        return getattr(model38,op)(p,**a)
    if op=='patch':return patch(p,**a)
    if op=='series':return series(p,**a)
    raise ValueError('unknown operation')
if __name__=='__main__':
    q=json.loads(Path(sys.argv[1]).read_text('utf8'))
    result={'request_id':q['request_id']}
    try:
        if q.get('bounded'):
            import time
            for _ in range(1500):
                if Path('ready').is_file():break
                time.sleep(.01)
            else:raise RuntimeError('未收到进程预算绑定确认')
        root=Path(q['root'])
        sys.path.insert(0,str(root/'python'))
        dll=os.add_dll_directory(str(root/'bin'))
        import edempy,numpy as np,h5py
        from edempy import Deck,Version
        configure_legacy_reader()
        result['data']=run(q)
        if adapters:result['data']['legacy_optional_keys']=sorted(adapters)
        payload=json.dumps(result,default=plain,allow_nan=False)
    except Exception as ex:
        payload=json.dumps(dict(request_id=q['request_id'],error=repr(ex)+' '+__import__('traceback').format_exc(limit=6)[:1150]))
    Path(sys.argv[2]).write_text(payload,'utf8')




