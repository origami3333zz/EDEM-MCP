import functools,html,math
from mcp.server.fastmcp import FastMCP
from .core import *
import inspect
app=FastMCP('edem-local',instructions='EDEM 2024.0 本地服务。先用 edem_doctor 核对版本和数字签名。用 edem_capabilities、edem_search_help、edem_inspect_deck、edem_audit 核查功能和存盘工程。默认 SI。建模先 edem_plan_recipe 再 edem_apply_recipe，只改新副本。复杂运动优先用 edem_read_objects 读取 rig 和 kinematics，用 edem_motion_preview 检查位姿和间隙，受力控制器用 edem_controller_trace 独立估算。修改显示文件先核对对象 ID，区分磁盘值和实时窗口。求解前必查 edem_preflight 与 edem_check_timestep。未经用户本次明确授权，严禁调用 edem_authorize、启动求解或删除数据。求解、联机和清理均须单独授权。用 edem_query、edem_shaft_load、edem_particle_fate 和 edem_mixing_3d 分析已有帧。请求成功不代表物理验证通过，报告缺项和证据。')
from . import safety
GATED={'edem_start_run','edem_run_sweep','edem_compute','edem_queue','edem_calibration','edem_cleanup','solve'}
def tool(fn):
    sig=inspect.signature(fn)

    @functools.wraps(fn)
    def protected(*args,**kwargs):
        ret=dict(ok=False,backend='EDEM2024-local',simulated=False,data=None,warnings=[],artifacts=[],error=None)
        try:
            if fn.__name__ in GATED:
                token=kwargs.pop('authorization_id','')
                request=sig.bind(*args,**kwargs)
                request.apply_defaults()
                kind=safety.intent(fn.__name__,request.arguments)
                if kind:safety.consume(kind,request.arguments,token)
            obj=fn(*args,**kwargs)
            ret.update(request_id=uid(),actual_backend=obj.get('actual_backend',obj.get('reader',fn.__module__)),
                       evidence=obj.get('artifacts',[]),missing_fields=obj.get('missing_fields',[]),next_step=obj.get('next_step'),
                       physics_validated=False)
            if obj.get('artifacts') and fn.__name__ not in GATED:
                from .receipts import record
                try:record(fn.__name__,dict(sig.bind_partial(*args,**kwargs).arguments),obj,ret['request_id'])
                except Exception as exc:obj.setdefault('warnings',[]).append('产物未登记，需独立核验 '+clean(str(exc))[:180])
            ret.update(ok=True,data=obj,warnings=obj.get('warnings',[]),artifacts=obj.get('artifacts',[]))
        except Exception as e:
            msg=clean(str(e))
            code=next((k for k in ('SIGNATURE_BLOCKED','AUTH_REQUIRED','AUTH_CHANGED','DFG_MISSING','PLAN_EXPIRED') if k in msg),
                      'RESOURCE_BUSY' if 'busy:' in msg else 'STALE_SOURCE' if 'fingerprint' in msg else 'INVALID_INPUT' if isinstance(e,ValueError) else 'BACKEND_ERROR')
            ret.update(request_id=uid(),actual_backend=fn.__module__,next_step='核实来源和签名' if code=='SIGNATURE_BLOCKED' else '核对输入及授权范围后重新预览')
            ret['error']=dict(code=code,type=type(e).__name__,message=clean(str(e))[:1500])
        return ret
    if fn.__name__ in GATED:
        protected.__signature__=sig.replace(parameters=[*sig.parameters.values(),inspect.Parameter('authorization_id',inspect.Parameter.KEYWORD_ONLY,annotation=str,default='')])
        protected.__doc__=(fn.__doc__ or '')+' 启动和实际清理须先通过 edem_authorize 绑定本次授权。'
    app.tool()(protected)
    return protected
def page(items,offset,limit):
    require(0<=offset and 1<=limit<=100,'offset >= 0, limit 1..100')
    return dict(total=len(items),offset=offset,items=items[offset:offset+limit])
@tool
def edem_doctor()->dict[str,object]:
    """探测 EDEM、Python 和 CLI。读写、许可和 CPU 返回最近实测状态或 UNKNOWN。"""
    return doctor()
