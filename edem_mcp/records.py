"""比较工程与时间序列，打包前后对所有成员逐个验算。"""
import hashlib,csv,json,math,shutil,zipfile
from pathlib import Path
from typing import Literal
from . import decks,lab
from .analysis import csv_file
from .core import (source,files,sha,uid,WORK,TOOLS,read,write,now,safe,require,ident,bridge,fingerprint,
                   inspect_deck,digest)

def folder():
    p=safe(WORK/'exports'/uid());p.mkdir(parents=True);return p

def layout(p):
    d=inspect_deck(p)
    a=bridge('audit',p,timeout=300)
    config={k:d.get(k) for k in ['density','poisson','shear_pa','static_friction','rolling_friction','restitution','gravity','models']}
    config.update({k:a[k] for k in ('radii_m','domain_m','materials','bulk')})
    config['particles']=[{k:v for k,v in x.items() if k!='count'} for x in d['particles']]
    config['parts']={str(v['id']):v for v in a['parts']}
    require(len(config['parts'])==len(a['parts']),'存在重复几何 ID')
    for key in ['motions','factories']:
        config[key]=sorted(a[key],key=lambda x:(x['id'],x['name']))
    return config,dict(frames=d['frames'],end_s=d['end_s'],count={v['name']:v['count'] for v in d['particles']})

def changes(a,b,prefix=''):
    if isinstance(a,dict) and isinstance(b,dict):
        for key in sorted(set(a)|set(b)):
            path=prefix+'/'+key.replace('~','~0').replace('/','~1')
            if key not in a or key not in b:yield dict(field=path,change='removed' if key not in b else 'added',before=a.get(key),after=b.get(key))
            else:yield from changes(a[key],b[key],path)
    elif a!=b:yield dict(field=prefix,change='changed',before=a,after=b)

def edem_compare_projects(left:str,right:str,models:bool=False)->dict:
    """对比两个已保存工程的几何 ID 与网格摘要、运动、工厂、物性及结果概况。完整差异输出 JSON 与 CSV。"""
    p,q=source(left),source(right);h,k=fingerprint(p),fingerprint(q)
    a,u=layout(p);b,v=layout(q)
    if models:
        from .materials import model_audit
        a['model_audit']=model_audit(p);b['model_audit']=model_audit(q)
    diff=list(changes(a,b))
    require(h==fingerprint(p) and k==fingerprint(q),'比较期间输入发生变化')
    base=folder()
    result=dict(left=str(p),right=str(q),left_summary=u,right_summary=v,settings_changed=len(diff),
                same_files=h==k,artifacts=[str(base/'diff.json')],warnings=['几何按编号匹配，设置摘要没有覆盖任意插件及全部时间步。'])
    if models:
        write(base/'models.json',dict(left=a['model_audit'],right=b['model_audit']))
        result['artifacts'].append(str(base/'models.json'))
        left_values=a['model_audit']['pair_parameters'];right_values=b['model_audit']['pair_parameters']
        parameters=[dict(key=name,left=left_values.get(name),right=right_values.get(name),
                    status='added' if name not in left_values else 'removed' if name not in right_values else 'changed')
                    for name in sorted(left_values.keys()|right_values.keys()) if left_values.get(name)!=right_values.get(name)]
        write(base/'parameters.json',dict(left_sha256=digest(h),right_sha256=digest(k),changes=parameters))
        result.update(parameter_changes=len(parameters),parameter_sample=parameters[:10])
        result['artifacts'].append(str(base/'parameters.json'))
        result['unit_alerts']=[a['model_audit']['unit_alerts'],b['model_audit']['unit_alerts']]
    if diff:
        csv_file(base/'diff.csv',[dict(r,before=json.dumps(r['before'],ensure_ascii=False),after=json.dumps(r['after'],ensure_ascii=False)) for r in diff])
        result['artifacts'].append(str(base/'diff.csv'))
    write(base/'diff.json',dict(result,left_hash=digest(h),right_hash=digest(k),differences=diff))
    return dict(result,preview=diff[:30])

def check_bundle(path,expected):
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        require(len(names)==len(set(names)) and set(names)==set(expected)|{'manifest.json'},'归档清单不符')
        require(z.getinfo('manifest.json').file_size<32*2**20,'清单过大')
        require(json.loads(z.read('manifest.json'))['files']==expected,'内外清单不一致')
        for key,v in expected.items():
            require(not Path(key).is_absolute() and '..' not in Path(key).parts and ':' not in key and '\\' not in key,'非法成员')
            with z.open(key) as f:require(hashlib.file_digest(f,'sha256').hexdigest()==v,'归档内容不符 '+key)
    return len(expected)

