"""将已核验统计结果、原始记录和方法打包。仅写本地新目录。"""
import zipfile,html,json,math,shutil
from pathlib import Path
from xml.sax.saxutils import escape
from .core import require,read,write,sha,source,inspect_deck,fingerprint,digest
from .analytics import lines

def workbook(file,rows):
    require(0<len(rows)<=100000,'工作簿行数超限')
    cols=list(rows[0])
    base='http://schemas.openxmlformats.org/'
    ns=base+'spreadsheetml/2006/main'
    rel=base+'officeDocument/2006/relationships'
    content='application/vnd.openxmlformats-officedocument.spreadsheetml.'
    def links(kind,target):
        return '<Relationships xmlns="'+base+'package/2006/relationships"><Relationship Id="rId1" Type="'+rel+'/'+kind+'" Target="'+target+'"/></Relationships>'
    with zipfile.ZipFile(file,'x',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="'+base+'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="'+content+'sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="'+content+'worksheet+xml"/></Types>')
        z.writestr('_rels/.rels',links('officeDocument','xl/workbook.xml'))
        z.writestr('xl/_rels/workbook.xml.rels',links('worksheet','worksheets/sheet1.xml'))
        z.writestr('xl/workbook.xml','<workbook xmlns="'+ns+'" xmlns:r="'+rel+'"><sheets><sheet name="逐帧统计" sheetId="1" r:id="rId1"/></sheets></workbook>')
        with z.open('xl/worksheets/sheet1.xml','w') as out:
            out.write(('<worksheet xmlns="'+ns+'"><cols><col min="1" max="'+str(len(cols))+'" width="20" customWidth="1"/></cols><sheetData>').encode())
            for i,row in enumerate([dict(zip(cols,cols)),*rows],1):
                text='<row r="%d">'%i
                for j,key in enumerate(cols):
                    x=row[key];cell='<c r="%s%d"'%(chr(65+j),i)
                    if x is not None:
                        text+=cell+('><v>'+str(x)+'</v></c>' if type(x) in (int,float) else ' t="inlineStr"><is><t>'+escape(str(x))+'</t></is></c>')
                out.write((text+'</row>').encode())
            out.write(b'</sheetData></worksheet>')

def package(folder,series,sources,unit,field,component,weight,budget):
    require(1<=budget<=2048,'交付预算 1 到 2048 MiB')
    settings=[];index={};items=[];notes=[];peaks=[]
    for i,manifest in enumerate(sources,1):
        file=Path(manifest);m=read(file);p=source(m['path']);fp=fingerprint(p)
        require(digest(fp)==m['fingerprint'],'统计后源摘要有变化')
        d=inspect_deck(p);require(fp==fingerprint(p),'设置读取期间发生变化')
        settings.append(dict(case=i,path=str(p),source_files=fp,settings=d,missing=m['missing_fields']))
        records=[r for r in series if r['case']==i and r['mean'] is not None]
        peak=max(records,key=lambda r:r['mean']) if records else None
        peaks.append(peak)
        notes.append('工况 %d '%i+('在 %.9g s 达到最高帧均值 %.9g %s。'%(peak['time_s'],peak['mean'],unit) if peak else '没有可计算的非空帧。')+'缺项 '+str(m['missing_fields'])+'。')
        for name in ['manifest.json','data.jsonl','data.csv']:
            items.append((file.parent/name,'raw/case%d/'%i+name))
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(9,4.5),layout='constrained')
    try:
        for i in range(1,len(sources)+1):
            records=[r for r in series if r['case']==i]
            ax.plot([r['time_s'] for r in records],[r['mean'] if r['mean'] is not None else float('nan') for r in records],label='Case '+str(i),marker='o')
        ax.set(xlabel='Time (s)',ylabel=f'{field} / {component} ({unit})')
        ax.grid(alpha=.25);ax.legend()
        with plt.rc_context({'svg.fonttype':'none','pdf.fonttype':42}):
            for ext in ['svg','pdf']:fig.savefig(folder/('comparison.'+ext))
    finally:plt.close(fig)
    workbook(folder/'statistics.xlsx',series)
    write(folder/'settings.json',settings)
    write(folder/'keyframes.json',peaks)
    times=[(s['case'],min(r['time_s'] for r in series if r['case']==s['case']),max(r['time_s'] for r in series if r['case']==s['case'])) for s in settings]
    explanation='各工况共用查询时间窗，使用各自真实保存帧，禁止外推。实际起止秒数 '+str(times)+'。帧均值为 Σ(权重×值)/Σ权重，权重 '+weight+'。峰值为有效帧均值最大值。分位数按累计权重计算，时间积分使用梯形法。缺值帧不推断完整积分。图表只比较当前选择的字段与分量，非原生截图。'
    page='<!DOCTYPE html><meta charset="utf-8"><title>工况对照</title><style>body{max-width:990px;margin:4% auto;padding:1em;color:#17394a;font:16px/1.8 Microsoft YaHei}img{width:100%}p{border-left:4px solid #118585;padding:0 1em}</style><h1>工况对照 · '+html.escape(field)+' / '+html.escape(component)+'</h1><img src="comparison.svg"><h2>峰值与缺项</h2>'+''.join('<p>'+html.escape(n)+'</p>' for n in notes)+'<h2>口径与局限</h2>'+html.escape(explanation)+'<p>原始帧见 raw。设置、来源和字段见 settings.json，选择与阈值见 parameters.json，关键时刻见 keyframes.json，成员摘要见 index.json。</p>'
    plot=frame_plots(folder,sources,peaks,field,component,unit,weight)
    write(folder/'frame_view.json',plot)
    items.append((folder/'frame_view.json','frame_view.json'))
    if plot.get('file'):
        items.append((folder/plot['file'],plot['file']))
        page+='<h2>各工况最高均值所在帧</h2><p>按世界坐标 XY 与 XZ 投影，使用统一范围和色标。显示各自峰值时刻，不代表同一时刻。'+html.escape(plot['sampling'])+'</p><img src="peak_frames.svg">'
    for case in plot['cases']:
        if case.get('missing'):page+='<p>工况 %d　%s</p>'%(case['case'],html.escape(case['missing']))
    (folder/'report.html').write_text(page,'utf8')
    for name in ['settings.json','parameters.json','keyframes.json','statistics.csv','statistics.xlsx','comparison.svg','comparison.pdf','report.html']:
        items.append((folder/name,name))
    size=sum(p.stat().st_size for p,_ in items)
    require(size<=budget*2**20 and shutil.disk_usage(folder).free>size+16*2**20,'交付包超过预算')
    for p,k in items:index[k]=sha(p)
    write(folder/'index.json',index)
    tmp=folder/'bundle.pending';final=folder/'research.zip'
    with zipfile.ZipFile(tmp,'x',zipfile.ZIP_DEFLATED) as z:
        for p,k in items:z.write(p,k)
        z.write(folder/'index.json','index.json')
    import hashlib
    with zipfile.ZipFile(tmp) as z:
        for k,v in index.items():
            with z.open(k) as src:require(hashlib.file_digest(src,'sha256').hexdigest()==v,'归档成员与原始记录不一致')
    tmp.rename(final)
    return [str(final),str(folder/'report.html'),str(folder/'statistics.xlsx'),str(folder/'comparison.svg'),str(folder/'comparison.pdf')]

