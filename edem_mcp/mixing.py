"""固定初始 ID 的两组示踪，按空间分箱的组分方差衡量分布，非物性标定。"""
import math,tempfile
from pathlib import Path
from typing import Literal
import numpy as np
from .core import WORK,require,source,bridge,fingerprint,write,digest
from .analysis import csv_file
from .records import folder

def segregation(tag,cell,ncell):
    counts=np.bincount(cell,minlength=ncell)
    left=np.bincount(cell[tag],minlength=ncell)
    used=counts>0
    total=int(counts.sum())
    fraction=float(left.sum()/total) if total else 0.
    score=None
    if 0<fraction<1 and used.sum()>1:
        v=np.average((left[used]/counts[used]-fraction)**2,weights=counts[used])
        score=float(np.clip(1.-v/(fraction*(1.-fraction)),0.,1.))
    return score,counts,left

def edem_mixing_index(path:str,axis:Literal['X','Y','Z'],split_m:float,start_s:float,bin_width_m:float,
                      particle:str='',end_s:float|None=None,stride:int=1)->dict:
    """以首个选定帧在分界面两侧的颗粒 ID 做标记，沿同一轴等宽分箱，计算 1 减去归一化组分方差。按颗粒数加权，只代表该尺度的轴向混合。"""
    p=source(path);fp=fingerprint(p);end=end_s if end_s is not None else 1e100
    require(all(math.isfinite(x) for x in (split_m,start_s,bin_width_m,end)) and 0<=start_s<end and bin_width_m>0 and stride>=1,'分箱和时刻无效')
    k='XYZ'.index(axis)
    rows=[];bins=[]
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        dest=Path(tmp)/'frames';dest.mkdir()
        a=bridge('samples',p,start=start_s,end=end,stride=stride,particle=particle,box=None,dest=str(dest),timeout=480)
        require(len(a['rows'])>1,'需要至少两个存盘帧')
        lo,hi=(v[k] for v in a['box_m'])
        require(lo<split_m<hi and (hi-lo)/bin_width_m<=2000,'分界面应在统计域内，分箱不超过 2002 个')
        first=math.floor((lo-split_m)/bin_width_m)
        ncell=math.ceil((hi-split_m)/bin_width_m)-first
        for i,r in enumerate(a['rows']):
            with np.load(dest/f'{i:05d}.npz',allow_pickle=False) as d:
                ids=d['ids'];x=d['pos'][:,k]
            if i==0:
                all_ids=ids.copy();tagged=ids[x<split_m]
                require(0<len(tagged)<len(ids),'首个选定帧需在分界面两侧均有颗粒')
            include=np.isin(ids,all_ids)
            tag=np.isin(ids[include],tagged)
            cell=np.clip(np.floor((x[include]-split_m)/bin_width_m).astype(int)-first,0,ncell-1)
            score,counts,left=segregation(tag,cell,ncell)
            t=r['time_s'];kept=int(include.sum())
            rows.append(dict(time_s=t,tracked=kept,missing=len(all_ids)-kept,new_excluded=len(ids)-kept,
                        tagged=int(tag.sum()),occupied_bins=int((counts>0).sum()),mixing_index=score))
            for j in np.flatnonzero(counts):
                low=split_m+(first+int(j))*bin_width_m
                bins.append(dict(time_s=t,lower_m=max(lo,low),upper_m=min(hi,low+bin_width_m),
                            count=int(counts[j]),tagged=int(left[j]),tag_fraction=float(left[j]/counts[j])))
    require(fingerprint(p)==fp,'统计时输入有变化')
    base=folder();csv_file(base/'mixing.csv',rows);csv_file(base/'bins.csv',bins)
    result=dict(path=str(p),axis=axis,split_m=split_m,bin_width_m=bin_width_m,particle=particle,first=rows[0],last=rows[-1],
                frames=len(rows),artifacts=[str(base/k) for k in ('mixing.csv','bins.csv','summary.json')],
                warnings=['按首个选定帧 ID 分组，忽略后加入者，缺失量单列。指数越高说明沿选定轴、在该分箱宽度下两组比例越接近总体。不能等同于全罐三维均匀度或实验标定。'])
    write(base/'summary.json',dict(result,source_hash=digest(fp),stride=stride,box_m=a['box_m']))
    return result
