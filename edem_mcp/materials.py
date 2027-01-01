"""个人材料条目为只增版本的 SI 配方片段，通过预览后才能在工程副本应用。"""
from typing import Literal
from pydantic import Field
from .core import *
from .configure import Material,Contact,Item,Setup,unique,Name
from .engineering import Particle,Distribution,Recipe,edem_plan_recipe
from .records import changes
from .quantities import convert
class LibraryItem(Item):
    provenance:str=Field(min_length=1,max_length=500)
    materials:list[Material]=Field(min_length=1,max_length=200)
    contacts:list[Contact]=[]
    particles:list[Particle]=[]
    distributions:list[Distribution]=[]
    original_units:dict[Literal['density','shear','length'],str]={}
    calibration_source:str=''
    def spec(self):
        require(self.provenance.strip(),'材料来源不能为空')
        unique([x.particle for x in self.distributions])
        names=[x.name for x in self.materials];unique(names)
        unique([x.name for x in self.particles])
        unique([tuple(sorted((x.a,x.b))) for x in self.contacts])
        require(all(x.material in {m.name for m in self.materials if m.bulk} for x in self.particles),'粒型材料未登记')
        require(all(x.a in names and x.b in names for x in self.contacts),'材料对引用缺失')
        require(all(x.particle in {m.name for m in self.particles} for x in self.distributions),'分布引用缺失')
        for key,unit in self.original_units.items():convert('1 '+unit,dict(density='kg/m3',shear='Pa',length='m')[key])
        return Recipe(provenance=self.provenance,base=Setup(materials=self.materials,contacts=self.contacts),
                      particles=self.particles,distributions=self.distributions)
def _compare_contact(pair,deck):
    keys=list(dict.fromkeys([pair.a+'~'+pair.b,pair.b+'~'+pair.a]))
    actual={};ambiguous={};missing=[]
    for field,col in [('restitution','restitution'),('static','static_friction'),('rolling','rolling_friction')]:
        values={name:deck[col][name] for name in keys if name in deck[col]}
        if not values:
            missing.append(field)
        elif len(set(values.values()))>1:
            ambiguous[field]=values
        actual[field]=None if field in ambiguous else next(iter(values.values()),None)
    return dict(pair=keys[0],actual=actual,ambiguous=ambiguous,missing=missing,
                differences=list(changes(pair.model_dump(exclude={'a','b'}),actual)))


def _check_revisions(versions):
    for i,row in enumerate(versions,1):
        require(type(row.get('revision')) is int and row['revision']==i,'材料库版本号重复、缺失或顺序异常')
        require('entry' in row and digest(row['entry'])==row.get('sha256'),'条目摘要不符')


def edem_material_library(action:Literal['save','compare','get','history','plan','native_inventory'],name:Name,
                          entry:LibraryItem|None=None,revision:int=0,path:str='')->dict:
    """native_inventory 配合 name=MaterialsDB 探测安装库。独立个人库数值必须已转为 SI，original_units 仅作来源记录。只增版本，plan 复用建模预览，不自动覆写同名材料。"""
    if action=='native_inventory':
        require(name=='MaterialsDB' and not path and entry is None and revision==0,'内置库只读探测请用 MaterialsDB')
        return native_inventory()
    f=safe(WORK/'materials'/(name.casefold()+'.json'))
    with lock('library-'+name.casefold()):
        m=read(f) if f.exists() else dict(name=name,versions=[])
        require(name==m['name'],'库名大小写冲突')
        v=m['versions']
        _check_revisions(v)
        if action=='save':
            require(entry and revision==len(v),'须提供库条目和当前版本号')
            entry.spec();raw=entry.model_dump();key=digest(raw)
            require(not any(x['sha256']==key for x in v),'已有相同版本')
            v.append(dict(revision=len(v)+1,sha256=key,created=now(),entry=raw))
            f.parent.mkdir(exist_ok=True);write(f,m)
        if action=='history':return dict(name=name,items=[{k:r[k] for k in ('revision','sha256','created')} for r in v])
        require(v and 0<=revision<=len(v),'库版本不存在')
        row=v[-1] if action=='save' or revision==0 else v[revision-1]
        saved=LibraryItem(**row['entry']);spec=saved.spec()
        result=dict(row,name=name,units='SI',artifacts=[str(f)])
        if action=='compare' and entry:
            entry.spec();result.update(differences=list(changes(row['entry'],entry.model_dump())))
        elif action in ('plan','compare'):
            p=source(path);fp=fingerprint(p);d=inspect_deck(p);snap=bridge('snapshot',p,timeout=240)
            require(fp==fingerprint(p),'工程变化')
            conflicts=[]
            for mat in saved.materials:
                n=mat.name
                if n in d['density']:
                    actual=dict(name=n,density_kg_m3=d['density'][n],shear_pa=d['shear_pa'][n],poisson=d['poisson'][n],bulk=n in snap['bulk'],work_function=snap['work_functions'].get(n))
                    conflicts.append(dict(name=n,kind='material',differences=list(changes(mat.model_dump(),actual))))
            for x in saved.particles:
                if x.name in snap['shapes']:conflicts.append(dict(name=x.name,kind='particle',saved=x.model_dump(),actual=snap['shapes'][x.name]))
            pairs=[_compare_contact(pair,d) for pair in saved.contacts]
            result.update(contact_comparison=pairs,conflicts=conflicts,non_si_sources={k:v for k,v in saved.original_units.items() if v!=dict(length='m',shear='Pa',density='kg/m3')[k]})
            if action=='plan':
                require(not any(x['ambiguous'] for x in pairs),'正反向接触对参数冲突，先 compare')
                require(not conflicts,'同名冲突，先 compare')
                result['plan']=edem_plan_recipe(str(p),spec)
        return result

