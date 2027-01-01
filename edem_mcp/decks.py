import math,shutil,copy
from .core import *

UNITS={'shear_pa':'Pa','poisson':'1','factory_start_s':'s','gravity':'m/s²','density':'kg/m³','static_friction':'1','rolling_friction':'1','restitution':'1'}
def number(x):
    require(type(x) in (int,float) and math.isfinite(x),'finite number required')
    return float(x)
def changes(before,values):
    require(values and set(values)<=set(UNITS),'use factory_start_s, gravity, density, shear_pa, poisson, static_friction, rolling_friction or restitution')
    require(before['reader']=='EDEMpy' and before['frames']==1 and before['start_s']==0,'initial EDEMpy template required')
    result=[]
    for k,v in values.items():
        if k=='gravity':
            require(type(v)==list and len(v)==3,'gravity [x,y,z] in m/s²')
            v={'global':[number(x) for x in v]}
        require(type(v)==dict and v,'nonempty object required')
        for target,value in v.items():
            if k=='gravity': old=before[k]
            elif k=='factory_start_s':
                matches=[f for f in before['factories'] if f['name']==target]
                require(len(matches)==1 and matches[0].get('start_s') is not None,
                        'exact unique factory with known start time required: '+str(before['factories'][:20]))
                value=number(value)
                require(value>=0,'factory start must be nonnegative seconds')
                old=matches[0]['start_s']
            else:
                require(target in before[k],f'exact {k} target required: {list(before[k])[:30]}')
                if k not in ('density','shear_pa','poisson'):require(target.count('~')==1,'ambiguous pair')
                value=number(value)
                require(value>0 if k in ('density','shear_pa') else value>=0 and (k!='restitution' or value<=1) and (k!='poisson' or value<.5),'invalid '+k)
                old=before[k][target]
            result.append(dict(field=k,target=target,old=old,new=value,unit=UNITS[k],frame=0,origin='MCP request'))
    return result
_PATH_HINT=re.compile(r'(?i)(?<![a-z0-9])[a-z]:[\\/][^\x00\r\n]|\\\\[^\s\\/:*?"<>|\x00]+\\|(?:^|[\s\\/:="\x00])\.\.[\\/]|[\w-]\.(?:dll|so|csv|bat|exe|py|stl|txt|tcl)\b')


def _unicode_reference(data):
    # Check decoded names as well as the legacy byte patterns. Removing NULs
    # alone cannot recover non-ASCII UTF-16 file names.
    step=256*1024
    for start in range(0,len(data),step):
        chunk=data[max(0,start-1024):start+step]
        if _PATH_HINT.search(chunk.decode('utf-8','replace')):return True
        if b'\0' in chunk:
            for codec in ('utf-16-le','utf-16-be'):
                for offset in (0,1):
                    if _PATH_HINT.search(chunk[offset:].decode(codec,'replace')):return True
    return False


def check_refs(p):
    flags=[]
    for f in files(p):
        if f.suffix.lower() in ('.h5','.dem'):continue
        if f.stat().st_size>64*1024**2:
            flags.append('oversize, cannot verify references: '+f.name);continue
        data=f.read_bytes()
        if _unicode_reference(data):
            flags.append('possible plugin/external/export reference: '+f.name)
            continue
        for raw in (data,data.replace(b'\0',b'')):
            if re.search(rb'(?i)(?<![A-Za-z0-9])[A-Z]:[\\/][\x20-\x7e]{3,}|\\\\[A-Za-z0-9_.-]+\\|(?:(?<![^\x00\s/\\:=])\.\.[\\/])|[A-Za-z0-9_ -]{3,}\.(?:dll|so|csv|bat|exe|py|stl|txt|tcl)\b',raw):
                flags.append('possible plugin/external/export reference: '+f.name);break
    return flags
def planpath(i):return safe(WORK/'plans'/ident(i)/'manifest.json')
def storeplan(m):
    f=planpath(m['plan_id']);f.parent.mkdir(parents=True,exist_ok=False)
    write(f,m)
    # Local consistency marker detects accidental changes after preview.
    f.with_suffix('.sha256').write_text(sha(f),encoding='ascii')
    return public(m)
def public(m):
    data={k:v for k,v in m.items() if k not in ('before','source_files')}
    data.pop('snapshot',None);data.pop('original_spec',None)
    if m['kind'] in ('sweep','compute','calibration','queue'):data.pop('output',None)
    return data