def archive_base(identifier):
    return safe(lab.LAB/'MCP'/('Archive_'+ident(identifier)))

def static_resources(deck,paths):
    # 仅支持工程目录内显式指定的相对路径，原样复制，绝不装载。
    require(len(paths)<=256,'外部资源超过 256 项')
    found={};missing=[];seen=set();size=0
    for name in paths:
        q=Path(name)
        require(q.parts and not q.drive and not q.root and '..' not in q.parts and
                q.suffix.lower() in ('.stl','.csv','.txt','.obj','.step','.stp','.xlsx') and
                q.parts[0].casefold()!=(deck.stem+'_data').casefold(),'只允许工程目录下独立的静态资源')
        key=q.as_posix()
        require(key.casefold() not in seen,'静态资源重名')
        seen.add(key.casefold())
        f=safe(deck.parent/q)
        require(f.is_relative_to(deck.parent),'资源越界')
        if not f.is_file():missing.append(key);continue
        size+=f.stat().st_size
        require(size<=512*2**20,'资源总量超过 512 MiB')
        found[key]=sha(f)
    return found,missing,size

def edem_archive(path:str,resources:list[str]|None=None,preview:bool=False,resource_digest:str='')->dict:
    """工程归档。可显式传工程旁的静态 resources 相对路径。先 preview=true 获取 resource_digest，再带同样参数和摘要归档。保留原目录结构与引用，不修改原工程。"""
    p=source(path);h=fingerprint(p)
    refs=decks.check_refs(p)+inspect_deck(p).get('reference_flags',[])
    static,missing,extra_size=static_resources(p,resources or [])
    contract=digest([str(p),h,static,missing])
    require(h==fingerprint(p),'资源核查期间工程变化')
    if preview:
        return dict(preview=True,static=static,missing=missing,resource_digest=contract,source_bytes=sum(x.stat().st_size for x in files(p)),
                    resource_bytes=extra_size,references=refs,ready=not missing,archive_created=False)
    require(not missing,'静态资源丢失 '+str(missing))
    require((not resources and not resource_digest) or resource_digest==contract,'请先预览并核对资源摘要，来源或引用可能发生变化')
    i=uid();base=archive_base(i);base.mkdir(parents=True)
    size=sum(x.stat().st_size for x in files(p))+extra_size
    require(size*1.03+512*2**20<shutil.disk_usage(base).free,'归档空间不足')
    expected={Path(k).as_posix():v for k,v in h.items()}
    expected.update(static)
    meta=dict(archive_id=i,created=now(),source=str(p),tools=TOOLS,files=expected,source_bytes=size,references=refs,static=static,resource_digest=contract)
    tmp=base/'pending.zip';dest=base/'project.zip'
    try:
        with zipfile.ZipFile(tmp,'x',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
            for key in expected:z.write(safe(p.parent/key),key)
            z.writestr('manifest.json',json.dumps(meta,ensure_ascii=False))
        check_bundle(tmp,expected)
        require(fingerprint(p)==h and static_resources(p,resources or [])==(static,[],extra_size),'归档期间来源有变化')
        tmp.rename(dest)
        write(base/'manifest.json',dict(meta,zip_sha256=sha(dest)))
    finally:
        if tmp.is_file():safe(tmp).unlink()
    return dict(archive_id=i,verified=len(expected),static=static,source_bytes=size,zip_bytes=dest.stat().st_size,artifacts=[str(dest),str(base/'manifest.json')],
                warnings=refs+['按相对路径归档声明的静态资源，不改写工程内部引用。未声明的外部资源、插件和许可需另行核对。'])

def edem_verify_archive(archive_id:str,trial_read:bool=False)->dict:
    """只读验证归档整体及每个压缩成员，可在原工程已移动后复验。可选 trial_read 在全新暂存区试读，不运行归档文件。"""
    base=archive_base(archive_id);meta=read(base/'manifest.json');p=safe(base/'project.zip')
    require(meta['archive_id']==archive_id and meta['zip_sha256']==sha(p),'归档整体摘要已改变')
    count=check_bundle(p,meta['files'])
    with zipfile.ZipFile(p) as z:
        inner=json.loads(z.read('manifest.json'))
        require(inner.get('static',{})==meta.get('static',{}) and inner.get('resource_digest')==meta.get('resource_digest'),'静态资源内外清单不一致')
    result=dict(archive_id=archive_id,verified=count,sha256=meta['zip_sha256'],path=str(p),recovery='成员哈希已核对',resumable_verified=False)
    if trial_read:
        tmp=safe(WORK/'archive_trials'/uid());tmp.mkdir(parents=True)
        with zipfile.ZipFile(p) as z:
            require(sum(x.file_size for x in z.infolist())<shutil.disk_usage(tmp).free-128*2**20,'归档试读空间不足')
            for k in meta['files']:
                dest=safe(tmp/k);require(dest.is_relative_to(tmp),'非法成员')
                dest.parent.mkdir(parents=True,exist_ok=True)
                with z.open(k) as src,dest.open('xb') as out:shutil.copyfileobj(src,out)
        entries=list(tmp.glob('*.dem'));require(len(entries)==1,'归档工程不唯一')
        deck=entries[0]
        restored={Path(k).as_posix():v for k,v in fingerprint(deck).items()}
        static,missing,_=static_resources(deck,list(meta.get('static',{})))
        require(not missing and static==meta.get('static',{}) and {**restored,**static}==meta['files'],'解包或引用校验失败')
        result.update(static=static,relative_paths_checked=len(static))
        d=inspect_deck(deck);timeline=bridge('timeline',deck,timeout=480)
        result.update(recovery='归档副本已重开，续算未验证',reader=d['reader'],timeline=timeline,references=meta['references'],trial_path=str(deck))
    return result

def align(series,tol):
    # 每个目标帧只允许一个匹配，禁止插值和重复利用。
    ix=[0]*len(series);out=[]
    while all(ix[k]<len(rows) for k,rows in enumerate(series)):
        group=[rows[ix[k]] for k,rows in enumerate(series)]
        times=[r['time_s'] for r in group]
        if max(times)-min(times)<=tol+1e-10:
            out.append(group);ix=[i+1 for i in ix]
        else:ix[times.index(min(times))]+=1
    require(out and out[-1][0]['time_s']>0,'没有共同的非零时刻')
    return out

def edem_compare_results(paths:list[str],metric:Literal['count','mass_kg','mean_speed_m_s','max_speed_m_s','solid_fraction','mean_x_m','mean_y_m','mean_z_m']='count',
                         start_s:float=0.,end_s:float|None=None,time_tolerance_s:float=.0005,particle:str='')->dict:
    """按实际保存时刻对齐 2 至 12 个案例并绘制曲线。取共同时间，不插值。可比性需核对模型、统计域与参数。"""
    end=1e100 if end_s is None else end_s
    require(2<=len(paths)<=12 and 0<=start_s<=end and math.isfinite(end) and 0<=time_tolerance_s<1e5,'数量或时刻无效')
    inputs=[source(s) for s in paths];require(len(set(inputs))==len(inputs),'工程重复')
    rows=[];hashes=[];boxes=[]
    for p in inputs:
        fp=fingerprint(p)
        a=bridge('samples',p,start=start_s,end=end,stride=1,particle=particle,box=None,dest='',max_frames=5000,timeout=480)
        require(fp==fingerprint(p),'比较期间输入有变化')
        r=a['rows']
        require(all(b['time_s']-a['time_s']>2*time_tolerance_s for a,b in zip(r,r[1:])),'容差过大，可能产生多重匹配')
        rows.append(r);hashes.append(digest(fp));boxes.append(a['box_m'])
    return comparison(inputs,boxes,rows,hashes,metric,time_tolerance_s,particle)

def comparison(inputs,boxes,rows,hashes,metric,time_tolerance_s,particle):
    require(all(box==boxes[0] for box in boxes),'统计区域不同，请先统一计算域')
    groups=align(rows,time_tolerance_s)
    flat=[dict(index=i,time_s=r['time_s'],reference_s=g[0]['time_s'],value=r[metric],metric=metric,
               delta=r[metric]-g[0][metric] if r[metric] is not None and g[0][metric] is not None else None) for g in groups for i,r in enumerate(g)]
    valid=[r['value'] for r in flat if r['value'] is not None]
    require(valid,'全部指标缺失')
    base=folder();csv_file(base/'aligned.csv',flat)
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.figure import Figure
    fig=Figure(figsize=(11,5),dpi=140,layout='constrained');ax=fig.subplots()
    for i in range(len(inputs)):
        ax.plot([g[i]['time_s'] for g in groups],[g[i][metric] for g in groups],marker='.' if len(groups)<100 else None,label=f'Case {i+1:02d}')
    ax.grid(True,alpha=.18);ax.legend();ax.set(xlabel='Time (s)',ylabel=metric)
    fig.savefig(base/'comparison.png')
    r=dict(paths=list(map(str,inputs)),metric=metric,common_frames=len(groups),start_s=groups[0][0]['time_s'],
           end_s=groups[-1][0]['time_s'],unused=[len(x)-len(groups) for x in rows],last=[r[metric] for r in groups[-1]],
           artifacts=[str(base/n) for n in ('comparison.png','aligned.csv','summary.json')])
    write(base/'summary.json',dict(r,particle=particle,box_m=boxes[0],hashes=hashes,time_tolerance_s=time_tolerance_s))
    return r

def table(p):
    with safe(p).open(encoding='utf-8-sig',newline='') as fh:
        yield from csv.DictReader(fh)

def report(export_id):
    root=safe(WORK/'exports'/ident(export_id));meta=read(root/'manifest.json')
    for k in ['metrics.csv','tracks.csv','settings.json','statistics.json']:
        require(sha(root/k)==meta['sha256'][k],'已导出的报告数据发生变化')
    return root,read(root/'settings.json'),meta

def edem_compare_reports(export_ids:list[str],metric:Literal['count','mass_kg','mean_speed_m_s','max_speed_m_s','solid_fraction','mean_x_m','mean_y_m','mean_z_m']='mean_speed_m_s',
                         time_tolerance_s:float=.0005)->dict:
    """比较 2 到 12 份 edem_visual_report 的导出目录编号，核验哈希后对齐帧，原始大文件可已回收。"""
    require(2<=len(export_ids)<=12 and len(set(export_ids))==len(export_ids) and 0<=time_tolerance_s<1e5,'导出编号重复或参数无效')
    rows=[];hashes=[];boxes=[];types=[]
    for i in export_ids:
        p,cfg,m=report(i)
        r=[dict(time_s=float(x['time_s']),**{metric:float(x[metric]) if x[metric] else None}) for x in table(p/'metrics.csv')]
        require(r and len(r)==m['statistics']['frame_count'] and all(y['time_s']-x['time_s']>2*time_tolerance_s for x,y in zip(r,r[1:])),'帧不全或时间容差过大')
        rows.append(r);hashes.append(digest(m['source_files']));boxes.append(cfg['box_m'])
        types.append((cfg['particle'],cfg['particle_types']))
    require(all(x==types[0] for x in types),'颗粒类型或筛选条件不一致')
    return comparison(export_ids,boxes,rows,hashes,metric,time_tolerance_s,types[0][0])

def edem_loss_review(history_id:str,visual_id:str,axis:Literal['X','Y','Z']='X',bins:int=12)->dict:
    """以同源 edem_track_particles 缺失清单对照包含这些 ID 的轨迹报告，输出末次观测位置、速度和分箱统计。仅定位到已保存帧。"""
    require(2<=bins<=200,'分箱数应为 2 至 200')
    h=safe(WORK/'exports'/ident(history_id));hist=read(h/'manifest.json')
    root,cfg,meta=report(visual_id)
    require(hist['mode']=='tracks' and hist['source_files']==meta['source_files'],'请使用同一工程快照')
    require(abs(hist['last']['time_s']-meta['statistics']['end_s'])<=1e-8,'两份报告结束时刻不一致')
    missing=safe(h/'missing.csv')
    require(hist['missing_count'] and sha(missing)==hist['sha256'][str(missing)],'无缺失或清单已改变')
    loss={int(r['id']):float(r['last_seen_s']) for r in table(missing)}
    last={}
    for r in table(root/'tracks.csv'):
        i=int(r['id'])
        if i in loss:last[i]=r
    k='XYZ'.index(axis);lo,hi=(v[k] for v in cfg['box_m'])
    width=(hi-lo)/bins;counts=[0]*bins;rows=[]
    for i,r in sorted(last.items()):
        if abs(loss[i]-float(r['time_s']))>1e-8:continue
        x=float(r[axis.lower()+'_m'])
        j=min(bins-1,max(0,math.floor((x-lo)/width)));counts[j]+=1
        data={key:int(v) if key=='id' else float(v) for key,v in r.items()}
        rows.append(dict(data,speed_m_s=math.sqrt(sum(data['v'+a+'_m_s']**2 for a in 'xyz'))))
    require(rows,'轨迹不含对应最后时刻，请补充 ID 和帧范围')
    groups=[dict(low_m=lo+i*width,high_m=lo+(i+1)*width,count=n) for i,n in enumerate(counts)]
    base=folder();csv_file(base/'last_seen.csv',rows);csv_file(base/'distribution.csv',groups)
    result=dict(axis=axis,matched=len(rows),missing=len(loss),unmatched=len(loss)-len(rows),densest=groups[counts.index(max(counts))],
                first_last_seen_s=min(float(r['time_s']) for r in rows),last_last_seen_s=max(float(r['time_s']) for r in rows),
                artifacts=[str(base/n) for n in ('last_seen.csv','distribution.csv','review.json')],
                warnings=['分布只统计有精确时刻匹配的颗粒。末次观测位置可能与真正离开位置不同，无法凭此认定泄漏原因。'])
    write(base/'review.json',dict(result,history_id=history_id,visual_id=visual_id,source_hash=digest(meta['source_files'])))
    return result

def edem_saved_report_review(report:Literal['1.5','1.6'])->dict:
    """只读复核 EDEM_LAB_ROOT/Reports 下的历史报告，按各自清单核对来源。不能恢复已清理的求解帧。"""
    root=safe(lab.LAB/'Reports'/report)
    candidates=[f.parent for f in root.rglob('metrics.csv') if f.parent.name==('主工况' if report=='1.6' else '01_Mixer')]
    require(len(candidates)==1,'未找到唯一的指定报告')
    base=safe(candidates[0]);meta=read(base/'manifest.json');hashes={}
    def rows(file,manifest=meta,original=None):
        p=safe((root if "/" in file else base)/file);h=sha(p)
        expected=[v for k,v in manifest['sha256'].items() if Path(k).name==(original or file)]
        require(expected==[h],'报告哈希不符 '+file)
        hashes[str(p.relative_to(root))]=h
        with p.open(encoding='utf-8-sig',newline='') as stream:return list(csv.DictReader(stream))
    metrics=rows('metrics.csv');peak=max(metrics,key=lambda x:float(x['max_speed_m_s'] or '-inf'))
    data=dict(report=report,source=str(base),frame_rows=len(metrics),last_s=float(metrics[-1]['time_s']),last_count=int(metrics[-1]['count']),
              peak_speed_m_s=float(peak['max_speed_m_s']),peak_time_s=float(peak['time_s']),source_fingerprint=digest(meta['source_files']),
              warnings=['仅复核已保存报告，速度异常与末见位置不能证明泄漏。'],actual_backend='报告 CSV 与原导出清单核对')
    if report=='1.6':
        history=read(base/'tracks_manifest.json')
        require(history['source_files']==meta['source_files'],'轨迹来源不一致')
        missing={int(x['id']):float(x['last_seen_s']) for x in rows('tracks_missing.csv',history,'missing.csv')}
        frames=rows('tracks_frames.csv',history,'frames.csv')
        require(len(frames)==len(metrics) and all(abs(float(x['time_s'])-float(y['time_s']))<1e-8 and x['count']==y['count'] for x,y in zip(frames,metrics)),'时间或数量不符')
        trace=safe(root/'缺失颗粒回溯')
        tm=read(trace/'manifest.json')
        require(tm['source_files']==meta['source_files'],'报告回溯工况与主工况不一致')
        matches=[]
        for row in rows('缺失颗粒回溯/tracks.csv',tm,'tracks.csv'):
            i=int(row['id'])
            if i in missing and abs(missing[i]-float(row['time_s']))<1e-8:matches.append(row)
        require(len(matches)==len(set(x['id'] for x in matches)),'重复末见记录')
        review=read(trace/'review.json');region=review['densest']
        require(review['axis']=='X','请核对分箱方向')
        data['densest_verified']=dict(region,count=sum(region['low_m']<=float(x['x_m'])<region['high_m'] for x in matches))
        negative=[float(x['x_m']) for x in matches if float(x['x_m'])<0]
        data.update(unique_observed=history['unique'],missing_at_end=len(missing),matched=len(matches),negative_x=len(negative),
            negative_range_m=[min(negative),max(negative)] if negative else None,reappeared=history['reappeared_ids'])
        dest=folder()/'last.csv'
        if matches:csv_file(dest,matches);data['artifacts']=[str(dest)]
    require(all(sha(root/k)==v for k,v in hashes.items()),'复核期间数据变化')
    return dict(data,verified_files=hashes)

