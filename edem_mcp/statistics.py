"""复用按字段导出的统计与跨工况可视化。"""
from typing import Literal
from .analytics import Query,extract,lines,table,output
from .core import require,write
import numpy as np,math,itertools
def number_field(row,key,component):
    v=row.get(key)
    if v is None:return None
    if isinstance(v,list):
        if component=='norm':return math.hypot(*v)
        require(component in ('X','Y','Z') and len(v)>=3,'矢量应选择 X、Y、Z 或 norm')
        return v['XYZ'.index(component)]
    require(component in ('scalar','norm'),'标量不能选矢量分量')
    return abs(v) if component=='norm' else v
def summarize(values,weights):
    n=len(values)
    if not n:return dict(samples=0,minimum=None,maximum=None,mean=None,p05=None,p50=None,p95=None,total=None)
    a=np.asarray(values);w=np.asarray(weights)
    require(np.isfinite(a).all() and np.isfinite(w).all() and min(w)>0,'样本或权重无效')
    perm=np.argsort(a);cdf=np.cumsum(w[perm])/w.sum()
    q=a[perm][np.searchsorted(cdf,[.05,.5,.95])]
    return dict(samples=n,minimum=float(a.min()),maximum=float(a.max()),mean=float(np.average(a,weights=w)),
                p05=float(q[0]),p50=float(q[1]),p95=float(q[2]),total=float(a.sum()))
FIELD_UNITS={'position':'m','velocity':'m/s','created':'s','mass':'kg','volume':'m³','force':'N','torque':'N·m','pressure':'Pa','omega':'rad/s',
           'normal_force':'N','tangential_force':'N','overlap':'m','kinetic_energy':'J','normal_energy':'J','shear_energy':'J','external_force':'N','external_torque':'N·m',
           'duration':'s','relative_velocity':'m/s','first_velocity':'m/s','second_velocity':'m/s','first_omega':'rad/s','second_omega':'rad/s',
           'total_normal':'N','total_tangential':'N','normal_torque':'N·m','tangential_torque':'N·m','physical_overlap':'m','overlap_volume':'m³','tangential_overlap':'m',
           'point':'m','start':'s','end':'s','break_time':'s','peak_normal':'N','peak_tangential':'N'}
FIELD_UNITS['scale']='1'

def edem_statistics(paths:list[str],query:Query,field:str,component:Literal['scalar','X','Y','Z','norm']='scalar',
        weight:Literal['equal','mass','volume']='equal',threshold:float|None=None,research_pack:bool=False,max_pack_mib:int=100)->dict:
    """逐帧分位数、均值、极值、总和和均值的时间积分，按实际时间绘制统一坐标对比图。research_pack 打包原始与处理数据、Excel 和 SVG/PDF。阈值筛选大于或等于该值的记录。"""
    require(1<=len(paths)<=8 and len(set(paths))==len(paths),'需 1 至 8 个不同工况')
    require(weight=='equal' or query.kind=='particle','仅颗粒可加权')
    require(query.kind!='load','轴载荷用 edem_shaft_load')
    q=query.model_copy(deep=True)
    q.columns=list(dict.fromkeys([field]+([weight] if weight!='equal' else [])))
    if research_pack and q.kind=='particle' and 'position' not in q.columns:q.columns.append('position')
    require(threshold is None or math.isfinite(threshold),'非有限阈值')
    folder=output();series=[];overall=[];sources=[]
    for index,path in enumerate(paths):
        root,r,_=extract(path,q)
        sources.append(str(root/'manifest.json'))
        group=iter(itertools.groupby(lines(root/'data.jsonl'),lambda row:row['time_s']))
        current=next(group,None);subset=[];integral=0.;prev=None;valid=True
        for tm in r['times']:
            vals=[];weights=[];missing=0
            if current and current[0]==tm:
                for row in current[1]:
                    val=number_field(row,field,component)
                    w=1. if weight=='equal' else row.get(weight)
                    if val is None or w is None:missing+=1;continue
                    if threshold is not None and val<threshold:continue
                    vals.append(val);weights.append(w)
                current=next(group,None)
            stats=summarize(vals,weights)
            if not vals or missing:valid=False
            if valid and prev is not None:integral+=(tm-prev[0])*(prev[1]+stats['mean'])/2
            prev=(tm,stats['mean'])
            subset.append(dict(case=index+1,time_s=tm,missing=missing,**stats))
        overall.append(dict(case=index+1,rows=len(subset),mean_integral=integral if valid and len(subset)>1 else None,missing_fields=r['missing_fields']))
        series.extend(subset)
    table(folder/'statistics.csv',series)
    write(folder/'parameters.json',dict(inputs=sources,query=q.model_dump(),field=field,component=component,weight=weight,threshold=threshold,summary=overall))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    units=FIELD_UNITS
    with plt.rc_context({'font.sans-serif':['Microsoft YaHei','SimHei','DejaVu Sans'],'axes.unicode_minus':False}):
        fig,ax=plt.subplots(figsize=(9,4.5),layout='constrained')
        try:
            for i,seq in itertools.groupby(series,key=lambda x:x['case']):
                rows=list(seq);ax.plot([x['time_s'] for x in rows],[np.nan if x['mean'] is None else x['mean'] for x in rows],marker='.',label='工况 '+str(i))
            ax.set(xlabel='实际保存时间 (s)',ylabel=field+' / '+component+' ('+units.get(field,'1')+')',title='按保存帧统计的均值')
            ax.grid(alpha=.25);ax.legend();fig.savefig(folder/'compare.png',dpi=155)
        finally:plt.close(fig)
    extra=[]
    if research_pack:
        from .publication import package
        require(field in units or field=='scale','该字段单位尚未核对')
        extra=package(folder,series,sources,units.get(field,'1'),field,component,weight,max_pack_mib)
    return dict(summary=overall,artifacts=[str(folder/k) for k in ['statistics.csv','parameters.json','compare.png']]+extra,
        actual_backend='独立统计及绘图',warnings=['分位数取经验累计权重首次达到位置，总和不加权。均值使用实际保存时刻梯形积分，遇缺帧或缺值不给全窗积分。'])
