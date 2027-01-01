"""从已保存帧自动生成可离线播放和复查的分析报告。"""
import sys,shutil,tempfile,math,json
from typing import Literal
from . import lab
from .configure import Box,check_box
from .analysis import csv_file
from .core import WORK,TOOLS,uid,now,require,source,safe,bridge,write,read,sha,fingerprint

def edem_visual_report(path:str,plane:Literal['XY','XZ','YZ']='XY',field:Literal['solid_fraction','speed']='solid_fraction',
                       box_m:Box|None=None,particle:str='',ids:list[int]|None=None,
                       start_s:float=0.,end_s:float|None=None,stride:int=1,bins:int=54,fps:int=12,trail:int=16,
                       title:str='颗粒运动与空间分布',video:bool=True,grid_cap:float|None=None,speed_cap_m_s:float|None=None)->dict:
    """用已保存帧自动生成云图、颗粒轨迹 MP4、离线中文 HTML 报告和 CSV。按世界坐标投影，固相体积分数按中心归格估算。跨工况比较时指定同一 box_m、plane、bins、grid_cap 和 speed_cap_m_s。原始数值不截断。"""
    p=source(path)
    end=1e100 if end_s is None else end_s
    require(math.isfinite(end) and 0<=start_s<=end and stride>=1 and 8<=bins<=180 and 1<=fps<=50 and 1<=trail<=100,'时间、网格或动画参数无效')
    require(0<len(title.strip())<=40,'标题须为 1 至 40 字')
    if box_m:check_box(box_m)
    require(all(v is None or math.isfinite(v) and v>=1.e-12 for v in (grid_cap,speed_cap_m_s)),'色标上限应为有限正数')
    ids=ids or []
    require(len(ids)<=200 and len(ids)==len(set(ids)) and all(0<=k<2**63 for k in ids),'最多 200 个不同非负 ID')
    ffmpeg=shutil.which('ffmpeg') if video else None
    ffprobe=shutil.which('ffprobe') if video else None
    require(not video or (ffmpeg and ffprobe),'缺少 FFmpeg 或 ffprobe，可改用 video=false')
    fp=fingerprint(p)
    base=safe(WORK/'exports'/uid());base.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        frames=safe(base/tmp/'frames');frames.mkdir()
        require(shutil.disk_usage(base).free>1500*2**20,'报告生成可用空间不足')
        a=bridge('samples',p,start=start_s,end=end,stride=stride,particle=particle,box=box_m,dest=str(frames),timeout=480)
        rows=a.pop('rows')
        require(not video or len(rows)>1,'动画至少需要两个已保存时刻，单帧请传 video=false')
        require(any(r['count'] for r in rows),'选定区域和时间内没有颗粒')
        require(fingerprint(p)==fp,'分析过程中工程有变化')
        csv_file(base/'metrics.csv',rows)
        opt=dict(a,grid_cap=grid_cap,speed_cap_m_s=speed_cap_m_s,plane=plane,field=field,ids=ids,bins=bins,fps=fps,trail=trail,title=title,video=video,
                 start_s=start_s,end_s=end_s,stride=stride,source=str(p))
        write(base/'settings.json',opt)
        write(frames.parent/'run.json',dict(opt,frames=frames,rows=rows,ffmpeg=ffmpeg,ffprobe=ffprobe))
        lab.worker(sys.executable,'visual_worker',base,frames.parent/'run.json',timeout=390)
    stats=read(base/'statistics.json')
    outputs=['report.html','cloud.png','metrics.csv','grid.csv','tracks.csv','settings.json','statistics.json']
    if video:outputs.insert(1,'motion.mp4')
    hashes={k:sha(base/k) for k in outputs}
    manifest=base/'manifest.json'
    write(manifest,dict(created=now(),source_files=fp,tools=TOOLS,sha256=hashes,statistics=stats,solver_started=False))
    return dict(**stats,actual_backend='独立投影绘制',export_id=base.name,path=str(base),artifacts=[str(base/k) for k in outputs]+[str(manifest)],
                warnings=['色标上限以外同色，数值文件保留原值。按中心归格并沿投影深度统计，边界颗粒按整颗计入。动画按采样帧等间隔播放，时间标注为实际保存时刻。'])
