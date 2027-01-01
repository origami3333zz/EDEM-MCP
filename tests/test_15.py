"""只测试离线计算、错误输入及文件审计。"""
import pytest
import numpy as np
from edem_mcp import calibration as cal,link,visual

def axis(**kw):
    return cal.Axis(**(dict(field='density',target='a',low=1.,high=9.)|kw))

@pytest.mark.parametrize('cfg',[dict(low=0.),dict(high=1.),dict(field='poisson'),dict(field='restitution'),dict(low=-1.),dict(field='static_friction',low=0.,scale='log')])
def test_bounds(cfg):
    with pytest.raises(ValueError):cal.validate_axes([axis(**cfg)])

def test_design():
    a=axis(scale='log')
    d=cal.design([a],'grid',0,3,42)
    assert d[1]['density']['a']==pytest.approx(3.)
    aa=[a,axis(target='b')]
    assert cal.design(aa,'lhs',7,2,4)==cal.design(aa,'lhs',7,2,4)
    with pytest.raises(ValueError):cal.design(aa,'grid',0,7,42)
    with pytest.raises(ValueError):cal.validate_axes([a,a])

def test_scoring():
    t=cal.Target(metric='count',time_s=1.,observed=15.,tolerance=2.)
    u=cal.Target(metric='mean_z_m',time_s=1.,observed=-2.,tolerance=1.,weight=3.)
    cal.validate_targets([t,u])
    row={'time_s':1.0003,'count':19,'mean_z_m':-2.}
    assert cal.errors([row],[t,u])[0]==1.
    with pytest.raises(ValueError):cal.errors([dict(row,time_s=1.1)],[t])
    with pytest.raises(ValueError):cal.errors([dict(row,count=None)],[t])
    with pytest.raises(ValueError):cal.validate_targets([t,t])

@pytest.mark.parametrize('cf,end,dist',[(1e-7,1.,.1),(.000015,1.,.1),(.001,1.0001,.1),(.001,1.,0.),(.001,float('inf'),.1)])
def test_schedule_invalid(cf,end,dist):
    with pytest.raises(ValueError):link.schedule(1e-5,cf,0.,end,dist)

def test_exchange():
    c=np.array([[0.,0.,0.,0.,0.,0.,1.,1.,.5],[.5,0.,0.,1.,0.,0.,1.,1.,.5]])
    p=np.array([[0.,0.,0.,0.,0.,0.,1.],[.51,0.,0.,0.,0.,0.,np.pi/6]])
    idx,f,s,r=link.exchange(p,c,.1)
    assert list(idx)==[0,1] and r==0. and f[1,0]==pytest.approx(3*np.pi*1.15)
    assert (s==-2*f).all() and (f[0]==0).all()
    with pytest.raises(ValueError):link.exchange(p,c,.001)

@pytest.mark.parametrize('row',['2,.002,.002,5,1,0,0','1,.002,.002,5,1,0,0','2,.002,.001,5,1,0,0','2,.002,.002,5,1,1,0','2,.002,.002,5,1,0,45'])
def test_sync(tmp_path,row):
    settings,n=link.schedule(1e-5,.001,0.,.002,.1)
    assert n==2 and settings['ED_SUBSTEPS']==100
    log=tmp_path/'exchange.csv'
    assert link.audit_log(log,settings)['state']=='no_log'
    log.write_text('1,.001,.001,5,1,0,0\n'+row+'\n')
    if row=='2,.002,.002,5,1,0,0':assert link.audit_log(log,settings)['state']=='complete'
    else:
        with pytest.raises(ValueError):link.audit_log(log,settings)

@pytest.mark.parametrize('kw',[dict(bins=0),dict(fps=0),dict(stride=-1),dict(ids=[9,9]),dict(start_s=.1,end_s=0.),dict(title=' ')])
def test_visual_reject(monkeypatch,kw):
    monkeypatch.setattr(visual,'source',lambda _:None)
    with pytest.raises(ValueError):visual.edem_visual_report('unused',**kw)


def test_sampling():
    b=cal.Batch(step_s=.0002,total_time_s=1.001,write_interval_s=.1)
    t=cal.Target(metric='count',time_s=1.001,observed=12.,tolerance=1.)
    cal.sampling_check(b,[t])
    t.time_s=.4
    cal.sampling_check(b,[t])
    t.time_s=.405
    with pytest.raises(ValueError):cal.sampling_check(b,[t])

def test_batch_controller(monkeypatch,tmp_path):
    # 用替身检查两个独立作业的顺序与评分衔接，无进程、无求解。
    monkeypatch.setattr(cal,'progress',lambda _:None)
    monkeypatch.setattr(cal,'read',lambda _:[])
    monkeypatch.setattr(cal,'verified',lambda *_:[dict(index=i,path=str(i)) for i in range(2)])
    monkeypatch.setattr(cal.compute,'build_plan',lambda path,**kw:dict(plan_id=path))
    monkeypatch.setattr(cal.decks,'claim',lambda _:None)
    monkeypatch.setattr(cal.decks,'storeplan',lambda _:None)
    monkeypatch.setattr(cal.jobs,'jobdir',lambda cid:tmp_path/cid)
    monkeypatch.setattr(cal.jobs,'update',lambda j,**kw:j.update(kw))
    monkeypatch.setattr(cal.compute,'execute',lambda m,j,s:j.update(state='succeeded',output=m['plan_id']))
    monkeypatch.setattr(cal,'edem_score_results',lambda paths,*_:dict(artifacts=paths,best=paths[0]))
    j=dict(job_id='a',supervisor=0,supervisor_created=0)
    m=dict(plan_id='a',case_count=2,batch={},axes=[],targets=[],target_source='test',particle='',box_m=None)
    cal.run_batch(m,j,tmp_path/'cancel')
    assert j['artifacts']==['0','1'] and j['best']=='0' and j['state']=='succeeded'

