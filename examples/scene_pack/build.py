"""可移植教学场景。只调用离线 MCP，默认只生成 CAD 和预览。"""
import sys,json,os,asyncio,time,math,runpy,argparse
from contextlib import asynccontextmanager
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
import numpy as np
from edem_mcp.core import fingerprint,sha,write,read,safe,digest,WORK
from edem_mcp.lab import LAB
from edem_mcp.decks import check_refs

HERE=Path(__file__).resolve().parent
shape=runpy.run_path(str(HERE/'geometry.py'))['make']
Z=[0.,0.,0.]
NAMES={'hopper':'料斗','drum':'转鼓','mixer':'搅拌','seeder':'排种','auger':'螺旋输送'}
SIZES={'hopper':.011,'drum':.010,'mixer':.008,'seeder':.004,'auger':.007}
DIMS={'hopper':dict(outlet=.05),'drum':dict(diameter=.20,length=.30),'mixer':dict(clearance=.011),
      'seeder':dict(seed=.008,hole=.014),'auger':dict(pitch=.080,gap=.006)}
INLETS={'hopper':[[0.,0.,.156]],'drum':[[0.,0.,.055]],'mixer':[[-.058,0.,.08],[.058,0.,.08]],
        'seeder':[[.065,0.,.038]],'auger':[[-.100,0.,.088]]}
AXIS={'drum':[1.,0,0],'auger':[1.,0,0],'mixer':[0,0,1.],'seeder':[0,0,1.]}
def config(name,roles):
    # 物性与接触参数逐项沿用 make.py 中 Hopper 的教学值。粒径与速度均为本例设计输入。
    profile=read(HERE/'teaching.json')
    points=INLETS[name]
    keys=['GrainA','GrainB'][:len(points)]
    wall=dict(name='DemoWall',bulk=False,**profile['wall'])
    base=dict(materials=[wall]+[dict(name=k,bulk=True,**profile['bulk']) for k in keys],
              assignments=[dict(ids=sorted(roles.values()),material=wall['name'])],contacts=[],gravity=[0.,0.,-9.81],
              domain_m=[[-.24,-.2,-.2],[.24,.2,.23]])
    recipe=dict(base=base,particles=[],factories=[],inlets=[],engine='CPU',provenance=profile['source'])
    for i,(k,center) in enumerate(zip(keys,points,strict=True)):
        for other in [wall['name']]+keys[:i+1]:
            base['contacts'].append(dict(a=k,b=other,**profile['wall_pair' if other==wall['name'] else 'bulk_pair']))
        recipe['particles'].append(dict(name=k+'Ball',shape='multisphere',material=k,spheres=[dict(center_m=Z,radius_m=.004)]))
        half=.007 if name=='seeder' else .015
        recipe['inlets'].append(dict(name='Inlet'+str(i),center_m=center,half_u_m=[half,0.,0.],half_v_m=[0.,-half,0.]))
        recipe['factories'].append(dict(name='Feed'+str(i),geometry='Inlet'+str(i),material=k,basis='number',total=12,
                                    rate_per_s=20.,start_s=.01,velocity_m_s=[0.,0.,-.1]))
    analysis=dict(hopper=dict(axis=[0,0,-1],point_m=[0,0,-.01],radius_m=.03),
            drum=dict(box_m=[[-.14,-.098,-.098],[.14,.098,.098]],start_s=0.,end_s=1.,horizontal='Y',vertical='Z',
                      rpm_range=.1,angle_range_deg=1.,rms_limit_m=.01,min_duration_s=.2),
            mixer=dict(component='GrainABall',box_m=[[-.105,-.105,-.06],[.105,.105,.115]],grid=[2,2,2]),
            seeder=dict(axis=[0,0,-1],point_m=[0,.065,-.015],radius_m=.01),auger={})
    scene=dict(name=NAMES[name],dimensions_m=DIMS[name],geometry_source='geometry.py / '+name+' 教学设计，长度由 mm 转为 m。未实算。',
               fixed=[roles['fixed']] if 'fixed' in roles else [],end_s=1.,analysis=analysis[name])
    if name!='hopper':
        scene.update(rotor=[roles['rotor']],axis_start_m=Z,axis_end_m=[u*.12 for u in AXIS[name]],rpm=-30. if name=='auger' else 10.)
    return dict(spec=recipe,scene=scene)

