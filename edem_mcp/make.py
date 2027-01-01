import sys,math
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[2])/'python'))
import os;dll=os.add_dll_directory(str(Path(sys.argv[2])/'bin'));sys.path.insert(0,str(Path(__file__).parent))
from edempy import Deck
import numpy as np,h5py
case=sys.argv[1]
mix=case in ('Mixer','Stir')
twin=case=='Twin'
ramp=case=='Ramp'
d=Deck(str(Path('Lab.dem').resolve()),mode='w')
d.createMaterial('Steel',.25,7e11,7800.,0.,False)
def bulk(n,r,G=1e6,rho=2500.):
 d.createMaterial(n,.3 if twin else .25,G,rho,0.,True)
 d.createInteraction(n,n,.15,.5,.3)
 d.createInteraction(n,'Steel',.15,.5,.2)
 part=n+'Ball'
 d.createMultisphereParticleType(n,part)
 for i in [2,1]:d.deleteSphere(part,i)
 d.setMultisphereSpherePosition(part,0,[0.,0.,0.])
 d.setMultispherePhysicalRadius(part,0,r)
 d.setMultisphereContactRadius(part,0,r)
 if twin:
  d.setMultisphereSpherePosition(part,0,[-.0015,0.,0.])
  for x,y,a in [(-.5,0,1),(.5,.5,.5),(1.5,0,1),(2.5,-.5,1),(3.5,0,1)]:d.addSphere(part,[x*.001,y*.001,0.],a*.001,a*.001)
 d.setAutoCalculateParticleProperties(part,True)
def geom(n,pts,tr,virtual=False):
 d.createGeometry(n,'' if virtual else 'Steel',np.array(pts,float),np.array(tr,np.int32),'Virtual' if virtual else 'Physical')
def quad(n,pts,v=False):geom(n,pts,[[0,1,2],[0,2,3]],v)
def feed(n,mat,x,y,z,a,b,count,rate,vy):
 quad(n,[[x-a,y,z-b],[x-a,y,z+b],[x+a,y,z+b],[x+a,y,z-b]],True)
 d.createFactory(n,n+'Gen',mat,fixed_velocity=[0.,float(vy),0.],total_to_create=count,creation_rate=rate)
def rot(n,p,q,rpm):
 d.createKinematic(n,n+'Spin','Linear Rotation',start_time=0.,end_time=100.,rotation_init_angular_velocity_value=rpm*math.pi/30,rotation_active_poa=[False,True,False],rotation_poa=p,rotation_start_point=p,rotation_end_point=q)
if mix:
 bulk('Sugar',.01)
 f=h5py.File(sys.argv[3],'r')
 g=f['CreatorData/0/GeometryGroups']
 assert len(g)==50
 for n,ids in [('Housing',list(range(22))+[48,49]),('Ribbon',list(range(22,48)))]:
  pts=[];tr=[]
  for i in ids:
   v=g[str(i)];tr.extend(v['triangle nodes'][()]+len(pts));pts.extend(v['coords'][()])
  geom(n,pts,tr)
 if case=='Mixer':feed('Inlet','Sugar',.034,.72,1.66,.68,.34,30000,5000,-1)
 else:
  import json
  src=Path(sys.argv[4])
  with h5py.File(max(src.glob('*.h5'),key=lambda p:int(p.stem))) as hist:
   step=list(hist['TimestepData'].values())[-1]
   a=step['ParticleTypes/0']
   assert abs(step.attrs['time']-10)<.001 and len(a['ids'])==30000
   d.createParticles('SugarBall',a['position'][()],velocities=a['velocity'][()],ang_velocities=a['angular velocity'][()],orientations=a['orientation'][()],scales=a['scale'][()])
  quad('Lid',[[-.73,.69,1.24],[.80,.69,1.24],[.8,.69,2.08],[-.73,.69,2.08]])
  rot('Ribbon',[0.,.35800366,1.66],[1.,.35800366,1.66],60)
 lo=[-.86,-.39,1.1];hi=[1.,.92,2.2]
elif ramp:
 bulk('Large',.012);bulk('Small',.007)
 d.createInteraction('Large','Small',.3,.4,.03)
 quad('Slope',[[-.7,.5,-.25],[-.7,.5,.25],[.9,-.3,.25],[.9,-.3,-.25]])
 for n,z in [('Large',-.05),('Small',.05)]:feed(n+'Feed',n,-.53,.69,z,.055,.042,20,40,-.3)
 lo=[-.8,-.6,-.35];hi=[1.1,.8,.35]
elif twin:
 bulk('Straw',.001,1.e6,100.)
 from twin import shell,blades,axes
 geom('Shell',*shell())
 for n,x,y,r,rpm in axes:
  geom(n,*blades(x,y,r,n))
  rot(n,[x,y,0.],[x,y,-1.],rpm)
 feed('Inlet','Straw',-.34,.01,1.1,.25,1.05,1000,200,10)
 lo=[-.72,-.1,-.05];hi=[.88,.98,2.25]
else:
 bulk('Grain',.012,1e7 if case=='Hopper' else 1e6)
 ring=np.arange(48)*np.pi/24
 pts=[[r*np.cos(a),y,r*np.sin(a)] for y,r in [(0,.05),(.22,.18),(.65,.18)] for a in ring]
 tr=[]
 for i in range(96):
  j=i+1 if i%48!=47 else i-47
  tr.extend([[i,i+48,j],[j,i+48,j+48]])
 geom('Hopper',pts,tr)
 feed('Inlet','Grain',0,.6,0,.11,.11,1200,2000,-1)
 lo=[-.24,-.2,-.24];hi=[.24,.7,.24]
d.setDomainMax(hi);d.setDomainMin(lo);d.setGravity([0.,-9.81,0.])
d.save()





