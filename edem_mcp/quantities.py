"""量纲检查与旧接口参数编译。单位大小写敏感，不向无单位字段猜配。"""
import math,re
from .core import require
FACTORS={'m':{'mm':.001,'cm':.01,'um':1e-6,'μm':1e-6,'inch':.0254},
         's':{'ms':.001,'us':1e-6,'μs':1e-6,'min':60,'h':3600},'kg':{'g':.001,'t':1000},
         'Pa':{'kPa':1e3,'MPa':1e6,'GPa':1e9},'kg/m3':{'g/cm3':1000,'t/m3':1000},
         'kg/s':{'g/s':.001,'kg/h':1/3600,'t/h':1/3.6,'kg/min':1/60},
         'rad':{'deg':math.pi/180,'°':math.pi/180,'rev':2*math.pi},
         'rad/s':{'rpm':math.pi/30,'deg/s':math.pi/180,'rev/s':math.tau},
         'rad/s2':{'rpm/s':math.pi/30,'deg/s2':math.pi/180},'rad/s3':{'rpm/s2':math.pi/30},
         '1/s':{'1/min':1/60,'particles/s':1,'particles/min':1/60},'m/s':{'mm/s':.001,'cm/s':.01,'m/min':1/60},'m/s2':{'mm/s2':.001},'m/s3':{'mm/s3':.001},
         'N':{'kN':1e3},'Nm':{'N*m':1,'N·m':1,'Nmm':.001},'kg*m2':{'kg*mm2':1e-6},'W':{'kW':1000},
         'C':{'mC':.001,'uC':1e-6,'μC':1e-6,'nC':1e-9,'pC':1e-12},'Pa*s':{'mPa*s':.001},'J':{'kJ':1000,'eV':1.602176634e-19},'m3':{'mm3':1e-9,'cm3':1e-6,'L':.001},'Hz':{'kHz':1e3},'1':{'%':.01}}
FACTORS.update({'Ns':{'N*s':1,'kN*s':1000},'J/m2':{'mJ/m2':.001},'1/Pa':{'1/MPa':1e-6},'J/m3':{},'N/m3':{},'m2':{'mm2':1e-6,'cm2':1e-4}})
FACTORS.update({'W/(m*K)':{'W/m/K':1},'K':{},'J/(kg*K)':{'kJ/(kg*K)':1000},'Nm*s/rad':{'Nm/rpm':30/math.pi},
    'Nm/rad':{'Nm/deg':180/math.pi},'Nm*s2/rad':{},'B':{'MiB':2**20,'GiB':2**30,'KiB':2**10}})
for k,v in FACTORS.items():v[k]=1.
FIELDS={'pa_s':'Pa*s','C':'C','eV':'eV','kg_m3':'kg/m3','kg_m2':'kg*m2','kg_s':'kg/s','rad_s3':'rad/s3','rad_s2':'rad/s2','rad_s':'rad/s',
        'm_s3':'m/s3','m_s2':'m/s2','m_s':'m/s','deg':'deg','rpm':'rpm','rad':'rad','pa':'Pa','kg':'kg',
        'Ns':'Ns','m2':'m2','m3':'m3','m':'m','s':'s','Nm':'Nm','N':'N','hz':'Hz','W':'W','J':'J'}
SPECIAL={'gravity':'m/s2','density':'kg/m3','shear_pa':'Pa','poisson':'1','static_friction':'1','rolling_friction':'1',
         'restitution':'1','rate_s':'1/s','rate_per_s':None,'solid_fraction':'1','material_pct':'%','mass_pct':'%','overlap_pct':'%','damping_per_s':'1/s','remove_iteration_pct':'%','static':'1','rolling':'1','equations_N':None,'equations_Nm':None,'positions':'m','velocities':'m/s','ang_velocities':'rad/s','seconds':'s','observed_birth_rate_s':'1/s','particles_s':'1/s','seconds_per_step':'s','frequency_hz':'Hz'}
SPECIAL.update({'conductivity_W_mK':'W/(m*K)','wall_K':'K','heat_capacity_J_kgK':'J/(kg*K)',
    'linear_damping_per_s':'1/s','angular_damping_per_s':'1/s','force_damping_per_s':'1/s',
    'kp':'Nm*s/rad','ki':'Nm/rad','kd':'Nm*s2/rad','friction':'1','rpm_range':'rpm','mixing_cv':'1',
    'free_mib':'MiB','free_ram_mib':'MiB','free_vram_mib':'MiB','peak_ram_mib':'MiB','peak_vram_mib':'MiB'})
def dimension(field):
    if field in SPECIAL:return SPECIAL[field]
    return next((v for k,v in FIELDS.items() if field==k or field.endswith('_'+k)),None)
