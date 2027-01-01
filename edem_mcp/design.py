"""受限量纲表达式、实验设计以及只读黑盒候选排名。"""
import ast,math,itertools,json
from typing import Literal
from pydantic import Field
import numpy as np
from .core import *
from .configure import Item,Name
from .tables import read_table
from .quantities import convert,FACTORS
from .analytics import output,table
from . import decks,engineering,calibration

# 顺序为长度、质量、时间和角度。角度保留独立维度，禁止把角速度当频率。
DIMS={'1':(0,0,0,0),'m':(1,0,0,0),'s':(0,0,1,0),'kg':(0,1,0,0),'kg/s':(0,1,-1,0),'kg/m3':(-3,1,0,0),
      'Pa':(-1,1,-2,0),'m/s':(1,0,-1,0),'m/s2':(1,0,-2,0),'rad':(0,0,0,1),'rad/s':(0,0,-1,1),'rad/s2':(0,0,-2,1),
      'J':(2,1,-2,0),'W':(2,1,-3,0),'Nm':(2,1,-2,-1),'N':(1,1,-2,0),'m3':(3,0,0,0),'Hz':(0,0,-1,0),'1/s':(0,0,-1,0)}
def dim(u):
    matches=[k for k in DIMS if u in FACTORS[k]]
    require(len(matches)==1,'不支持的单位 '+u)
    return matches[0]
def si(x,u):
    if isinstance(x,str):
        try:x=float(x)
        except ValueError:return convert(x,dim(u))[1]['si']
    return convert(x,u)[1]['si'] if u in ('rpm','deg') else convert(str(x)+' '+u,dim(u))[1]['si']
def expression(text,values):
    require(len(text)<=256,'表达式太长')
    try:tree=ast.parse(text,mode='eval')
    except (ValueError,SyntaxError,RecursionError) as ex:raise ValueError('表达式无效') from ex
    require(sum(1 for n in ast.walk(tree))<=64,'表达式过长')
    def calc(n):
        if isinstance(n,ast.Name) and n.id in values:return values[n.id]
        if isinstance(n,ast.Constant) and type(n.value) in (int,float):
            require(math.isfinite(n.value),'非常量');return float(n.value),DIMS['1']
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)):
            x,u=calc(n.operand);return (-x if isinstance(n.op,ast.USub) else x),u
        require(isinstance(n,ast.BinOp),'只接受前序变量、常数及四则运算')
        x,u=calc(n.left);y,v=calc(n.right)
        if isinstance(n.op,(ast.Add,ast.Sub)):
            require(u==v,'加减量纲不一致')
            result=x+y if isinstance(n.op,ast.Add) else x-y
        elif isinstance(n.op,(ast.Mult,ast.Div)):
            sign=1 if isinstance(n.op,ast.Mult) else -1
            require(sign==1 or y!=0,'分母为零')
            result=x*y if sign==1 else x/y;u=tuple(a+sign*b for a,b in zip(u,v))
        else:raise ValueError('不支持此运算')
        require(math.isfinite(result),'计算溢出')
        return result,u
    return calc(tree.body)

class Variable(Item):
    name:Name
    unit:str
    values:list[float|str]=Field(default=[],max_length=256)
    formula:str=''
    low:float|str|None=None
    high:float|str|None=None
    field:Literal['','density','poisson','restitution','rolling_friction','static_friction','shear_pa','factory_start_s','gravity','recipe']=''
    target:str=''
