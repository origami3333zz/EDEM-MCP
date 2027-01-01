import json, os, re, sys, subprocess, tempfile, uuid, hashlib, msvcrt, winreg
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from importlib.metadata import version
from . import __version__
import win32api

def detect():
    for base in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(base,r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall") as reg:
                for i in range(winreg.QueryInfoKey(reg)[0]):
                    try:
                        with winreg.OpenKey(reg,winreg.EnumKey(reg,i)) as key:
                            get=lambda n: winreg.QueryValueEx(key,n)[0]
                            if 'EDEM' in get('DisplayName') and get('DisplayVersion').startswith('2024.0'):
                                loc=get('InstallLocation')
                                if loc: return Path(loc),'registry '+get('DisplayVersion')
                    except OSError: continue
        except OSError: pass
    return Path('D:/EDEM2024'),'default'
base,discovery=detect()
BASE=Path(os.getenv('EDEM_HOME',base)).absolute()
E=BASE/'EDEM'
EX=E/'examples'
PY=BASE/'common/python/python3.8/win64/python.exe'
CLI=E/'bin/edem.exe'
WORK=Path(os.getenv('EDEM_WORK',Path(sys.prefix).parent/'runs')).absolute()
EXTRA=[Path(x).absolute() for x in os.getenv('EDEM_PROJECT_ROOTS','').split(';') if x]
def versions():
    try:
        f=win32api.GetFileVersionInfo(str(CLI),'\\')
        a,b=f['FileVersionMS'],f['FileVersionLS']
        return '.'.join(map(str,[a>>16,a&65535,b>>16,b&65535]))
    except Exception:return 'UNKNOWN'
TOOLS=dict(edem_exe=versions(),server=__version__,mcp=version('mcp'),python=sys.version.split()[0])
def require(cond,msg):
    if not cond: raise ValueError(msg)
def safe(p):
    p=Path(p)
    require(p.is_absolute() and not p.drive.startswith('\\') and '..' not in p.parts and
            all(':' not in s and not s.endswith((' ','.')) and not Path(s).is_reserved() for s in p.parts[1:]),'unsafe path')
    for x in [*reversed(p.parents),p]:
        try: st=x.lstat()
        except FileNotFoundError: continue
        require(not st.st_file_attributes & 1024,'reparse point rejected')
        if x.is_file(): require(st.st_nlink==1,'hard link rejected')
    require(p.resolve()==p,'path alias rejected')
    return p
safe(WORK)
require(not WORK.is_relative_to(BASE),'work inside installation')
WORK.mkdir(parents=True,exist_ok=True)
def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()
def ident(s):
    require(re.fullmatch('[0-9a-f]{32}',s),'invalid id')
    return s
def write(p,obj):
    safe(p)
    tmp=p.with_name(uid()+'.tmp')
    with tmp.open('x',encoding='utf8') as f: json.dump(obj,f,ensure_ascii=False,allow_nan=False,indent=2,default=str)
    # On Windows concurrent readers briefly prevent replacement.
    import time
    for retry in range(12):
        try:
            tmp.replace(p)
            break
        except PermissionError:
            if retry==11:raise
            time.sleep(.015*(retry+1))
def read(p):return json.loads(safe(p).read_text('utf8'))
def sha(p):
    with safe(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,default=str).encode()).hexdigest()
@contextmanager
def lock(name):
    with safe(WORK/(name+'.lock')).open('a+b') as f:
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise RuntimeError('busy: '+name)
        try: yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
def source(path):
    p=Path(path)
    if not p.is_absolute():
        require(not p.drive and not p.root,'relative path required')
        p=EX/p
    safe(p)
    require(p.suffix.lower()=='.dem' and p.is_file(),'expected existing .dem')
    require(not p.stem.endswith((' ','.')),'unsafe deck basename')
    if p.is_relative_to(WORK):
        rel=p.relative_to(WORK)
        require(len(rel.parts)==3 and rel.parts[0]=='cases','unpublished case')
        ident(rel.parts[1])
        m=read(p.parent/'manifest.json')
        require(m['state']=='published' and Path(m['output'])==p,'case unavailable or running')
    elif not any(p.is_relative_to(root) for root in [EX,*EXTRA]):
        # 教学扩展仅允许带完整清单的建模、求解和发布副本。
        from . import lab
        require(p.is_relative_to(lab.LAB/'MCP'),'outside configured roots')
        require(lab.allowed_deck(str(p))==p,'unpublished case')
    files(p)
    return p