def model_audit(p):
    d=inspect_deck(p);snap=bridge('snapshot',p,timeout=240)
    coeff={};units={'density':'kg/m3','shear_pa':'Pa','poisson':'1','restitution':'1','rolling_friction':'1','static_friction':'1'}
    alerts=[]
    for key,u in units.items():
        for n,val in d[key].items():
            target='~'.join(sorted(n.split('~')))
            coeff.setdefault(target,{})[key]=dict(value=val,unit=u)
            if not (0<=val<.5 if key=='poisson' else 0<=val<=1 if key=='restitution' else val>0 if u!='1' else val>=0):
                alerts.append(dict(field=key,target=n,reason='范围异常，请核对单位'))
    chain={}
    for group,seq in snap['chains'].items():
        body=chain[group]={'order':[x['name'] for x in seq],'models':{}}
        for i,x in enumerate(seq):
            key=str(i)+'/'+x['name'];body['models'][key]=x
            if x['params'] and x['name'] not in MODEL_UNITS:alerts.append(dict(field=key,reason='链参数须依模型核对单位，未按通用系数推断'))
    values,warnings=pair_parameters(snap['chains']);alerts+=warnings
    return dict(pair_parameters=values,chains=chain,coefficients=coeff,unit_alerts=alerts,source='存盘 EDEMpy 与初始帧模型数据')


# 仅对本机文档已核对的列赋量纲。未知模型保留原数据和出处。
MODEL_UNITS={
    'Edinburgh Elasto-Plastic Adhesion':dict(constPullOffForce='N',surfaceEnergy='J/m2',contactPlasticityRatio='1',
        slopeExponential='1',tensileExponential='1',tangentStiffMultiplier='1'),
    'Archard Wear':dict(value='1/Pa'),
    'Hertz-Mindlin with JKR':dict(value='J/m2'),
    'Linear Cohesion V2':dict(value='J/m3'),
    'Bonding V2':dict(normalStiffness='N/m3',tangStiffness='N/m3',normalStrength='Pa',shearStrength='Pa',bondDiskScale='1'),
}
def pair_parameters(chains):
    import json
    values={};alerts=[]
    for group,seq in chains.items():
        for m in seq:
            model=m['name']
            for label,table in m['params'].items():
                cols=table['columns']
                if cols[:2]!=['name1','name2']:
                    alerts.append(dict(field=group+'/'+model+'/'+label,reason='非材料对表，保留原列，单位未确认'))
                    continue
                for row in table['rows']:
                    require(len(row)==len(cols) and len(set(cols))==len(cols),'参数表列数异常或重复')
                    pair=sorted(row[:2]) if group=='SurfaceSurface' else row[:2]
                    for name,val in zip(cols[2:],row[2:]):
                        key=json.dumps([group,model,label,*pair,name],ensure_ascii=False)
                        require(key not in values,'同模型材料对列重复，禁止覆盖')
                        u=MODEL_UNITS.get(model,{}).get(name)
                        if not u or (name=='contactPlasticityRatio' and not 0<=val<=1) or (name in ('surfaceEnergy','normalStrength','shearStrength') and val<0):
                            alerts.append(dict(field=key,reason='缺单位定义' if not u else '值域异常，复核量纲'))
                        values[key]=dict(value=val,unit=u,source='CreatorData/0/PhysicsModels/'+group+'/'+model+'/'+label,materials=pair,column=name)
    return values,alerts

def native_inventory():
    """只读随安装提供的数据库，拒绝将内部集合当成可用的库条目。"""
    from .safety import trusted
    f=safe(E/'docs/materialsDB.h5')
    db=safe(E/'bin/GEMM.gddb')
    require(f.exists(),'安装目录没有随附材料数据库')
    fp=sha(f)
    trusted(PY)
    code="""import h5py,sys,json
with h5py.File(sys.argv[1],'r') as f:
    g=f['MaterialDatabase']
    out={}
    for k in ('Materials','Interactions','ParticleTypes','SizeDistributions'):
        if not isinstance(g.get(k,getlink=True),h5py.HardLink):raise ValueError(k)
        out[k]=len(g[k])
    print(json.dumps(out))"""
    data=subprocess.check_output([str(PY),'-IB','-X','utf8','-c',code,str(f)],stdin=subprocess.DEVNULL,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
    require(sha(f)==fp,'材料数据库变化')
    return dict(database=str(f),sha256=fp,collection_sizes=json.loads(data),gemm_sha256=sha(db) if db.exists() else None,
                licensed=None,calibrated=None,imported=False,entry_point='Deck.importMaterialsDatabaseEntry',
                warnings=['集合长度不是界面条目数。未获取有来源的可导入条目，不加载材料块或外部插件。'])
