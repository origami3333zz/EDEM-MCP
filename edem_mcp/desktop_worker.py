"""仅访问当前安装目录中的 EDEM 窗口，独立进程隔离 Qt 无响应。"""
import sys,json,os,time
import win32gui as gui,win32process as proc,win32api
from pathlib import Path

def windows(exe):
    found=[]
    def visit(h,_):
        title=gui.GetWindowText(h)
        if not gui.IsWindowVisible(h) or not title.startswith(('EDEM Analyst - ','EDEM Creator - ','EDEM Simulator - ')):return
        _,pid=proc.GetWindowThreadProcessId(h)
        try:
            with_handle=win32api.OpenProcess(0x410,False,pid)
            path=proc.GetModuleFileNameEx(with_handle,0)
            with_handle.Close()
            if Path(path)!=Path(exe):return
        except Exception:return
        found.append(dict(hwnd=h,pid=pid,title=title,enabled=bool(gui.IsWindowEnabled(h))))
    gui.EnumWindows(visit,None)
    return found

def diagnostics(win):
    output=[]
    def visit(h,_):
        if not gui.IsWindowVisible(h) or proc.GetWindowThreadProcessId(h)[1]!=win['pid'] or h==win['hwnd']:return
        title=gui.GetWindowText(h)
        if not title:return
        row=dict(title=title,hwnd=h)
        if title in ('Messages','EDEM Messages','Warning','Error'):
            root=connect(h)
            elements=root.FindAll(4,api.CreateTrueCondition())
            lines=[]
            for i in range(min(elements.Length,160)):
                e=elements.GetElement(i)
                if e.CurrentControlType in (50004,50007,50020,50029,50025):
                    content=e.CurrentName or e.GetCurrentPropertyValue(30045)
                    if isinstance(content,str) and content:lines.append(content[-800:])
            row['text']=lines[-12:]
        output.append(row)
    gui.EnumWindows(visit,None)
    return output[:10]

def connect(h):
    import comtypes.client as c
    global u,api
    u=c.GetModule('UIAutomationCore.dll')
    api=c.CreateObject(u.CUIAutomation,interface=u.IUIAutomation)
    return api.ElementFromHandle(h)

def controls(root):
    items=root.FindAll(4,api.CreateTrueCondition())
    for i in range(items.Length):
        e=items.GetElement(i)
        if e.CurrentControlType in (50000,50002,50003,50015,50021,50013) and not e.CurrentIsOffscreen:yield e


def one(items):
    if len(items)!=1:raise ValueError('expected one matching EDEM window or control')
    return items[0]

def combo(items,name):
    if name=='display':return one([e for e in items if e.CurrentName=='displayModeCombo' and e.CurrentClassName=='QComboBox'])
    if name=='time':return one([e for e in items if e.CurrentName=='TimesCombo'])
    bar=one([e for e in items if e.CurrentName=='View Controls' and e.CurrentClassName=='QToolBar'])
    return one([e for e in controls(bar) if e.CurrentClassName=='QComboBox'])

def value(items,key):
    try:return str(combo(items,key).GetCurrentPropertyValue(30045)).strip()
    except Exception:return None

def playback(items):
    # Qt 的播放栏没有按钮文本，仅在结构匹配时使用同一栏中 Scheduler 后的七个按钮。
    index=one([i for i,e in enumerate(items) if e.CurrentName=='Scheduler' and e.CurrentClassName=='QPushButton'])
    row=items[index+1:index+8]
    if len(row)!=7 or not all(b.CurrentClassName=='QPushButton' and b.CurrentControlType==50000 and not b.CurrentName for b in row):
        raise RuntimeError('unsupported playback toolbar')
    if len({b.CurrentBoundingRectangle.top for b in row})!=1:raise RuntimeError('unexpected playback layout')
    return dict(zip(['first','reverse','previous','pause','next','play','last'],row))

def invoke(e):
    if not e.CurrentIsEnabled:raise RuntimeError('control disabled')
    e.GetCurrentPattern(10000).QueryInterface(u.IUIAutomationInvokePattern).Invoke()

