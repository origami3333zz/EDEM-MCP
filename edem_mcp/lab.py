"""教学案例扩展，所有写入都在独立运行及导出目录内。"""
import json,os,re,shutil,subprocess,sys,time
from pathlib import Path
from typing import Literal
from .core import E,CLI,PY,WORK,files,safe,require,lock,uid,write,read,fingerprint,source

LAB=Path(os.getenv('EDEM_LAB_ROOT',str(Path.home()/'EDEM_Lab'))).absolute()
HERE=Path(__file__).resolve().parent
EXE=sys.executable
Case=Literal['Mixer','Stir','Ramp','Hopper','Soft','Twin']
Code=Literal['01_Fill','02_Stir','03_Slope','04_Hard','05_Soft','06_CUDA','07_Twin']
CODES=dict(zip(Code.__args__,['Mixer','Stir','Ramp','Hopper','Soft','Soft','Twin']))
DT=dict(Mixer=.0005,Stir=.0002,Twin=.0000025,Ramp=.00014,Hopper=.00015,Soft=.00048)
CAD=Path(os.getenv('EDEM_LAB_GEOMETRY',str(LAB/'Seed/Geometry_data/0.h5')))

def worker(exe,name,p,*args,timeout=180):
    if Path(exe)==PY:
        from .safety import trusted
        trusted(PY)
    cmd=[str(exe),'-IB','-X','utf8',str(HERE/(name+'.py')),*map(str,args)]
    r=subprocess.run(cmd,cwd=p,stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout,
                     creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:raise RuntimeError((r.stdout+r.stderr).decode('utf8','replace')[-1300:] or str(r.returncode))
    return r.stdout.decode('utf8','replace').strip()

def result(code):
    require(code in CODES,'unknown code')
    return safe(LAB/'Results'/code)

def fresh(prefix):
    p=safe(LAB/'MCP'/(prefix+'_'+str(time.time_ns())))
    p.mkdir(parents=True)
    return p

def casepath(folder):
    require(re.fullmatch(r'(Mixer|Stir|Ramp|Hopper|Soft|Twin)_\d+(_run_\d+)?',folder),'expected folder identifier')
    return safe(LAB/'MCP'/folder)

def copydeck(src,p):
    for item in files(src/'Lab.dem'):
        dst=safe(p/item.relative_to(src))
        dst.parent.mkdir(exist_ok=True,parents=True)
        require(not dst.exists(),'destination exists')
        shutil.copy2(item,dst)

def manifest(p,state):
    write(p/'lab.json',dict(state=state,hashes=fingerprint(p/'Lab.dem')))

def verify(p,state):
    meta=read(p/'lab.json')
    actual=fingerprint(p/'Lab.dem')
    expected=meta['hashes'].copy()
    # Analyst 退出时会另存视角。容许已发布副本的显示配置变动，保持模型与求解帧的校验。
    if state=='published':
        expected.pop('Lab.dfg',None)
        actual.pop('Lab.dfg',None)
    require(meta['state']==state and expected==actual,'unexpected or modified case')

def preflight()->dict:
    """检查 EDEM、空白模板、几何源、绘图和网格依赖、Fluent 及剩余空间。"""
    from importlib.metadata import version
    return dict(cli=str(CLI),installed=CLI.is_file(),lab=str(LAB),seed=(LAB/'Seed/Lab.dem').is_file(),
                mixer_geometry=CAD.is_file(),fluent=shutil.which('fluent'),
                ansys_roots=[k for k in os.environ if k.startswith('AWP_ROOT')],
                fluent_files=[x.name for x in E.rglob('*fluent*.dll')],
                dependencies={n:version(n) for n in ('comtypes','gmsh','matplotlib','numpy')},
                disk_GB=shutil.disk_usage(LAB.anchor).free/1e9)

def build(case:Case,fill_folder:str='')->dict:
    """创建教学工程。Mixer 装料，Stir 沿用装料末帧，Ramp 斜坡，Twin 双转子，Hopper 和 Soft 料斗。"""
    require(case in DT,'unknown case')
    fill=result('01_Fill')
    if fill_folder:
        fill=casepath(fill_folder)
        require(case=='Stir' and fill_folder.startswith('Mixer_'),'expected Mixer run')
        verify(fill,'solved')
    if case in ('Mixer','Stir'):require(safe(CAD).is_file(),'missing mixer geometry')
    if case=='Stir':files(fill/'Lab.dem')
    p=fresh(case)
    copydeck(safe(LAB/'Seed'),p)
    worker(PY,'make',p,case,E,CAD,fill/'Lab_data')
    check=worker(PY,'check',p)
    manifest(p,'built')
    return dict(folder=p.name,path=str(p/'Lab.dem'),check=check)

def solve(folder:str,seconds:float,interval:float,gpu:bool=False)->dict:
    """仅对 build 返回的未改动工程副本计算，最长 10 秒仿真、510 个间隔。同步等待并核验实际保存时刻。"""
    src=casepath(folder)
    require('_run' not in folder and 0<interval<=seconds<=10 and seconds/interval<=510,'invalid time budget')
    k=folder.split('_')[0]
    dt=DT[k]
    require(interval>=dt and shutil.disk_usage(LAB).free>8e9,'invalid interval or insufficient disk space')
    with lock('submission'),lock('solver'):
        verify(src,'built')
        p=fresh(folder+'_run')
        copydeck(src,p)
        verify_copy=read(src/'lab.json')['hashes']
        require(verify_copy==fingerprint(p/'Lab.dem'),'copy mismatch')
        from .safety import trusted
        trusted(CLI)
        cmd=[str(CLI),'-c','-i',str(p/'Lab.dem'),'-E','2' if gpu else '0','-p','4','-r',str(seconds),'-w',str(interval),'-t',str(dt)]
        if not gpu:cmd+=['-g','100' if k=='Twin' else '5']
        cmd+=['--particle-properties','--file-logger',str(p/'solver.log')]
        write(p/'cmd.json',cmd)
        t=time.monotonic()
        with open(p/'console.txt','xb') as log:
            r=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,cwd=p,timeout=800,
                             stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        elapsed=time.monotonic()-t
        text=(p/'console.txt').read_text(errors='replace')
        require(r.returncode==0 and 'Simulation Finished' in text,f'{p}: {text[-500:]}')
        check=json.loads(worker(PY,'framecheck38',p,seconds,interval,dt))
        require(verify_copy==fingerprint(src/'Lab.dem'),'教学源工程变化')
        logs=text+((p/'solver.log').read_text(errors='replace') if (p/'solver.log').is_file() else '')
        engine='CUDA' if 'GPU is chosen for simulation' in logs or 'CUDALOG::' in logs else 'CPU' if 'CPU is chosen for simulation' in logs else 'UNKNOWN'
        require(engine=='CUDA' if gpu else engine!='CUDA','未确认目标引擎或引擎冲突')
        check.update(engine_observed=engine,physics_verified=False,source_unchanged=True)
        manifest(p,'solved')
        return dict(folder=p.name,path=str(p/'Lab.dem'),wall_s=elapsed,engine_requested=cmd[5],
                    log=str(p/'console.txt'),**check)

def fluid_mesh()->dict:
    """生成双转子 Gmsh 三域网格、STEP 及 CFD/DEM 同步表，不调用 Fluent。"""
    p=fresh('CFD')
    worker(EXE,'flow',p)
    return dict(path=str(p),mesh=read(p/'setup.json')['mesh'],solver='not run')

def publish(folder:str,code:Code)->dict:
    """发布本轮已验证的结果，保留所有旧版本。返回可在桌面打开的 path 及供 measure 使用的 folder。"""
    p=casepath(folder)
    require(folder.startswith(CODES[code]+'_') and '_run' in folder,'wrong case type')
    verify(p,'solved')
    if code in ('05_Soft','06_CUDA'):
        require(read(p/'cmd.json')[5]==('2' if code=='06_CUDA' else '0'),'engine mismatch')
    out=fresh('Published')/code
    out.mkdir()
    copydeck(p,out)
    for name in ('cmd.json','solver.log','console.txt'):
        if safe(p/name).exists():shutil.copy2(p/name,out/name)
    cfg=out/'Lab.dfg'
    kv={'00001:ATTR NAME':'QT STRING:Velocity','00001:COLOUR BY ATTR':'BOOLEAN:TRUE',
        '00001:COMP NAME':'QT STRING:Magnitude','00001:TAKE COLOURING FROM':'QT STRING:All Particles',
        '00001:COLOUR:CHART:ENABLED':'BOOLEAN:TRUE','00003:TRANSPARENCY':'FLOAT:0.20'}
    lines=cfg.read_bytes().splitlines()
    for i,line in enumerate(lines):
        key=line.split(b'=')[0].decode('ascii',errors='ignore')
        for suffix,value in kv.items():
            if key=='ANALYST:DISPLAY OPTIONS:'+suffix:lines[i]=(key+'='+value).encode()
    cfg.write_bytes(b'\r\n'.join(lines)+b'\r\n')
    manifest(out,'published')
    return dict(folder=out.parent.name,path=str(out/'Lab.dem'),frames=len(list((out/'Lab_data').glob('*.h5'))))

def select(code,folder):
    if not folder:return result(code)
    require(re.fullmatch(r'Published_\d+',folder),'expected Published identifier')
    p=safe(LAB/'MCP'/folder/code)
    verify(p,'published')
    return p

def export(code,folder,p):
    src=select(code,folder)
    files(src/'Lab.dem')
    p.mkdir()
    worker(PY,'measure',p,src)
    return read(p/'validation.json')

def measure(code:Code,folder:str='')->dict:
    """逐帧验证与导出。folder 留空读取七课历史结果，或填 publish 返回的 folder。"""
    p=fresh('Metrics')/code
    return dict(path=str(p),**export(code,folder,p))

def charts(twin:bool=False,overrides:dict[str,str]|None=None)->dict:
    """绘制双转子轨迹或装料、搅拌及斜坡图。overrides 可按编号指定已发布的 folder。"""
    p=fresh('Figures')
    keys=['07_Twin'] if twin else ['01_Fill','02_Stir','03_Slope']
    overrides=overrides or {}
    require(set(overrides)<=set(keys),'unexpected override')
    for code in keys:export(code,overrides.get(code,''),p/code)
    if not twin:require((p/'02_Stir/frame8.npz').exists(),'need 8 s stirring frame')
    stats=worker(EXE,'plots',p,'twin' if twin else 'main')
    return dict(path=str(p),stats=stats,figures=[str(x) for x in p.rglob('*.png')])

def allowed_deck(path):
    p=Path(path)
    if p.is_absolute() and p.is_relative_to(LAB):
        safe(p)
        if p.parent.name.startswith('Deck_'):
            from .delivery import checked
            return checked(p)
        require(p.name=='Lab.dem','expected Lab.dem')
        if p.parent in [result(k) for k in CODES]:files(p)
        elif p.parent.parent==LAB/'MCP':
            verify(casepath(p.parent.name),'solved' if '_run' in p.parent.name else 'built')
        else:
            require(p.parent.name in CODES and select(p.parent.name,p.parent.parent.name)==p.parent,'unpublished')
        return p
    return source(path)



