"""显示设置只能进入新的隔离副本。"""
import math,re,hashlib,sys,subprocess,json
from pathlib import Path

def replace(raw,idx,value):
    if not math.isfinite(value) or not 0<=value<=1:raise ValueError('opacity 0..1')
    text=raw.decode('utf8')
    prefix='ANALYST:DISPLAY OPTIONS:'
    rows=re.findall('(?m)^'+prefix+r'(\d+):NAME=QT STRING:t'+str(int(idx))+r'\r?$',text)
    if len(rows)!=1:raise ValueError('DFG_MISSING 缺少唯一几何显示记录，请在 Analyst 中建立该零件的独立显示设置')
    row=prefix+rows[0]+':'
    if re.findall('(?m)^'+row+r'TYPE=QT STRING:([^\r\n]+)',text)!=['Geometry']:raise ValueError('DFG 类型不符')
    if len(re.findall('(?m)^'+row+r'NAME=',text))!=1:raise ValueError('DFG 名称重复')
    fields=list(re.finditer('(?m)^'+row+r'TRANSPARENCY=FLOAT:([^\r\n]+)',text))
    if len(fields)!=1:raise ValueError('DFG 透明度缺失或重复')
    f=fields[0]
    old=float(f.group(1))
    if not 0<=old<=1:raise ValueError('DFG 原值越界')
    return old,(text[:f.start(1)]+str(float(value))+text[f.end(1):]).encode('utf8')
def sha256(b):return hashlib.sha256(b).hexdigest()
def edem_plan_opacity(path:str,geometry:str,opacity:float,geometry_id:int|None=None)->dict:
    """在新的工程副本预览 DFG 设置。重名时还须传精确 geometry_id。不会改动已打开的窗口。"""
    from . import decks
    from .core import source,bridge,require,fingerprint
    p=source(path)
    m=decks.build(path,'opacity')
    rows=bridge('audit',p)['parts']
    target=[x for x in rows if x['name']==geometry and (geometry_id is None or x['id']==geometry_id)]
    require(len(target)==1,'请按精确名称和唯一几何 ID 定位')
    idx=target[0]['id']
    f=p.with_suffix('.dfg')
    require(m['before']['frames']==1,'多帧 DFG 的几何编号随时间变化尚未核对')
    display=target[0]['display_index']
    old,b=replace(f.read_bytes(),display,opacity)
    require(fingerprint(p)==m['source_files'],'预览时源发生变化')
    m['changes']=[dict(field='TRANSPARENCY',geometry=geometry,geometry_id=idx,display_index=display,old=old,new=opacity,unit='1',expected=sha256(b))]
    return decks.storeplan(m)
def persist(p,m):
    from .core import WORK,require,safe
    require(p.parent.parent==WORK/'staging' and p.parent.name==m['plan_id'],'只允许暂存副本')
    c=m['changes'][0];f=safe(p.with_suffix('.dfg'))
    old,b=replace(f.read_bytes(),c['display_index'],c['new'])
    require(old==c['old'] and sha256(b)==c['expected'],'显示设置已改变')
    tmp=safe(f.with_suffix('.dfg.tmp'))
    with tmp.open('xb') as fh:fh.write(b)
    tmp.replace(f)
    return {}
def verify(p,m):
    from .core import require,fingerprint
    c=m['changes'][0];f=p.with_suffix('.dfg')
    data=subprocess.check_output([sys.executable,'-IB',__file__,str(f),str(c['display_index'])],stdin=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
    value=json.loads(data)
    require(value==c['new'] and fingerprint(p)==dict(m['source_files'],**{f.name:c['expected']}),'非目标字段发生变化')
    return dict(geometry_id=c['geometry_id'],display_index=c['display_index'],geometry=c['geometry'],previous_opacity=c['old'],opacity=value,
                verified=True,requires_deck_reload=True,window_confirmed=False,direction_verified=False,
                settings_file=str(Path(m['output']).with_suffix('.dfg')))
def edem_apply_opacity(plan_id:str)->dict:
    """只发布显示设置已回读的新副本，不重载原窗口。"""
    from . import decks
    m=decks.fetch(plan_id,'opacity');decks.claim(plan_id)
    result=decks.publish(m)
    result.update(result['verification'])
    return result
if __name__=='__main__':
    print(json.dumps(replace(Path(sys.argv[1]).read_bytes(),int(sys.argv[2]),0.)[0]))