def fabric(rows):
    # 二阶方向张量不依赖端点排序，以边上法向力模之和作为权重。
    M=np.zeros((3,3));weight=0.;unknown=0
    for edge in rows:
        u=edge['center_direction']
        if u is None:unknown+=1;continue
        f=edge['sum_force_magnitudes_N']
        require(math.isfinite(f) and f>=0 and math.isclose(math.hypot(*u),1.),'力链方向或权重异常')
        M+=f*np.outer(u,u);weight+=f
    if not weight:return dict(weight_N=0.,unknown=unknown,tensor=None,principal_axis=None)
    M/=weight
    w,v=np.linalg.eigh(M)
    a=v[:,-1]
    if a[np.argmax(abs(a))]<0:a=-a
    return dict(weight_N=weight,unknown=unknown,tensor=M.tolist(),eigenvalues=w[::-1].tolist(),
        principal_axis=a.tolist() if w[-1]-w[-2]>1e-9 else None,anisotropy=float(w[-1]-w[0]),
        basis='按边上法向力模之和加权的无向质心连线，主轴正负等价。重根不报告唯一主轴。')

def edem_contact_network(path:str,frame:int,min_force_N:float=0)->dict:
    """颗粒间接触网络，按无序 ID 对合并同一帧多接触点，法向力模求和。墙面不计入配位数。"""
    require(min_force_N>=0,'阈值必须非负')
    base,r,_=extract(path,Query(kind='contact',frame=frame,columns=['normal_force']))
    pts,t,_=extract(path,Query(frame=frame,columns=['position']))
    require(r['fingerprint']==t['fingerprint'],'两次查询源不同')
    positions={v['id']:np.asarray(v['position']) for v in lines(pts/'data.jsonl')}
    require(all(x.shape==(3,) and np.isfinite(x).all() for x in positions.values()),'力链需要完整的位置')
    ids=[v['id'] for v in lines(pts/'data.jsonl')]
    require(len(set(ids))==len(ids),'跨类型 ID 冲突')
    degree={i:0 for i in ids};edges={}
    for row in lines(base/'data.jsonl'):
        require(len(row['ids'])==2 and row['normal_force'] is not None,'接触双方或法向力缺失')
        a,b=sorted(row['ids'])
        require(a in degree and b in degree and a!=b,'接触端点不在颗粒表')
        edges[a,b]=edges.get((a,b),0)+float(np.linalg.norm(row['normal_force']))
    require(edges and ids,'无可核实非空接触快照')
    rows=[]
    for (a,b),f in edges.items():
        if f>=min_force_N:
            delta=positions[b]-positions[a];length=float(np.linalg.norm(delta))
            rows.append(dict(first=a,second=b,sum_force_magnitudes_N=f,center_direction=(delta/length).tolist() if length else None))
            degree[a]+=1;degree[b]+=1
    folder=output();table(folder/'network.csv',rows);table(folder/'degree.csv',[dict(id=k,degree=v) for k,v in degree.items()])
    return dict(fabric=fabric(rows),nodes=len(ids),edges=len(rows),mean_coordination=sum(degree.values())/len(ids),time_s=r['times'][0],threshold_N=min_force_N,
        artifacts=[str(folder/'network.csv'),str(folder/'degree.csv')],warnings=['包括未接触的颗粒。网络为瞬时快照，不等于碰撞事件。'])


