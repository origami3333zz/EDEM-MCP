"""2024.0 功能清单与中文本机帮助。条目对应能力，不按工具数计。"""
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .core import E,require,safe,source,bridge,fingerprint
import re,html,functools
from html.parser import HTMLParser
from . import __version__
ALIASES={'正弦':'sinusoidal','输送带':'conveyor','传送带':'conveyor','受力':'force','力矩控制':'torque','运动控制':'motion','随体':'body','父子':'parent','速度曲线':'curve','间隙':'clearance','运动包络':'envelope','休止角':'angle of repose','安息角':'angle of repose','堆积角':'angle of repose','投料':'factory','颗粒工厂':'factory','工厂':'factory',
         '扭矩':'torque','力矩':'torque','轴功率':'torque','功耗':'power','颗粒去向':'particle','碰撞能量':'collision','碰撞':'collision','轨迹':'particle',
         '静态休止角':'static angle','动态休止角':'dynamic angle','材料':'material','填充':'volume packing','粒径':'size distribution','运动':'motion','转轴':'rotation',
         '标定':'calibration','混合':'mixing','磨损':'wear','导热':'heat conduction','耦合':'coupling','黏结':'bonding','破碎':'breakage','求解':'solver','续算':'time step','质量流量':'mass flow'}
class Extractor(HTMLParser):
    def __init__(self):super().__init__();self.parts=[];self.skip=0
    def handle_starttag(self,name,attrs):
        if name in ('script','style','nav','header','footer','aside','noscript'):self.skip+=1
    def handle_endtag(self,name):
        if name in ('script','style','nav','header','footer','aside','noscript'):self.skip=max(0,self.skip-1)
    def handle_data(self,text):
        if not self.skip:self.parts.append(text)
@functools.lru_cache(maxsize=2)
def pages(root):
    values=[]
    for base in (root/'help/topics',root/'EDEMpy/win64/help'):
        for p in sorted(base.rglob('*.htm*')):
            if p.suffix not in ('.htm','.html') or safe(p).stat().st_size>8000000:continue
            s=p.read_text('utf8',errors='replace')
            m=re.search(r'<(?:main|article)\b[^>]*>(.*?)</(?:main|article)>',s,re.S|re.I)
            parser=Extractor();parser.feed(m[1] if m else s)
            text=' '.join(' '.join(parser.parts).split())
            text=re.split(r'Copyright ©|Intellectual Property Rights Notice|© Altair',text)[0]
            values.append((p.relative_to(root).as_posix(),text))
    return values
def search(query):
    query=query.strip().lower()
    require(1<=len(query)<=100,'请输入检索词')
    term=ALIASES.get(query,query)
    results=[]
    for file,text in pages(E):
        pos=text.lower().find(term)
        if pos<0:continue
        results.append(dict(file=file,snippet=text[max(0,pos-58):pos+182],term=term))
    return sorted(results,key=lambda x:term.replace(' ','_') not in x['file'].lower())
