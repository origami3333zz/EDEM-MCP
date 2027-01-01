"""作业诊断和离线 HTML 看板。已回读进度与实时日志分开呈现。"""
import shutil,time,threading,html,tempfile,os,re
from pathlib import Path
from . import compute,jobs
from .core import WORK,require,read,write,uid,safe,now,clean

ACTIONS={
 'output_limit':'单段输出已触达容量上限。检查剩余磁盘，增大保存间隔或提高单段容量后重新预检。',
 'license':'许可签出失败。请核对学校授权环境与可用席位。',
 'input_path':'无法打开输入。核对工程锁、TEMP 和文件名是否为 ASCII。',
 'timeout':'求解超时。检查最后一次迭代及卡顿原因，按实测耗时调整超时。',
 'no_new_frame':'无新增帧。检查保存间隔、总时长和实际结束时刻。',
 'missing_results':'新增 HDF5 结果数量与保存帧数不符。请检查磁盘空间及输出完整性。',
 'incomplete_time_window':'未保存到目标时刻，请从最近已验证的检查点复核步长和间隔。',
 'source_changed':'来源在计算期间改变。请以新快照重建计划。',
 'unknown':'监督进程状态丢失。请核对整个子作业链与进程，不要重复提交。',
 'cancelled':'作业已取消。可以根据最近的完整检查点规划续算。',
 'paused':'已暂停。分段作业可生成续算计划，队列可预览剩余工况。',
 'cli_exit':'命令行异常退出，请查看末尾日志与返回码。',
 'model_or_runtime':'模型加载或运行失败。检查模型、接触参数、几何及运行日志。',
 'runtime_error':'求解器报告错误，请查看日志并复核模型和设备。',
 'missing_log':'缺少日志，无法确认求解结果。'
}
STATES=dict(submitted='已提交',preparing='准备中',running='计算中',verifying='回读中',succeeded='已完成',partial='部分完成',
            paused='已暂停',failed='失败',unknown='状态待核对',cancelled='已取消',pending='待计算')

def chain(i):
    nodes=[]
    while i:
        require(len(nodes)<5 and all(x['job_id']!=i for x in nodes),'作业引用异常')
        j=jobs.status(i)
        if nodes:require(j.get('parent')==nodes[-1]['job_id'],'作业父子关系不符')
        nodes.append(j)
        i=j.get('active_child') or j.get('child')
    return nodes

def diagnose(i):
    nodes=chain(i);j=nodes[0];leaf=nodes[-1]
    progress=next((compute.progress(n['job_id']) for n in reversed(nodes) if n['kind']=='compute'),{})
    log=jobs.logs(leaf['job_id'],2400)
    progress.update(compute.parse_progress(log['console']))
    files=0;last_size=0;used=0;predicted=None
    if leaf.get('cli_copy') and leaf['state'] in ('running','verifying'):
        p=safe(Path(leaf['cli_copy']))
        if p.parent.parent==Path(tempfile.gettempdir()) and p.parent.name=='edem_cli_'+leaf['job_id']:
            try:
                h5=sorted((p.parent/(p.stem+'_data')).glob('*.h5'),key=lambda f:f.stat().st_mtime_ns)
                files=len(h5);used=jobs.size(p.parent)
                if len(h5)>2:last_size=h5[-2].stat().st_size
                if last_size and progress.get('reported_s') is not None:
                    a=leaf['args'];w=float(a[a.index('-w')+1]);end=float(a[a.index('-r')+1])
                    predicted=used+max(0,round((end-progress['reported_s'])/w))*last_size
            except (OSError,ValueError):pass
    reason=leaf.get('validation',{}).get('reason') or leaf.get('error') or j.get('error') or j['state']
    if j['state']=='unknown':reason='unknown'
    skipped=[r for r in j.get('results',[]) if isinstance(r,dict) and r.get('state')!='succeeded']
    why=[dict(label=x.get('label'),reason=x.get('error'),advice=ACTIONS.get(x.get('error'),'检查该子作业的日志。')) for x in skipped]
    limit=next((n.get('options',{}).get('max_mib') for n in nodes if n.get('options')),None)
    warning=bool(predicted and limit and predicted>limit*2**20)
    return dict(job_id=i,state=j['state'],kind=j['kind'],chain=[n['job_id'] for n in nodes],
        engine=leaf.get('validation',{}).get('engine_observed'),reason=reason,diagnosis=ACTIONS.get(reason,''),
        problems=why,progress=progress,work_free_mib=shutil.disk_usage(WORK).free//2**20,
        temp_free_mib=shutil.disk_usage(tempfile.gettempdir()).free//2**20,files=files,used_mib=round(used/2**20,1),
        projected_mib=round(predicted/2**20) if predicted else None,limit_mib=limit,capacity_warning=warning,
        log_tail=clean(log['console'][-450:]),updated=now())

