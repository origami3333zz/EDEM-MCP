"""多试验评分、休止角拟合、离线载荷和 SDK 接口探测。"""
import shutil,os,subprocess,re,math,json,csv,html
from pathlib import Path
from typing import Literal
from pydantic import Field
import numpy as np
from .analytics import extract,Query,output,lines,table
from .configure import Item,Vec,Box,check_box,unique
from .core import write,require,E,safe,sha,now,TOOLS,read
class Observation(Item):
    case:str=Field(min_length=1)
    metric:str=Field(min_length=1)
    unit:str=Field(min_length=1)
    source:str=Field(min_length=1)
    repeats:list[float]=Field(min_length=1)
    uncertainty:float=Field(ge=0)
    tolerance:float=Field(gt=0)
    weight:float=Field(default=1,gt=0)
    validation:bool=False
class Candidate(Item):
    label:str=Field(min_length=1)
    parameters:dict[str,float]
    seed:int
    model_version:str=Field(min_length=1)
    predictions:dict[str,float]
    failure:str=''
def edem_multi_score(targets:list[Observation],candidates:list[Candidate],parameter_units:dict[str,str]|None=None)->dict:
    """多工况多指标离线评价。预测键为 工况/指标/单位。按容差归一、加权 RMS 和 Pareto 比较，独立验证不参与训练排序。"""
    from .unit_io import parameter_units as validate_units
    validate_units(parameter_units or {},candidates)
    require(1<=len(candidates)<=500 and len(targets)<=100,'候选或目标数量越界')
    names=[x.case+'/'+x.metric+'/'+x.unit for x in targets]
    unique(names);unique([x.label for x in candidates])
    folder=output();scores=[];vectors={}
    for c in candidates:
        unknown=set(c.predictions)-set(names)
        require(not targets or not unknown,'未知预测或单位不符 '+str(unknown))
        error=c.failure or ('缺少 '+str(sorted(set(names)-set(c.predictions))) if set(names)-set(c.predictions) else '')
        score=dict(label=c.label,failure=error,fit=None,validation=None,pareto=None)
        if not error:
            for val,label in [(False,'fit'),(True,'validation')]:
                selected=[(n,t) for n,t in zip(names,targets) if t.validation==val]
                if not selected:continue
                err=[abs(c.predictions[k]-float(np.mean(t.repeats)))/t.tolerance for k,t in selected]
                score[label]=math.sqrt(sum(x*x*t.weight for x,(_,t) in zip(err,selected))/sum(t.weight for k,t in selected))
                if not val:vectors[c.label]=np.array(err)
        scores.append(score)
    for row in scores:
        v=vectors.get(row['label'])
        if v is not None:row['pareto']=not any(np.all(w<=v) and np.any(w<v) for w in vectors.values())
    scores.sort(key=lambda x:x['fit'] if x['fit'] is not None else math.inf)
    table(folder/'scores.csv',scores)
    design=dict(parameter_units=parameter_units or {},targets=[x.model_dump() for x in targets],candidates=[x.model_dump() for x in candidates],scores=scores,
                version=TOOLS,method='重复测量算术平均，绝对偏差按容差归一，训练组按权重计算均方根。测量不确定度独立保留。')
    write(folder/'design.json',design)
    (folder/'report.html').write_text('<!doctype html><meta charset=utf-8><title>标定比较</title><h1>标定候选比较</h1><p>独立计算，未提交求解。缺验证工况不判定唯一最优。</p><pre>'+html.escape(json.dumps(design,ensure_ascii=False,indent=2))+'</pre>','utf8')
    return dict(ranking=scores[:30],validation_present=any(x.validation for x in targets),actual_backend='独立计算',solver_started=False,
                warnings=['比较只针对传入的目标及预测，缺实测或独立验证时不能确定唯一最优材料。'],artifacts=[str(folder/k) for k in ('design.json','scores.csv','report.html')])
def fit_surface(positions,box,h,v,bins):
    x=positions[:,h];y=positions[:,v]
    boundaries=np.linspace(box[0][h],box[1][h],bins+1)
    top=[]
    for lo,hi in zip(boundaries,boundaries[1:]):
        z=y[(x>=lo)&(x<hi)]
        if len(z)>=3:top.append(((lo+hi)/2,float(np.quantile(z,.95))))
    require(len(top)>=7,'有效截面少于七箱')
    peak=max(range(len(top)),key=lambda i:top[i][1])
    def line(data):
        require(len(data)>=4,'峰值一侧有效箱不足')
        u,w=np.array(data).T
        a,b=np.polyfit(u,w,1)
        return dict(angle_deg=math.degrees(math.atan(abs(a))),slope=a,rms_m=math.sqrt(float(np.mean((w-a*u-b)**2))),bins=len(data))
    left,right=line(top[:peak+1]),line(top[peak:])
    require(left['slope']>0 and right['slope']<0,'截面不是左右两坡结构')
    return left,right