def build(path,kind,values=None):
    p=source(path);fp=fingerprint(p);d=inspect_deck(p)
    require(fp==fingerprint(p),'source changed while inspecting')
    diff=changes(d,values) if values is not None else []
    i=uid();warnings=d.get('warnings',[])[:]
    recalc=any(c['field']=='density' for c in diff)
    if p.is_relative_to(WORK):recalc|=read(p.parent/'manifest.json').get('recalculate',False)
    if recalc:warnings.append('密度涉及质量与惯量，求解时将对全部材料使用 --particle-properties，可能覆盖手动属性。')
    refs=check_refs(p)+d.get('reference_flags',[])
    if diff:require(not refs,str(refs))
    if diff and any(c['field']=='density' for c in diff) and any(p.get('auto_properties') is False for p in d['particles']):
        warnings.append('检测到关闭自动计算的颗粒。回读属性保持旧值时不可直接用于物性结论。')
    return dict(plan_id=i,kind=kind,source=str(p),source_files=fp,fingerprint=digest(fp),before=d,
        changes=diff,output=str(WORK/'cases'/i/p.name),file_version=d['file_version'],
        upgrade_to=d['max_version'] if diff and d['file_version']<d['max_version'] else None,
        recalculate=recalc,tools=TOOLS,created=now(),warnings=warnings+refs,references=refs,state='planned')
def fetch(i,kind):
    f=planpath(i)
    marker=safe(f.with_suffix('.sha256'))
    require(marker.exists(),'old or incomplete plan: preview again')
    raw=f.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==marker.read_text('ascii'),'plan changed: preview again')
    m=json.loads(raw)
    if m.get('created') and kind in ('setup','physics','patch','opacity','recipe','conversion'):
        require(0<=(datetime.now(timezone.utc)-datetime.fromisoformat(m['created'])).total_seconds()<=86400,'PLAN_EXPIRED 重新预览')
    require(m.get('tools',TOOLS)==TOOLS,'environment changed: preview again')
    require(m['plan_id']==i and m['kind']==kind,'wrong plan type')
    p=source(m['source'])
    require(Path(m['output'])==WORK/'cases'/i/p.name,'plan path mismatch')
    require(digest(fingerprint(p))==m['fingerprint'],'stale fingerprint, re-plan')
    require(digest(m['source_files'])==m['fingerprint'],'source file list changed')
    if kind=='patch':
        values={}
        for c in m['changes']:
            if c['field']=='gravity':values['gravity']=c['new']
            else:values.setdefault(c['field'],{})[c['target']]=c['new']
        require(changes(m['before'],values)==m['changes'],'inconsistent changes')
    return m
def claim(i):
    safe(planpath(i).parent/'submitted').touch(exist_ok=False)
def compare(before,after,diff):
    expected=copy.deepcopy(before)
    for c in diff:
        if c['field']=='gravity':expected['gravity']=c['new']
        elif c['field']=='factory_start_s':
            next(f for f in expected['factories'] if f['name']==c['target'])['start_s']=c['new']
        else:expected[c['field']][c['target']]=c['new']
    def eq(a,b):
        if isinstance(a,dict):return isinstance(b,dict) and a.keys()==b.keys() and all(eq(v,b[k]) for k,v in a.items())
        if isinstance(a,list):return isinstance(b,list) and len(a)==len(b) and all(eq(x,y) for x,y in zip(a,b))
        if type(a)==float:return type(b) in (int,float) and math.isclose(a,b,rel_tol=1e-7,abs_tol=1e-15)
        return a==b
    for k in ['frames','start_s','end_s','gravity','density','poisson','shear_pa','static_friction','restitution','rolling_friction','geometries','factories','models']:
        if k in expected:require(eq(expected[k],after.get(k)),f'verification failed {k}: {after.get(k)}')
    for k in ['name','material','count']:
        require([a[k] for a in before['particles']]==[a[k] for a in after['particles']],'particle mismatch '+k)
    affected={c['target'] for c in diff if c['field']=='density'}
    for a,b in zip(before['particles'],after['particles'],strict=True):
        require(a.get('auto_properties')==b.get('auto_properties'),'property policy changed')
        if a.get('material') not in affected:
            require(eq(a,b),'unexpected mass/inertia change')
from contextlib import contextmanager
@contextmanager
def deny_writers(src):
    """持有只读共享句柄直到原子发布，防止并发写入或替换原工程。"""
    import win32file,win32con
    handles=[]
    try:
        for f in files(src):
            try:
                handles.append(win32file.CreateFile(str(f),win32con.GENERIC_READ,win32con.FILE_SHARE_READ,None,
                                win32con.OPEN_EXISTING,win32con.FILE_ATTRIBUTE_NORMAL,None))
            except Exception as ex:raise RuntimeError('busy: 源文件正在写入或无法独占读保护 '+str(f)) from ex
        yield
    finally:
        for h in handles:h.Close()

