"""Offline analytic fixtures only. Never saved to a .dem."""
import numpy as np,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from edem_mcp import worker38 as w
w.np=np
class Triangle:
    def getTriangleNodes(self):return [[0,1,2]]
    def getCoords(self):return [[1,0,0],[1,1,0],[1,-1,1]]
    def getCoM(self):return [0,0,1/3]
f=np.array([[0.,2.,0.]])
t=np.array([[0.,0.,.5]])
assert np.allclose(w.total_torque(f,t,Triangle()),[0,0,2.5])
try:w.total_torque(f,t*np.nan,Triangle())
except ValueError:pass
else:raise AssertionError('NaN must not pass')
class Part:
    def getNumParticles(self):return 2
    def getVelocities(self):return [[3,4,0],[0,0,1]]
class Snap:
    particleNames=['one','two']
    particle={0:Part(),1:Part(),'0':Part(),'one':Part()}
class Fixture:
    timestepValues=[0.,.1,.2,.3,.4]
    timestep=[Snap()]*5
    numTimesteps=5
    def __init__(self,*a,**kw):pass
    def __enter__(self):return self
    def __exit__(self,*a):pass
    @staticmethod
    def getFileVersion(p):return 1
w.Version=w.Deck=Fixture
r=w.series('simulated',.1,.4,2,None,None,False)
assert [v['time_s'] for v in r['rows']]==[.1,.3]
assert all(v['particle_count']==4 and v['mean_speed_m_s']==3 for v in r['rows'])

# Synthetic metadata only. Never load EDEM projects in this fixture.
import h5py,tempfile
w.h5py=h5py
with tempfile.TemporaryDirectory() as temp:
    base=Path(temp)/'test.dem'
    with h5py.File(base,'w') as file:
        a=file.create_dataset('indices',data=np.array(list(b'-.-/../0/1001213'),dtype=np.uint8))
        flags=set()
        w.metadata_refs(a,flags)
        assert not flags
        a.attrs['export_file']=r'D:\source\out.csv'
        w.metadata_refs(a,flags)
        assert flags
        file['link']=h5py.ExternalLink('untrusted.h5','/')
    try:w.guard(base)
    except ValueError as e:assert 'linked' in str(e)
    else:raise AssertionError('external HDF5 link')


print(json.dumps(dict(simulated=True,metadata_and_links='PASS',torque_shift='PASS',missing_torque='PASS',window_and_stride='PASS',alias_count='PASS')))


