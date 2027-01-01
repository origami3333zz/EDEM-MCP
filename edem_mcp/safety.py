"""进程级别的启动检查。白名单参数由 jobs / compute 构造。"""
import subprocess,os,sys,time,json,functools
from pathlib import Path
from .core import CLI,PY,safe,require,WORK,sha,read,write,ident,lock,uid,digest

@functools.lru_cache(maxsize=8)
def _status(executable,mtime,size,hash_value):
    env=dict(os.environ,EDEM_SIGNED_TARGET=executable)
    cmd=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    env['PSModulePath']=str(cmd.parent/'Modules')
    script="$a=Get-AuthenticodeSignature -LiteralPath $env:EDEM_SIGNED_TARGET; [string]$a.Status; [string]$a.SignerCertificate.Subject"
    r=subprocess.run([str(cmd),'-NoProfile','-NonInteractive','-Command',script],capture_output=True,timeout=20,
        env=env,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    lines=r.stdout.decode('ascii','replace').splitlines()
    return {'status':lines[0] if lines else 'UNKNOWN','signer':lines[1] if len(lines)>1 else '', 'sha256':hash_value}
def signature(path):
    try:
        s=safe(path).stat()
        return _status(str(path),s.st_mtime_ns,s.st_size,sha(Path(path)))
    except Exception as exc:return dict(status='UNKNOWN',detail=str(exc))
def trusted(path):
    info=signature(path)
    vendor=('Altair Engineering',) if path==CLI else ('ActiveState','Python Software Foundation','Altair Engineering')
    require(info['status']=='Valid' and any(n in info.get('signer','') for n in vendor),
            'SIGNATURE_BLOCKED '+path.name+' '+info['status']+'，请核实安装来源及数字签名')
    return info
def intent(name,kw):
    if name=='solve':return 'tutorial'
    if name=='edem_start_run':return 'run'
    if name=='edem_run_sweep' and kw.get('action') in ('run','resume'):return 'sweep'
    if kw.get('action')=='start':return {'edem_queue':'queue','edem_compute':'compute','edem_calibration':'calibration'}.get(name)
    if name=='edem_cleanup' and kw.get('confirm_token'):return 'delete'
def scope(kind,kw):
    from .decks import fetch
    if kind=='tutorial':
        from .lab import casepath,verify
        from .core import fingerprint
        folder=casepath(kw['folder']);verify(folder,'built');p=folder/'Lab.dem'
        return dict(kind=kind,request=kw,files=fingerprint(p),timeout_s=800,threads=4,engine='CUDA' if kw.get('gpu') else 'CPU')
    if kind=='delete':
        from .retention import edem_cleanup
        return edem_cleanup(**dict(kw,confirm_token=''))
    m=fetch(kw.get('plan_id') or kw['identifier'],kind)
    extra={}
    from .decks import planpath
    if kind=='calibration':
        extra['budget']=read(planpath(m['plan_id']).parent/'budget.json')
        extra['variants']=digest(read(planpath(m['plan_id']).parent/'variants.json'))
    return dict(kind=kind,manifest=digest(m),request=kw,extra=extra,limits={k:m.get(k) for k in
                ('plan_id','fingerprint','engine','device','threads','max_bytes','timeout_s','total_time_s','write_interval_s','count','budget','queue','cases','values','estimated_segments','aggregate_timeout_s','aggregate_limit_mib','all_segments_limit_mib') if k in m})
def issue(kind,kw,confirmation):
    require(confirmation=='DELETE' if kind=='delete' else confirmation=='SOLVE','必须在本次明确获准后声明对应授权范围')
    if kind!='delete':trusted(CLI)
    data=scope(kind,kw)
    token=uid()
    dest=safe(WORK/'permits'/token)
    dest.mkdir(parents=True,exist_ok=False)
    rec=dict(kind=kind,scope=digest(data),expires=time.time()+300)
    write(dest/'scope.json',rec)
    return dict(authorization_id=token,expires=rec['expires'],scope=data,started=False)
def consume(kind,kw,token):
    require(token,'AUTH_REQUIRED 先核实本次明确授权，并通过 edem_authorize 绑定完整请求')
    if kind!='delete':trusted(CLI)
    dest=safe(WORK/'permits'/ident(token))
    with lock('permit-'+token):
        rec=read(dest/'scope.json')
        require(rec['kind']==kind and time.time()<rec['expires'] and rec['scope']==digest(scope(kind,kw)),'AUTH_CHANGED 授权过期或范围变化')
        safe(dest/'used').touch(exist_ok=False)