# 模块 | 中文 | 关键词 | 对应工具 | 已实现范围 | 仍需验证或手工操作 | 证据编号
CAPABILITIES="""工程|环境与签名|installation|doctor|读取|许可与 CLI 执行|doctor
工程|已保存工程|deck|inspect_deck|读取|未保存界面|inspect
工程|工程副本|copy|clone_deck|复制|外部依赖迁移未完成|clone
工程|设置比较|compare|compare_projects|读取|插件参数语义|
工程|空白工程|new deck|| |原生新建、另存|
工程|旧格式转换|upgrade|plan_conversion|预览 修改|只在独立副本升级|converted
工程|模板与教学|template|build|新建|需本机教学模板|
工程|模拟状态派生|simulation deck|| |任意帧导出和工厂历史|
工程|归档|archive|archive|导出|大工程恢复|
工程|归档完整性|archive verification|verify_archive|验证|可续算性|
工程|清理|cleanup|cleanup|预览 执行|删除未授权|
Creator|设备和散体材料|material|plan_recipe|新建|重命名、复制、删除|mixcopy
Creator|材料密度与摩擦系数|material pair|plan_patch|修改|模型专用系数|patched
Creator|成对交互矩阵|interaction|plan_recipe|新建 验证|已有重复对修复|mixcopy
Creator|设备赋材|assignment|plan_recipe|修改|暂存区低层赋材待原生复核|mixcopy
Creator|材料库与材料块|materials database|| |本机库为空，导入待验证|
Creator|GEMM 与粉体库|GEMM powders|| |组件许可和向导|
Creator|土壤与粉体预设|starter pack|list_examples|读取|非标定数据|examples
Creator|单球和多球团簇|multisphere|plan_recipe|新建|修改、删除和手动物性|mixcopy
Creator|球柱体|spherocylinder|plan_recipe|新建|GPU 实算|fillcopy
Creator|长方体及凸网格|polyhedral|plan_recipe|新建|棱柱和锥体、非凸网格|fillcopy
Creator|粒形与属性|particle shapes|read_objects|读取|粒形库导入导出|fillread
Creator|粒形拟合与网格|CAD template Delaunay|| |原生拟合、重网格|
Creator|柔性纤维|meta particle|| |柔性结构建模|
Creator|初始实例|particles|plan_recipe|新建|新增单球检查，异形仅包络，未查壁面|fillcopy
Creator|筛分表和分位数|sieve|sieve|预览|实际产出分布|sieve
Creator|质量粒径分布|size distribution|plan_recipe|新建|无原生连续分布 setter 对照|mixcopy
Creator|实体和虚拟盒|box|plan_recipe|新建|实体另验|fillcopy
Creator|四边形入口|inlet|plan_recipe|新建|任意轮廓|mixcopy
Creator|几何和工厂清单|geometry|audit|读取|装配树关系|mixer
Creator|STEP 和 STL|step stl|plan_import|预览 新建|自交、薄壁和局部加密|
Creator|IGES 和 OBJ|iges obj|plan_import|预览 新建|OBJ 限三角面，IGES 需核对单位|
Creator|原生 CAD 格式|Parasolid CATIA SolidWorks NX Creo Inventor JT ACIS Rhino Fluent|| |需原生导入或外部转换|
Creator|几何树管理|group parent child|| |分组、父子、合并、替换、删除|
Creator|复合转动和平移|motion rotation|plan_recipe|新建|循环、随体链验证|mixcopy
Creator|运动控制|motion conveyor force torque sinusoidal|plan_recipe|新建 预览|力阻尼写入及真实受力响应未验|ctrlcopy
Creator|旋转间隙|clearance|clearance|验证 导出|离散角度，近零时只复核代表角度、零件对和严格穿面|blades
Creator|同入口质量配比|factory|plan_recipe|新建|多个有限质量工厂，非原生混合工厂|mixcopy
Creator|按数量动态工厂|factory number|plan_setup|新建 修改|持续和随机速度|
Creator|体积填充|volume packing|plan_recipe|新建|迭代结果和残余重叠|fillcopy
Creator|静态、块、回放与插件工厂|static block recorded plugin factory|| |工厂历史与跨工程资源|
Creator|重力|gravity|plan_patch|修改|仅初始帧|patched
Creator|计算域与线周期|domain periodic|plan_recipe|修改|包络越域检查|fillcopy
Creator|圆柱周期与动态域|cylindrical dynamic domain|preflight|预览|设置、冻结和解冻|
物理|三条作用链|contact models|read_objects|读取|未知结构会拒绝读写|chains
物理|赫兹与标准滚动|Hertz Mindlin Standard Rolling|plan_recipe|修改|原生链对照|mixcopy
物理|线性弹簧和 JKR|linear spring JKR|plan_physics|修改|特征速度与表面能|
物理|JKR V2 界面能|JKR V2|plan_recipe|修改|逐材料对 J/m²|mixcopy
物理|磨损|relative wear|plan_recipe|新建|相对值非深度|mixcopy
物理|多列黏附参数|EEPA|plan_recipe|修改|参数估计器未核|eepacopy
物理|黏聚和磨损系数|linear cohesion V2 Archard wear|plan_recipe|新建|原生磨损深度未验|eepacopy
物理|附加自旋|spinning friction|plan_recipe|新建|仅纯多面体，参数待实测|spincopy
物理|其余基础模型|Nassauer Kuna Volume Spring no base|| |只读已有模型，创建与替换未开|
物理|滚动摩擦变体|type C RVD|plan_recipe|修改|不模拟接触效果|eepacopy
物理|成键|Bonding V2 linear elastic|plan_recipe|新建|强度、刚度与键合圆盘倍率，成键时刻另核|bond2copy
物理|破碎|Tavares UFRJ|preflight|预览|碎片族和破碎 PSD|
物理|热与电|heat conduction temperature update electrostatics tribocharging|preflight|预览|起电与配套属性待核|
物理|湿混|wet mixing|preflight|预览|实验，不写入|
物理|表面模型|spray coating hydrodynamic lubrication|| |专用参数与属性更新|
物理|流场和体力|field CGNS Ganser Haider Levenspiel Morsi Alexander Schiller Naumann Magnus Saffman|| |原生场导入待核|
物理|自定义插件|plugin residence time|| |仅保留，不执行未知库|
Simulator|步长估算|time step|check_timestep|验证|非球形、碰撞和黏结控制量|rayleigh
Simulator|目标反查与冲突|collision CUDA|preflight|预览|声明字段非实际保存设置|gpu_conflict
Simulator|时间轴与完整帧|time step|preflight|读取|完整标志非可续算证明|preflight_CPU
Simulator|预算|CPU CUDA budget|preflight|预览|无基准不填墙钟|preflight_CUDA
Simulator|CPU 短算|CPU|plan_run|预览 执行|签名和授权|
Simulator|分段计算|compute CUDA|compute|预览 执行|未验证重启后真实求解|
Simulator|多卡与分区|multi GPU|preflight|预览|多卡启动、分区、精度|
Simulator|选择保存和实时查询|selective save compression|| |原生持久设置与压缩|
Simulator|队列与恢复|queue|queue|预览 执行|真实暂停、重提与预算|
Simulator|作业诊断|job|job_status|读取|对账和取消需实测|
Analyst|颗粒记录|particle|query|读取 导出|工厂归属未知|ramp_particle
Analyst|三角面载荷|geometry forces|query|读取 导出|压力与磨损选择保存|ramp_geometry
Analyst|接触快照|contact|query|读取 导出|未做原生力链对照|touching
Analyst|逐次碰撞|collision|query|读取 导出|缺保存的完整事件|
Analyst|黏结断裂|bond|query|读取 导出|缺断裂样本|
Analyst|自定义属性|custom property|custom_properties|读取 导出|仅新增默认定义，原生单位和历史数据修改未开放|custom_read
Analyst|轴矩及旋转功率|torque|shaft_load|读取 导出|面心参考待 Analyst 核对|shaft
Analyst|去向和有向流量|mass flow|particle_fate|读取 导出|相邻帧插值，无法独立判因|fate
Analyst|三维混合|mixing|mixing_3d|读取 导出|组分标签和分箱敏感性|mix3d
Analyst|质心区域统计|bin density|region_stats|读取 导出|非几何裁切|
Analyst|多区域质量、密度、速度与偏析|sensor|sensors|读取 导出|整粒质心归箱，需原生对照|sensor
Analyst|连续场|continuum|continuum|读取 导出|仅空目录实测，创建需界面|
Analyst|显示文件|transparency opacity|set_geometry_opacity|修改|非实时，方向未对照|opacity1
Analyst|窗口与播放|desktop|desktop|读取 修改|需窗口与 UIA，实时透明度不支持|
Analyst|颜色和摄像机|camera clipping visibility log scale|| |隔离、隐藏、测量和原生截图|
Analyst|独立云图与视频|visual|visual_report|导出|统一色标为独立投影，未对照原生截图|first_plot
Analyst|历史报告|report|saved_report_review|验证|仅两套历史报告|report_1.6
Analyst|分位数和工况曲线|statistics|statistics|读取 导出|独立统计与绘图|stats
Analyst|接触网络|network|contact_network|读取 导出|需非空接触对|network
Analyst|原生导出|HyperMesh SimSolid ANSYS Workbench|| |原生格式和载荷守恒|
标定|试验设计|calibration grid lhs|plan_calibration|预览|非 EDEM Cal|
标定|静态休止角|angle of repose|repose|读取|需稳定窗、排壁截面|
标定|动态休止角|dynamic angle|dynamic_repose|读取 导出|需有效连续转速与稳定窗口，待原生对照|
标定|多指标评估|Pareto|multi_score|验证 导出|用户提供预测|multi_score
标定|原生标定|EDEM Cal|| |未运行可选软件|
扩展|接口探测与编译|SDK|sdk_probe|读取 导出|非完整插件，未链接|sdk_contact
扩展|GPU 插件|CUDA|sdk_probe|读取|需 nvcc 和数值对照|sdk_cuda
耦合|CFD 离线交换|Fluent|replay_coupling|验证|非联机|
耦合|刚体离线载荷|MBD|mbd_replay|验证 导出|单刚体|coupling_offline
耦合|真实双向联机|Fluent AcuSolve MotionSolve MotionView RecurDyn|| |对端、许可和授权均待核实|
标定|剪切和 FT4|shear FT4|test_response|读取 导出|按轴与角位移积分，只有解析测试，待原始试验对照|
Analyst|原生传感器与选择组|sensor selection|| |原生创建与原生对照|
Creator|自定义属性初始定义|custom property|plan_recipe|新建|仅默认值，无历史改写|custom_copy
Creator|固定、均匀、正态和对数正态离散|normal lognormal distribution|size_distribution|预览|质量分位中点离散，非原生随机生成|distribution
Analyst|世界坐标 STL 和逐面载荷|STL surface load|export_surface|导出 验证|通用格式，移矩参考点待原生核对|surface
Creator|速度曲线、正弦、循环和随体运动|motion curve sinusoidal body conveyor|plan_recipe|新建 预览|相位语义待对照|motioncopy
Creator|按 ID 改名、替换、复制和删除运动|motion edit|plan_recipe|修改|仅新副本，重建会影响顺序|editcopy
Creator|世界姿态与局部轴|geometry transform|plan_recipe|修改|无依赖实体，先转后移|posecopy
Creator|父子运动、运动包络和双转子间隙|motion parent clearance envelope|motion_preview|预览 导出|独立回放，父子关系未写入|twingap
Creator|受力与力矩响应|force torque motion|controller_trace|导出 验证|独立积分，无颗粒求解|motor
物理|导热和温度更新|heat conduction temperature update|plan_recipe|新建|无热场数值验收|heatcopy
物理|滞回弹簧与静电|hysteretic spring electrostatics|plan_recipe|新建|无电荷实测|elasticcopy
物理|线性黏聚和 Oka 磨损|linear cohesion Oka wear|plan_recipe|新建|无变形|cohesioncopy
物理|恒定流速曳力|Schiller Naumann Morsi Alexander drag|plan_recipe|新建|导入场不支持|springcopy
Analyst|随体传感器和分层比较|body sensor bins|sensors|读取 导出|逐帧矩阵差分，质心归箱|body_sensor
Creator|零件依赖关系|geometry dependencies|read_objects|读取|不检查外部与显示引用|depend
Creator|几何复制、缩放和面片拼接|geometry copy scale merge|plan_recipe|新建|不做布尔并集或移除源件|meshcopy
Creator|定程加减速与同步启停|stroke motion profile|plan_recipe|预览 新建|分段匀加速，未平滑加加速度|strokecopy
标定|压缩与锥入轴向位移|penetration compression|test_response|读取 导出|行程接口已验，试验物理未验|penetration
工程|失败副本重新预览|recover recipe|recover_recipe|预览|仅有明确失败清单、原始计划有效且源未变|recover
工程|统一体检与逐帧清单|health frame audit|project_health|读取 导出|未实算及原生设置写入|
工程|项目版本及产物|project version|workspace|读取 创建|仅登记已存在的派生副本|
工程|非求解声明流程|workflow DAG|workflow|预览 创建|只接受受限 JSON|
工程|带量纲输入核对|units|prepare_inputs|预览|按已声明字段转换|
Creator|约束转速与离线控制|drive pid|drive_study|预览 导出|不执行闭环|
Creator|个人材料版本库|material library|material_library|读取 创建 预览|独立库|
Creator|全装配筛查和三维选择|assembly|assembly_review|读取 导出|仅部分精查|
Creator|网格体检及多球拟合|mesh review|mesh_review|读取 导出|STL 估计|
标定|工程核算与重复试验|study|study|读取 导出|外部数据需注明来源|
标定|设计矩阵|design matrix|design_matrix|预览 导出|不启动队列|
标定|代理模型候选排序|optimization|optimize|预览 导出|未复算|
Analyst|可复用指标|metric recipe|metric_recipe|读取 导出|只接受声明的字段与受限表达式|
Analyst|事件时长与碰撞能谱|collision spectrum|event_spectrum|读取 导出|需要非空原生事件样本|"""
def capabilities():
    for i,row in enumerate(CAPABILITIES.splitlines(),1):
        module,cn,en,tool,actions,limit,evidence=row.split('|')
        yield dict(id='E%03d'%i,module=module,zh=cn,en=en,tool=tool if tool=='build' else 'edem_'+tool if tool else None,actions=actions.split(),limitations=limit,
                    verification='参见本机验收记录' if evidence else ('待实测' if tool else '未实现'),test=evidence or None,version='2024.0.0')
