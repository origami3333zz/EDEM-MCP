"""仅准备同步包、回放与审计。MCP 不发起联机、不执行外来 DLL。"""
from pathlib import Path
import os,shutil,math,csv,tempfile,json
from pydantic import Field
import numpy as np
from .configure import Item
from . import lab
from .core import safe,source,E,require,WORK,read,write,sha,bridge,fingerprint,now,TOOLS

CODE=Path(__file__).with_name('coupling')
SDK=E/'src/Api'
LIB=E/'lib/EDEMCouplingClient4.lib'
FILES=('bridge.cpp','fluent_adapter.c','exchange.h','offline.c')

class Cell(Item):
    center_m:list[float]=Field(min_length=3,max_length=3)
    velocity_m_s:list[float]=Field(min_length=3,max_length=3)
    density_kg_m3:float=Field(gt=0)
    viscosity_pa_s:float=Field(gt=0)
    volume_m3:float=Field(gt=0)

def schedule(dem,cfd,start,end,distance):
    require(all(math.isfinite(x) for x in (dem,cfd,start,end,distance)) and 0<dem<=cfd and 0<=start<end and distance>0,'时间范围、步长或映射距离无效')
    eps=dem*1e-5
    ticks=round(cfd/dem);n=round((end-start)/cfd)
    require(1<=ticks<=100000 and 1<=n<=1000000 and abs(n*ticks*dem-n*cfd)<=eps and abs(start+n*cfd-end)<=eps,'步长须整除，时长须为整步，最多一百万个交换步')
    require(eps>=math.ulp(end)*8,'时间精度不足')
    return dict(ED_DT=dem,CFD_DT=cfd,ED_START=start,ED_END=end,ED_DISTANCE=distance,ED_SUBSTEPS=ticks,ED_EPS=eps),n

def audit_log(log,s):
    if not log.is_file():return dict(state='no_log',verified=0)
    last=None;n=0
    with safe(log).open(encoding='ascii') as fh:
        for row in csv.reader(fh):
            step,t,u,p,c,r,rc=row
            step=int(step);t=float(t);u=float(u);r=float(r)
            expected=s['ED_START']+(n+1)*s['CFD_DT']
            require(int(rc)==0 and int(p)>=0 and int(c)>0 and 0<=r<=1e-9 and (last is None or step==last+1)
                    and abs(t-expected)<=s['ED_EPS'] and abs(u-t)<=s['ED_EPS'] and t<=s['ED_END']+s['ED_EPS'],f'第 {n+1} 行时钟、步序、状态或动量不符')
            n+=1;last=step
    return dict(state='complete' if n and abs(t-s['ED_END'])<=s['ED_EPS'] else 'partial',verified=n,last_step=last)

def edem_coupling_status(folder:str='')->dict:
    """检查本机 Fluent、EDEM 4 接口库、编译环境，按可选包名审计交换日志及文件。不发起连接。"""
    roots=[Path(v) for k,v in os.environ.items() if k.startswith('AWP_ROOT') and v]
    for disk in ('C:','D:','E:'):
        for d in ('Program Files/ANSYS Inc','ANSYS Inc'):
            roots.extend(Path(disk+'/'+d).glob('v[0-9]*'))
    found=shutil.which('fluent')
    if found:roots.extend([x.parent for x in Path(found).parents if x.name.lower()=='fluent'])
    fluent=set([found] if found else []);headers=set()
    for root in set(roots):
        fluent.update(str(x) for x in (root/'fluent/ntbin/win64').glob('fluent.exe'))
        headers.update(str(x) for x in (root/'fluent').glob('fluent*/src/udf/udf.h'))
    deps=[LIB,LIB.with_suffix('.dll'),SDK/'Coupling/IEDEMCoupling.h',SDK/'Core']
    result=dict(fluent=sorted(fluent),udf_headers=sorted(headers),cl_on_path=shutil.which('cl'),
                missing_sdk=[str(p) for p in deps if not p.exists()],license_checked=False,connected_by_tool=False)
    if folder:
        require(folder.startswith('Coupling_') and folder[9:].isdecimal(),'仅支持生成的 Coupling_ 包名')
        p=safe(lab.LAB/'MCP'/folder)
        m=read(safe(p/'manifest.json'))
        keys=set(FILES)|{'compile.cmd','settings.h','sync.csv','README.md'}
        require(keys==set(m['hashes']) and all(sha(safe(p/k))==m['hashes'][k] for k in keys),'同步包文件有变化')
        result.update(bridge_built=(p/'edem_bridge.dll').is_file(),log=audit_log(p/'exchange.csv',m['settings']))
    return result