@contextmanager
def protect_donor(m):
    record=m.get('transfer')
    if record is None:
        yield None
        return
    donor=source(record['source_path'])
    require(donor!=source(m['source']),'来源工程与模板相同')
    with lock('deck-'+digest(str(donor).casefold())),deny_writers(donor):
        require(digest(fingerprint(donor))==record['source_sha256'],'转入来源摘要变化')
        yield donor

def publish(m,running=False):
    i=ident(m['plan_id']);src=source(m['source']);dest=safe(WORK/'cases'/i)
    stage=safe(WORK/'staging'/i);p=stage/src.name
    require(not dest.exists() and Path(m['output'])==dest/p.name,'already published or illegal destination')
    with protect_donor(m) as donor,lock('deck-'+digest(str(src).casefold())),deny_writers(src):
        fp=fingerprint(src)
        require(fp==m['source_files'] and digest(fp)==m['fingerprint'],'source fingerprint changed')
        require(shutil.disk_usage(WORK).free>sum(x.stat().st_size for x in files(src))+16*2**20,'insufficient disk')
        stage.mkdir(parents=True)
        require(os.access(stage,os.W_OK),'not writable')
        try:
            write(stage/'manifest.json',dict(m,state='copying'))
            for rel in fp:
                a=safe(src.parent/rel);b=safe(stage/rel)
                b.parent.mkdir(exist_ok=True,parents=True)
                with a.open('rb') as f,b.open('xb') as g:shutil.copyfileobj(f,g)
                require(not a.samefile(b),'shared file')
            require(fingerprint(p)==fp,'copy mismatch')
            random_before=None
            if m['changes']:
                if m['kind'] not in ('recipe','opacity') and m.get('before',{}).get('factories'):
                    random_before=bridge('audit',src,timeout=240)['factories']
                if m['kind']!='opacity':require(not check_refs(p) and not m['references'],'unresolved references')
                if m['kind']=='conversion':
                    report=bridge('patch',p,changes=[],upgrade=True,timeout=240)
                elif m['kind']=='recipe':
                    report=bridge('recipe',p,spec=m['recipe'],timeout=480)
                elif m['kind']=='opacity':
                    from .appearance import persist
                    report=persist(p,m)
                elif m['kind']=='physics':
                    report=bridge('physics',p,models=m['changes'][0]['models'])
                elif m['kind']=='setup':
                    report=bridge('setup',p,spec=m['changes'][0]['new'],timeout=180)
                else:
                    report=bridge('patch',p,changes=m['changes'],upgrade=bool(m['upgrade_to']))
                m['warnings']+=report.get('warnings',[])
            after=inspect_deck(p)
            if random_before and any('velocity_range_m_s' in x for x in random_before):
                new=bridge('audit',p,timeout=240)['factories']
                for x in random_before:
                    if 'velocity_range_m_s' in x:
                        require(any(y['id']==x['id'] and y['name']==x['name'] and y.get('velocity_range_m_s')==x['velocity_range_m_s'] for y in new),'随机速度范围发生意外变化，拒绝发布')
            if m['kind']=='recipe':
                from .engineering import verify
                m['verification']=verify(m,p,after)
            elif m['kind']=='opacity':
                from .appearance import verify
                compare(m['before'],after,[])
                m['verification']=verify(p,m)
            elif m['kind']=='physics':
                from .physics import verify
                m['verification']=verify(m,p,after)
            elif m['kind']=='setup':
                from .configure import verify
                m['verification']=verify(m,p,after)
            else:compare(m['before'],after,[] if m['kind']=='conversion' else m['changes'])
            require(after['file_version']==(m['upgrade_to'] or m['file_version']),'unexpected format')
            require(fingerprint(src)==fp,'source changed during copy')
            if donor is not None:
                require(digest(fingerprint(donor))==m['transfer']['source_sha256'],'发布前转入来源变化')
                m['verification'].update(transfer_source_unchanged=True,transfer_mode=m['transfer']['mode'],
                    restart_verified=False,restored_particles=m['transfer'].get('particle_count',0))
            m=dict(m,after=after,source_unchanged=True,output_files=fingerprint(p),completed=now(),state='running' if running else 'published')
            write(stage/'manifest.json',m)
            dest.parent.mkdir(exist_ok=True)
            stage.rename(dest)
        except Exception as e:
            write(stage/'manifest.json',dict(m,state='invalid',error=clean(str(e)),source_unchanged=fingerprint(src)==fp))
            raise
    if m['changes']:evidence('write','PASS',i)
    return dict(path=str(dest/p.name),artifacts=[str(dest/'manifest.json')],source_unchanged=True,
        verification=m.get('verification'),file_version=after['file_version'],changes=m['changes'],particles_before=m['before']['particles'][:20],
        particles_after=after['particles'][:20],warnings=m['warnings'])
def apply(i):
    m=fetch(i,'patch');claim(i)
    return publish(m)

