"""参数拒绝、物理约束与窗口目标保护的本地回归测试。"""
import pytest
from edem_mcp.configure import Setup,validate
from edem_mcp import desktop_worker,history,delivery
from pathlib import Path

def check(params,frames=1):
    spec=Setup.model_validate(params)
    a=dict(parts=[dict(id=4,name='主轴',kind=1)],materials=['Steel','Sand'],bulk=['Sand'],
           domain_m=[[-1.,-1.,-1.],[1.,1.,1.]],motions=[],factories=[])
    d=dict(reader='EDEMpy',frames=frames,start_s=0,file_version=1,max_version=1,
           particles=[dict(name='Grain',material='Sand')],restitution={'Sand~Steel':.1,'Sand~Sand':.2})
    validate(spec,a,d)

spin=dict(ids=[4],start_m=[0.,0.,0.],end_m=[1.,0.,0.],rpm=60.,end_s=10.)
feed=dict(name='Feed',material='Sand',center_m=[0.,0.,0.],half_u_m=[.3,0.,0.],half_v_m=[0.,0.,.5],
          velocity_m_s=[0.,-1.,0.],count=100,rate_s=200.)

def test_setup():
    check(dict(rotations=[spin],feeds=[feed],assignments=[dict(ids=[4],material='Steel')]))

@pytest.mark.parametrize('bad',[{},dict(rogue=True),dict(gravity=[0.,float('nan'),0.]),
    dict(assignments=[dict(ids=[4],material='Sand')]),dict(feeds=[dict(feed,count=True)]),
    dict(feeds=[dict(feed,half_u_m=feed['half_v_m'])]),dict(feeds=[dict(feed,center_m=[2.,0.,0.])]),
    dict(feeds=[dict(feed,material='Steel')]),dict(feeds=[dict(feed,existing=True)]),
    dict(spheres=[dict(name='Grain2',material='Steel',radius_m=.02)]),
    dict(rotations=[dict(spin,ids=[5])]),dict(rotations=[dict(spin,ids=[4,4])]),
    dict(rotations=[dict(spin,ids=[True])]),dict(rotations=[dict(spin,existing='wrong')]),
    dict(rotations=[dict(spin,end_m=[0.,0.,0.])]),dict(rotations=[dict(spin,start_s=11.)]),
    dict(domain_m=[[0.,0.,0.],[1.,0.,1.]]),dict(rotations=[dict(spin,rpm=float('inf'))]),
    dict(contacts=[dict(a='Sand',b='Steel',restitution=.5,static=.1,rolling=.3)])])
def test_reject_setup(bad):
    with pytest.raises(ValueError):check(bad)
def test_history_read_only():
    with pytest.raises(ValueError):check(dict(rotations=[spin]),frames=2)
@pytest.mark.parametrize('ids',[[1,1],[-1],list(range(101))])
def test_track_validation(ids):
    with pytest.raises(ValueError):history.edem_track_particles('unknown',ids)
@pytest.mark.parametrize('wrong',[dict(expected_pid=13),dict(path='C:/Other.dem')])
def test_window_changed(monkeypatch,wrong):
    monkeypatch.setattr(desktop_worker,'windows',lambda _:[dict(hwnd=9,pid=12,title='EDEM Creator - C:/Target.dem',enabled=True)])
    with pytest.raises(ValueError):desktop_worker.main(dict(exe='edem.exe',hwnd=9,action='focus',**wrong))

@pytest.fixture
def delivery_root():
    import tempfile
    with tempfile.TemporaryDirectory(prefix='edem_ascii_') as folder:
        yield Path(folder)

def test_delivery_tamper(tmp_path,monkeypatch,delivery_root):
    src=tmp_path/'模型.dem'
    src.write_bytes(b'test')
    data=tmp_path/'模型_data'
    data.mkdir()
    (data/'0.h5').write_bytes(b'initial')
    monkeypatch.setattr(delivery,'source',lambda _:src)
    monkeypatch.setattr(delivery,'LAB',tmp_path)
    if not str(tmp_path).isascii():
        with pytest.raises(ValueError,match='ASCII'):delivery.edem_publish_copy(str(src))
    monkeypatch.setattr(delivery,'LAB',delivery_root)
    dest=Path(delivery.edem_publish_copy(str(src))['path'])
    assert dest.name=='Model.dem'
    dest.with_suffix('.dfg').write_bytes(b'view')
    assert delivery.checked(dest)==dest
    dest.write_bytes(b'changed')
    with pytest.raises(ValueError):delivery.checked(dest)
    assert src.read_bytes()==b'test'
