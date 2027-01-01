"""只测解析、参数与控制边界。此文件不启动求解器。"""
import pytest
import math,struct
import numpy as np
from edem_mcp import compute,physics,mesh_worker,cad,creator_ui

def tetra():
    return np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]),np.array([[0,1,2],[0,1,3],[0,2,3],[1,2,3]])

def test_manifold_cleanup():
    x,t=tetra()
    x,t,r=mesh_worker.repair(x,np.vstack((t,[[2,1,0],[1,1,2]])),1e-8)
    assert r['degenerate_removed']==r['duplicates_removed']==1 and not r['boundary_edges']
    assert not r['nonmanifold_edges'] and r['triangles']==4
    a,b,c=x[t].transpose(1,0,2)
    assert np.einsum('ij,ij->',a,np.cross(b,c))>0

def test_open_mesh():
    x,t=tetra()
    assert mesh_worker.repair(x,t[:3],1e-9)[2]['boundary_edges']==3

def test_nonmanifold():
    x,t=tetra()
    assert mesh_worker.repair(np.vstack([x,[1.,1.,1.]]),np.vstack((t,[[0,1,4]])),1e-9)[2]['nonmanifold_edges']==1

def test_ascii_binary(tmp_path):
    path=tmp_path/'中文.stl'
    path.write_text('solid test\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid test\n')
    x,t=mesh_worker.stl(path)
    path.write_bytes(b'solid'+bytes(75)+struct.pack('<I12fH',1,0.,0.,1.,*x.ravel(),0))
    v,k=mesh_worker.stl(path)
    assert np.array_equal(v,x) and np.array_equal(k,t)

def test_ambiguous_reference():
    r=dict(name='零件',id=0,bounds_m=[[0]*3,[1]*3])
    with pytest.raises(ValueError):cad.match_names([dict(index=i,**r) for i in range(2)],[r,r],.002)

@pytest.mark.parametrize('bad',[(0,1,1,.2),(1,0,1,.2),(1,1,0,.2),(1,1,1,.5),(1,1,float('nan'),.2)])
def test_bad_properties(bad):
    with pytest.raises(ValueError):physics.rayleigh(*bad)

def test_rayleigh():
    assert math.isclose(physics.rayleigh(.01,2500.,1e6,.25),.0017122728729199038)
    d=dict(density={'Sand':2500.},shear_pa={'Sand':1e6},poisson={'Sand':.25},models={})
    raw=dict(unknown=[],particles=[dict(material='Sand',radius_m=.01,scale=1.)],contact={})
    assert physics.evaluate(d,raw,.0002,.2)['status']=='within_reference'
    raw['particles'][0]['scale']=.5
    assert physics.evaluate(d,raw,.0002,.2)['status']=='above_reference'
    raw['unknown']=['非固定分布']
    assert physics.evaluate(d,raw,.0002,.2)['estimated_step_s'] is None

def test_no_implicit_compute(monkeypatch):
    monkeypatch.setattr(compute.jobs,'start',lambda *args:pytest.fail('未授权启动'))
    with pytest.raises(ValueError):compute.edem_compute('start','0'*32)

def test_progress():
    assert compute.parse_progress('  88| 0.55| 6.6| 1.0\n 100| 1.01| 7.2| 1.1')['iteration']==100
    assert not compute.parse_progress('0|0.3|')
    assert not compute.parse_progress('simulation failed')

@pytest.mark.parametrize('bad',[dict(t0=1.),dict(interval=0.),dict(step=2.),dict(engine='bad'),dict(device=-1),dict(threads=0),dict(chunk=0),dict(timeout=1),dict(max_mib=0)])
def test_budgets(bad):
    args=dict(t0=0.,total=1.,interval=.1,step=.001,chunk=2,threads=1,timeout=30,max_mib=128,engine='CUDA',device=0)
    with pytest.raises(ValueError):compute.budget(**dict(args,**bad))

@pytest.mark.parametrize('step,interval',[(.0002,.1),(.00014,.02),(.00034245457458,.1),(.03,.037)])
def test_target(step,interval):
    m=dict(total_time_s=2.,write_interval_s=interval,step_s=step,checkpoint_every=5)
    t=0.
    for i in range(100):
        target,w=compute.target(m,t)
        assert t<target and w>=step and math.isclose((target-t)/w,round((target-t)/w),rel_tol=1e-7)
        t=target
        if t>=2.-step*1e-6:break
    assert 2.-step*1e-6<=t<2.+step*1.01

@pytest.mark.parametrize('name,value',[('Sugar.density',0),('Steel.poisson',.5),('Sugar~Sugar.restitution',1.01),('gravity.X',math.inf),('domain.min.X',1.)])
def test_creator_invalid(name,value):
    with pytest.raises(ValueError):creator_ui.check(name,value,{'domain.max.X':1.})