def match(plan,expected):
    if plan['blocking'] or plan['warnings'] or plan['parts']!=len(expected):raise ValueError('导入部件数量或网格拓扑异常')
    names={};checks=[]
    for part in plan['items']:
        roles=[k for k,x in expected.items() if np.allclose(part['bounds_m'],x['bounds_m'],rtol=0,atol=.001)]
        if len(roles)!=1 or roles[0] in names:raise ValueError('包围盒不能唯一定位实体')
        role=roles[0];names[role]=part['name']
        err=abs(part['after']['signed_volume_m3']/expected[role]['volume_m3']-1)
        checks.append(dict(role=role,volume_relative_error=err,triangles=part['triangles']))
        if not part['volume_valid'] or err>.025 or part['degenerate_removed'] or part['duplicates_removed']:
            raise ValueError('网格需复核 '+str(checks))
    return names,checks

def blank(info):
    return info['reader']=='EDEMpy' and info['frames']==1 and info['start_s']==info['end_s']==0 and info['max_version']==info['file_version'] and not any(info[k] for k in ['density','geometries','particles','factories','reference_flags'])

@asynccontextmanager
async def service(base,seed,stage):
    # 独立实例仅授予所选模板所在目录和本次运行目录。全局配置不变。
    env={k:v for k,v in os.environ.items() if k in ('EDEM_HOME','EDEM_WORK','EDEM_LAB_ROOT')}
    env['EDEM_PROJECT_ROOTS']=os.pathsep.join([str(seed.parent),str(base)])
    async with stdio_client(StdioServerParameters(command=sys.executable,args=['-IB','-m','edem_mcp'],env=env)) as (r,w),ClientSession(r,w) as session:
        await session.initialize()
        names={t.name for t in (await session.list_tools()).tools}
        permitted={'inspect_deck','audit','read_objects','clone_deck','plan_import','apply_import','plan_recipe','apply_recipe','export_surface','assembly_review'}
        async def call(ids,tool,negative=False,**args):
            name='edem_'+tool
            if tool not in permitted or name not in names:raise ValueError(name)
            response=await session.call_tool(name,args)
            result=response.structuredContent or (dict(ok=False,error=response.content[0].text) if response.isError else json.loads(response.content[0].text))
            item=dict(ids=ids.split(),name=name,negative=negative,ok=result['ok'],file='%03d_%s.json'%(len(stage['calls'])+1,tool))
            write(base/item['file'],dict(args=args,result=result))
            stage['calls'].append(item)
            write(base/'progress.json',stage)
            if negative==result['ok']:raise RuntimeError(str(result.get('error') or '错误输入未被拦截')[:500])
            return result.get('data')
        yield call

