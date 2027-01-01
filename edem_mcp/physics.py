"""接触链配置与 Rayleigh 时间步预检。"""
import math
from typing import Literal
from . import decks
from .core import bridge,source,require,fingerprint,inspect_deck
from .decks import number

BASE=('Hertz-Mindlin (no slip)','Linear Spring','Hertz-Mindlin with JKR')
CHAINS={'SurfaceSurface':'surfSurf','SurfaceGeometry':'surfGeom'}

def rayleigh(radius,density,shear,poisson):
    require(all(number(x)>0 for x in (radius,density,shear)) and 0<=number(poisson)<.5,'物性或半径无效')
    return math.pi*radius*math.sqrt(density/shear)/(.1631*poisson+.8766)

def evaluate(d,raw,step_s,fraction):
    require(0<number(fraction)<=.4,'比例应在 (0,0.4] 范围内')
    if step_s is not None:require(number(step_s)>0,'时间步必须为正数')
    limits=[];warnings=list(raw['unknown'])
    for row in raw['particles']:
        n=row['material'];r=row['radius_m']*row['scale']
        value=rayleigh(r,d['density'][n],d['shear_pa'][n],d['poisson'][n])
        limits.append(dict(row,effective_radius_m=r,rayleigh_s=value))
    limits.sort(key=lambda r:r['rayleigh_s'])
    confident=bool(limits) and not warnings
    if not limits:warnings.append('未找到可核实的颗粒半径')
    ref=limits[0]['rayleigh_s'] if confident else None
    ratio=step_s/ref if ref and step_s else None
    status='unknown' if not ref else 'estimated' if not step_s else 'within_reference' if ratio<=fraction+1e-12 else 'above_reference'
    if status=='above_reference':warnings.append('时间步超出设定参考比例')
    if any(k not in (BASE[0],'Standard Rolling Friction') for chain in d['models'].values() for k in (chain or [])):
        warnings.append('特殊模型或外力还需单独检查接触时间与附加刚度')
    warnings.append('按初始颗粒定义估算。非稳态冲击、破碎和后续缩放可能需要更小步长，不能保证数值稳定。')
    return dict(status=status,step_s=step_s,fraction=fraction,min_rayleigh_s=ref,estimated_step_s=ref*fraction if ref else None,
                actual_fraction=ratio,limits=limits,models=d['models'],parameters=raw['contact'],warnings=warnings)

def edem_check_timestep(path:str,step_s:float|None=None,fraction:float=.2)->dict:
    """按最小球半径、粒径比例、密度、剪切模量和泊松比估算 Rayleigh 步长。step_s 可选，比例默认 0.2。无法确认分布下限时返回 unknown。只读。"""
    p=source(path);fp=fingerprint(p)
    d=bridge('inspect',p,timeout=300);a=bridge('stability',p,timeout=300)
    require(fp==fingerprint(p),'源文件在检查时变化')
    return evaluate(d,a,step_s,fraction)

def edem_plan_physics(path:str,model:Literal['Hertz-Mindlin (no slip)','Linear Spring','Hertz-Mindlin with JKR'],
                      scope:Literal['both','particle','wall']='both',pair_values:dict[str,float]|None=None)->dict:
    """预览颗粒间或颗粒与设备之间的基模型替换。Linear Spring 需逐对指定特征速度 m/s，JKR 为表面能 J/m²，Hertz-Mindlin 无需参数。传精确材料对名。保留标准滚动摩擦。"""
    m=decks.build(path,'physics');d=m['before'];p=source(path)
    require(not m['references'] and d['reader']=='EDEMpy' and d['file_version']==d['max_version'] and d['frames']==1 and d['end_s']==0,'要求当前格式的单帧无外部引用工程')
    a=bridge('audit',p);bulk=set(a['bulk']);models={};needed=set()
    require(bulk and d['particles'] and not a['missing_material_ids'],'请先配置材料、颗粒和设备材料')
    for k,label in CHAINS.items():
        if (scope=='particle' and label=='surfGeom') or (scope=='wall' and label=='surfSurf'):continue
        chain=d['models'][label]
        require(chain and chain[0] in BASE and chain[1:] in ([],['Standard Rolling Friction']),'不覆盖其他接触链 '+str(chain))
        pairs=[s for s in d['restitution'] if (set(s.split('~'))<=bulk)==(label=='surfSurf')]
        need={tuple(sorted((x,y))) for x in bulk for y in (bulk if label=='surfSurf' else set(a['materials'])-bulk)}
        require(pairs and need=={tuple(sorted(s.split('~'))) for s in pairs},'缺少指定范围的接触材料对或材料命名有歧义')
        models[k]=dict(old=chain[0],new=model,pairs={})
        if model!=BASE[0]:
            needed.update(pairs)
            models[k]['pairs']={n:(pair_values or {}).get(n) for n in pairs}
    require(needed==set(pair_values or {}),'需要精确材料对 '+str(sorted(needed)))
    for v in (pair_values or {}).values():require(number(v)>0 if model==BASE[1] else number(v)>=0,'接触参数无效')
    require(m['source_files']==fingerprint(p),'预览时源发生变化')
    m['changes']=[dict(field='physics',models=models,unit={BASE[0]:None,BASE[1]:'m/s',BASE[2]:'J/m²'}[model])]
    return decks.storeplan(m)


def verify(m,p,d):
    import copy
    expected=copy.deepcopy(m['before'])
    raw=bridge('stability',p)
    for k,v in m['changes'][0]['models'].items():
        expected['models'][CHAINS[k]][0]=v['new']
        require(raw['contact'][k].get(v['new'],{})==v['pairs'],'接触参数回读不一致')
    decks.compare(expected,d,[])
    return dict(models=d['models'],contact=raw['contact'])

def edem_apply_physics(plan_id:str)->dict:
    """在新副本应用接触模型，独立回读模型链及每对材料的参数，不启动求解。"""
    m=decks.fetch(plan_id,'physics');decks.claim(plan_id)
    return decks.publish(m)