def spectrum(rows,edges,unordered=True):
    require(2<=len(edges)<=200 and edges[0]==0 and all(math.isfinite(x) and y<x for y,x in itertools.pairwise(edges)),'能谱边界从零严格递增')
    seen=set();data=[]
    for row in rows:
        ids=row.get('ids')
        require(isinstance(ids,(list,tuple)) and len(ids)==2 and all(type(i) is int for i in ids),
                '事件双方 ID 不完整')
        require(not unordered or ids[0]!=ids[1],'粒子碰撞双方 ID 相同，无法区分')
        require(len(row['ids'])==2 and all(type(row.get(k)) in (float,int) and math.isfinite(row[k]) for k in ('start','end','normal_energy','shear_energy')),'缺完整逐次事件字段')
        require(row['end']>=row['start']>=0 and min(row['normal_energy'],row['shear_energy'])>=0,'事件能量或时刻不可解释')
        key=(tuple(sorted(row['ids']) if unordered else row['ids']),row['start'],row['end'])
        require(key not in seen,'同一对相同时窗存在重复记录，缺少唯一事件标识，禁止累计')
        seen.add(key);e=row['normal_energy']+row['shear_energy']
        data.append(dict(frame=row['frame'],ids=row['ids'],start_s=row['start'],end_s=row['end'],duration_s=row['end']-row['start'],
                         normal_J=row['normal_energy'],shear_J=row['shear_energy'],energy_J=e))
    require(data,'没有非空原生事件，不能以瞬时接触代替')
    data.sort(key=lambda x:x['end_s'])
    hist=[0]*len(edges);energy=[0.]*len(edges);acc=0.;by_pair={}
    for r in data:
        acc+=r['energy_J'];r['cumulative_J']=acc
        require(math.isfinite(acc),'累计碰撞能量溢出')
        idx=int(np.searchsorted(edges,r['energy_J'],side='right'))-1
        hist[idx]+=1;energy[idx]+=r['energy_J']
        pair=tuple(sorted(r['ids']) if unordered else r['ids'])
        by_pair[pair]=by_pair.get(pair,0.)+r['energy_J']
        r['pair_cumulative_J']=by_pair[pair]
    return data,dict(edges_J=edges,counts=hist,energy_by_bin_J=energy,cumulative_by_bin_J=list(itertools.accumulate(energy)),
        distinct_pairs=len(by_pair),mean_duration_s=math.fsum(r['duration_s']/len(data) for r in data),
        zero_duration_events=sum(r['duration_s']==0 for r in data),
        last_bin='含末界至正无穷',total_J=acc,events=len(data))
def edem_event_spectrum(path:str,edges_J:list[float],scope:Literal['surfSurf','surfGeom']='surfSurf',start_s:float=0.,end_s:float|None=None)->dict:
    """仅分析存盘 collision 的起止时间和法向、切向能量，不从瞬时接触推断完整碰撞。"""
    src,m,_=extract(path,Query(kind='collision',scope=scope,start_s=start_s,end_s=end_s,columns=['start','end','normal_energy','shear_energy']))
    require(m['rows'] and not m['missing_fields'],'事件样本为空或字段不全 '+str(m['missing_fields']))
    records,summary=spectrum(lines(src/'data.jsonl'),edges_J,scope=='surfSurf')
    dest=output();table(dest/'events.csv',records);write(dest/'spectrum.json',summary)
    return dict(summary,artifacts=[str(dest/'events.csv'),str(dest/'spectrum.json'),str(src/'manifest.json')],
                warnings=['只覆盖给定保存帧中可唯一识别的碰撞。无法证明全程无遗漏，不将断键和碰撞混计。'])