def edem_diagnose(job_id:str)->dict:
    """追踪队列、计算与分段，核对引擎、日志、失败原因、临时空间及按近期帧大小估算的输出风险。只读。"""
    return diagnose(job_id)

def render(j,d):
    esc=lambda v:html.escape(str(v))
    pct=lambda x:max(0,min(100,x))
    labels=j.get('labels') or [str(j.get('kind'))]
    done={r['index']:r for r in j.get('results',[]) if isinstance(r,dict) and 'index' in r}
    info=d['progress'];live=info.get('reported_s');verified=info.get('verified_s')
    overall=0;rows=''
    for k,label in enumerate(labels):
        r=done.get(k,{})
        active=k==j.get('index',0) and not r
        state=r.get('state',j['state'] if active else 'pending')
        fraction=100 if state=='succeeded' else 0
        detail=r.get('error','')
        if r.get('verified_s') is not None:detail='已核实 %.6g s'%r['verified_s']
        if active and info.get('total_time_s'):
            t0=info.get('initial_s',0.)
            at=max(verified or t0,live or t0)
            fraction=pct(100*(at-t0)/max(1e-16,info['total_time_s']-t0))
            detail='日志 %.5g / %.5g s，已回读 %.5g s'%(at,info['total_time_s'],verified or t0)
        overall+=fraction/len(labels)
        rows+=f'<tr><td>{esc(label)}</td><td>{esc(STATES.get(state,state))}</td><td><progress max="100" value="{fraction}"></progress> {fraction:.1f}%</td><td>{esc(detail)}</td></tr>'
    refresh='<meta http-equiv="refresh" content="8">' if j['state'] not in jobs.FINAL|{'unknown'} else ''
    alert='按最近完整帧推算可能超过容量，请检查。' if d['capacity_warning'] else ''
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">{refresh}<meta name="viewport" content="width=device-width,initial-scale=1">
<title>EDEM 计算进度</title><style>body{{background:#eff4f6;color:#18374a;font:16px/1.8 'Microsoft YaHei',sans-serif}}main{{max-width:1050px;margin:6vh auto;padding:2vw}}section{{background:white;border-radius:16px;padding:24px;overflow:auto}}table{{width:100%;text-align:left;border-collapse:collapse;white-space:nowrap}}td,th{{border-bottom:1px solid #d6e2e4;padding:12px}}progress{{accent-color:#00847a}}small{{color:#527083}}b{{color:#00786f}}pre{{white-space:pre-wrap}}aside{{color:#b24c09}}</style>
<main><b>EDEM 2024　 /　 MCP 1.6</b><h1>{esc(STATES.get(j['state'],j['state']))}　{overall:.1f}%</h1>
<section><table><tr><th>工况</th><th>状态</th><th>进度</th><th>时间与验证</th></tr>{rows}</table>
<p>工作盘剩余 {d['work_free_mib']/1024:.1f} GiB　临时目录已用 {d['used_mib']} MiB　预计本段输出 {d['projected_mib'] or '—'} MiB　单段上限 {d['limit_mib'] or '—'} MiB</p>
<aside>{esc(alert)} {esc(d['diagnosis'])}</aside><pre>{esc(d['log_tail'])}</pre></section>
<p>总进度按工况等权估算。日志时间可能领先于已核实的结果。输出容量取最近完整帧估算，未计后续颗粒数变化。</p>
<small>最后采样（UTC） {esc(d['updated'])}　作业 {esc(j['job_id'])}</small></main></html>"""

def edem_job_dashboard(job_id:str)->dict:
    """生成或刷新本机离线 HTML 看板。新作业由监督进程定时更新，浏览器自动重载。查看采样时间以识别失联。"""
    j=jobs.status(job_id);d=diagnose(job_id)
    target=safe(jobs.jobdir(job_id)/'dashboard.html')
    tmp=safe(target.with_name(uid()+'.tmp'))
    tmp.write_text(render(j,d),'utf8');os.replace(tmp,target)
    return dict(path=str(target),artifacts=[str(target)],state=j['state'],updated=d['updated'])

def follow(job_id):
    def watch():
        while True:
            try:
                r=edem_job_dashboard(job_id)
                if r['state'] in jobs.FINAL|{'unknown'}:break
            except Exception:pass
            time.sleep(6)
    threading.Thread(target=watch,daemon=True).start()

