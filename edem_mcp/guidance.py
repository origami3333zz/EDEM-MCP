"""按真实输入 Schema 检查要求。此路由不调用目标工具。"""
from .core import require
SCENES={
'料斗':(['出口宽度 m','入口与重力方向','材料对','质量投料 kg/s'],'质量流量','edem_particle_fate','Hopper'),
'转鼓':(['内径 m','长度 m','轴向','填充率','转速 rpm'],'轨迹','edem_dynamic_repose',None),
'螺旋输送':(['叶片和壳体 ID','轴线 m','螺距 m','间隙 m','进料 kg/s','转速 rpm'],'轴功率','edem_shaft_load',None),
'搅拌':(['叶片和壳体 ID','装料 kg','分批时刻 s','转速 rpm','目标粒型和分箱'],'混合','edem_mixing_3d','Stir'),
'排种':(['种粒几何 m','种盘 ID','孔径 m','转速 rpm','检测面 m'],'停留时间','edem_particle_fate',None)}
ROUTES=[
(('签名','环境','许可'),'doctor'),(('工程','检查','体检'),'project_health'),(('分析','数据','导出'),'query'),
(('几何','建模','材料','工厂','投料','入口'),'plan_recipe'),(('导入','CAD','网格'),'plan_import'),
(('装配','间隙','干涉','转轴'),'assembly_review'),(('转速','调速','反转','运动','加减速'),'drive_study'),
(('混匀','混合'),'mixing_3d'),(('能耗','功率','扭矩'),'shaft_load'),(('批量','扫描'),'design_matrix'),
(('运行','求解','仿真','实算'),'plan_compute'),(('标定','校准'),'plan_calibration'),(('对比','论文','报告'),'statistics'),
(('碰撞','接触','力链'),'contact_network'),(('耦合','联机'),'plan_coupling'),(('工作流','续接'),'workflow'),
(('留出','收敛','守恒','有限元'),'study'),(('归档','恢复归档'),'archive'),(('删除','清理'),'cleanup')]
def route(text,provided,request):
    from .planning import evaluate
    from .server import app
    text=text.replace('粮食','排种')
    scenes=[];selected=[]
    for name,(needs,goal,analysis,case) in SCENES.items():
        if name not in text:continue
        scenes.append(dict(name=name,required=needs,goal=goal,analysis=analysis,teaching_case=case,
                           source='几何实测、用户工艺及材料标定资料',limit='仅初始单帧，未提供的尺寸和物性不得自动填充'))
        selected+=['edem_assembly_review','edem_plan_recipe','edem_project_health',analysis]
    selected+=['edem_'+name for keywords,name in ROUTES if any(k.lower() in text.lower() for k in keywords)]
    entries=[]
    for name in dict.fromkeys(selected or ['edem_search_help']):
        tool=app._tool_manager.get_tool(name);require(tool is not None,'目录与注册不一致 '+name)
        schema=tool.parameters
        args=provided.get(name,{})
        require(isinstance(args,dict),'provided 按工具名提供参数')
        params=schema['properties']
        missing=[k for k in schema.get('required',[]) if k not in args]
        invalid=sorted(args.keys()-params.keys())
        issues=[]
        if not missing and not invalid:
            from pydantic import ValidationError
            try:tool.fn_metadata.arg_model.model_validate(args)
            except ValidationError as e:issues=[dict(path=list(x['loc']),reason=x['type']) for x in e.errors()[:20]]
        approval={'edem_plan_compute':'仅预览，启动前需可信签名、许可、设备、预算和一次性 SOLVE',
                  'edem_cleanup':'只预览，删除另需 DELETE','edem_plan_coupling':'仅规划，联机需对端和明确批准',
                  'edem_plan_calibration':'真实批算前须 SOLVE'}.get(name)
        entries.append(dict(tool=name,missing=missing,unknown=invalid,validation=issues,approval=approval,parameters=list(params)))
    return dict(routes=entries,scenes=scenes,units='默认 SI，速度字段 rpm 依 Schema；edem_prepare_inputs 核对单位',
                engines=evaluate(request) if request else '待指定引擎、粒形和模型，调用 edem_preflight 核对',executed=False)