def frame_plots(folder,sources,peaks,field,component,unit,weight):
    """从同一查询的真实行提取峰值帧，所有工况共享空间坐标与颜色范围。"""
    from .statistics import number_field
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    import numpy as np
    params=read(folder/'parameters.json')
    cutoff=params['threshold']
    info=dict(planes=['XY','XZ'],coordinate_system='world',field=field,component=component,unit=unit,
              sampling='按原始行顺序等距抽样，每工况最多 20000 点。色标按全部有效峰值帧样本。',cases=[])
    batches=[]
    for i,(file,peak) in enumerate(zip(sources,peaks),1):
        case=dict(case=i,peak=peak,plotted=0)
        info['cases'].append(case)
        if peak is None or params['query']['kind']!='particle':
            case['missing']='无有效颗粒峰值帧'
            continue
        points=[];step=max(1,math.ceil(peak['samples']/20000));cnt=0
        for row in lines(Path(file).parent/'data.jsonl'):
            if row['time_s']!=peak['time_s']:continue
            value=number_field(row,field,component)
            if value is None or weight!='equal' and row.get(weight) is None or cutoff is not None and value<cutoff:continue
            pos=row.get('position')
            if pos is None:
                case['missing']='未保存所需位置'
                points=[]
                break
            require(len(pos)==3 and all(map(math.isfinite,pos)),'空间位置异常')
            if cnt%step==0:points.append([*pos,value])
            cnt+=1
            case['frame']=row['frame']
        if not points:continue
        require(cnt==peak['samples'],'峰值帧有效数量与统计不符')
        case.update(plotted=len(points),stride=step)
        batches.append((case,np.asarray(points,float)))
    if not batches:return info
    allpts=np.vstack([points for _,points in batches])
    lo=allpts[:,:3].min(0);hi=allpts[:,:3].max(0)
    pad=max(float((hi-lo).max())*.04,1.e-9)
    lo-=pad;hi+=pad
    low=min(p['minimum'] for p in peaks if p is not None)
    high=max(p['maximum'] for p in peaks if p is not None)
    if low==high:
        width=max(abs(low)*1.e-6,1.e-12)
        low-=width;high+=width
    info.update(color_range=[low,high],bounds_m=[lo.tolist(),hi.tolist()])
    fig,axes=plt.subplots(len(batches),2,figsize=(10,3.8*len(batches)),squeeze=False,layout='constrained')
    try:
        norm=Normalize(vmin=low,vmax=high)
        for j,(case,pts) in enumerate(batches):
            for k,ax in enumerate(axes[j],1):
                sc=ax.scatter(pts[:,0],pts[:,k],c=pts[:,3],s=12,marker='o',cmap='viridis',norm=norm,linewidths=0)
                ax.set(xlim=(lo[0],hi[0]),ylim=(lo[k],hi[k]),xlabel='X (m)',ylabel='XYZ'[k]+' (m)',
                       title='Case %d   frame %s    t = %.7g s'%(case['case'],case['frame'],case['peak']['time_s']))
                ax.set_aspect('equal',adjustable='box');ax.grid(alpha=.14)
        fig.colorbar(sc,ax=axes.ravel().tolist(),label=f'{field} / {component} ({unit})',shrink=.85)
        with plt.rc_context({'svg.fonttype':'none'}):fig.savefig(folder/'peak_frames.svg')
        info['file']='peak_frames.svg'
    finally:plt.close(fig)
    return info
