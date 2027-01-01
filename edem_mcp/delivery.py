"""发布可直接打开的独立工程，处理 EDEM 2024 的非 ASCII 路径问题。"""
import shutil
from pathlib import Path
from .core import safe,fingerprint,require,uid,write,now,source,read,ident,files
from .lab import LAB

def checked(p):
    base=safe(LAB/'MCP')
    require(p.parent.parent==base and p.parent.name.startswith('Deck_'),'目录不符')
    ident(p.parent.name[5:])
    m=read(p.parent/'delivery.json')
    require(m['state']=='published' and p==Path(m['output']),'不是已发布的工程')
    actual=fingerprint(p);expected=m['files']
    for obj in (expected,actual):obj.pop(p.stem+'.dfg',None)
    require(actual==expected,'副本模型或结果已改变，请核查后重新授权')
    return p

def edem_publish_copy(path:str)->dict:
    """将已授权工程及配套文件逐个校验，发布到实验目录的独立纯英文路径供 EDEM 打开。保留英文文件名，中文文件名改为 Model.dem。不会自动开启或求解。"""
    src=source(path)
    original=fingerprint(src)
    stem=src.stem if src.stem.isascii() else 'Model'
    dest=safe(LAB/'MCP'/('Deck_'+uid()))
    require(str(dest).isascii(),'实验根目录须为 ASCII 路径')
    require(shutil.disk_usage(dest.anchor).free>sum(f.stat().st_size for f in files(src))+512*2**20,'磁盘空间不足')
    dest.mkdir(parents=True)
    output=dest/(stem+'.dem')
    expected={}
    for rel,h in original.items():
        require(rel.startswith(src.stem),'关联文件名不符合规范')
        name=stem+rel[len(src.stem):]
        dst=safe(dest/name)
        dst.parent.mkdir(parents=True,exist_ok=True)
        with safe(src.parent/rel).open('rb') as f,dst.open('xb') as g:shutil.copyfileobj(f,g)
        expected[name]=h
    require(fingerprint(output)==expected and fingerprint(src)==original,'副本或源文件校验失败')
    manifest=dest/'delivery.json'
    write(manifest,dict(source=src,output=output,files=expected,state='published',created=now()))
    return dict(path=str(checked(output)),verified=len(expected),source_unchanged=True,artifacts=[str(output),str(manifest)])

def saved_fields(p):
    from .core import bridge,inspect_deck
    d=inspect_deck(p);a=bridge('audit',p)
    fields={}
    for label,v in [('gravity',d['gravity']),('domain.min',a['domain_m'][0]),('domain.max',a['domain_m'][1])]:
        fields.update({label+'.'+k:val for k,val in zip('XYZ',v)})
    for k,label in [('density','density'),('poisson','poisson'),('static_friction','static'),('rolling_friction','rolling'),('restitution','restitution')]:
        for n,val in d[k].items():
            fields[n+'.'+label]=val
            if '~' in n:fields['~'.join(reversed(n.split('~')))+'.'+label]=val
    return fields,d,a

def commit(p,expected,save):
    from .core import uid
    import math
    checked(p)
    require(expected and all(type(v) in (float,int) and math.isfinite(v) for v in expected.values()),'请给出预期写入值')
    before,model,a=saved_fields(p)
    require(set(expected)<=set(before) and model['frames']==1 and model['start_s']==0,'仅限初始副本的受支持属性')
    path=p.parent/'delivery.json';original=read(path)
    write(p.parent/('before-save-'+uid()+'.json'),original)
    result=save()
    current,updated,b=saved_fields(p)
    require(updated['frames']==1 and model['geometries']==updated['geometries'] and a['triangles']==b['triangles'],'保存后的几何或帧数发生变化，请核对副本')
    require(not updated['reference_flags'],'检测到新增外部引用')
    require(all(k in current and math.isclose(current[k],v,rel_tol=1e-7,abs_tol=1e-12) for k,v in expected.items()),'保存后预期值不一致，请核对独立副本')
    diff={k:dict(old=v,new=current[k]) for k,v in before.items() if k in current and current[k]!=v}
    write(path,dict(original,files=fingerprint(p),last_saved=now(),last_diff=diff))
    return dict(result,path=str(checked(p)),verified=expected,differences=diff,artifacts=[str(path)])