from .configure import Item,Vec
from typing import Literal
from pydantic import Field

class Scene(Item):
    name:Literal['料斗','转鼓','螺旋输送','搅拌','排种']
    dimensions_m:dict[str,float]
    fixed:list[int]=[]
    rotor:list[int]=[]
    axis_start_m:Vec|None=None
    axis_end_m:Vec|None=None
    rpm:float|None=None
    start_s:float=Field(default=0,ge=0)
    end_s:float=Field(gt=0)
    analysis:dict
    geometry_source:str=Field(min_length=1)

DIMENSIONS={'料斗':{'outlet'},'转鼓':{'diameter','length'},'螺旋输送':{'pitch','gap'},'搅拌':{'clearance'},'排种':{'hole','seed'}}

def bind_scene(scene,spec,snapshot,path):
    from .server import app
    from .motion import Motion
    from .planning import GOALS
    name=scene.name
    require(set(scene.dimensions_m)==DIMENSIONS[name] and min(scene.dimensions_m.values())>0,'尺寸要求 m '+str(sorted(DIMENSIONS[name])))
    require(spec.engine and spec.provenance.strip() and scene.geometry_source.strip() and scene.start_s<scene.end_s,'需引擎、参数及几何来源和有效时间窗')
    geom={v['id']:v for v in snapshot['parts'] if v['kind']==1}
    ids=scene.fixed+scene.rotor
    require(ids and len(set(ids))==len(ids) and set(ids)<=geom.keys(),'零件 ID 不存在、非实体或角色冲突')
    require(scene.fixed or name in ('转鼓','排种'),'需指定固定壳体')
    rotational=name!='料斗'
    require(all(x==rotational for x in [bool(scene.rotor),bool(scene.rpm),bool(scene.axis_start_m),bool(scene.axis_end_m)]) and (rotational or scene.rpm is None),'转动场景需给出转子、两个轴端和有符号转速')
    goal,analysis=SCENES[name][1:3]
    params=dict(scene.analysis)
    require('path' not in params,'分析路径在工况完成后另行绑定')
    recipe=spec.model_copy(deep=True)
    if rotational:
        require(not any(set(ids)&set(m.ids) for m in recipe.motions),'场景与已有运动重复')
        motion=Motion(ids=scene.rotor,name='SceneRotation',kind='Linear Rotation',start_s=scene.start_s,end_s=scene.end_s,
                      start_m=scene.axis_start_m,end_m=scene.axis_end_m,point_m=scene.axis_start_m,speed=scene.rpm)
        recipe.motions.append(motion)
        names=[geom[i]['name'] for i in scene.rotor]
        if name=='转鼓':
            require(len(names)==1 and 'drum' not in params,'转鼓只接受单个主体')
            params['drum']=names[0]
        if name=='螺旋输送':
            require(not set(params)&{'axis','point_m','rpm','geometries'},'轴功率参数应继承本次转轴')
            params.update(geometries=names,point_m=scene.axis_start_m,rpm=scene.rpm,axis=[b-a for a,b in zip(scene.axis_start_m,scene.axis_end_m)])
    if name in ('料斗','螺旋输送'):
        require(recipe.factories or snapshot['factories'],'须有入口工厂')
    if name=='搅拌':
        require(params.get('component') in set(snapshot['shapes'])|{v.name for v in spec.particles},'混合分析目标粒型缺失')
    t=app._tool_manager.get_tool(analysis)
    require(set(params)<=t.parameters['properties'].keys(),'分析参数不受支持')
    t.fn_metadata.arg_model.model_validate(dict(params,path=str(path)))
    if goal not in recipe.goals:recipe.goals.append(goal)
    return recipe,dict(spec=scene.model_dump(),geometry={str(i):geom[i] for i in ids},analysis=analysis,arguments=params,
        fields=GOALS[goal],validated_by_solver=False,limits='外部尺寸由用户提供，未从网格反推。分析输入需改绑已完成的结果工程后再核验。')
