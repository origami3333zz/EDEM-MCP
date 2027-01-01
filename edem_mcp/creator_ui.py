"""从 Creator 属性面板读写参数，独立读取 Data Browser 摘要。"""
def scan(root,api):
    items=root.FindAll(4,api.CreateTrueCondition())
    rows=[]
    for i in range(items.Length):
        e=items.GetElement(i)
        if e.CurrentIsOffscreen:continue
        k=e.CurrentControlType
        if e.CurrentClassName not in ('CDoubleSpinBox','QLabel','QGroupBox','CMaterialFrame','CEnvironment','CComboBox','CHtmlBrowser'):continue
        r=e.CurrentBoundingRectangle
        value=e.GetCurrentPropertyValue(30045)
        rows.append((e,dict(name=e.CurrentName,cls=e.CurrentClassName,kind=k,
                       value=value if isinstance(value,str) else None,enabled=bool(e.CurrentIsEnabled),
                       writable=bool(e.GetCurrentPattern(10002)) and not bool(e.GetCurrentPropertyValue(30046)),
                       xy=[r.left,r.top,r.right,r.bottom])))
    return rows


import math,time,re
import win32gui as gui,win32process

def fields(rows):
    labels=[d for e,d in rows if d['cls']=='QLabel']
    boxes=[(e,d) for e,d in rows if d['cls']=='CDoubleSpinBox']
    env=any(d['cls']=='CEnvironment' for e,d in rows)
    mat=any(d['cls']=='CMaterialFrame' for e,d in rows)
    if env==mat:return {}
    names=[d['name'][:-11] for _,d in rows if d['cls']=='QGroupBox' and d['name'].endswith(' Properties')]
    pairs=[d['value'] for _,d in rows if d['cls']=='CComboBox']
    result={}
    for e,d in boxes:
        x,y,r,b=d['xy']
        near=[v['name'] for v in labels if abs(sum(v['xy'][1::2])-y-b)<=4 and v['xy'][2]<=x]
        if len(near)!=1:continue
        label=near[0];key=None
        if env and label in ('X:','Y:','Z:'):
            if d['name']=='Gravity':key='gravity.'+label[0]
            if d['name'].strip()=='Domain':
                side=[l['name'][:-1].lower() for l in labels if l['name'] in ('Min:','Max:') and l['xy'][0]<=x+5<=l['xy'][2]]
                if len(side)==1:key='domain.'+side[0]+'.'+label[0]
        elif mat and len(names)==1:
            if d['name']==names[0]+' Properties':
                if label.startswith('Solids Density'):key=names[0]+'.density'
                if label.startswith("Poisson's Ratio"):key=names[0]+'.poisson'
            if len(pairs)==1 and label.startswith('Coefficient of '):
                k={'Coefficient of Rolling Friction:':'rolling','Coefficient of Static Friction:':'static','Coefficient of Restitution:':'restitution'}.get(label)
                if k:key=names[0]+'~'+pairs[0]+'.'+k
        if not key:continue
        if key in result:raise ValueError('面板字段歧义')
        result[key]=(e,d)
    return result

def current(root,api):
    rows=scan(root,api);props=fields(rows)
    html=next((r['value'] for _,r in rows if r['cls']=='CHtmlBrowser'),'') or ''
    return props,html

def read_model(html,key):
    target,attr=key.rsplit('.',1)
    if target in ('gravity','domain.min','domain.max'):
        prefix={'gravity':'gravity','domain.min':'min','domain.max':'max'}[target]
        lines=[l for l in html.splitlines() if l.startswith(prefix+': x = ')]
        attr=attr.lower()
    elif '~' in target:
        a,b=target.split('~')
        lines=[l for l in html.splitlines() if l.startswith('interaction') and any(
            'material1 = '+m+', material2 = '+n+',' in l for m,n in [(a,b),(b,a)])]
        attr='coeff_'+attr+('_friction' if attr!='restitution' else '')
    else:lines=[l for l in html.splitlines() if l.startswith(target+': poisson = ')]
    if len(lines)!=1:return None
    hit=re.search(r'\b'+re.escape(attr)+r' = ([-+0-9.eE]+)',lines[0])
    return float(hit[1]) if hit else None