def convert(raw,unit):
    si=next((k for k,units in FACTORS.items() if unit in units),unit)
    require(si in FACTORS,'不支持该量纲 '+str(unit))
    if isinstance(raw,str):
        m=re.fullmatch(r'\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(\S+)\s*',raw)
        require(m,'数值后须有单位')
        u=re.sub(r'\^([23])',r'\1',m[2].replace('²','2').replace('³','3'))
        require(u in FACTORS[si],str(raw)+' 量纲要求 '+si)
        x=float(m[1])*FACTORS[si][u]
    else:
        require(type(raw) in (float,int),'数值类型无效')
        x=float(raw)*FACTORS[si][unit]
    require(math.isfinite(x),'非有限数')
    value=x/FACTORS[si][unit]
    require(math.isfinite(value),'换算超界')
    return value,dict(raw=raw,si=x,si_unit=si,target_unit=unit)
def normalize(data,log,field='',expected=None,loc='',motion=None):
    if isinstance(data,dict):
        kind=data.get('kind','')
        if isinstance(kind,str) and kind.endswith(('Rotation','Translation')):motion=kind.endswith('Rotation')
        result={}
        for k,v in data.items():
            dim=expected or dimension(k)
            if k=='limit' and isinstance(data.get('metric'),str):dim=dimension(data['metric'])
            if k in ('low','high') and isinstance(data.get('field'),str) and 'unit' not in data:dim=dimension(data['field'])
            if k in ('observed','tolerance') and isinstance(data.get('metric'),str):dim=dimension(data['metric'])
            if k in ('reference_diameter','lower','upper','mean','sigma') and data.get('unit') in FACTORS['m']:dim=data['unit']
            if k in ('density_kg_m3','density') and isinstance(v,dict) and 'basis' in v and 'value' in v:
                require(set(v)=={'basis','value'} and v['basis']=='particle','只接受颗粒真密度，不可直接填入堆积密度')
                v=v['value']
            if k in ('low','high','values') and 'unit' in data and 'name' in data:dim=None
            if k=='gravity' and type(v)==bool:dim=None
            if data.get('basis') in ('number','mass') and k in ('total','rate_per_s'):
                dim=('kg' if k=='total' else 'kg/s') if data['basis']=='mass' else ('1' if k=='total' else '1/s')
            if k in ('units','columns','original_units','source','labels') and isinstance(v,dict):
                result[k]=v
                continue
            if motion is not None:
                dim={'travel':['m','rad'],'max_rate':['m/s','rad/s'],'max_acceleration':['m/s2','rad/s2'],
                     'amplitude':['m','rad'],'speed':['m/s','rpm'],'acceleration':['m/s2','rad/s2']}.get(k,[dim,dim])[int(motion)]
            result[k]=normalize(v,log,k,dim,loc+'.'+k if loc else k,motion)
        return result
    if isinstance(data,list):return [normalize(x,log,field,expected,loc+'['+str(i)+']',motion) for i,x in enumerate(data)]
    if type(data) in (int,float) and expected:
        _,item=convert(data,expected);log.append(dict(item,field=loc));return data
    if isinstance(data,str) and expected:
        value,item=convert(data,expected);log.append(dict(item,field=loc));return value
    return data

def edem_prepare_inputs(tool_name:str,arguments:dict,preview:bool=False)->dict:
    """将高层工具的带单位参数按字段编译到本机 Schema。默认仅校验。preview 可直接调用明确列出的只读、建模计划和分析入口。裸数字沿用目标接口单位，真实粒子密度须与堆积密度分开。"""
    from .server import app,GATED
    t=app._tool_manager.get_tool(tool_name)
    require(t is not None and tool_name not in GATED|{'edem_authorize','edem_prepare_inputs'},'仅限非执行接口')
    require(set(arguments)<=set(t.parameters['properties']),'多余参数')
    log=[]
    if hasattr(t.fn_metadata,'original'):
        from .unit_io import compile_args
        args=compile_args(tool_name,t.fn_metadata.original,arguments,log,record_numbers=True)
    else:args=normalize(arguments,log)
    parsed=t.fn_metadata.arg_model.model_validate(args)
    output=dict(tool=tool_name,arguments=args,conversions=log,executed=False)
    if preview:
        require(tool_name in {'edem_plan_recipe','edem_plan_setup','edem_plan_compute','edem_plan_queue','edem_plan_calibration',
            'edem_preflight','edem_motion_preview','edem_assembly_review','edem_project_health','edem_query','edem_particle_fate',
            'edem_design_matrix','edem_study','edem_shaft_load','edem_mixing_3d','edem_drive_study','edem_check_timestep',
            'edem_read_objects','edem_plan_patch','edem_plan_import','edem_size_distribution','edem_sieve','edem_clearance'},
            '该工具仅支持参数编译，禁止在此调用')
        result=t.fn(**dict(parsed))
        require(result.get('ok'),str(result.get('error')))
        output.update(executed=True,result=result['data'],artifacts=result.get('artifacts',[]))
    return output