def edem_repose(path:str,box_m:Box,start_s:float,end_s:float,speed_limit_m_s:float,angle_range_deg:float,
                horizontal:Literal['X','Y','Z']='X',vertical:Literal['X','Y','Z']='Z',bins:int=24)->dict:
    """静态堆积角。box_m 为用户选定排壁截面，竖轴向上，至少三帧。分箱 95% 高度分别拟合两坡。"""
    check_box(box_m)
    require(horizontal!=vertical and 8<=bins<=200 and end_s>start_s>=0 and speed_limit_m_s>0 and angle_range_deg>0,'截面方向、时间或稳定阈值不符')
    folder,r,_=extract(path,Query(start_s=start_s,end_s=end_s,box_m=box_m,columns=['position','velocity']))
    require(r['frames']>=3 and not r['missing_fields'],'缺速度字段或稳定窗口不足')
    rows=[]
    for t,group in __import__('itertools').groupby(lines(folder/'data.jsonl'),lambda x:x['time_s']):
        records=list(group)
        speeds=np.linalg.norm([x['velocity'] for x in records],axis=1)
        l,b=fit_surface(np.array([x['position'] for x in records]),box_m,'XYZ'.index(horizontal),'XYZ'.index(vertical),bins)
        rows.append(dict(time_s=t,left_deg=l['angle_deg'],right_deg=b['angle_deg'],rms_left_m=l['rms_m'],rms_right_m=b['rms_m'],speed_p95_m_s=float(np.quantile(speeds,.95))))
    require(len(rows)==r['frames'],'窗口存在无颗粒帧')
    angles=np.array([[x['left_deg'],x['right_deg']] for x in rows])
    stable=max(x['speed_p95_m_s'] for x in rows)<=speed_limit_m_s and np.ptp(angles,axis=0).max()<=angle_range_deg
    dest=output();table(dest/'fit.csv',rows)
    return dict(stable=bool(stable),degrees=float(angles.mean()) if stable else None,last=rows[-1],artifacts=[str(dest/'fit.csv'),str(folder/'manifest.json')],
                warnings=['颗粒中心截面估算，所选截面需排除侧壁和底部。速度和角度波动均满足输入阈值才给出稳定角。'])
class Load(Item):
    time_s:float=Field(ge=0)
    body:str=Field(min_length=1)
    point_m:Vec
    force_N:Vec
    moment_Nm:Vec
class Pose(Item):
    time_s:float=Field(ge=0)
    center_m:Vec
    quaternion:list[float]=Field(min_length=4,max_length=4)
def edem_mbd_replay(loads:list[Load],poses:list[Pose],dem_step_s:float,max_pose_gap_s:float|None=None)->dict:
    """单刚体 MBD 离线回放。世界系 SI。max_pose_gap_s 可限制载荷时窗内姿态采样的最大间隔，超限不插值。"""
    require(len(poses)>=2 and 2<=len(loads)<=50000 and type(dem_step_s) in (int,float)
            and math.isfinite(dem_step_s) and dem_step_s>0,'时间步或样本量不符')
    require(max_pose_gap_s is None or (type(max_pose_gap_s) in (int,float) and math.isfinite(max_pose_gap_s)
            and max_pose_gap_s>0),'姿态间隔上限必须为有限正数')
    times=np.asarray([x.time_s for x in poses])
    require(np.all(np.diff(times)>0) and len({v.body for v in loads})==1 and loads[0].body.strip(),'要求单一刚体和有序姿态')
    require(all(a.time_s<b.time_s for a,b in zip(loads,loads[1:])),'载荷时刻重复或倒退')
    require(times[0]<=loads[0].time_s and loads[-1].time_s<=times[-1],'载荷时钟越界')
    largest=0.
    for i,(a,b) in enumerate(zip(poses,poses[1:])):
        if b.time_s<=loads[0].time_s or a.time_s>=loads[-1].time_s:continue
        gap=b.time_s-a.time_s
        largest=max(largest,gap)
        if max_pose_gap_s is not None:
            tol=min(2*math.ulp(b.time_s),max_pose_gap_s*1e-9)
            require(gap<=max_pose_gap_s+tol,f'姿态断档：索引 {i} 至 {i+1}，间隔 {gap:g} s')
    require(all(abs(math.hypot(*v.quaternion)-1)<1e-7 for v in poses),'要求单位四元数')
    result=[];impulse=np.zeros(3)
    for i,v in enumerate(loads):
        t=v.time_s
        require(times[0]<=t<=times[-1] and abs((t-loads[0].time_s)-i*dem_step_s)<dem_step_s*1e-6,'时钟越界、掉帧或步长不一致')
        j=min(int(np.searchsorted(times,t,side='right')),len(poses)-1)
        a,b=poses[j-1:j+1];f=(t-a.time_s)/(b.time_s-a.time_s)
        c=(1-f)*np.array(a.center_m)+f*np.array(b.center_m)
        q,r=np.array(a.quaternion),np.array(b.quaternion)
        q=q/np.linalg.norm(q)
        r=r/np.linalg.norm(r)
        if q@r<0:r=-r
        angle=math.acos(np.clip(q@r,-1,1))
        rot=q if angle<1e-8 else (math.sin((1-f)*angle)*q+math.sin(f*angle)*r)/math.sin(angle)
        rot=rot/np.linalg.norm(rot)
        F=np.array(v.force_N);M=v.moment_Nm+np.cross(v.point_m-c,F)
        if i:impulse+=(F+loads[i-1].force_N)*dem_step_s/2
        require(np.isfinite(M).all() and np.isfinite(impulse).all(),f'载荷索引 {i} 的力矩或冲量超出范围')
        result.append(dict(time_s=t,body=v.body,center_m=c.tolist(),quaternion=rot.tolist(),force_N=F.tolist(),moment_at_center_Nm=M.tolist(),reaction_N=(-F).tolist(),reaction_at_center_Nm=(-M).tolist()))
    folder=output();table(folder/'mbd.csv',result)
    write(folder/'inputs.json',dict(loads=[x.model_dump() for x in loads],poses=[x.model_dump() for x in poses],
                                    dem_step_s=dem_step_s,max_pose_gap_s=max_pose_gap_s))
    return dict(samples=len(result),last=result[-1],impulse_Ns=impulse.tolist(),connected=False,actual_backend='独立 MBD 离线交换',
                observed_max_pose_gap_s=largest,pose_gap_limit_checked=max_pose_gap_s is not None,
                artifacts=[str(folder/'mbd.csv'),str(folder/'inputs.json')],warnings=['反作用由输入推导，未与真实对端核对守恒。'])
