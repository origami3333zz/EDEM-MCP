"""封闭转鼓预览回归。只写临时 STEP 和三角网格，无求解。"""
from pathlib import Path
import runpy
import numpy as np
import pytest
from edem_mcp.mesh_worker import repair,measures,step

def shells():
    x=np.vstack([np.zeros((1,3)),np.eye(3)])
    t=np.array([[0,2,1],[0,1,3],[0,3,2],[1,2,3]])
    return np.vstack([x,.5*x+.1]),np.vstack([t,4+t[:,::-1]])

@pytest.mark.parametrize('sign',[1,-1])
def test_A10_A40_nesting(sign):
    x,t=shells()
    ref=(1-.5**3)/6
    v,tri,st=repair(x,t[:,::sign],1e-9,ref)
    assert st['cavity_count']==1 and st['volume_relative_error']<1e-12
    assert measures(v,tri)['signed_volume_m3']==pytest.approx(ref)
    assert measures(v,tri[4:])['signed_volume_m3']<0

@pytest.mark.parametrize('mode',['bad_winding','negative_ref','wrong_volume','two_positive','open'])
def test_A40_invalid(mode):
    x,t=shells()
    ref=(1-.5**3)/6
    if mode=='bad_winding':t[4]=t[4,::-1]
    if mode=='negative_ref':ref=-1
    if mode=='wrong_volume':ref=1
    if mode=='two_positive':t[4:]=t[4:,::-1]
    if mode=='open':t=t[:-1]
    with pytest.raises(ValueError):repair(x,t,1e-9,ref)

def test_A10_A40_A52_drum(tmp_path):
    directory=Path(__file__).resolve().parents[1]/'examples/scene_pack'
    make=runpy.run_path(str(directory/'geometry.py'))['make']
    expected=make('drum',tmp_path)['rotor']['volume_m3']
    opt=dict(size_m=.01,tolerance_m=1e-8,heal_cad=False)
    [(label,xyz,t,ref)]=list(step(tmp_path/'drum.step',opt))
    assert ref==pytest.approx(expected,rel=1e-8)
    v,tri,st=repair(xyz,t,1e-8,ref)
    assert st['components']==2 and st['cavity_count']==1
    assert measures(v,tri)['signed_volume_m3']==pytest.approx(ref,rel=.025)
    with pytest.raises(FileExistsError):make('drum',tmp_path)

def test_A31_A52_config():
    directory=Path(__file__).resolve().parents[1]/'examples/scene_pack'
    module=runpy.run_path(str(directory/'build.py'))
    for key in module['NAMES']:
        roles={} if key=='drum' else dict(fixed=3)
        if key!='hopper':roles.update(rotor=5)
        config=module['config'](key,roles)
        assert len(config['spec']['factories'])==(2 if key=='mixer' else 1)
        assert set(config['spec']['base']['assignments'][0]['ids'])==set(roles.values())
        assert config['scene']['name']==module['NAMES'][key]