def design(variables,file):
    names=[x.name for x in variables]
    require(1<=len(names)==len(set(names))<=32,'变量重名或数量越界')
    roots=[x for x in variables if not x.formula]
    require(roots and not any(x.formula and x.values for x in variables),'变量与公式冲突')
    if file:
        raw,h=read_table(file)
        require(not any(x.values for x in roots) and set(raw[0])=={x.name for x in roots},'表头与自变量不符或重复指定')
    else:
        require(0<math.prod(len(x.values) for x in roots)<=512,'工况数要求 1 到 512')
        raw=[dict(zip([v.name for v in roots],row)) for row in itertools.product(*(v.values for v in roots))];h=None
    require(len(raw)<=512,'工况太多')
    rows=[];seen=set()
    for r in raw:
        values={}
        for v in variables:
            u=DIMS[dim(v.unit)]
            if v.formula:
                x,actual=expression(v.formula,values)
                require(actual==u,'公式量纲冲突 '+v.name)
            else:x=si(r[v.name],v.unit)
            require((v.low is None or x>=si(v.low,v.unit)) and (v.high is None or x<=si(v.high,v.unit)),'变量越界 '+v.name)
            values[v.name]=(x,u)
        sig=tuple(format(x,'.13g') for x,u in values.values())
        require(sig not in seen,'重复工况');seen.add(sig)
        rows.append({k:x for k,(x,u) in values.items()})
    return rows,h

def set_scalar(recipe,target,value,dimensional):
    import re
    require(re.fullmatch(r'(?:base\.)?(?:materials|contacts|particles|motions|factories|factory_edits|packing|boxes|inlets|placements|geometry_copies)\.\d{1,3}\.[a-zA-Z_0-9]+(?:\.[012])?',target),'配方路径不在白名单')
    keys=target.split('.');obj=recipe
    for key in keys[:-1]:
        k=int(key) if key.isdigit() else key
        require(isinstance(obj,list) and type(k)==int and k<len(obj) or isinstance(obj,dict) and k in obj,'配方索引或对象不存在')
        obj=obj[k]
    require(isinstance(obj,(dict,list)),'目标不是可扫描字段')
    key=keys[-1];field=keys[-2] if key.isdigit() else key
    unit={'density_kg_m3':'kg/m3','shear_pa':'Pa','poisson':'1','rolling':'1','static':'1','restitution':'1','radius_m':'m','length_m':'m','height_m':'m',
          'start_s':'s','end_s':'s','center_m':'m','size_m':'m','half_u_m':'m','half_v_m':'m','contact_m':'m','start_m':'m','end_m':'m','point_m':'m','omega_rad_s':'rad/s','velocity_range_m_s':'m/s','omega_range_rad_s':'rad/s','scale':'1','translate_m':'m','pivot_m':'m','angle_deg':'deg','overlap_pct':'%','velocity_m_s':'m/s','rpm':'rpm','solid_fraction':'1'}.get(field)
    if field=='acceleration':unit='rad/s2' if obj['kind'].endswith('Rotation') else 'm/s2'
    if field=='speed':unit='rpm' if obj['kind'].endswith('Rotation') else 'm/s'
    if field=='total' and obj.get('basis')=='number':unit='1'
    if field=='rate_per_s' and obj.get('basis')=='number':unit='1/s'
    if field in ('rate_per_s','total') and obj.get('basis')=='mass':unit='kg/s' if field=='rate_per_s' else 'kg'
    k=int(key) if key.isdigit() else key
    require(isinstance(obj,list) and type(k)==int and k<len(obj) or isinstance(obj,dict) and k in obj,'配方标量缺失')
    require(unit and dim(unit)==dimensional and type(obj[k]) in (int,float),'标量不存在、单位错误或未纳入白名单')
    old=obj[k];obj[k]=value/FACTORS[dimensional][unit]
    return dict(field=target,old=old,new=obj[k],unit=unit)