@tool
def edem_list_examples(query:str='',offset:int=0,limit:int=50)->dict[str,object]:
    """列出官方示例，返回可用作 path 的相对路径。支持休止角、静态休止角、动态休止角或英文子串。"""
    query=query.replace('安息角','休止角').replace('堆积角','休止角')
    q={'休止角':'angle_of_repose','静态休止角':'static_angle','动态休止角':'dynamic_angle'}.get(query,query).lower()
    return page([str(safe(x).relative_to(EX)) for x in sorted(EX.rglob('*.dem')) if q in str(x.relative_to(EX)).lower()],offset,limit)
@tool
def edem_inspect_deck(path:str,offset:int=0,limit:int=50)->dict[str,object]:
    """读取磁盘工程末帧。path 为示例相对路径或已授权绝对路径。每个集合独立分页，单位 SI。"""
    p=source(path)
    data=inspect_deck(p)
    evidence('read','PASS',p.name+' '+data['reader'])
    data['path']=str(p)
    sizes={}
    for k,v in list(data.items()):
        if isinstance(v,(dict,list)) and k not in ['warnings','gravity']:
            sizes[k]=len(v)
            sub=page(list(v.items() if isinstance(v,dict) else v),offset,limit)['items']
            data[k]=dict(sub) if isinstance(v,dict) else sub
    data['totals']=sizes
    return data
@tool
def edem_search_help(query:str,offset:int=0,limit:int=6)->dict[str,object]:
    """检索本机 2024.0 中文别名或英文关键词，过滤无关导航。"""
    from .catalog import search
    return page(search(query),offset,limit)

from .decks import build,storeplan,publish,apply
@tool
def edem_clone_deck(path:str)->dict[str,object]:
    """复制关联文件和 _data 到全新工作区目录，不覆盖已有工程。"""
    return publish(build(path,'clone'))
@tool
def edem_plan_patch(path:str,values:dict)->dict[str,object]:
    """初始单帧工程差异预览。values 可含 factory_start_s:{唯一工厂名:启动秒数}，gravity:[x,y,z] (m/s²)，density:{材料名:kg/m³}，shear_pa 和 poisson 按材料名传数值，static_friction、rolling_friction、restitution 为 {精确材料对名:无量纲数}。"""
    from .quantities import normalize
    log=[];m=build(path,'patch',normalize(values,log))
    if log:m['conversions']=log
    return storeplan(m)
@tool
def edem_apply_patch(plan_id:str)->dict[str,object]:
    """按已预览的 plan_id 写全新副本，独立进程回读后发布。不会求解。"""
    return apply(plan_id)

from .jobs import plan_run,start,status,logs,cancel,recent_jobs
@tool
def edem_list_jobs(offset:int=0,limit:int=15)->dict[str,object]:
    """跨会话查找已提交的仿真及扫描作业，按状态更新时间倒序，不读取正在写入的工程。"""
    return recent_jobs(offset,limit)

@tool
def edem_plan_run(path:str,total_time_s:float,write_interval_s:float,timeout_s:int=45,mode:str='initial')->dict[str,object]:
    """预览单线程 CPU 副本短算。长算和 GPU 请使用 edem_plan_compute。total_time_s 是总时间。历史工程显式用 continue，绝不回退。"""
    return storeplan(plan_run(path,total_time_s,write_interval_s,timeout_s,mode))
@tool
def edem_start_run(plan_id:str)->dict[str,object]:
    """启动已预览的短算，返回 job_id。使用新副本。"""
    return start(plan_id)
@tool
def edem_job_status(job_id:str,wait_s:float=0)->dict[str,object]:
    """读取跨会话持久状态。wait_s 最多 30 秒，到时仅返回状态，不取消。可从发布清单恢复终态，并区分监督丢失、求解器仍活跃和诊断失败。"""
    from .workspace import wait_job
    return wait_job(job_id,wait_s)
@tool
def edem_job_log(job_id:str,chars:int=4000)->dict[str,object]:
    """查看指定作业的 CLI 和监督程序日志尾部，最多各 16000 字符。"""
    return logs(job_id,chars)
@tool
def edem_cancel_job(job_id:str)->dict[str,object]:
    """请求取消本项目的指定活动作业。请再用 status 确认结束。"""
    return cancel(job_id)