def edem_sdk_probe(component:Literal['contact','body','factory','cuda','coupling'],compile_object:bool=False)->dict:
    """按本机 SDK 生成受控接口探测源文件。可用受信任的本机工具链做目标文件编译，不链接或装载外部库。"""
    root=E/'src/Api';folder=output()
    family,name,ns={'contact':('ContactModels','ContactModel','NApiCm'),'body':('ParticleBodyForce','ParticleBodyForce','NApiPbf'),
        'factory':('Factories','ParticleFactory','NApiFactory'),'cuda':('Cuda','CApiParticle',''),'coupling':('Coupling','IEDEMCoupling','')}[component]
    headers=sorted((root/family).glob('IPlugin'+name+'V*.h')) if ns else [root/family/(name+('.cuh' if component=='cuda' else '.h'))]
    require(headers and safe(headers[-1]).is_file(),'本机缺少指定 SDK 头文件')
    header=headers[-1];text=header.read_text('utf8',errors='replace')
    src='#include "'+header.name+'"\n'
    if ns:
        src+='#include "ICustomPropertyDataApi_1_0.h"\n#include <type_traits>\nusing PluginInterface = '+ns+'::'+header.stem+';\n'
        src+='static_assert(std::is_abstract<PluginInterface>::value,"SDK contract");\n'
        src+='extern "C" unsigned interface_size(){return sizeof(PluginInterface);}\n'
    source=folder/('probe.cu' if component=='cuda' else 'probe.cpp')
    source.write_text(src,'utf8')
    compiler=shutil.which('nvcc.exe' if component=='cuda' else 'cl.exe')
    result=dict(component=component,headers=[x.name for x in headers],header_sha256=sha(header),callbacks=sorted(set(re.findall(r'virtual\s+[\w:<>*& ]+\s+(\w+)\(',text))),
        compiler=compiler,compiled=False,linked=False,loaded=False,numeric_verified=False,connected=False,artifacts=[str(source)])
    if compile_object:
        if not compiler:result['blocked']='未发现匹配的编译器'
        else:
            from .safety import signature
            info=signature(Path(compiler))
            require(info['status']=='Valid' and any(x in info['signer'] for x in ('Microsoft','NVIDIA')),'编译器签名未核实')
            includes=['-I'+str(root/d) for d in (family,'Core','Coupling')]
            args=['-c',source.name,'-o','probe.obj'] if component=='cuda' else ['/nologo','/c','/EHsc','/std:c++17',source.name,'/Foprobe.obj']
            proc=subprocess.run([compiler]+includes+args,cwd=folder,stdin=subprocess.DEVNULL,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW,capture_output=True)
            result.update(compiled=proc.returncode==0 and (folder/'probe.obj').exists(),log=(proc.stdout+proc.stderr).decode('gbk','replace')[-800:])
    write(folder/'manifest.json',result)
    result['artifacts'].append(str(folder/'manifest.json'))
    return result