def files(p):
    d=safe(p.parent/(p.stem+'_data'))
    require(d.is_dir() and safe(d/'0.h5').is_file(),'missing _data/0.h5')
    for name in [p.name+'.lock',p.stem+'.lock',p.stem+'.lck',p.name+'.lck']:
        require(not (p.parent/name).exists(),'source lock')
    items=[p]+[x for ext in ('.ess','.ptf','.dfg','.efd') if (x:=safe(p.with_suffix(ext))).exists()]
    for folder,dirs,fs in d.walk(on_error=lambda e: (_ for _ in ()).throw(e)):
        for name in dirs+fs:
            x=safe(folder/name)
            require(x.suffix.lower() not in {'.dll','.exe','.dem','.lock','.lck','.bat','.cmd','.py','.ps1'},'unsupported or locked _data')
            if name in fs:items.append(x)
    return sorted(items)
def fingerprint(p):
    return {str(x.relative_to(p.parent)):sha(x) for x in files(p)}
def clean(s):
    return re.sub(r'(?i)(?:\S+@\S+|(?:token|password|license.key)\s*[:=]\s*\S+)','[redacted]',s).replace(str(Path.home()),'%USERPROFILE%')
def bridge(op,p=None,timeout=45,process_mib=None,**args):
    require(op in ['doctor','inspect','patch','series','audit','setup','history','mesh_write','mesh_verify','physics','stability','samples','snapshot','recipe','custom','query','clearance','fields','timeline','bincheck','surface','tracks','meshes'],'unknown worker operation')
    if op in ('patch','setup','mesh_write','physics','recipe'):
        require(p.is_relative_to(WORK/'staging') and p.parent.parent==WORK/'staging','staging only')
        ident(p.parent.name)
        files(safe(p))
    from .safety import trusted
    trusted(PY)
    with tempfile.TemporaryDirectory(dir=safe(WORK)) as tmp:
        q=Path(tmp)/'in.json';out=q.with_name('out.json')
        rid=uid()
        require(process_mib is None or (op in ('timeline','query') and 128<=process_mib<=4096),'进程内存预算超限')
        write(q,dict(request_id=rid,op=op,path=str(p),args=args,root=str(E),bounded=process_mib is not None))
        cmd=[str(PY),'-B','-I','-X','utf8',str(Path(__file__).with_name('worker38.py')),str(q),str(out)]
        if process_mib is not None:
            from .process_budget import bounded
            proc=bounded(cmd,tmp,timeout,process_mib)
        else:
            proc=subprocess.run(cmd,cwd=tmp,stdin=subprocess.DEVNULL,shell=False,capture_output=True,timeout=timeout,creationflags=subprocess.CREATE_NO_WINDOW)
        log=clean((proc.stderr+proc.stdout).decode('utf8','replace'))
        if proc.returncode or not out.exists(): raise RuntimeError(f'worker {proc.returncode} {log[-800:]}')
        obj=read(out)
        require(obj['request_id']==rid,'worker response mismatch')
        if 'error' in obj:raise RuntimeError(clean(obj['error'])+' '+log[-450:])
        data=obj['data']
        if process_mib is not None:data['worker_peak_bytes']=proc.peak
        if log.strip():data.setdefault('warnings',[]).append(log[:550])
        return data
def inspect_deck(p):return bridge('inspect',p,timeout=480)
def evidence(k,status,info):
    write(WORK/('last_'+k+'.json'),dict(status=status,time=now(),info=info,base=BASE))
def doctor():
    d=dict(host=TOOLS,base=str(BASE),discovery='override' if 'EDEM_HOME' in os.environ else discovery,
           work=str(WORK),cli='PASS' if CLI.is_file() else 'FAIL',cuda='UNKNOWN',python_import='FAIL')
    from .safety import signature,trusted
    cal=safe(E/'EDEMCal/bin/EDEMCal.exe')
    d['calibration_component']=dict(present=cal.is_file(),signature=signature(cal) if cal.is_file() else None,execution='未启动',license='UNKNOWN')
    d['compilers']={n:__import__('shutil').which(n) for n in ('cl.exe','nvcc.exe')}
    try:trusted(CLI);usable=True
    except ValueError:usable=False
    d.update(signatures={x.name:signature(x) for x in (CLI,PY)},cli_usable=usable,cli_present=CLI.is_file(),historical_fields=['read','write','license','cpu','cuda'])
    try:
        d.update(bridge('doctor'));d['python_import']='PASS'
    except Exception as err:d['diagnostic']=str(err)
    for k in ['read','write','license','cpu','cuda']:
        path=WORK/('last_'+k+'.json')
        d[k]='UNKNOWN'
        if path.exists() and (a:=read(path))['base']==str(BASE):d[k]=a
    return d



