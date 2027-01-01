"""为独立导出保留可复核索引。只在本机工作区记录，不复制工程或授权。"""
from pathlib import Path
from .core import WORK,TOOLS,read,write,sha,safe,uid,digest,now,require,ident,source,fingerprint

def record(name,args,output,request_id):
    groups={}
    for value in output.get('artifacts',[]):
        f=Path(value)
        if not f.is_relative_to(WORK/'exports'):continue
        parts=f.relative_to(WORK/'exports').parts
        if len(parts)!=2 or not safe(f).is_file():continue
        groups.setdefault(ident(parts[0]),{})[parts[1]]=sha(f)
    if not groups:return
    # 只记录入口与输入指纹。不得将授权口令或未过滤参数写入收据。
    selected={k:v for k,v in args.items() if k in ('path','paths','left','right','sample_path')}
    for key,files in groups.items():
        p=safe(WORK/'receipts'/key);p.mkdir(parents=True,exist_ok=True)
        doc=dict(tool=name,request_id=request_id,export_id=key,files=files,source=selected,
                 argument_digest=digest(args),created=now(),versions=TOOLS)
        write(p/(ident(request_id)+'.json'),doc)

def inspect_export(d):
    root=safe(WORK/'receipts'/ident(d.name))
    if not root.is_dir():return dict(state='unindexed',published=False)
    paths=sorted(root.glob('*.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    if not paths:return dict(state='unindexed',published=False)
    rec=read(paths[0])
    require(rec['export_id']==d.name and rec['files'],'导出索引不是该目录')
    for name,h in rec['files'].items():
        f=safe(d/name)
        require(f.parent==d and sha(f)==h,'导出文件摘要不符')
    return dict(state='verified',source=rec['source'],tool=rec['tool'],published=True,
                verified_path=str(d),verified_files=rec['files'],receipt=str(paths[0]))

def reconcile_project(path):
    p=source(path);fp=fingerprint(p)
    matches=[]
    for category in ('plans','cases','staging'):
        for f in safe(WORK/category).glob('*/manifest.json'):
            try:
                doc=read(f)
                if doc.get('source')!=str(p):continue
                i=ident(f.parent.name)
                matches.append(dict(id=i,category=category,state=doc.get('state'),updated=f.stat().st_mtime,
                    kind=doc.get('kind'),source_current=doc.get('source_files')==fp))
            except (OSError,ValueError,TypeError,KeyError) as ex:
                matches.append(dict(id=f.parent.name,category=category,state='unreadable',error=type(ex).__name__,updated=0))
    require(fingerprint(p)==fp,'来源变化')
    pending={x['id'] for x in matches if x['category']=='staging'}
    completed={x['id'] for x in matches if x['category']=='cases' and x['state']=='published'}
    return dict(source=str(p),fingerprint=digest(fp),unreconciled=sorted(pending-completed),duplicate_locations=sorted(pending&completed),
                history=sorted(matches,key=lambda x:-x['updated']),automatically_retried=False)

def run_manifest(p,fp,meta,resources,seed,seed_source):
    from .records import static_resources
    require((seed is None)==(not seed_source.strip()),'种子和来源必须同时提供')
    if seed is not None:require(type(seed)==int and 0<=seed<2**64,'种子应为非负整数')
    static,missing,size=static_resources(p,resources or [])
    m=read(p.parent/'manifest.json') if p.is_relative_to(WORK/'cases') else {}
    settings={k:m[k] for k in ('kind','spec','engine','device','threads','checkpoint_every','step_s','write_interval_s','total_time_s','mode','initial_s','command','hardware','validation','created','completed') if k in m}
    declared={k:settings.get(k) for k in ('engine','step_s','write_interval_s','total_time_s')}
    observed=meta.get('actual_engine')
    unknown=[]
    if seed is None:unknown.append('随机种子')
    if not observed or str(observed).upper()=='UNKNOWN':unknown.append('实际引擎')
    if not any(d.get('driver') for d in meta['hardware']):unknown.append('GPU 驱动版本')
    if any(v is None for v in declared.values()):unknown.append('部分求解参数')
    unknown+=['运行时插件及版本']+['丢失静态文件 '+k for k in missing]
    require(static_resources(p,resources or [])==(static,missing,size) and fingerprint(p)==fp,'工程或资源变化')
    return dict(files=fp,static=static,missing=unknown,static_bytes=size,settings=settings,declared=declared,
                actual_engine=observed,seed_declared=seed,seed_source=seed_source,seed_verified=False,
                plugin_versions=None,invocation=dict(entry=meta['tool'],arguments=meta['request'],source_sha256=digest(fp),
                server=TOOLS['server'],schema=meta['interface']['schema_sha256']),versions=meta['environment'].get('host'))
