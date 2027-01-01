"""队列与离线分析回归。测试不发起真实求解。"""
import hashlib,json,zipfile
import numpy as np
import pytest
from edem_mcp import batch,monitor,records,mixing

def task(label='a'):
    return batch.Task(label=label,path='x.dem',total_time_s=1.,write_interval_s=.1,step_s=.001)

@pytest.mark.parametrize('labels',[[],['x','X'],[' ','y'],['A',' A '],list(map(str,range(25)))])
def test_input(labels):
    with pytest.raises(ValueError):batch.edem_plan_queue([task(x) for x in labels])

def test_no_implicit_queue():
    with pytest.raises(ValueError):batch.edem_queue('fake','start')

def test_mixed_queue(monkeypatch,tmp_path):
    fake=batch.jobs
    monkeypatch.setattr(fake,'jobdir',lambda i:tmp_path/i)
    monkeypatch.setattr(fake,'update',lambda j,**x:j.update(x))
    monkeypatch.setattr(batch,'verify_row',lambda r:batch.Task(**r['spec']))
    monkeypatch.setattr(batch,'build',lambda t:dict(plan_id=t.label,fingerprint='a',engine='CPU'))
    monkeypatch.setattr(batch.decks,'storeplan',lambda p:None)
    monkeypatch.setattr(batch.decks,'claim',lambda i:None)
    monkeypatch.setattr(batch,'source',lambda p:p)
    monkeypatch.setattr(batch,'fingerprint',lambda p:{})
    calls=[]
    def sub(p,j,s):
        calls.append(p['plan_id'])
        if p['plan_id']=='b':raise ValueError('test error')
        j.update(state='succeeded',checkpoint_hash=batch.digest({}),output='x',verified_s=1.)
    monkeypatch.setattr(batch.compute,'execute',sub)
    j=dict(job_id='root',supervisor=0,supervisor_created=0)
    m=dict(queue=[dict(spec=task(c).model_dump(),input_hash='a') for c in 'abc'],on_failure='skip')
    batch.execute(m,j,tmp_path/'stop')
    assert calls==list('abc') and j['completed']==2 and j['state']=='partial'
    assert j['results'][1]['error']=='test error'
    (tmp_path/'stop').touch()
    batch.execute(m,j,tmp_path/'stop')
    assert j['state']=='cancelled' and len(calls)==3

def test_axis_groups():
    tag=np.array([True,True,False,False])
    assert mixing.segregation(tag,np.array([0,0,1,1]),2)[0]==0.
    assert mixing.segregation(tag,np.array([0,1,0,1]),2)[0]==1.
    assert mixing.segregation(tag,np.zeros(4,dtype=int),2)[0] is None
    assert mixing.segregation(tag[:2],np.arange(2),2)[0] is None

def test_diff():
    a={'x':{'z':1},'y':2};b={'y':2,'x':{'z':2,'n':3}}
    d=list(records.changes(a,b))
    assert [v['change'] for v in d]==['added','changed']
    assert d[-1]['field']=='/x/z' and not list(records.changes(a,a))

def test_aligned():
    data=[[{'time_s':i} for i in seq] for seq in ([0.,1.,2.],[0.,.5,1.001,2.])]
    assert len(records.align(data,.002))==3 and len(records.align(data,0.))==2
    with pytest.raises(ValueError):records.align([[data[0][0]],[data[1][0]]],.1)

@pytest.mark.parametrize('key,raw,ok',[('data/0.h5',b'yes',True),('data/0.h5',b'no',False),('../oops',b'yes',False),('C:/oops',b'yes',False)])
def test_bundle(tmp_path,key,raw,ok):
    p=tmp_path/'demo.zip'
    files={key:hashlib.sha256(b'yes').hexdigest()}
    with zipfile.ZipFile(p,'w') as z:
        z.writestr('manifest.json',json.dumps(dict(files=files)))
        z.writestr(key,raw)
    if ok:assert records.check_bundle(p,files)==1
    else:
        with pytest.raises(ValueError):records.check_bundle(p,files)

def test_dashboard():
    j=dict(job_id='x',kind='queue',state='running',labels=['<tag>','工况二'])
    d=dict(progress=dict(reported_s=.5,total_time_s=1.),capacity_warning=True,updated='now',diagnosis='',
           work_free_mib=10000,used_mib=2,projected_mib=5,limit_mib=4,log_tail='<script>')
    page=monitor.render(j,d)
    assert '25.0%' in page and 'refresh' in page and '<script>' not in page and '&lt;tag&gt;' in page
    j.update(state='succeeded',results=[dict(index=i,state='succeeded') for i in range(2)])
    page=monitor.render(j,d)
    assert '100.0%' in page and 'refresh' not in page


def test_report_filter(tmp_path,monkeypatch):
    files={}
    for key in ('metrics.csv','tracks.csv','settings.json','statistics.json'):
        file=tmp_path/key
        file.write_bytes(b'{}')
        files[key]=hashlib.sha256(b'{}').hexdigest()
    (tmp_path/'manifest.json').write_text(json.dumps(dict(sha256=files)))
    monkeypatch.setattr(records,'WORK',tmp_path)
    target=tmp_path/'exports'/('a'*32)
    target.mkdir(parents=True)
    for f in tmp_path.iterdir():
        if f.is_file():f.rename(target/f.name)
    assert records.report('a'*32)[0]==target
    (target/'metrics.csv').write_text('unexpected')
    with pytest.raises(ValueError):records.report('a'*32)

def test_cleanup_guard(monkeypatch,tmp_path):
    from edem_mcp import retention
    monkeypatch.setattr(retention.jobs,'jobdir',lambda i:tmp_path)
    monkeypatch.setattr(retention.jobs,'status',lambda i:dict(kind='segment',state='running'))
    with pytest.raises(ValueError):retention.edem_cleanup('2'*32)
    with pytest.raises(ValueError):retention.edem_cleanup('../bad')

def test_cleanup_token(tmp_path,monkeypatch):
    from edem_mcp import retention
    sid='3'*32
    f=tmp_path/'keep.dem';f.write_bytes(b'intact')
    monkeypatch.setattr(retention.jobs,'jobdir',lambda i:tmp_path)
    monkeypatch.setattr(retention,'owned',lambda *a:({f:(6,'hash')},[tmp_path],dict(output_files={},source='somewhere')))
    assert not retention.edem_cleanup(sid)['deleted']
    with pytest.raises(ValueError):retention.edem_cleanup(sid,confirm_token='unrelated')
    assert f.read_bytes()==b'intact'

def test_cleanup_receipt(tmp_path,monkeypatch):
    from edem_mcp import retention
    sid='4'*32
    monkeypatch.setattr(retention.jobs,'jobdir',lambda i:tmp_path)
    (tmp_path/'cleanup.json').write_text(json.dumps(dict(deleted=True,job_id=sid)))
    assert retention.edem_cleanup(sid)['already_deleted']
    with pytest.raises(ValueError):retention.edem_cleanup('3'*32)