from .analysis import analyze
from . import sweep
@tool
def edem_result_summary(path:str,geometry:str|None=None,particle:str|None=None,start_s:float=0,end_s:float|None=None,stride:int=1,allow_initial:bool=False)->dict[str,object]:
    """按时间、颗粒类型、几何体筛选保存帧，返回首尾行。仅 t=0 须显式 allow_initial。"""
    return analyze(path,geometry,particle,start_s,end_s,stride,allow_initial)
@tool
def edem_export_csv(path:str,geometry:str|None=None,particle:str|None=None,start_s:float=0,end_s:float|None=None,stride:int=1,allow_initial:bool=False)->dict[str,object]:
    """导出 UTF-8 BOM CSV。全局 XYZ，几何体合力 N 和关于质心力矩 N·m（面心参考假设待对照）。空白表示缺失。"""
    return analyze(path,geometry,particle,start_s,end_s,stride,allow_initial,True)
@tool
def edem_plan_sweep(path:str,pair:str,values:list[float],total_time_s:float,write_interval_s:float,geometry:str|None=None)->dict[str,object]:
    """预览同一初始模板上指定材料对的静摩擦扫描，最多 6 组。"""
    return sweep.plan(path,pair,values,total_time_s,write_interval_s,geometry)
@tool
def edem_run_sweep(plan_id:str,action:str='prepare')->dict[str,object]:
    """prepare 仅生成独立变体。短算成功且用户明确批算范围后才可传 run，断点续算用 resume。"""
    return sweep.execute(plan_id,action)


from . import lab,configure,delivery
for extension in (delivery.edem_publish_copy,configure.edem_audit,configure.edem_plan_setup,configure.edem_apply_setup):tool(extension)
for extension in (lab.preflight,lab.build,lab.solve,lab.publish,lab.measure,lab.charts,lab.fluid_mesh):
    tool(extension)


from typing import Literal
@tool
def edem_desktop(action:Literal['list','open','close_copy','messages','status','focus','creator','analyst','simulator','first','previous','next','last','play','pause','reverse','view','display','seek','geometry_opacity']='list',hwnd:int=0,path:str='',time_s:float=0.,view:Literal['Default','+X','+Y','+Z','-X','-Y','-Z']='Default',expected_pid:int=0,display:Literal['Filled','Mesh','Points']='Filled',geometry:str='',opacity:float=1.)->dict[str,object]:
    """直接操作 EDEM 桌面。list 获取窗口，open 打开工程，其余显式指定 hwnd、path 和 expected_pid。focus 恢复并置前台。display 选择填充、网格或点显示。播放仅限 Analyst，seek 选择最近保存帧并返回实际秒数。切换 Simulator 不启动求解。"""
    if action=='open':
        safety.trusted(CLI)
        path=str(lab.allowed_deck(path))
        require(path.isascii(),'本机 EDEM 直接打开非 ASCII 路径曾失败，请先用 edem_publish_copy 生成纯英文路径副本')
    if action not in ('list','open','geometry_opacity'):require(hwnd>0 and expected_pid>0 and path and Path(path).is_absolute(),'指定完整路径、hwnd 与 PID')
    if action=='close_copy':
        require(expected_pid>0 and Path(path).parent.name.startswith('Deck_'),'仅限指定进程的独立发布副本')
        delivery.checked(safe(Path(path)))
    q=dict(action=action,hwnd=hwnd,expected_pid=expected_pid,path=path,time_s=time_s,view=view,display=display,geometry=geometry,opacity=opacity,exe=str(CLI))
    with lock('desktop'):
        return json.loads(lab.worker(sys.executable,'desktop_worker',WORK,json.dumps(q),timeout=55 if action=='open' else 15))

@tool
def edem_set_geometry_opacity(path:str,geometry:str,opacity:float,geometry_id:int|None=None)->dict[str,object]:
    """按精确 EDEM 几何名设置 Analyst 显示不透明度（原始值 0..1，方向待窗口实测），并原子写入、回读验证 新副本的 .dfg。只修改显示设置，不改物理模型或结果。设置在重新载入 deck 后显示。"""
    from .appearance import edem_plan_opacity,edem_apply_opacity
    return edem_apply_opacity(edem_plan_opacity(path,geometry,opacity,geometry_id)['plan_id'])

