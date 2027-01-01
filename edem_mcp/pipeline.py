"""可复验的非求解流程，参数仅交给固定处理函数。"""
from typing import Literal
from pydantic import Field
from .core import *
from .configure import Item,Name
from . import calibration,batch,cad,configure,analytics,engineering,planning,decks
from .workspace import discovery

class Node(Item):
    name:Name
    action:Literal['import','clone','patch','recipe','preflight','audit','query','inspect']
    path:str=''
    upstream:str=''
    after:list[Name]=[]
    args:dict=Field(default_factory=dict)
class Flow(Item):
    version:Literal['1.0']='1.0'
    nodes:list[Node]=Field(min_length=1,max_length=24)
    provenance:str=Field(min_length=1,max_length=400)

def plan(flow):
    nodes={n.name:n for n in flow.nodes};deps={};roots={};order=[]
    require(len({n.casefold() for n in nodes})==len(flow.nodes) and all(not Path(n).is_reserved() for n in nodes),'节点重名或 Windows 保留名')
    require(flow.provenance.strip(),'参数来源为空')
    require(len(json.dumps(flow.model_dump(),allow_nan=False))<=2_000_000,'工作流过大')
    for key,n in nodes.items():
        require(bool(n.path)!=bool(n.upstream),'必须指定唯一上游或路径')
        deps[key]=set(n.after+([n.upstream] if n.upstream else []))
        require(deps[key]<=nodes.keys(),'未找到依赖')
        if n.action=='import':
            require(n.path and set(n.args)<={'stl_unit','size_m','tolerance_m','heal_cad','allow_open','template_path','reference_path','match_tolerance_m'},'导入参数或路径无效')
            import inspect,typing
            from pydantic import TypeAdapter
            for k,v in n.args.items():
                TypeAdapter(typing.get_type_hints(cad.edem_plan_import)[k]).validate_python(v,strict=True)
            roots[key]=[sha(cad.input_path(n.path))]+[digest(fingerprint(source(n.args[x]))) for x in ['template_path','reference_path'] if n.args.get(x)]
        elif n.path:roots[key]=digest(fingerprint(source(n.path)))
        if n.action=='query':analytics.validate(analytics.Query(**n.args))
        elif n.action=='recipe':engineering.Recipe(**n.args)
        elif n.action=='preflight':planning.Request(**n.args)
        elif n.action=='patch':
            require(n.args and set(n.args)<={'factory_start_s','gravity','density','shear_pa','poisson','static_friction','rolling_friction','restitution'},'补丁字段无效')
            if n.path:decks.build(n.path,'patch',n.args)
        elif n.action!='import':require(not n.args,'此节点不允许参数')
    while len(order)<len(nodes):
        ready=[k for k in nodes if k not in order and deps[k].issubset(order)]
        require(ready,'工作流存在环路')
        order+=ready
    return dict(order=order,dependencies={k:sorted(v) for k,v in deps.items()},roots=roots,
                interface=discovery()['schema_sha256'],flow=flow.model_dump(),environment=TOOLS)

def perform(n,path):
    if n.action=='clone':return decks.publish(decks.build(path,'clone'))
    if n.action=='import':
        proposal=cad.edem_plan_import(path,**n.args)
        require(not proposal['blocking'],str(proposal['blocking']))
        return cad.edem_apply_import(proposal['plan_id'])
    if n.action=='patch':
        proposal=decks.storeplan(decks.build(path,'patch',n.args))
        return decks.apply(proposal['plan_id'])
    if n.action=='recipe':
        proposal=engineering.edem_plan_recipe(path,engineering.Recipe(**n.args))
        return engineering.edem_apply_recipe(proposal['plan_id'])
    if n.action=='inspect':return inspect_deck(source(path))
    if n.action=='audit':return configure.edem_audit(path)
    if n.action=='query':return analytics.edem_query(path,analytics.Query(**n.args))
    report=planning.edem_preflight(planning.Request(**n.args),path)
    require(not report['conflicts'],str(report['conflicts']))
    return report

