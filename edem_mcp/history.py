"""对已保存时间步做交叉校验，导出带来源记录的 CSV。"""
from .core import safe,WORK,uid,source,require,bridge,fingerprint,sha,write,now,TOOLS
from .decks import number
from .analysis import csv_file
from .configure import Box,check_box

def export(path,mode,start_s,end_s,**args):
    p=source(path)
    end=number(end_s) if end_s is not None else 1e100
    require(0<=number(start_s)<=end,'时间区间无效')
    fp=fingerprint(p)
    data=bridge('history',p,timeout=480,mode=mode,start=start_s,end=end,**args)
    require(fp==fingerprint(p),'分析期间源文件已改变')
    rows=data.pop('rows')
    require(rows and rows[-1]['time_s']>0,'未找到非零时刻的保存帧')
    root=safe(WORK/'exports'/uid());root.mkdir(parents=True)
    hashes={}
    for name,items in [('frames',rows),('tracks',data.pop('tracks',[])),('missing',data.pop('missing',[]))]:
        if mode=='tracks' and name=='missing':data.update(missing_count=len(items),missing_preview=items[:30])
        if name=='tracks' and mode=='tracks':data['track_rows']=len(items)
        if items:
            file=root/(name+'.csv')
            csv_file(file,items)
            hashes[str(file)]=sha(file)
    manifest=root/'manifest.json'
    data.update(export_id=root.name,path=str(p),mode=mode,first=rows[0],last=rows[-1],frames=len(rows),artifacts=[*hashes,str(manifest)])
    if mode=='tracks':data['warnings']=['末帧缺失仅表示区间内曾观测到、最后一帧未观测到，不能单凭此判断泄漏或删除原因。']
    if mode=='region':data['warnings']=['按颗粒中心归属，整颗粒体积计入。边界有近似，非裁切体积分数。']
    write(manifest,dict(data,parameters=args,requested_s=[start_s,end_s],source_files=fp,sha256=hashes,tools=TOOLS,created=now()))
    return data

def edem_track_particles(path:str,ids:list[int]|None=None,particle:str='',start_s:float=0.,end_s:float|None=None)->dict:
    """对已保存帧按 ID 核对颗粒数量、新出现、消失和重现，导出末帧缺失清单。传不超过 100 个 ids 可同时导出 XYZ 轨迹和速度。"""
    ids=ids or []
    require(len(ids)<=100 and all(i>=0 for i in ids) and len(set(ids))==len(ids),'最多 100 个不重复非负 ID')
    return export(path,'tracks',start_s,end_s,particle=particle,ids=ids)

def edem_region_stats(path:str,box_m:Box,particle:str='',start_s:float=0.,end_s:float|None=None)->dict:
    """按世界坐标盒 [下限XYZ,上限XYZ] 米，导出各帧颗粒数、质量、体积、近似固相体积分数和速率。中心点左闭右开，整颗粒计入。"""
    check_box(box_m)
    return export(path,'region',start_s,end_s,particle=particle,box=box_m)

def edem_check_axis(path:str,geometry_id:int,start_s:float=0.,end_s:float|None=None)->dict:
    """按 audit 的 id 核对单一定轴旋转。用保存帧变换矩阵计算轴上点漂移和方向误差，导出记录角速度的投影 rpm。"""
    return export(path,'axis',start_s,end_s,idx=geometry_id)
