"""在 MCP 原参数校验前处理显式量纲。只访问实际 Schema 的数值叶，不解释文本或任意对象键。"""
from copy import deepcopy
import re
from mcp.server.fastmcp.utilities.func_metadata import FuncMetadata
from .quantities import convert, dimension, FACTORS
from .core import require

PATTERN=r'^\s*[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\s*\S+\s*$'
MOTION={'travel':('m','rad'),'max_rate':('m/s','rad/s'),'max_acceleration':('m/s2','rad/s2'),
        'speed':('m/s','rpm'),'acceleration':('m/s2','rad/s2'),'amplitude':('m','rad')}
RATIOS=set('fraction opacity max_cv max_error ratio min_lacey max_slow_fraction max_layer_range min_coverage damping_ratio relative_permittivity'.split())
SPECIAL={
    'FactoryEdit':'rate_per_s','edem_controller_trace':'feedback','edem_statistics':'threshold',
    'edem_plan_physics':'pair_values','edem_plan_sweep':'values','edem_convert':'values',
    'edem_sieve':'reference_diameter','edem_size_distribution':'reference_diameter lower upper center spread',
    'edem_optimize':'candidates','Observation':'uncertainty tolerance repeats responses variables',
    'Property':'initial','Axis':'low high','Rule':'limit','Target':'observed tolerance',
    'Goal':'target tolerance','Metric':'threshold','Factory':'total rate_per_s','Model':'pairs',
    'Physics':'parameters observed absolute_tolerance','Convergence':'observations tolerance axis',
    'Run':'values parameters','Candidate':'predictions parameters',
}
def hint(owner,key):
    if key in MOTION and owner in ('Motion','Stroke','Oscillation','Knot'):return 'context'
    if key in SPECIAL.get(owner,'').split():return 'context'
    if key in RATIOS:return '1'
    return dimension(key)

def broaden(schema,name):
    """始终保留原始数字分支，单位输入转换后再过同一 Pydantic 模型。"""
    out=deepcopy(schema)
    def visit(node,key,unit):
        if node.get('type') in ('number','integer'):
            raw={k:node.pop(k) for k in list(node) if k not in ('default','title','description')}
            text=dict(type='string',pattern=PATTERN,maxLength=96)
            node['anyOf']=[raw,text]
            if key=='density_kg_m3':
                node['anyOf'].append(dict(type='object',properties=dict(basis={'const':'particle','type':'string'},
                    value={'anyOf':[deepcopy(raw),deepcopy(text)]}),required=['basis','value'],additionalProperties=False))
            node['description']=(node.get('description','')+' 数值或带单位字符串，按'+('上下文核对。' if unit=='context' else unit+' 换算。')).strip()
            return
        for part in node.get('anyOf',[]):
            if isinstance(part,dict):visit(part,key,unit)
        for k in ('items','additionalProperties'):
            if isinstance(node.get(k),dict):visit(node[k],key,unit)
    for owner,spec in [(name,out),*out.get('$defs',{}).items()]:
        for key,prop in spec.get('properties',{}).items():
            unit=hint(owner,key)
            if unit:visit(prop,key,unit)
    return out

def resolve(owner,key,parent,root,context,map_key,index):
    unit=hint(owner,key)
    if unit!='context':return unit
    if key in MOTION:
        rot=context.get('rot')
        return MOTION[key][int(rot)] if rot is not None else None
    if owner=='FactoryEdit':return {'mass':'kg/s','number':'1/s'}.get(parent.get('rate_basis'))
    if owner=='edem_controller_trace':return parent.get('feedback_unit')
    if owner=='edem_statistics':
        from .statistics import FIELD_UNITS
        return FIELD_UNITS.get(parent.get('field'))
    if owner=='Factory':
        if parent.get('basis')=='mass':return 'kg' if key=='total' else 'kg/s'
        if parent.get('basis')=='number':return '1' if key=='total' else '1/s'
    if owner=='Model':
        from .materials import MODEL_UNITS
        from .chains import BASE,EXTRAS
        model=parent.get('name')
        cols=(BASE|EXTRAS).get(model,[])
        if index is not None and index<len(cols):
            return MODEL_UNITS.get(model,{}).get(cols[index])
        return None
    if owner=='edem_plan_physics':
        return {'Linear Spring':'m/s','Hertz-Mindlin with JKR':'J/m2'}.get(parent.get('model'))
    if owner=='edem_plan_sweep':return '1'
    if owner=='Physics':
        if key=='parameters':return dimension(map_key)
        return {'fall':'m','slide':'m/s2','bounce':'m/s','rotation':'rad','bond':'Pa'}.get(parent.get('model'))
    if owner=='Axis':return dimension(parent.get('field',''))
    if owner in ('Target','Rule'):
        metric=parent.get('metric','')
        return '1' if metric=='count' else dimension(metric)
    if owner=='Convergence' and key=='axis':return dimension(parent.get('varying',''))
    if owner=='Metric':return context.get('units',{}).get(parent.get('column'))
    if key=='parameters' and owner in ('Run','Candidate'):
        return context.get('parameter_units',{}).get(map_key) or dimension(map_key)
    if owner=='Run':return context.get('goals',{}).get(map_key)
    if owner=='Candidate':
        obs=root.get('targets',[])
        return next((o.get('unit') for o in obs if '/'.join((o['case'],o['metric'],o['unit']))==map_key),None)
    if owner=='edem_optimize' or owner=='Observation' and key in ('responses','variables'):
        return root.get('units',{}).get(map_key)
    if owner=='edem_size_distribution' and key=='spread' and parent.get('law')=='lognormal':return '1'
    return parent.get('unit')