def edem_workflow(action:Literal['preview','apply','resume','queue_preview'],flow:Flow|None=None,flow_id:str='',approved_digest:str='',max_nodes:int=24,budget:calibration.Batch|None=None)->dict:
    """仅 JSON 非求解 DAG。preview 输出核对摘要及可移植 JSON。apply 和 resume 传 flow_id 与 approved_digest，可用 max_nodes 分段。queue_preview 对已完成的独立工况重新验摘要，接收 budget，仅输出串行队列计划。"""
    require((action=="queue_preview")==bool(budget),"仅队列预览须指定预算")
    require(1<=max_nodes<=24,'单次最多 24 个节点')
    if action=='preview':
        require(flow and not flow_id and not approved_digest,'预览需要完整声明')
        i=uid();d=safe(WORK/'flows'/i);m=plan(flow);d.mkdir(parents=True)
        write(d/'flow.json',flow.model_dump())
        write(d/'plan.json',m);write(d/'manifest.json',dict(state='planned',results={},created=now()))
        return dict(flow_id=i,approved_digest=digest(m),order=m['order'],dependencies=m['dependencies'],inputs=m['roots'],
                    steps=[n.model_dump() for n in flow.nodes],artifacts=[str(d/'flow.json'),str(d/'plan.json')],solver_started=False)
    require(flow is None,'有改动必须重新预览')
    d=safe(WORK/'flows'/ident(flow_id));f=d/'manifest.json'
    with lock('flow-'+flow_id):
        require(flow is None,'执行时不接收替换声明，请重新预览')
        m=read(d/'plan.json');flow=Flow(**m['flow']);j=read(f)
        require(digest(m)==approved_digest==digest(plan(flow)),'fingerprint 或版本变化，请重新预览')
        require((datetime.now(timezone.utc)-datetime.fromisoformat(j['created'])).total_seconds()<=86400,'PLAN_EXPIRED')
        require(j['state']=='completed' if action=='queue_preview' else j['state']=='planned' if action=='apply' else j['state'] in ('paused','failed','running'),'重复提交或状态无效')
        nodes={n.name:n for n in flow.nodes};done=j['results'];count=0
        for key,rec in done.items():
            require(key in nodes and digest(fingerprint(source(rec['path'])))==rec['hash'] and sha(d/(key+'.result.json'))==rec['result_sha256'],'上游产物已变化')
            for file,value in rec['artifacts'].items():
                require(Path(file).is_relative_to(WORK) and sha(Path(file))==value,'产物不再有效')
        require(list(done)==m['order'][:len(done)],'状态与依赖不一致')
        if action=='queue_preview':
            require(len(done)==len(nodes) and all(n.path and n.action in ('recipe','patch') for n in nodes.values()),'仅接受完整的独立工况')
            tasks=[]
            for key,r in done.items():
                res=read(d/(key+'.result.json'))
                require(res['path']==r['path'] and source(r['path'])!=source(nodes[key].path),'发布记录不符')
                tasks.append(batch.Task(label=key,path=r['path'],**budget.model_dump()))
            q=batch.edem_plan_queue(tasks)
            for row in q['queue']:
                require(row['input_hash']==done[row['spec']['label']]['hash'],'队列来源变化')
            return dict(q,flow_id=flow_id)
        for key in m['order'][len(done):]:
            n=nodes[key];path=n.path or done[n.upstream]['path']
            if count>=max_nodes:
                j.update(state='paused');break
            if j.get('inflight') and n.action in ('clone','recipe','import','patch'):
                raise ValueError('上次中断发生于写操作，必须核对发布清单，不自动重提')
            j.update(state='running',inflight=key);write(f,j)
            try:
                if n.path:
                    require(digest(plan(flow))==approved_digest,'fingerprint changed')
                else:require(digest(fingerprint(source(path)))==done[n.upstream]['hash'],'上游变化')
                result=perform(n,path)
                p=source(result['path'] if n.action in ('import','clone','patch','recipe') else path)
                dest=d/(key+'.result.json');write(dest,result)
                done[key]=dict(path=str(p),hash=digest(fingerprint(p)),result_sha256=sha(dest),
                               artifacts={a:sha(Path(a)) for a in result.get('artifacts',[])})
                j.update(inflight=None);j.pop('error',None);write(f,j);count+=1
            except Exception as e:
                j.update(state='failed',error=clean(str(e))[:450]);write(f,j);raise
        else:j.update(state='completed')
        write(f,j)
        return dict(j,flow_id=flow_id,artifacts=[str(f),*[str(d/(k+'.result.json')) for k in done]],solver_started=False)