def edem_plan_coupling(dem_step_s:float,cfd_step_s:float,end_s:float,max_distance_m:float,start_s:float=0.)->dict:
    """生成 Fluent 3D 双精度单计算进程的稀相阻力双向适配源码和同步表。需另行编译和联机验收，不启动求解。"""
    s,n=schedule(dem_step_s,cfd_step_s,start_s,end_s,max_distance_m)
    p=lab.fresh('Coupling')
    require(all(str(x).isascii() and not any(c in str(x) for c in '%!"\r\n') for x in [p,E]),'适配源码目录请用 ASCII 路径')
    for k in FILES:shutil.copyfile(CODE/k,p/k)
    opts=dict(s,ED_DLL=(p/'edem_bridge.dll').as_posix(),ED_LOG=(p/'exchange.csv').as_posix())
    (p/'settings.h').write_text(''.join(f'#define {k} {json.dumps(v)}\n' for k,v in opts.items()),encoding='ascii')
    cmd=f'''@echo off
setlocal
cd /d "%~dp0"
cl /nologo /std:c++17 /MD /EHsc /LD /utf-8 /I"{SDK / 'Core'}" /I"{SDK / 'Coupling'}" bridge.cpp /link "{LIB}" /OUT:edem_bridge.dll
exit /b %ERRORLEVEL%
'''
    (p/'compile.cmd').write_text(cmd,encoding='ascii')
    with (p/'sync.csv').open('w',encoding='ascii',newline='') as f:
        w=csv.writer(f);w.writerow(['exchange','start_s','end_s','dem_ticks','cumulative_ticks'])
        for i in range(n):w.writerow([i+1,start_s+i*cfd_step_s,start_s+(i+1)*cfd_step_s,s['ED_SUBSTEPS'],(i+1)*s['ED_SUBSTEPS']])
    (p/'README.md').write_text(INSTRUCTIONS.replace('@LIB@',str(E/'lib')).replace('@BIN@',str(E/'bin')),encoding='utf8')
    hashes={f.name:sha(f) for f in p.iterdir()}
    write(p/'manifest.json',dict(created=now(),tools=TOOLS,settings=s,steps=n,hashes=hashes))
    return dict(path=str(p),folder=p.name,steps=n,settings=s,status=edem_coupling_status(p.name),solver_started=False,live_verified=False)

INSTRUCTIONS="""# 自研实验性接口，未做 Fluent 联机验收

限 Windows x64、瞬态、三维双精度、一个计算进程、单相静止网格。稀相球形等体积 Schiller–Naumann 阻力，最近单元中心映射，一次显式交换保持一个流体步。无浮力、热交换、孔隙率修正或转矩反馈。核对 SI 坐标、流体区域和距离阈值，勿用于密相或隔壁单元串扰明显的网格。禁止与其他同类源叠加。包内含绝对路径，迁移需重建。

1. 在 x64 MSVC 开发者终端编译 compile.cmd，检查 EDEM SDK 和 ABI。启动 Fluent 的进程 PATH 需包含 @LIB@ 和 @BIN@。在 Fluent 编译 UDF 时仅添加 fluent_adapter.c 及两个头文件 settings.h、exchange.h。勿加载来源不明的库。
2. 仅在获准求解后，使用专用测试副本，核对双方时间、固定步长与 sync.csv。确认本机仅目标 EDEM 打开耦合服务。预留独占 UDM 0 至 5，初始化 Fluent，执行按需函数 em_connect。将 em_stage_forces 挂 Adjust，全部流体区三向动量源分别挂 em_x、em_y、em_z，将 em_sync 挂 Execute At End。
3. 先人工验收一个流体步。检查 exchange.csv 的步号、流体和颗粒时间、颗粒数、单元数、相对力残差、返回码。只有成功且匹配才可继续。异常、回退或重复步立即停止双方，从同一检查点新建同步包。日志不含回滚机制，求解器可能部分推进。断开前解除挂接，执行 em_disconnect，随后关闭服务。
"""


