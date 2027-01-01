"""渲染真实帧。左右两幅分别为截面柱统计和颗粒中心轨迹。"""
import json,sys,html,csv,base64,subprocess,math
from pathlib import Path
import numpy as np
from PIL import Image,ImageFont,ImageDraw
from functools import lru_cache
from matplotlib import colormaps
from collections import deque
cfg=json.loads(Path(sys.argv[1]).read_text('utf8'))
rows=cfg['rows'];base=Path(cfg['frames']);plane=cfg['plane']
u,v=['XYZ'.index(x) for x in plane]
lo,hi=np.array(cfg['box_m']);size=hi-lo
solid=cfg['field']=='solid_fraction'
W,H=1600,900;N=len(rows)
ink='#132c46';muted='#536c80';teal='#007c79';orange='#e47736'
@lru_cache(None)
def font(n,bold=False):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',n)
def text(x,y,s,n=21,c=ink,b=False,anchor='lt'):
    draw.text((x,y),str(s),font=font(n,b),fill=c,anchor=anchor)
def pixels(arr):
    return np.clip(np.rint(arr),-100,1800).astype(int)
def frames(i):
    return np.load(base/('%05d.npz'%i),allow_pickle=False)
nx=cfg['bins'];ny=max(6,min(150,round(nx*size[v]/size[u])))
volume=np.prod(size)/(nx*ny)
probes=[];samples=[];allids=set();selected=set();maxcount=0
for i,r in enumerate(rows):
    with frames(i) as a:
        pos=a['pos'];vol=a['vol'];speed=np.linalg.norm(a['vel'],axis=1)
        ids=a['ids'];allids.update(ids.tolist())
        if len(speed):probes.append(speed[::max(1,len(speed)//2000)])
        if len(ids)>maxcount:
            maxcount=len(ids);selected=set(np.sort(ids)[np.linspace(0,len(ids)-1,min(42,len(ids)),dtype=int)].tolist())
        x=np.clip(((pos[:,u]-lo[u])*nx/size[u]).astype(int),0,nx-1)
        y=np.clip(((pos[:,v]-lo[v])*ny/size[v]).astype(int),0,ny-1)
        key=x+nx*y;count=np.bincount(key,minlength=nx*ny).reshape(ny,nx)
        z=np.bincount(key,weights=vol if solid else speed,minlength=nx*ny).reshape(ny,nx)
        grid=z/volume if solid else z/np.maximum(count,1)
        samples.append((grid,count))
if cfg['ids']:selected=set(cfg['ids'])&allids
if not selected:raise ValueError('指定颗粒在采样区域内未出现')
peak=max(float(a.max()) for a,b in samples)
vmax=cfg.get('grid_cap') or max(peak,1e-10)
speedmax=max((r['max_speed_m_s'] or 0 for r in rows))
smax=max(1e-8,min(speedmax,float(np.quantile(np.concatenate(probes),.995))*1.12))
if smax>.82*speedmax:smax=max(speedmax,1e-8)
smax=cfg.get('speed_cap_m_s') or smax
density_map=(colormaps['viridis'](np.linspace(.08,.99,256))[:,:3]*255).astype('uint8')
velmap=(colormaps['plasma'](np.linspace(.10,.98,256))[:,:3]*255).astype('uint8')
width=min(668,round(365*size[u]/size[v]));height=min(365,round(668*size[v]/size[u]))
if min(width,height)<35:raise ValueError('投影过细，请改选投影方向或统计区域')
def legend(x,y,lut,limit,label):
    text(x,y,label,17,muted)
    bar=Image.fromarray(lut[None,:,:]).resize((300,12))
    img.paste(bar,(x+229,y+3));text(x+218,y,'0',16,muted,False,'rt')
    text(x+541,y,'%.4g'%limit,16,muted)
def axis(left):
    x=left+(750-width)//2;y=228+(370-height)//2
    draw.rectangle((x,y,x+width,y+height),fill='#e9eff3',outline='#cedbe4')
    for k in range(5):
        px=x+width*k/4;py=y+height*(1-k/4)
        text(px,y+height+10,'%.3g'%(lo[u]+size[u]*k/4),15,muted,False,'mt')
        text(x-7,py,'%.3g'%(lo[v]+size[v]*k/4),14,muted,False,'rm')
    text(x+width/2,y+height+31,plane[0]+'  /  m',15,muted,False,'mt')
    text(x,y-23,plane[1]+'  /  m',15,muted)
    return x,y
def curve(ticks,values):
    x0,x1=215,1526;y0,y1=760,840
    limit=max([k for k in values if k is not None]+[1e-9])
    span=ticks[-1]-ticks[0] or 1.
    x=[x0+(t-ticks[0])/span*(x1-x0) for t in ticks]
    for h in [y0,(y1+y0)/2,y1]:draw.line((x0,h,x1,h),'#dce7eb',1)
    for j in range(1,len(ticks)):
        if values[j-1] is not None and values[j] is not None:
            draw.line((x[j-1],y1-values[j-1]/limit*80,x[j],y1-values[j]/limit*80),teal,3)
    draw.line((x[i],y0-4,x[i],y1+1),orange,3)
    if values[i] is not None:
        yy=y1-values[i]/limit*80
        draw.ellipse((x[i]-6,yy-6,x[i]+6,yy+6),orange)
    text(x0,854,'%.5g s'%ticks[0],15,muted)
    text(x1,854,'%.5g s'%ticks[-1],15,muted,False,'rt')
    text(x0-13,y0,'%.3g'%limit,15,muted,False,'rm')
    text(x0-13,y1,'0',15,muted,False,'rm')
times=[x['time_s'] for x in rows];speeds=[x['mean_speed_m_s'] for x in rows]
best=max(range(N),key=lambda i:rows[i]['mean_speed_m_s'] if speeds[i] is not None else -1)
tails={k:deque(maxlen=cfg['trail']+1) for k in selected}
clips=[]
if cfg['video']:
    cmd=[cfg['ffmpeg'],'-hide_banner','-loglevel','error','-nostdin','-f','rawvideo','-pix_fmt','rgb24','-s','1600x900','-r',str(cfg['fps']),'-i','pipe:0','-an','-c:v','libx264','-threads','4','-preset','veryfast','-crf','17','-pix_fmt','yuv420p','-movflags','+faststart','motion.mp4']
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
try:
 with open('grid.csv','x',encoding='utf-8-sig',newline='') as gf,open('tracks.csv','x',encoding='utf-8-sig',newline='') as tf:
    gridout=csv.writer(gf);trackout=csv.writer(tf)
    gridout.writerow(['time_s',plane[0]+'_center_m',plane[1]+'_center_m','count',cfg['field']+('' if solid else '_m_s')])
    trackout.writerow(['time_s','id','x_m','y_m','z_m','vx_m_s','vy_m_s','vz_m_s'])
    for i,row in enumerate(rows):
        img=Image.new('RGB',(W,H),'#f0f5f7');draw=ImageDraw.Draw(img)
        draw.rectangle((0,0,W,119),ink)
        text(43,23,'EDEM   /   保存帧分析      •      '+plane+'  投影',18,'#7cddd0',True)
        text(42,56,cfg['title'],32,'white',True)
        text(1552,22,'%.5g s'%times[i],34,'white',True,'rt')
        text(1552,75,'第 %d / %d 帧      ·      区域内 %s 颗'%(i+1,N,format(row['count'],',')),18,'#c6e2e8',False,'rt')
        for left in [27,813]:draw.rounded_rectangle((left,141,left+758,699),16,'white')
        text(56,161,'01    '+('固相体积分数估算' if solid else '颗粒平均速率'),23,ink,True)
        text(754,167,'%d × %d 网格'%(nx,ny),17,muted,False,'rt')
        text(841,161,'02    颗粒运动轨迹',23,ink,True)
        text(1541,167,'追踪 %d 个 ID  /  尾迹 %d 帧'%(len(selected),cfg['trail']),17,muted,False,'rt')
        x,y=axis(32);x2,y2=axis(818)
        grid,count=samples[i]
        rgb=density_map[(np.clip(grid/vmax,0,1)*255).astype('uint8')];rgb[count==0]=[233,239,243]
        img.paste(Image.fromarray(rgb[::-1]).resize((width,height),Image.Resampling.NEAREST),(x,y))
        for a,b in np.argwhere(count>0):
            gridout.writerow([times[i],lo[u]+(b+.5)*size[u]/nx,lo[v]+(a+.5)*size[v]/ny,int(count[a,b]),float(grid[a,b])])
        with frames(i) as a:
            pos=a['pos'];vel=a['vel'];ids=a['ids'];speed=np.linalg.norm(vel,axis=1)
            px=pixels(x2+width*(pos[:,u]-lo[u])/size[u]);py=pixels(y2+height*(hi[v]-pos[:,v])/size[v])
            stride=max(1,len(px)//12000)
            if len(px)>900:
                draw.point(list(zip(px[::stride].tolist(),py[::stride].tolist())),fill='#849eb3')
            else:
                for a,b in zip(px,py):draw.ellipse((a-2,b-2,a+2,b+2),'#9eb3bf')
            hits={int(ids[j]):j for j in np.flatnonzero(np.isin(ids,list(selected)))}
            for k,line in tails.items():
                if k not in hits:line.clear();continue
                j=hits[k];point=(int(px[j]),int(py[j]))
                color=tuple(velmap[min(255,int(255*speed[j]/smax))].tolist())
                line.append((point,color));trackout.writerow([times[i],k,*pos[j],*vel[j]])
                for j in range(1,len(line)):
                    draw.line([line[j-1][0],line[j][0]],line[j][1],3)
                a,b=point;draw.ellipse((a-5,b-5,a+5,b+5),color,'white',1)
        legend(62,658,density_map,vmax,'体积分数  /  1' if solid else '平均速率  /  m/s')
        legend(847,658,velmap,smax,'颗粒速率  /  m/s')
        if peak>vmax:text(754,658,'超限同色',15,muted,False,'rt')
        if speedmax>smax:text(1539,658,'超限同色',15,muted,False,'rt')
        draw.rounded_rectangle((27,721,1571,882),16,'white')
        text(55,759,'平均速率',20,ink,True);text(55,800,'—' if speeds[i] is None else '%.3g m/s'%speeds[i],18,teal,True)
        curve(times,speeds)
        if i==best:img.save('cloud.png')
        if cfg['video']:proc.stdin.write(img.tobytes())
finally:
 if cfg['video']:
    proc.stdin.close()
    if proc.wait(90):raise RuntimeError('FFmpeg 编码失败')
if cfg['video']:
    info=subprocess.check_output([cfg['ffprobe'],'-v','error','-select_streams','v:0','-count_frames','-show_entries','stream=width,height,nb_read_frames','-of','json','motion.mp4'],creationflags=subprocess.CREATE_NO_WINDOW)
    probe=json.loads(info)['streams'][0]
    if int(probe['nb_read_frames'])!=N or probe['width']!=W or probe['height']!=H:raise ValueError('视频帧数或分辨率不符')
stats=dict(frame_count=N,start_s=times[0],end_s=times[-1],peak_mean_speed_s=times[best],
           peak_mean_speed_m_s=speeds[best],peak_grid_value=peak,grid_color_cap=vmax,grid_saturated=peak>vmax,speed_color_cap_m_s=smax,speed_max_m_s=speedmax,selected_ids=sorted(selected),
           not_seen=sorted(set(cfg['ids'])-allids),unique_ids=len(allids),grid=[nx,ny],video_verified=cfg['video'])
Path('statistics.json').write_text(json.dumps(stats,allow_nan=False,indent=2),'utf8')

def data(name):
    return base64.b64encode(Path(name).read_bytes()).decode('ascii')
poster='data:image/png;base64,'+data('cloud.png')
media='<img src="'+poster+'">' if not cfg['video'] else '<video id="movie" playsinline controls preload="metadata" poster="'+poster+'" src="data:video/mp4;base64,'+data('motion.mp4')+'"></video>'
note='每格固相体积分数等于颗粒体积之和除以投影柱体积。边界按颗粒中心归属，整颗计入，局部估算可能超过 1。' if solid else '每格速率按颗粒中心归属，对三维速度模做算术平均。'
page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>@title</title>
<style>*{box-sizing:border-box}body{margin:0;background:#eff4f7;color:#132c46;font:16px/1.7 "Microsoft YaHei",sans-serif}main{max-width:1180px;margin:auto;padding:26px}header{color:#007c79;letter-spacing:2px;font-weight:bold}h1{margin:6px 0 20px}section,article{background:white;padding:1.2em;border-radius:14px}section{margin-top:18px}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}b{display:block;font-size:clamp(19px,2vw,29px);color:#007c79}video,img{width:100%;display:block;border-radius:12px}section p{margin:8px 0}h2{font-size:19px;margin:0 0 10px}small,footer{color:#506a7d;overflow-wrap:anywhere}button{color:white;background:#176967;padding:7px 13px;border:0;border-radius:6px;cursor:pointer}table{width:100%;font-size:14px;text-align:right;border-collapse:collapse}td,th{border-bottom:1px solid #dbe7ed;padding:9px}.scroll{overflow:auto;max-height:310px}footer{padding:18px 2px}tr:hover{background:#e4f5f1}@media(max-width:740px){.cards{grid-template-columns:repeat(2,1fr)}main{padding:14px}}@media print{video,button{display:none}article,section{break-inside:avoid}.scroll{max-height:none}#paper{display:block!important}}</style>
<main><header>EDEM  /  已保存结果分析</header><h1>@title</h1><div class="cards">@cards</div><section>@player<img id="paper" style="display:none" src="@poster"><p>@nav</p>
<small>封面取平均速率最高的采样帧。时间标签为原保存时刻，动画按采样序号等间隔播放。断帧后不连线。</small></section>
<section><h2>结果摘要</h2><p>@summary</p><p>@note 灰底表示无颗粒。背景点为抽样，云图统计使用区域内全部匹配颗粒。轨迹选择 @selection。</p>
<p>统计范围（m） @box。颗粒类型为 @particle。只使用已有结果，没有新增求解。</p></section>
<section><h2>逐帧数据</h2><div class="scroll"><table><thead><tr><th>时间 / s</th><th>颗粒数</th><th>质量 / kg</th><th>平均速率 / (m/s)</th><th>最高速率 / (m/s)</th><th>区域体积分数</th></tr></thead><tbody>@rows</tbody></table></div></section><footer>源工程　@source<br>同目录含 metrics.csv、grid.csv、tracks.csv。网格表只列非空单元。报告可离线打开。</footer></main>
<script>const m=document.getElementById('movie'),ts=@times;function seek(i){if(m){m.pause();m.currentTime=(i+.15)/@fps}}if(m){m.ontimeupdate=()=>{let i=Math.min(ts.length-1,Math.floor(m.currentTime*@fps));document.getElementById('stamp').textContent='　保存时刻 '+ts[i].toPrecision(6)+' s'}}</script></html>'''
nav=''.join('<button onclick="seek(%d)">%s</button> '%(i,label) for i,label in [(0,'首帧'),(best,'平均速率峰值'),(N-1,'末帧')])+'<span id="stamp"></span>' if cfg['video'] else ''
cards=[('保存帧数',N),('观测到的颗粒 ID',format(len(allids),',')),('末帧颗粒数',format(rows[-1]['count'],',')),('平均速率峰值','%.4g m/s'%speeds[best])]
def fmt(x):return '—' if x is None else '%.6g'%x
table=''.join('<tr>'+''.join('<td>'+fmt(r[k])+'</td>' for k in ['time_s','count','mass_kg','mean_speed_m_s','max_speed_m_s','solid_fraction'])+'</tr>' for r in rows)
import re
if peak>vmax:note+=' 网格色标上限 %.5g，超限同色，实际峰值 %.5g。'%(vmax,peak)
repl=dict(title=html.escape(cfg['title']),player=media,poster=poster,nav=nav,note=note+(' 轨迹色标上限 %.4g m/s，超限同色，已保存帧内最高速率 %.4g m/s。'%(smax,speedmax) if speedmax>smax else ''),
          cards=''.join('<article>'+k+'<b>'+str(x)+'</b></article>' for k,x in cards),rows=table,
          summary='%.6g 至 %.6g 秒内，区域颗粒数从 %d 变为 %d。平均速率在 %.6g 秒达到区间峰值 %.5g m/s。数量变化不能单独判定为泄漏。'%(times[0],times[-1],rows[0]['count'],rows[-1]['count'],times[best],speeds[best]),
          selection=('指定 ID 中实际出现的' if cfg['ids'] else '颗粒最多一帧按 ID 等距抽取的')+str(len(selected))+' 颗',
          box=html.escape(str(cfg['box_m'])),particle=html.escape(cfg['particle'] or '全部'),source=html.escape(cfg['source']),times=json.dumps(times),fps=str(cfg['fps']))
Path('report.html').write_text(re.sub(r'@([a-z]+)',lambda m:repl.get(m[1],m[0]),page),'utf8')
