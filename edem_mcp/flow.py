"""有向截面和首个正穿越停留时间统计。"""
import numpy as np
import math
from .core import require

def crossing(a,b,point,u,radius):
    z=float(np.subtract(b['position'],point)@u)
    d=a['distance_m']
    if (d<0)==(z<0):return None
    f=d/(d-z)
    pos=a['position']+f*np.subtract(b['position'],a['position'])
    if radius is not None and math.dist(pos,point)>=radius:return None
    t=a['last_s']+f*(b['time_s']-a['last_s'])
    sign=1 if z>=0 else -1
    born=a['created_s']
    return dict(type=b['type'],id=b['id'],time_s=t,direction=sign,mass_kg=b['mass'],position_m=pos.tolist(),
        residence_s=t-born if born is not None and born>=0 and sign>0 and t>=born else None)

def analyze(events,times,blockage_s):
    require(len(times)>=2 and all(b>a for a,b in zip(times,times[1:])),'时间轴无效')
    forward=np.zeros(len(times)-1);reverse=np.zeros_like(forward)
    count=np.zeros_like(forward,int);missing=set();first={};last=times[0];gaps=[];cum=0.
    def gap(t,cut):
        if blockage_s and t-last>=blockage_s:
            gaps.append(dict(start_s=last,end_s=t,duration_s=t-last,left_censored=last==times[0],right_censored=cut))
    axis=np.asarray(times)
    for e in sorted(events,key=lambda x:x['time_s']):
        t=e['time_s'];i=max(0,int(np.searchsorted(axis,t,side='left'))-1)
        if e['mass_kg'] is None:missing.add(i)
        else:(forward if e['direction']>0 else reverse)[i]+=e['mass_kg']
        if e['direction']>0:
            count[i]+=1;gap(t,False);last=t
            first.setdefault((e['type'],e['id']),e['residence_s'])
    gap(times[-1],True)
    rows=[]
    for i,(a,b) in enumerate(zip(times,times[1:])):
        v=float(forward[i]-reverse[i]) if i not in missing else None
        cum=cum+v if cum is not None and v is not None else None
        rows.append(dict(start_s=a,end_s=b,forward_count=int(count[i]),forward_kg=None if v is None else float(forward[i]),
                         reverse_kg=None if v is None else float(reverse[i]),net_kg_s=v/(b-a) if v is not None else None,cumulative_kg=cum))
    values=[v for v in first.values() if v is not None]
    summary=dict(first_forward_ids=len(first),count=len(values),unknown=len(first)-len(values),mean_s=float(np.mean(values)) if values else None,
                 p10_p50_p90_s=np.quantile(values,[.1,.5,.9]).tolist() if values else None)
    return summary,rows,gaps