def edem_design_matrix(variables:list[Variable],provenance:str,file:str='',path:str='',recipe:engineering.Recipe|None=None,
                       budget:calibration.Batch|None=None)->dict:
    """输入变量、公式、范围和可选单表。绑定已支持的补丁或配方标量后生成非求解工作流 JSON，按 SI 返回。"""
    require(provenance.strip(),'缺少参数来源')
    rows,h=design(variables,file)
    bindings=[v for v in variables if v.field]
    require(len(set((v.field,v.target) for v in bindings))==len(bindings) and all(v.target for v in bindings),'字段冲突或缺目标')
    require(bool(path)==bool(bindings) and (bool(recipe)==any(v.field=='recipe' for v in bindings)),'工程、配方和字段不匹配')
    out=output();steps=[];differences=[];seen=set();input_hash=None
    if path:
        require(len(rows)<=24,'独立工作流最多 24 个工况')
        p=source(path);fp=fingerprint(p);input_hash=digest(fp);before=inspect_deck(p)
        if recipe:snapshot=bridge('snapshot',p,timeout=240)
        for i,row in enumerate(rows):
            args=recipe.model_dump(mode='json') if recipe else {};diff=[]
            for v in bindings:
                val=row[v.name];u=dim(v.unit)
                if recipe:
                    require(v.field=='recipe','配方与补丁分开扫描')
                    diff.append(set_scalar(args,v.target,val,u))
                elif v.field=='gravity':
                    require(v.target in ('x','y','z') and u=='m/s2','重力轴或量纲无效')
                    args.setdefault('gravity',list(before['gravity']))['xyz'.index(v.target)]=val
                else:
                    require(u==dict(density='kg/m3',shear_pa='Pa',factory_start_s='s').get(v.field,'1'),'补丁单位错误')
                    args.setdefault(v.field,{})[v.target]=val
            if recipe:engineering.prepare(engineering.Recipe(**args),snapshot,before)
            else:diff=decks.changes(before,args)
            differences.append(dict(case='Case%03d'%i,changes=diff))
            require(digest(args) not in seen,'绑定后出现重复工况')
            seen.add(digest(args))
            steps.append(dict(name='Case%03d'%i,path=str(p),action='recipe' if recipe else 'patch',args=args))
        require(fp==fingerprint(p),'设计期间工程变化')
    record=dict(differences=differences,provenance=provenance,variables=[v.model_dump() for v in variables],table_sha256=h,source_sha256=input_hash,
                units={v.name:dim(v.unit) for v in variables},rows=rows,solver_started=False,
                budget=dict(per_case=budget.model_dump(),timeout_s_per_segment=budget.timeout_s,step_count=math.ceil(budget.total_time_s/budget.step_s)*len(rows)) if budget else None)
    table(out/'design.csv',rows);write(out/'matrix.json',record)
    files=[out/'matrix.json',out/'design.csv']
    if steps:
        write(out/'workflow.json',dict(version='1.0',nodes=steps,provenance=provenance))
        files.append(out/'workflow.json')
    return dict(cases=len(rows),differences=differences,preview=rows[:10],units=record['units'],budget=record['budget'],artifacts=list(map(str,files)),solver_started=False)

class Metric(Item):
    name:Name
    operation:Literal['peak','min','time_mean','integral','above_s','formula']
    column:str=''
    threshold:float|None=None
    formula:str=''
    output_unit:str
class Metrics(Item):
    object_id:str=Field(min_length=1)
    time_column:str
    time_unit:str
    start_s:float
    end_s:float
    units:dict[str,str]
    metrics:list[Metric]=Field(min_length=1,max_length=40)
    max_gap_s:float=Field(gt=0)
def metrics(rows,spec):
    require(dim(spec.time_unit)=='s' and spec.end_s>spec.start_s,'秒数窗口无效')
    t=np.array([si(r[spec.time_column],spec.time_unit) for r in rows])
    require(len(t)>1 and np.all(np.diff(t)>0) and t[0]<=spec.start_s<spec.end_s<=t[-1],'乱序或窗口未覆盖')
    active=(t[:-1]<spec.end_s)&(t[1:]>spec.start_s)
    require(np.all(np.diff(t)[active]<=spec.max_gap_s*(1+1e-10)),'采样间距超限')
    times=np.r_[spec.start_s,t[(t>spec.start_s)&(t<spec.end_s)],spec.end_s]
    result={};values={}
    for m in spec.metrics:
        require(m.name not in result,'重名指标')
        if m.operation=='formula':
            x,u=expression(m.formula,values)
        else:
            require(m.column in spec.units,'未声明字段单位')
            unit=spec.units[m.column];u=DIMS[dim(unit)]
            y=np.interp(times,t,[si(r[m.column],unit) for r in rows])
            if m.operation=='peak':x=y.max()
            if m.operation=='min':x=y.min()
            if m.operation in ('time_mean','integral'):
                x=np.trapezoid(y,times)
                if m.operation=='time_mean':x/=times[-1]-times[0]
                else:u=tuple(a+b for a,b in zip(u,DIMS['s']))
            if m.operation=='above_s':
                require(m.threshold is not None,'缺少阈值')
                th=si(m.threshold,unit);x=0.;u=DIMS['s']
                for a,b,dt in zip(y,y[1:],np.diff(times)):
                    if min(a,b)>th:x+=dt
                    elif max(a,b)>th:x+=dt*(max(a,b)-th)/abs(b-a)
        base=dim(m.output_unit)
        require(u==DIMS[base] and math.isfinite(x),'指标量纲不一致或非有限')
        values[m.name]=(float(x),u);result[m.name]=float(x)/FACTORS[base][m.output_unit]
    return result