class LubricationInputs(BaseModel):
    """Dynamic viscosity in Pa·s and dimensionless gaps normalized by particle radius."""
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,strict=True)
    fluid_viscosity_pa_s:float=Field(gt=0)
    inner_cutoff:float=Field(gt=0)
    outer_cutoff:float=Field(gt=0)

    @model_validator(mode='after')
    def check_cutoffs(self):
        if self.inner_cutoff>=self.outer_cutoff:
            raise ValueError('内截断值须小于外截断值，均为按粒子半径归一化的无量纲量')
        return self


class ContactCheck(BaseModel):
    model_config=ConfigDict(extra='forbid')
    model:str=Field(min_length=1,max_length=120)
    shape:Literal['Multi-Sphere','Sphero-Cylinder','Polyhedral']
    engine:Literal['CPU','CUDA']
    lubrication:LubricationInputs|None=None

    @model_validator(mode='after')
    def check_model(self):
        if not self.model.strip():raise ValueError('需要模型名')
        if self.lubrication is not None and self.model.strip().casefold() not in (
                'hydrodynamic lubrication','hydrodynamic lubrication model','hydrodynamiclubrication'):
            raise ValueError('润滑参数仅适用于 Hydrodynamic Lubrication')
        return self


def contact_review(request):
    check=ContactCheck.model_validate(request)
    model=check.model.strip()
    table=engine_table(model)
    column=check.shape+(' CPU' if check.engine=='CPU' else ' CUDA GPU/Multi-GPU')
    rows=[r for r in table['items'] if r['feature'].casefold()==model.casefold()]
    # Keep the suffix from the installed 2024 table (footnote 3: experimental).
    if not rows and model.casefold()=='wet mixing model':
        rows=[r for r in table['items'] if r['feature']=='Wet Mixing Model3']
    row=rows[0] if len(rows)==1 else None
    mark=row['support'].get(column) if row else None
    status={'Yes':'listed','No':'not_listed_as_supported'}.get(mark,'unconfirmed')
    return dict(model=model,column=column,feature=row['feature'] if row else None,
                mark=mark,documentation_status=status,notes=table['notes'],
                source=table['source'],sha256=table['sha256'],native_verified=False,
                parameter_check='offline_bounds_only' if check.lubrication else 'not_checked',
                applicability=table['applicability'])