def check(key,v,vals):
    if not math.isfinite(v):raise ValueError('数值必须有限')
    if key.startswith('domain.'):
        a,b,c=key.split('.')
        if b=='min' and v>=float(vals['domain.max.'+c]) or b=='max' and v<=float(vals['domain.min.'+c]):raise ValueError('计算域上下限无效')
    elif not key.startswith('gravity.'):
        param=key.rsplit('.',1)[1]
        if v<0 or param=='density' and v==0 or param=='poisson' and v>=.5 or param=='restitution' and v>1:
            raise ValueError('材料参数超出范围')

def run(root,api,u,q,win):
    props,html=current(root,api)
    values={k:d['value'] for k,(e,d) in props.items()}
    key=q['field']
    observed={k:read_model(html,k) for k in props}
    if not key:return dict(window=win,fields=values,browser=observed,units='输入遵循窗口显示单位，浏览器摘要可能滞后。保存回读用 SI。')
    if key not in props:raise ValueError('当前未显示该字段或标签无法唯一识别')
    e,d=props[key]
    if not d['enabled'] or not d['writable'] or not q['previous'] or q['previous']!=d['value']:raise ValueError('旧值已变化或字段不可写，请先重新读取')
    val=float(q['value']);check(key,val,values)
    if float(d['value'])==val:raise ValueError('该字段已是目标值')
    if observed[key] is None:raise ValueError('未找到对应模型参数')
    h=win['hwnd']
    if gui.GetWindowText(h)!=win['title'] or not gui.IsWindowEnabled(h) or win32process.GetWindowThreadProcessId(h)[1]!=win['pid']:raise ValueError('窗口已变化')
    if str(e.GetCurrentPropertyValue(30045))!=q['previous']:raise ValueError('编辑前旧值已变化')
    if gui.IsIconic(h):
        gui.ShowWindow(h,9)
        time.sleep(.4)
        props,_=current(root,api)
        if key not in props or props[key][1]['value']!=q['previous']:raise ValueError('恢复窗口后字段发生变化')
        e=props[key][0]
    if gui.GetWindowText(h)!=win['title']:raise ValueError('窗口已变化')
    e.SetFocus()
    time.sleep(.1)
    pat=e.GetCurrentPattern(10002).QueryInterface(u.IUIAutomationValuePattern)
    pat.SetValue(format(val,'.14g'))
    time.sleep(.22)
    # 触发 Qt 的编辑完成事件，随后从独立的工程概要和控件同时回读。
    other=next(x for k,(x,y) in props.items() if k!=key and y['enabled'])
    other.SetFocus()
    for _ in range(4):
        time.sleep(.25)
        after,html=current(root,api)
        actual=after[key][1]['value'];model=read_model(html,key)
        if gui.GetWindowText(h).endswith('*') and math.isclose(float(actual),val,rel_tol=1e-9,abs_tol=1e-12) and model is not None and math.isclose(model,val,rel_tol=1e-5,abs_tol=1e-12):
            return dict(field=key,previous=values[key],actual=actual,model=model,verified=True,saved=False)
    if not gui.GetWindowText(h).endswith('*'):raise RuntimeError('窗口没有确认修改，切换面板回读后再试')
    if math.isclose(float(actual),val,rel_tol=1e-9,abs_tol=1e-12):
        return dict(field=key,previous=values[key],actual=actual,model=model,verified=False,saved=False,warnings=['仅控件回显，工程摘要未更新，需保存副本后验证。'])
    raise RuntimeError('控件未接受数值，请回读。控件 %s，模型 %s'%(actual,model))