@tool
def edem_tree(hwnd:int,expected_pid:int,path:str,operation:Literal['list','toggle','focus']='list',query:str='',offset:int=0,limit:int=60)->dict:
    """从指定 EDEM 窗口读界面树。list 查当前可访问节点，toggle 切换 Creator 顶层分类的展开状态，focus 定位可见节点。操作须精确名称并回读，选中状态未知时为 null。path 为当前标题中的工程路径。"""
    require(hwnd>0 and expected_pid>0 and path and offset>=0 and 1<=limit<=100,'请指定窗口、进程、工程路径及有效分页')
    q=dict(action='tree',hwnd=hwnd,expected_pid=expected_pid,path=path,operation=operation,query=query,offset=offset,limit=limit,exe=str(CLI))
    with lock('desktop'):
        return json.loads(lab.worker(sys.executable,'desktop_worker',WORK,json.dumps(q),timeout=30))

from . import history
for extension in (history.edem_track_particles,history.edem_region_stats,history.edem_check_axis):tool(extension)

from . import cad
for extension in (cad.edem_plan_import,cad.edem_apply_import):tool(extension)

@tool
def edem_creator_fields(hwnd:int,expected_pid:int,path:str,field:str='',value:str='',previous:str='')->dict:
    """读取 Creator 当前属性面板。先用 edem_tree focus 定位 Environment 或材料，再以返回的精确 field、value 和 previous 修改。支持重力、域上下限、密度、泊松比和接触系数。仅在 MCP 发布的测试副本上编辑，不保存不求解。"""
    require(hwnd>0 and expected_pid>0 and path,'窗口、进程和路径必填')
    if field:
        require(Path(path).parent.name.startswith('Deck_'),'仅允许编辑已发布的独立工程')
        delivery.checked(safe(Path(path)))
    q=dict(action='creator_fields',hwnd=hwnd,expected_pid=expected_pid,path=path,field=field,
           value=value,previous=previous,exe=str(CLI))
    with lock('desktop'):
        return json.loads(lab.worker(sys.executable,'desktop_worker',WORK,json.dumps(q),timeout=30))

@tool
def edem_creator_commit(hwnd:int,expected_pid:int,path:str,expected:dict[str,float])->dict:
    """显式保存指定 Creator 独立发布副本的全部未保存修改，并回读 expected 中的属性（SI）。仅限初始副本。不会覆盖来源。"""
    require(hwnd>0 and expected_pid>0 and Path(path).parent.name.startswith('Deck_'),'仅限指定的发布副本')
    q=dict(action='creator_commit',hwnd=hwnd,expected_pid=expected_pid,path=path,exe=str(CLI))
    with lock('desktop'):
        return delivery.commit(safe(Path(path)),expected,lambda:json.loads(lab.worker(sys.executable,'desktop_worker',WORK,json.dumps(q),timeout=30)))

from . import physics
for extension in (physics.edem_check_timestep,physics.edem_plan_physics,physics.edem_apply_physics):tool(extension)

from . import compute
for extension in (compute.edem_plan_compute,compute.edem_compute):tool(extension)

from . import visual
tool(visual.edem_visual_report)

from . import calibration
for extension in (calibration.edem_plan_calibration,calibration.edem_calibration,calibration.edem_score_results):tool(extension)

from . import link
for extension in (link.edem_plan_coupling,link.edem_coupling_status,link.edem_replay_coupling):tool(extension)

from . import batch
for extension in (batch.edem_plan_queue,batch.edem_queue):tool(extension)

from . import monitor
for extension in (monitor.edem_diagnose,monitor.edem_job_dashboard):tool(extension)

from . import records
for extension in (records.edem_compare_projects,records.edem_compare_results,records.edem_archive,records.edem_verify_archive):tool(extension)

from . import mixing
tool(mixing.edem_mixing_index)

from . import retention
tool(retention.edem_cleanup)
for extension in (records.edem_compare_reports,records.edem_loss_review):tool(extension)

