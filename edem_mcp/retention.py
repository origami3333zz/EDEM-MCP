"""两阶段回收已终止的分段副本。只接受受管编号，逐个文件核对，不递归删除。"""
from pathlib import Path
import tempfile
from . import jobs,delivery,records
from .core import WORK,uid,read,write,safe,sha,digest,require,lock,ident,fingerprint,now

def owned(job_id,deck_id='',archive_id=''):
    job_id=ident(job_id)
    j=jobs.status(job_id)
    require(j['kind']=='segment' and j['state'] in ('succeeded','failed','cancelled'),'仅可回收已终止的分段作业')
    require(not j.get('pid') or not jobs.alive(j['pid'],j['process_created']),'求解进程仍在执行')
    require(jobs.status(j['parent'])['state'] in jobs.FINAL,'上层计算尚未结束')
    base=safe(WORK/'cases'/job_id)
    m=read(base/'manifest.json')
    p=safe(Path(j['output']))
    require(m['kind']=='segment' and m['plan_id']==job_id and m['state'] in ('published','invalid')
            and p.parent==base and p.suffix.lower()=='.dem' and str(p)==m['output'] and p!=Path(m['source']),'不是受管输出')
    require(m['output_files']==fingerprint(p),'工程内容已改变或正在打开')
    selection={};roots=[]
    def add(root,items):
        safe(root)
        for key,value in items.items():
            x=safe(root/key)
            require(x.is_relative_to(root) and x.is_file() and x not in selection,'范围错误或文件重复')
            selection[x]=(x.stat().st_size,value)
        roots.append(root)
    add(base,m['output_files'])
    if j.get('cli_copy'):
        q=safe(Path(j['cli_copy']))
        require(q==Path(tempfile.gettempdir())/('edem_cli_'+job_id)/p.name,'临时路径已变化')
        if q.parent.exists():
            h=fingerprint(q)
            require(all(Path(k).suffix in ('.dem','.ess','.efd','.dfg','.ptf') or
                        (len(Path(k).parts)==2 and Path(k).parent.name==q.stem+'_data'
                         and Path(k).stem.isdecimal() and Path(k).suffix=='.h5') for k in h),'临时目录包含未识别文件')
            log=safe(q.parent/'solver.log')
            if log.exists():h['solver.log']=sha(log)
            add(q.parent,h)
    if deck_id:
        d=safe(delivery.LAB/'MCP'/('Deck_'+ident(deck_id)))
        dm=read(d/'delivery.json')
        require(dm['source']==str(p) and Path(dm['output']).parent==d and dm['files']==m['output_files'],'非本次交付副本')
        copy=delivery.checked(Path(dm['output']))
        require(fingerprint(copy)==dm['files'],'交付工程已修改')
        add(d,dm['files'])
    if archive_id:
        d=records.archive_base(archive_id)
        a=read(d/'manifest.json')
        require(a['archive_id']==archive_id and a['source']==str(p) and a['files']=={Path(k).as_posix():v for k,v in m['output_files'].items()},'归档来源不符')
        require(sha(d/'project.zip')==a['zip_sha256'],'归档已变化')
        add(d,{'project.zip':a['zip_sha256']})
    return selection,roots,m

def summary(job_id,selection,roots,m):
    keys={str(k):v for k,v in selection.items()}
    return dict(job_id=job_id,folders=[str(d) for d in roots],files=len(keys),bytes=sum(v[0] for v in keys.values()),
                result_hash=digest(m['output_files']),token=digest(keys),source_preserved=m['source'])

def edem_cleanup(job_id:str,deck_id:str='',archive_id:str='',confirm_token:str='')->dict:
    """仅回收已终止的分段作业副本及同源交付和归档。先不传确认码预览。核实导出并获得删除授权后，以同参数加 confirm_token 执行。不可撤销，无法再用这些帧续算。"""
    with lock('retention-'+ident(job_id)):
        receipt=jobs.jobdir(job_id)/'cleanup.json'
        if receipt.exists():
            r=read(receipt)
            require(r.get('deleted') and r['job_id']==job_id,'清理凭据不符')
            return dict(r,already_deleted=True)
        selection,roots,m=owned(job_id,deck_id,archive_id)
        data=summary(job_id,selection,roots,m)
        if not confirm_token:return dict(data,deleted=False)
        require(confirm_token==data['token'],'清单变化或未确认')
        with lock('solver'):
            # 仅清理清单中的普通文件。禁止遍历删除未知内容。
            for p,(n,h) in selection.items():
                require(safe(p).stat().st_size==n and sha(p)==h,'文件已变化，停止回收')
            for p in selection:safe(p).unlink()
            for d in sorted({p.parent for p in selection},key=lambda d:-len(d.parts)):
                if d.is_dir() and not any(d.iterdir()):safe(d).rmdir()
            require(all(not p.exists() for p in selection),'仍有文件未清除')
            data.update(deleted=True,finished=now())
            write(jobs.jobdir(job_id)/'cleanup.json',data)
            m.update(state='cleaned',cleaned=data['finished'])
            write(WORK/'cases'/job_id/'manifest.json',m)
            return data