async def build(names,seed,commit,test):
    if not __debug__:raise RuntimeError('验收脚本禁用 -O')
    if not seed.is_absolute() or seed.suffix.lower()!='.dem':raise ValueError('须使用本机授权的 .dem 文件绝对路径')
    safe(seed)
    if seed.is_relative_to(WORK) or seed.parent==seed.parent.parent or check_refs(seed):raise ValueError('请选择单独模板目录，排除运行区、根目录及外部引用')
    fp=fingerprint(seed)
    root=safe(WORK/'scene_examples'/str(time.time_ns()))
    root.mkdir(parents=True,exist_ok=False)
    print(root,flush=True)
    stage=dict(seed=str(seed),source_before=fp,actual_source='existing_seed',created_blank=False,solver_started=False,
               teaching=read(HERE/'teaching.json'),ok=False,calls=[],cases={},commit=commit)
    # WORK 仅对已发布的 cases 开放工程读取。模板源另行限定于种子目录。
    async with service(root,seed,stage) as call:
        info=await call('A31','inspect_deck',path=str(seed))
        if not blank(info):raise ValueError('须使用没有自定义材料、几何、工厂、粒形和历史帧的模板')
        if commit:
            clone=await call('A31','clone_deck',path=str(seed))
            copy=Path(clone['path'])
            assert copy!=seed and fp==fingerprint(copy)
            stage['blank_copy']=str(copy)
    async with service(root,seed,stage) as call:
        if commit:
            assert blank(await call('A31','inspect_deck',path=str(copy)))
            assert not (await call('A31','audit',path=str(copy)))['items']
        for name in names:
            cad=root/(name+'.step')
            expected=shape(name,root)
            args=dict(path=str(cad),size_m=SIZES[name],template_path=str(copy if commit else seed))
            plan=await call('A31 A40 A52','plan_import',**args)
            found,checks=match(plan,expected)
            stage['cases'][name]=case=dict(expected=expected,mesh=checks,parts=found,cad_hash=sha(cad),source=str(cad),solver_started=False)
            print(name,checks,flush=True)
            if not commit:continue
            made=await call('A31 A40 A52','apply_import',plan_id=plan['plan_id'])
            assert made['source_unchanged'] and fingerprint(copy)==fp
            path=made['path']
            before=fingerprint(Path(path))
            geoms=await call('A52','read_objects',path=path,collection='parts')
            actual={x['value']['name']:x['value'] for x in geoms['items']}
            assert set(actual)==set(found.values()) and all(r['kind']==1 for r in actual.values())
            roles={k:actual[v]['id'] for k,v in found.items()}
            setup=config(name,roles)
            write(root/(name+'.json'),setup)
            result=await call('A52','plan_recipe',path=path,**setup)
            assert result['changes'] and not result['scene']['validated_by_solver'] and result['scene']['fields']
            cp=await call('A52','apply_recipe',plan_id=result['plan_id'])
            assert cp['source_unchanged'] and cp['verification']['independent_readback'] and before==fingerprint(Path(path))
            assert fp==fingerprint(copy)==fingerprint(seed)
            case.update(roles=roles,empty_geometry=path,path=cp['path'],scene=result['scene'],geometry_fp=before,output_fp=fingerprint(Path(cp['path'])))
            print('建模副本',cp['path'],flush=True)
            if name==names[0] and test:
                await call('A52 A57','apply_recipe',True,plan_id=result['plan_id'])
                await call('A52 A57','apply_import',True,plan_id=plan['plan_id'])
                await call('A52','plan_recipe',True,path=path,spec=setup['spec'],scene=dict(setup['scene'],fixed=[99999999]))
                bad=await call('A31','plan_import',**dict(args,template_path=path))
                await call('A31','apply_import',True,plan_id=bad['plan_id'])
                stale=root/'stale.step'
                stale.write_bytes(cad.read_bytes())
                changed=await call('A57','plan_import',**dict(args,path=str(stale)))
                with stale.open('ab') as f:f.write(b'\n')
                await call('A57','apply_import',True,plan_id=changed['plan_id'])
    if commit:
        async with service(root,seed,stage) as call:
            for name,case in stage['cases'].items():
                new=case['path'];roles=case['roles']
                data=await call('A52','inspect_deck',path=new)
                audit=await call('A52','audit',path=new)
                assert not blank(data) and not audit['missing_material_ids']
                assert len(data['particles'])==len(data['factories'])==len(INLETS[name])
                assert all(r['material']=='DemoWall' for r in audit['items'] if r['kind']==1)
                assert len(audit['motions'])==int(name!='hopper')
                if 'rotor' in roles:assert audit['motions'][0]['id']==roles['rotor']
                assert fingerprint(Path(new))==case['output_fp'] and fingerprint(Path(case['empty_geometry']))==case['geometry_fp']
                assert case['cad_hash']==sha(Path(case['source']))
                case.update(independent_reopen=True,triangles=audit['triangles'])
            assert fp==fingerprint(copy) and blank(await call('A31','inspect_deck',path=str(copy)))
    stage.update(source_after=fingerprint(seed))
    assert fp==stage['source_after']
    stage['ok']=True
    write(root/'results.json',stage)
    print('PASS',len(names),len(stage['calls']),flush=True)

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--seed',type=Path,default=LAB/'Seed/Lab.dem')
    cli.add_argument('--case',choices=list(NAMES),action='append')
    cli.add_argument('--copies',action='store_true',help='向全新的副本应用教学参数，默认只预览')
    cli.add_argument('--negative-tests',action='store_true',help='运行测试专用的拒绝场景')
    args=cli.parse_args()
    names=args.case or list(NAMES)
    if len(names)!=len(set(names)) or args.negative_tests and not args.copies:cli.error('工况重复或缺少 --copies')
    asyncio.run(build(names,args.seed,args.copies,args.negative_tests))