from . import appearance
tool(appearance.edem_plan_opacity)
tool(appearance.edem_apply_opacity)
@tool
def edem_authorize(target:Literal['edem_start_run','edem_run_sweep','edem_compute','edem_queue','edem_calibration','edem_cleanup','solve'],arguments:dict,confirmation:Literal['SOLVE','DELETE'])->dict:
    """仅在用户明确授权后，按实际工具参数签发一次性启动或删除凭据，五分钟有效。签发不会执行。禁止依据旧授权调用。"""
    func=app._tool_manager.get_tool(target).fn
    params=inspect.signature(func.__wrapped__).bind(**arguments)
    params.apply_defaults()
    kind=safety.intent(target,params.arguments)
    require(kind,'该动作无需启动或删除授权')
    return safety.issue(kind,params.arguments,confirmation)
from . import engineering
for extension in (engineering.edem_read_objects,engineering.edem_plan_recipe,engineering.edem_apply_recipe):tool(extension)
from . import analytics,planning
for extension in (analytics.edem_query,analytics.edem_continuum,analytics.edem_shaft_load,analytics.edem_particle_fate,analytics.edem_mixing_3d,
                  planning.edem_preflight,planning.edem_sieve,planning.edem_convert):tool(extension)
tool(analytics.edem_clearance)
tool(planning.edem_size_distribution)
from . import laboratory
for extension in (laboratory.edem_repose,laboratory.edem_multi_score,laboratory.edem_mbd_replay,laboratory.edem_sdk_probe):tool(extension)
tool(records.edem_saved_report_review)

from . import catalog
tool(catalog.edem_capabilities)
from . import statistics
tool(statistics.edem_statistics)
tool(statistics.edem_contact_network)
from . import sensors
tool(sensors.edem_sensors)
tool(sensors.edem_dynamic_repose)
@tool
def edem_plan_conversion(path:str)->dict:
    """仅预览旧格式初始单帧工程升级到本地 EDEMpy 可写版本。派生新副本，不要求附带物性修改。"""
    from . import decks
    m=decks.build(path,'conversion')
    d=m['before']
    require(d['frames']==1 and d['start_s']==0 and d['reader']=='EDEMpy' and d['file_version']<d['max_version'] and not m['references'],'当前格式无需转换，或不满足初始单帧与无外部引用要求')
    m.update(upgrade_to=d['max_version'],changes=[dict(field='file_version',old=d['file_version'],new=d['max_version'],origin='EDEMpy Version')])
    return decks.storeplan(m)
@tool
def edem_apply_conversion(plan_id:str)->dict:
    """执行一次性格式转换，比较材料、粒型、几何名称、工厂、作用链和重力后发布。"""
    from . import decks
    m=decks.fetch(plan_id,'conversion');decks.claim(plan_id)
    return decks.publish(m)
@tool
def edem_custom_properties(path:str,scope:Literal['','particle','geometry','simulation','surfSurf','surfGeom']='',name:str='',frame:int=0,object_name:str='')->dict:
    """按作用域列出属性定义、原始索引、分量和默认值。指定 scope 和 name 后导出已保存的值，几何或颗粒须指定 object_name。"""
    p=source(path);fp=fingerprint(p)
    require(not name or scope,'读取属性值时请指定作用域')
    data=bridge('custom',p,scope=scope,name=name,frame=frame,object_name=object_name,dest=str(analytics.output()/'values.csv') if name else None,timeout=480)
    require(fp==fingerprint(p),'读取期间源变化')
    return data
from . import surface
tool(surface.edem_export_surface)
from . import timeline
tool(timeline.edem_motion_preview)
from .controllers import edem_controller_trace
tool(edem_controller_trace)
from .response import edem_test_response
tool(edem_test_response)
tool(engineering.edem_recover_recipe)
from . import workspace
tool(workspace.edem_project_health)
tool(workspace.edem_workspace)
from .pipeline import edem_workflow
tool(edem_workflow)
from .quantities import edem_prepare_inputs
tool(edem_prepare_inputs)
from .drives import edem_drive_study
tool(edem_drive_study)
from .research import edem_study
tool(edem_study)
from .meshes import edem_mesh_review
tool(edem_mesh_review)
from .assembly import edem_assembly_review
tool(edem_assembly_review)
from .materials import edem_material_library
tool(edem_material_library)
from . import design
tool(design.edem_design_matrix)
tool(design.edem_metric_recipe)
tool(design.edem_optimize)
tool(statistics.edem_event_spectrum)

from .unit_io import enable as enable_units
enable_units(app,GATED|{'edem_authorize','edem_desktop','edem_creator_commit','edem_creator_fields','edem_prepare_inputs'})