def parameter_units(declared,records):
    keys={k for r in records for k in r.parameters}
    require(set(declared)<=keys,'存在未使用的参数单位')
    for key,u in declared.items():
        require(bool(key.strip()) and any(u in group for group in FACTORS.values()),'不支持的参数单位 '+u)
        expected=dimension(key)
        require(not expected or expected==u,'带单位后缀的键须按该目标单位归一化 '+key)

def compile_args(name,schema,args,log,record_numbers=False):
    definitions=schema.get('$defs',{})
    def visit(node,val,owner,key,parent,path,context,map_key=None,index=None):
        if val is None:return None
        if '$ref' in node:
            owner=node['$ref'].split('/')[-1]
            node=definitions[owner]
        if 'discriminator' in node and isinstance(val,dict):
            disc=node['discriminator']
            ref=disc['mapping'].get(val.get(disc['propertyName']))
            if not ref:return val
            owner=ref.split('/')[-1]
            node=definitions[owner]
        if 'anyOf' in node:
            # 只转换独立常量。表达式仍由原受限语法检查，不解释表达式内的单位。
            if owner in ('Force','Torque') and key in ('equations_N','equations_Nm') and isinstance(val,str) and re.fullmatch(r'\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*[a-zA-Z]+(?:[*·][a-zA-Z]+)?\s*',val):
                number,receipt=convert(val,'N' if owner=='Force' else 'Nm')
                log.append(dict(receipt,raw=val,field=path,converted=number))
                return number
            parts=[p for p in node['anyOf'] if p.get('type')!='null']
            if len(parts)==1:return visit(parts[0],val,owner,key,parent,path,context,map_key,index)
            return val
        if isinstance(val,list) and 'items' in node:
            return [visit(node['items'],v,owner,key,parent,f'{path}[{i}]',context,map_key,i) for i,v in enumerate(val)]
        if isinstance(val,dict) and 'properties' in node:
            if owner in ('Repeats','edem_multi_score'):
                context=dict(context,parameter_units=val.get('parameter_units') or {})
            if owner=='Motion' and 'kind' in val:context=dict(context,rot=str(val.get('kind','')).endswith('Rotation'))
            if owner=='Metrics':context=dict(context,units=val.get('units',{}))
            if owner=='Repeats':context=dict(context,goals={g['name']:g['unit'] for g in val.get('goals',[])})
            props=node['properties']
            return {k:visit(props[k],v,owner,k,val,path+'.'+k if path else k,context) if k in props else v for k,v in val.items()}
        sub=node.get('additionalProperties')
        if isinstance(val,dict) and isinstance(sub,dict):
            return {k:visit(sub,v,owner,key,parent,f'{path}[{k}]',context,k) for k,v in val.items()}
        if node.get('type') not in ('number','integer') or not hint(owner,key):return val
        if type(val) in (float,int) and not record_numbers:return val
        unit=resolve(owner,key,parent,args,context,map_key,index)
        raw=val
        if key=='density_kg_m3' and isinstance(val,dict):
            require(set(val)=={'basis','value'} and val['basis']=='particle','不可把堆积密度填作颗粒真密度')
            val=val['value']
        if isinstance(unit,str):unit=unit.replace('²','2').replace('³','3')
        if not unit or not any(unit in choices for choices in FACTORS.values()):
            require(type(val) in (int,float),path+' 缺少已确认的量纲')
            return val
        if isinstance(val,str):require(len(val)<=96 and re.fullmatch(PATTERN,val),path+' 缺少单位或输入过长')
        number,item=convert(val,unit)
        if node['type']=='integer':
            require(number.is_integer(),path+' 必须换算为整数')
            number=int(number)
        log.append(dict(item,raw=raw,field=path,converted=number))
        return number if isinstance(raw,(dict,str)) else val
    return visit(schema,args,name,'',args,'',{})

class QuantityMetadata(FuncMetadata):
    # 每个请求单独收集回执，避免并发工具相互污染。
    original:dict
    tool_name:str
    async def call_fn_with_arg_validation(self,fn,fn_is_async,arguments_to_validate,arguments_to_pass_directly):
        log=[]
        try:
            args=compile_args(self.tool_name,self.original,arguments_to_validate,log)
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as exc:
            from .core import uid,clean
            return dict(ok=False,request_id=uid(),backend='EDEM2024-local',actual_backend='unit_io',simulated=False,
                data=None,warnings=[],artifacts=[],physics_validated=False,
                error=dict(code='INVALID_INPUT',type=type(exc).__name__,message=clean(str(exc))[:500]))
        if len(log)>128:
            from .analytics import output
            from .core import write,sha
            path=output()/'quantities.json'
            write(path,log)
            receipt=dict(count=len(log),path=str(path),sha256=sha(path),preview=log[:5])
        else:receipt=log
        obj=await super().call_fn_with_arg_validation(fn,fn_is_async,args,arguments_to_pass_directly)
        if log:obj['input_conversions']=receipt
        return obj

def enable(app,excluded):
    for t in app._tool_manager.list_tools():
        if t.name in excluded:continue
        expanded=broaden(t.parameters,t.name)
        if expanded==t.parameters:continue
        base=t.fn_metadata
        t.fn_metadata=QuantityMetadata(**{k:getattr(base,k) for k in FuncMetadata.model_fields},
            original=t.parameters,tool_name=t.name)
        t.parameters=expanded

