"""按完整对象帧推进的本地查询，读进程只处理一个物理帧。"""
import itertools,time,subprocess
from pydantic import Field
from typing import Literal
from .core import *
from .configure import Item

class Chunk(Item):
    action:Literal['start','resume','status','cancel']
    stream_id:str=''
    frames_per_call:int=Field(default=10,ge=1,le=300)
    seconds:int=Field(default=60,ge=1,le=900)
    array_mib:int=Field(default=256,ge=1,le=2048)
    process_mib:int=Field(default=1024,ge=128,le=4096)
    output_mib:int=Field(default=512,ge=1,le=16384)

def paged(path,query,chunk,offset,limit):
    from . import analytics as a
    require(query.frame is None and query.nearest_s is None,'分块按时间窗选择。单帧或最近时间请用普通查询')
    a.validate(query);p=source(path);fp=fingerprint(p);begin=time.monotonic()
    key=digest([fp,str(p),query.model_dump(),TOOLS,sha(Path(__file__).with_name('reader38.py'))])
    if chunk.action=='start':
        require(not chunk.stream_id,'启动不指定编号')
        i=uid();d=safe(WORK/'streams'/i);d.mkdir(parents=True)
        timeline=bridge('timeline',p,dest=str(d/'frames.jsonl'),timeout=chunk.seconds,process_mib=chunk.process_mib)
        require(fingerprint(p)==fp,'源文件变化')
        selected=[(r['frame'],r['time_s']) for r in a.lines(d/'frames.jsonl') if r['time_s']>=query.start_s and (query.end_s is None or r['time_s']<=query.end_s)][::query.stride]
        require(selected,'范围内无帧')
        write(d/'manifest.json',dict(stream_id=i,key=key,path=str(p),selected=selected,completed=[],rows=0,bytes=0,kind=query.kind,worker_peak_bytes=timeline['worker_peak_bytes'],missing_fields=[],state='paused'))
    else:i=ident(chunk.stream_id);d=safe(WORK/'streams'/i)
    f=d/'manifest.json'
    m=read(f);require(m['key']==key and m['stream_id']==i,'查询参数、引擎或源文件发生变化')
    stop=safe(d/'cancel')
    if chunk.action=='cancel' and m['state']!='completed':stop.touch()
    with lock('stream-'+i):
        m=read(f)
        require(len(m['completed'])<=len(m['selected']) and [[r['frame'],r['time_s']] for r in m['completed']]==m['selected'][:len(m['completed'])] and sum(r['rows'] for r in m['completed'])==m['rows'],'已完成分块顺序或总数不一致')
        for rec in m['completed']:
            require(sha(safe(d/(ident(rec['id'])+'.jsonl')))==rec['sha256'],'分块摘要错误')
        if chunk.action in ('start','resume') and m['state']!='completed':
            if chunk.action=='resume' and stop.exists():stop.rename(d/('cancel-'+uid()))
            for frame,tm in m['selected'][len(m['completed']):][:chunk.frames_per_call]:
                remaining=chunk.seconds-(time.monotonic()-begin)
                if remaining<=0 or stop.exists():break
                q=query.model_copy(update=dict(frame=frame,stride=1))
                file=safe(d/(uid()+'.jsonl'))
                require(m['bytes']<chunk.output_mib*2**20,'分块输出预算不足，请使用更大预算续接 stream_id='+i)
                try:
                    meta=bridge('query',p,spec=q.model_dump(),dest=str(file),timeout=remaining,array_mib=chunk.array_mib,process_mib=chunk.process_mib)
                except subprocess.TimeoutExpired:break
                require(meta['times']==[tm] and fp==fingerprint(p),'分块时间或源摘要变化')
                size=file.stat().st_size
                require(m['bytes']+size<=chunk.output_mib*2**20,'分块输出预算不足，未登记本帧，请使用更大预算续接 stream_id='+i)
                m['bytes']+=size;m['worker_peak_bytes']=max(m['worker_peak_bytes'],meta['worker_peak_bytes'])
                m['completed'].append(dict(id=file.stem,frame=frame,time_s=tm,sha256=sha(file),rows=meta['rows'],balance=meta.get('balance',[])))
                m['rows']+=meta['rows'];m['missing_fields']=sorted(set(m['missing_fields'])|set(meta['missing_fields']))
                m['state']='paused';write(f,m)
        m['state']='completed' if len(m['completed'])==len(m['selected']) else 'cancelled' if stop.exists() else 'paused'
        write(f,m)
        def rows():
            for rec in m['completed']:yield from a.lines(d/(ident(rec['id'])+'.jsonl'))
        return dict(stream_id=i,kind=query.kind,worker_peak_bytes=m['worker_peak_bytes'],bytes=m['bytes'],state=m['state'],frames=len(m['completed']),total_frames=len(m['selected']),rows=m['rows'],
                    missing_fields=m['missing_fields'],items=list(itertools.islice(rows(),offset,offset+limit)),
                    artifacts=[str(f)],warnings=['每帧独立进程。process_mib 为内核提交内存上限，array_mib 为数组估算量，output_mib 限制已登记数据。超时在帧边界返回，摘要核对另计。'])