def exchange(p,c,distance):
    require(math.isfinite(distance) and distance>0 and np.isfinite(p).all() and np.isfinite(c).all()
            and (p[:,6]>0).all() and (c[:,6:9]>0).all(),'交换量无效')
    idx=[]
    for pos in np.array_split(p[:,:3],1+len(p)//2048):
        r2=((pos[:,None,:]-c[None,:,:3])**2).sum(2)
        require((r2.min(1)<=distance**2).all(),'颗粒与最近单元中心的距离超出阈值')
        idx.append(r2.argmin(1))
    idx=np.concatenate(idx)
    d=np.cbrt(6*p[:,6]/np.pi)
    du=c[idx,3:6]-p[:,3:6];mu=c[idx,7]
    re=c[idx,6]*np.linalg.norm(du,axis=1)*d/mu
    f=du*(3*np.pi*mu*d*np.where(re<1000,1+.15*re**.687,.44*re/24))[:,None]
    s=np.zeros((len(c),3))
    np.add.at(s,idx,-f/c[idx,8,None])
    balance=abs(f.sum(0)+(s*c[:,8,None]).sum(0)).sum()/(abs(f).sum() or 1.)
    require(np.isfinite(s).all() and np.isfinite(f).all() and balance<=1e-9,'动量交换不平衡')
    return idx,f,s,float(balance)

def edem_replay_coupling(path:str,time_s:float,cells:list[Cell],max_distance_m:float,fluid_source:str,
                         time_tolerance_s:float=.0005,particle:str='')->dict:
    """以一帧已存 DEM 及给定流体单元回放双向阻力，输出每粒受力与每单元反向源项。fluid_source 须注明测试或实测来源。"""
    require(1<=len(cells)<=256 and fluid_source.strip() and 0<=time_tolerance_s<time_s and math.isfinite(time_s),'需 1 至 256 个有来源的单元和有效时间范围')
    c=np.array([x.center_m+x.velocity_m_s+[x.density_kg_m3,x.viscosity_pa_s,x.volume_m3] for x in cells],float)
    require(len(np.unique(c[:,:3],axis=0))==len(c),'重复单元中心')
    deck=source(path);fp=fingerprint(deck)
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        dest=Path(tmp)/'frames';dest.mkdir()
        a=bridge('samples',deck,start=time_s-time_tolerance_s,end=time_s+time_tolerance_s,stride=1,particle=particle,box=None,dest=str(dest),max_frames=2,timeout=300)
        require(len(a['rows'])==1 and a['rows'][0]['count']>0,'时间范围应只包含一帧且颗粒数须大于零')
        with np.load(dest/'00000.npz',allow_pickle=False) as data:
            p=np.column_stack([data['pos'],data['vel'],data['vol']]).astype(float)
            ids=data['ids']
    require(fp==fingerprint(deck),'回放过程中工程有变化')
    idx,f,s,balance=exchange(p,c,max_distance_m)
    folder=lab.fresh('Exchange')
    np.savez(folder/'validation.npz',p=p,c=c,force=f,source=s,ids=ids,cell=idx)
    with (folder/'particles.csv').open('w',newline='',encoding='ascii') as fh:
        w=csv.writer(fh);w.writerow(['id','cell','Fx_N','Fy_N','Fz_N'])
        w.writerows((int(i),j,*v) for i,j,v in zip(ids,idx,f))
    with (folder/'fluid.csv').open('w',newline='',encoding='ascii') as fh:
        w=csv.writer(fh);w.writerow(['cell','x_m','y_m','z_m','u','v','w','rho','mu','volume_m3','Sx_N_m3','Sy_N_m3','Sz_N_m3'])
        w.writerows((i,*row,*v) for i,(row,v) in enumerate(zip(c,s)))
    r=dict(path=str(folder),deck=str(deck),time_s=a['rows'][0]['time_s'],particles=len(p),cells=len(c),
           fluid_source=fluid_source,particle=particle,max_distance_m=max_distance_m,relative_imbalance=balance,
           particle_force_N=f.sum(0).tolist(),fluid_force_N=(s*c[:,8,None]).sum(0).tolist(),solver_started=False,offline=True)
    write(folder/'manifest.json',dict(r,source_hashes=fp,tools=TOOLS,created=now()))
    return r