def edem_capabilities(query:str='',path:str='',offset:int=0,limit:int=15,client_hash:str='',interfaces:bool=False,intent:str='',provided:dict|None=None,engine_request:dict|None=None,engine_feature:str='',contact_check:ContactCheck|None=None)->dict:
    """中文功能目录，按原生对象、中文别名和目标筛选。可选 path 读取实际帧范围。intent 输入中文任务，provided 按工具名提供参数，engine_request 按预检 Schema 提供。engine_feature 按英文名检索本机引擎表，* 列全部。contact_check 按英文全称、粒形和引擎核本机帮助，可检查润滑参数，不启动求解。"""
    require(offset>=0 and 1<=limit<=100,'分页无效')
    q=query.strip().lower();term=ALIASES.get(q,q)
    hits=[x for x in capabilities() if q==x['id'].lower() or q in x['zh'] or term in x['en'].lower() or q in x['module'].lower() or q in (x['tool'] or '')]
    from .workspace import discovery
    result=dict(total=len(hits),items=hits[offset:offset+limit],**discovery(client_hash,interfaces))
    if engine_feature:result['engine_table']=engine_table(engine_feature)
    if contact_check is not None:result['contact_review']=contact_review(contact_check)
    if intent:
        from .guidance import route
        from .planning import Request
        result['guide']=route(intent,provided or {},Request(**engine_request) if engine_request is not None else None)
    if path:
        p=source(path);fp=fingerprint(p);d=bridge('inspect',p,timeout=480)
        result.update(frames=d['frames'],end_s=d['end_s'],references=d['reference_flags'],initial_only=d['frames']==1 and d['end_s']==0)
        from .planning import ALIASES as names,GOALS
        result['required_fields']=GOALS.get(names.get(q,q),[])
        require(fp==fingerprint(p),'源工程发生变化')
    return result

def engine_table(term):
    """解析本机帮助原表，保留脚注编号和条件。不把支持标记当作成功配置。"""
    from .core import sha
    f=safe(E/'help/topics/solver_capabilities/understanding_the_edem_solver_capabilties_c.htm')
    s=f.read_text('utf8')
    def visible(x):
        p=Extractor();p.feed(x)
        return ' '.join(''.join(p.parts).split())
    rows=[[visible(cell) for cell in re.findall(r'<t[hd]\b.*?</t[hd]>',row,re.S)] for row in re.findall(r'<tr\b.*?</tr>',s,re.S)]
    require(rows and len(rows[0])==5,'本机帮助矩阵格式不符')
    hits=[];group=''
    for row in rows[1:]:
        if len(row)==1:group=row[0];continue
        require(len(row)==5,'存在未识别合并单元格')
        if term=='*' or term.casefold() in row[0].casefold() or term.casefold() in group.casefold():
            hits.append(dict(section=group,feature=row[0],support=dict(zip(rows[0][1:],row[1:]))))
    return dict(source=str(f),sha256=sha(f),notes=visible(s.split('</table>')[-1])[:900],items=hits,
                applicability='本机帮助列出的支持范围，不证明当前许可、插件、驱动或文件持久化')