def tree_click(e,win,double,arrow=False):
    r=e.CurrentBoundingRectangle
    if e.CurrentIsOffscreen or r.right<=r.left or r.bottom<=r.top:raise ValueError('节点未显示')
    xy=(r.left+(8 if arrow else min(40,(r.right-r.left)//2)),(r.top+r.bottom)//2)
    h=gui.WindowFromPoint(xy)
    if gui.IsIconic(win['hwnd']):raise ValueError('窗口已最小化，请先 focus')
    if not h or gui.GetAncestor(h,2)!=win['hwnd'] or proc.GetWindowThreadProcessId(h)[1]!=win['pid']:
        # 窗口被遮挡时仅定向发送到已核实的 Qt 窗口，不向覆盖它的程序发送任何事件。
        h=win['hwnd']
        if not gui.GetClassName(h).startswith('Qt') or gui.GetWindowText(h)!=win['title']:
            raise ValueError('目标窗口已变化')
        cx,cy=gui.ScreenToClient(h,xy)
        _,_,width,height=gui.GetClientRect(h)
        if not 0<=cx<width or not 0<=cy<height:raise ValueError('节点位于客户区外')
    else:
        hit=api.ElementFromPoint(u.tagPOINT(*xy))
        if hit.CurrentControlType!=50024 or hit.CurrentName!=e.CurrentName:raise ValueError('节点位置不符')
    x,y=gui.ScreenToClient(h,xy)
    for msg,arg in [(512,0),(513,1),(514,0)]+([(515,1),(514,0)] if double else []):
        gui.SendMessageTimeout(h,msg,arg,(y<<16)|x,2,1000)

def tree(root,q,win):
    def scan():
        items=root.FindAll(4,api.CreatePropertyCondition(30003,50024))
        return [items.GetElement(i) for i in range(items.Length)]
    nodes=scan()
    old=[x.CurrentName for x in nodes]
    query=q['query']
    if q['operation']!='list':
        if not query:raise ValueError('需要目标名称')
        node=one([e for e in nodes if e.CurrentName==query])
        if not node.CurrentIsEnabled:raise ValueError('节点不可用')
        if gui.GetWindowText(win['hwnd'])!=win['title']:raise ValueError('目标已变更')
        if q['operation']=='focus':
            tree_click(node,win,False)
        elif q['operation']=='toggle':
            if query not in ('Geometries','Project','Bulk Material','Equipment Material','Physics','Environment'):
                raise ValueError('不支持此树节点展开')
            if not win['title'].startswith('EDEM Creator - '):raise ValueError('Creator required')
            tree_click(node,win,True)
        time.sleep(.3)
        nodes=scan()
        if q['operation']=='focus' and not one([x for x in nodes if x.CurrentName==query]).CurrentHasKeyboardFocus:
            raise RuntimeError('未确认节点焦点')
        if q['operation']=='toggle':
            if old==[x.CurrentName for x in nodes]:raise RuntimeError('树未发生可验证变化，请先读状态')
            query=''
    rows=[]
    for e in nodes:
        n=e.CurrentName
        if query.casefold() not in n.casefold():continue
        rows.append(dict(name=n,visible=not e.CurrentIsOffscreen,focused=bool(e.CurrentHasKeyboardFocus),
                         selected=bool(e.GetCurrentPropertyValue(30079)) if e.GetCurrentPattern(10010) else None))
    if gui.GetWindowText(win['hwnd'])!=win['title']:raise ValueError('读取期间窗口已切换')
    return dict(window=win,tree_changed=old!=[x.CurrentName for x in nodes],matched=len(rows),
                nodes=rows[q['offset']:q['offset']+q['limit']],scope='仅 Qt 当前可访问节点，完整清单请用 edem_audit')

def main(q):
    exe=q['exe'];act=q['action'];target=q['hwnd']
    if act=='geometry_opacity':
        return dict(supported=False,geometry=q['geometry'],opacity=q['opacity'],modified=False,
                    next_step='实时设置未验证。改用 edem_plan_opacity 和 edem_apply_opacity 生成独立显示副本，手工重载。')
    ws=windows(exe)
    if act=='list':return dict(windows=ws)
    if act=='open':
        import subprocess
        p=Path(q['path'])
        old=[w for w in ws if Path(w['title'].split(' - ',1)[1].rstrip('*'))==p]
        if old:return dict(window=one(old),opened=False)
        child=subprocess.Popen([exe,'-f',str(p)],cwd=p.parent,stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(160):
            match=[w for w in windows(exe) if w['pid']==child.pid and Path(w['title'].split(' - ',1)[1])==p]
            if match and one(match)['enabled']:
                time.sleep(.4)
                ready=[w for w in windows(exe) if w['pid']==child.pid and w['enabled'] and Path(w['title'].split(' - ',1)[1])==p]
                if ready:return dict(window=one(ready),opened=True)
            if _%8==7:
                for w in windows(exe):
                    if w['pid']==child.pid and any('Could not open file for input' in line for msg in diagnostics(w) for line in msg.get('text',[])):
                        raise RuntimeError('Could not open file for input. 请用 edem_publish_copy 发布到纯英文路径，再打开返回的副本。')
            if child.poll() is not None:break
            time.sleep(.25)
        raise RuntimeError('no matching EDEM window confirmed, inspect list before retrying')
    win=one([w for w in ws if w['hwnd']==target])
    if q.get('expected_pid') and q['expected_pid']!=win['pid']:raise ValueError('窗口进程已变更')
    if q.get('path') and Path(q['path'])!=Path(win['title'].split(' - ',1)[1].rstrip('*').strip()):raise ValueError('当前窗口工程与预期不符')
    if act=='messages':return dict(window=win,dialogs=diagnostics(win))
    if not win['enabled']:raise RuntimeError('modal dialog active')
    if act=='close_copy':
        if not win['title'].startswith('EDEM Creator - ') or win['title'].endswith('*') or gui.GetWindowText(target)!=win['title']:
            raise RuntimeError('仅关闭已保存且目标未变化的 Creator 副本')
        gui.PostMessage(target,16,0,0)
        for _ in range(60):
            time.sleep(.12)
            if not gui.IsWindow(target):return dict(closed=True,window=win)
            if not gui.IsWindowEnabled(target):break
        raise RuntimeError('未确认关闭，请检查窗口状态或提示框，不会强制结束')
    if act=='focus':
        gui.ShowWindow(target,9 if gui.IsIconic(target) else 5)
        try:gui.SetForegroundWindow(target)
        except Exception:pass
        return dict(window=win,foreground=gui.GetForegroundWindow()==target)
    root=connect(target)
    if act=='creator_commit':
        if not win['title'].startswith('EDEM Creator - ') or not win['title'].endswith('*'):raise ValueError('仅支持有未保存修改的 Creator 副本')
        button=one([x for x in controls(root) if x.CurrentName=='Save' and x.CurrentClassName=='QToolButton'])
        if gui.GetWindowText(target)!=win['title'] or not gui.IsWindowEnabled(target):raise ValueError('目标发生变化')
        invoke(button)
        for _ in range(100):
            time.sleep(.12)
            if gui.GetWindowText(target)==win['title'].rstrip('*') and gui.IsWindowEnabled(target):
                return dict(saved=True,title=gui.GetWindowText(target))
        raise RuntimeError('保存未确认，请读取窗口状态')
    if act=='creator_fields':
        if not win['title'].startswith('EDEM Creator - '):raise ValueError('需要 Creator')
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import creator_ui
        return creator_ui.run(root,api,u,q,win)
    if act=='tree':
        import ctypes
        ctypes.windll.user32.SetThreadDpiAwarenessContext(-4)
        return tree(root,q,win)
    items=list(controls(root))
    before=value(items,'time')
    def check_target():
        if gui.GetWindowText(target)!=win['title'] or not gui.IsWindowEnabled(target) or proc.GetWindowThreadProcessId(target)[1]!=win['pid']:
            raise ValueError('窗口或工程发生变化，请重新核对')
    check_target()
    if act in ('creator','analyst','simulator'):
        if not win['title'].startswith('EDEM '+act.title()+' - '):
            invoke(one([e for e in items if e.CurrentName==act.title() and e.CurrentClassName=='QToolButton']))
            for _ in range(60):
                time.sleep(.1)
                if gui.GetWindowText(target).startswith('EDEM '+act.title()+' - '):break
            else:raise RuntimeError('mode switch unconfirmed')
    elif act=='seek':
        if not win['title'].startswith('EDEM Analyst - '):raise ValueError('Analyst required')
        box=combo(items,'time')
        buttons=playback(items)
        if buttons['pause'].CurrentIsEnabled:raise RuntimeError('pause playback first')
        goal=q['time_s']
        if not 0<=goal<1e12:raise ValueError('time_s must be finite and nonnegative')
        deadline=time.monotonic()+9
        while time.monotonic()<deadline:
            now=float(box.GetCurrentPropertyValue(30045))
            if abs(now-goal)<1e-8:break
            forward=now<goal
            key='next' if forward else 'previous'
            if not buttons[key].CurrentIsEnabled:break
            check_target()
            invoke(buttons[key])
            for poll in range(60):
                time.sleep(.01)
                actual=float(box.GetCurrentPropertyValue(30045))
                if actual!=now:break
            else:raise RuntimeError('time did not advance')
            if (actual-goal)*(now-goal)<=0:
                if abs(now-goal)<abs(actual-goal):
                    invoke(buttons['previous' if forward else 'next'])
                    time.sleep(.15)
                break
        else:raise RuntimeError('seek partial, read status and repeat for long timelines')
    elif act in ('view','display'):
        box=combo(items,act)
        opts=box.FindAll(4,api.CreatePropertyCondition(30003,50007))
        choices=[opts.GetElement(i) for i in range(opts.Length)]
        key=q[act].replace(' ','')
        chosen=one([e for e in choices if e.CurrentName.replace(' ','')==key])
        expected=chosen.CurrentName.strip()
        if not box.CurrentIsEnabled:raise RuntimeError('pause playback first')
        if value(items,act)!=expected:
            def popup():
                r=chosen.CurrentBoundingRectangle
                xy=((r.left+r.right)//2,(r.top+r.bottom)//2)
                handle=gui.WindowFromPoint(xy)
                if r.right>r.left and r.bottom>r.top and handle and handle!=target and proc.GetWindowThreadProcessId(handle)[1]==win['pid'] and gui.GetClassName(handle).startswith('Qt'):
                    return handle,gui.ScreenToClient(handle,xy)
            if not popup():
                invoke(box)
                time.sleep(.18)
            pop=popup()
            if not pop:raise RuntimeError('EDEM popup unavailable')
            check_target()
            handle,(x,y)=pop
            for msg,arg in [(512,0),(513,1),(514,0)]:
                gui.SendMessageTimeout(handle,msg,arg,(y<<16)|x,2,1000)
        time.sleep(.35)
        if value(list(controls(root)),act)!=expected:raise RuntimeError('selection unconfirmed')
    elif act!='status':
        if not win['title'].startswith('EDEM Analyst - '):raise ValueError('Analyst required')
        invoke(playback(items)[act])
        time.sleep(.35)
    items=list(controls(root))
    window=one([w for w in windows(exe) if w['hwnd']==target])
    if win['pid']!=window['pid'] or win['title'].split(' - ',1)[1]!=window['title'].split(' - ',1)[1]:raise ValueError('操作期间窗口目标发生变化，请重新 list')
    info=dict(window=window,previous_time=before,time=value(items,'time'),view=value(items,'view'),display=value(items,'display'))
    if window['title'].startswith('EDEM Analyst - '):
        try:info['available']=[k for k,v in playback(items).items() if v.CurrentIsEnabled]
        except Exception:info['available']=[]
    if act=='status':info['dialogs']=diagnostics(window)
    if act=='seek':info.update(requested_s=goal,exact=abs(float(info['time'])-goal)<1e-8)
    return info

if __name__=='__main__':
    ans=main(json.loads(sys.argv[1]))
    if ans:print(json.dumps(ans,ensure_ascii=False))