def edem_metric_recipe(files:list[str],spec:Metrics)->dict:
    """按对象声明复用同一时间窗和指标，线性插值、梯形积分、阈值时长或受限公式。单个输入文件应只包含指定对象。"""
    require(1<=len(files)<=30 and len(set(files))==len(files),'工况数量或重复文件')
    out=output();data=[]
    for file in files:
        raw,key=read_table(file)
        if 'object_id' in raw[0]:
            raw=[x for x in raw if x['object_id']==spec.object_id]
            require(raw,'对象不存在')
        data.append(dict(path=file,sha256=key,**metrics(raw,spec)))
    write(out/'recipe.json',spec.model_dump());table(out/'metrics.csv',data)
    return dict(items=data,object_id=spec.object_id,artifacts=[str(out/'recipe.json'),str(out/'metrics.csv')],sampling='分段线性，禁止外推')


class Observation(Item):
    variables:dict[str,float]
    responses:dict[str,float]
    source:str=Field(min_length=1)
def edem_optimize(history:list[Observation],objectives:dict[str,Literal['min','max']],candidates:list[dict[str,float]],
                  budget:int,units:dict[str,str],length_scale:float=.35,holdout:list[Observation]|None=None,
                  reruns:list[Observation]|None=None)->dict:
    """归一化径向基代理模型。可用 reruns 按变量精确匹配候选，比较用户提供的复算值。对照不参与训练，预算为建议数。"""
    require(3<=len(history)<=300 and 1<=budget<=len(candidates)<=1000 and 1<=len(objectives)<=8 and .01<=length_scale<=10,'样本、预算或尺度无效')
    keys=sorted(history[0].variables);names=list(objectives)
    require(1<=len(keys)<=20 and not set(keys)&set(names) and set(units)==set(keys+names) and all(units.values()),'参数和响应需要逐项唯一名称及单位')
    require(all(sorted(r.variables)==keys and set(r.responses)==set(names) and r.source.strip() for r in history) and all(sorted(c)==keys for c in candidates),'变量或响应不一致')
    data=np.array([[r.variables[k] for k in keys] for r in history]+[[c[k] for k in keys] for c in candidates])
    require(np.isfinite(data).all() and len(np.unique(data,axis=0))==len(data),'参数重复或无效')
    lo=data[:len(history)].min(0);span=np.ptp(data[:len(history)],axis=0)
    require(np.all(span>0),'设计参数无变化')
    x=(data-lo)/span
    require(np.all((x>=0)&(x<=1)),'不外推；候选必须位于历史范围内')
    y=np.array([[r.responses[k] for k in names] for r in history]);center=y.mean(0)
    train=x[:len(y)];pool=x[len(y):]
    def kernel(x,z):return np.exp(-((x[:,None,:]-z)**2).sum(2)/(2*length_scale**2))
    mat=kernel(train,train)+1e-7*np.eye(len(train));coef=np.linalg.solve(mat,y-center)
    cross=kernel(pool,train);pred=center+cross@coef
    unc=np.sqrt(np.maximum(0,1-(cross*np.linalg.solve(mat,cross.T).T).sum(1)))
    sens=np.einsum('ij,ijk,jl->ikl',cross,(train[None,:,:]-pool[:,None,:])/(length_scale**2*span),coef)
    sign=np.array([1 if objectives[k]=='min' else -1 for k in names])
    def front(values):
        values=values*sign
        return [int(i) for i,r in enumerate(values) if not np.any((values<=r).all(1)&(values<r).any(1))]
    pf=front(pred);order=sorted(range(len(pool)),key=lambda i:(i not in pf,-unc[i],i))
    ranked=[dict(index=i,variables=candidates[i],predicted=dict(zip(names,pred[i].tolist())),relative_uncertainty=float(unc[i]),
                 pareto=i in pf,sensitivity={k:dict(zip(names,v)) for k,v in zip(keys,sens[i].tolist())},verified=False) for i in order]
    comparisons=[]
    if reruns is not None:
        require(1<=len(reruns)<=len(candidates),'复算数量无效')
        positions={tuple(c[k] for k in keys):i for i,c in enumerate(candidates)}
        matched=set()
        for r in reruns:
            require(sorted(r.variables)==keys and set(r.responses)==set(names) and r.source.strip(),'复算字段或来源无效')
            i=positions.get(tuple(r.variables[k] for k in keys))
            require(i is not None and i not in matched,'复算点不在候选集或重复')
            matched.add(i)
            residual={k:r.responses[k]-float(pred[i,j]) for j,k in enumerate(names)}
            require(all(np.isfinite(v) for v in residual.values()),'复算偏差非有限')
            comparisons.append(dict(index=i,source=r.source,observed=r.responses,
                observed_minus_prediction=residual,trained_on_rerun=False,native_verified=False))
    validation=None
    if holdout is not None:
        require(1<=len(holdout)<=300 and all(sorted(r.variables)==keys and set(r.responses)==set(names) and r.source.strip() for r in holdout),'留出集字段不一致')
        test=np.array([[v.variables[k] for k in keys] for v in holdout])
        require(len(np.unique(np.vstack([test,data]),axis=0))==len(test)+len(data),'留出集与训练或候选点重合')
        tx=(test-lo)/span
        require(np.all((tx>=0)&(tx<=1)),'留出超出训练范围')
        estimate=center+kernel(tx,train)@coef
        errors=estimate-np.asarray([[v.responses[k] for k in names] for v in holdout])
        validation=dict(count=len(test),rmse=dict(zip(names,np.sqrt(np.mean(errors**2,axis=0)).tolist())),
                        mae=dict(zip(names,np.abs(errors).mean(0).tolist())),trained_on_holdout=False)
    # 留一误差由核矩阵求逆对角项计算，中心按每次去掉该样本之后重算。
    inverse=np.linalg.solve(mat,np.eye(len(train)))
    centers=(y.sum(0)-y)/(len(train)-1)
    errors=(inverse@y-inverse.sum(1)[:,None]*centers)/np.diag(inverse)[:,None]
    diagnostic=dict(rmse=dict(zip(names,np.sqrt(np.mean(errors**2,axis=0)).tolist())),
        mae=dict(zip(names,np.mean(np.abs(errors),axis=0).tolist())),
        max_abs=dict(zip(names,np.max(np.abs(errors),axis=0).tolist())),
        basis='固定训练设计变量尺度及核参数，逐一移除响应后重估均值。训练诊断不替代独立留出或真实复算。')
    dest=output()/'predictions.json'
    write(dest,dict(leave_one_out=diagnostic,validation=validation,holdout=[r.model_dump() for r in holdout or []],history=[v.model_dump() for v in history],objectives=objectives,units=units,ranking=ranked,budget=budget,length_scale=length_scale,rerun_comparisons=comparisons))
    return dict(leave_one_out=diagnostic,validation=validation,proposed=ranked[:min(30,budget)],budget=budget,historical_front=front(y),predicted_front=pf,solver_started=False,rerun_comparisons=comparisons,
        warnings=['按预测非支配性和核插值不确定度排序，非置信区间。需真实复算并回填有来源响应后再更新。'],artifacts=[str(dest)])
