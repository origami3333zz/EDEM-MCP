import h5py,numpy as np,json,csv,sys
from pathlib import Path
p=Path(sys.argv[1])
a=[];tracks=[];axisErr=[];created=[]
for file in sorted((p/'Lab_data').glob('*.h5'),key=lambda v:int(v.stem)):
 with h5py.File(file) as f:
  t=list(f['TimestepData'].values())[-1];s=float(t.attrs['time'])
  speed=[];tot=0
  for n,v in t['ParticleTypes'].items():
   if 'position' not in v:continue
   pos=v['position'][()];vel=v['velocity'][()];ids=v['ids'][()]
   assert len(pos)==len(ids)==v.attrs['size'] and np.isfinite(pos).all() and np.isfinite(vel).all()
   speed.extend(np.linalg.norm(vel,axis=1));tot+=len(ids)
   if p.name.startswith(('03','07')):
    tracks.extend([[s,n,i,*x,*u] for i,x,u in zip(ids,pos,vel)])
   if p.name.startswith(('02','01')) and abs(s-8)<1e-4:np.savez('frame8.npz',pos=pos,vel=vel)
  a.append([s,tot,*([np.mean(speed),min(speed),max(speed)] if speed else ['','',''])])
  axes={'02':[[0,.35800366,1.66]],'07':[[-.33686,.3125,0],[.208,.604,0]]}.get(p.name[:2],[])
  for i,pt in enumerate(axes,1):
   m=t['GeometryGroups/'+str(i)+'/global transform'][()]
   axisErr.append(np.linalg.norm((m@np.r_[pt,1])[:3]-pt))
  for g in t['GeometryGroups'].values():
   for factory in g['Factories'].values():
    if 'creation count' in factory.attrs:created.append(int(factory.attrs['creation count']))
assert len(a)>1 and np.all(np.diff([i[0] for i in a])>0)
assert max(axisErr or [0])<.00001
def save(name,fields,data):
 with open(name+'.csv','w',newline='') as f:
  w=csv.writer(f);w.writerow(fields.split());w.writerows(data)
save('metrics','time_s count mean_m_s min_m_s max_m_s',a)
if tracks:save('tracks','time_s type id x_m y_m z_m vx_m_s vy_m_s vz_m_s',tracks)
report=dict(frames=len(a),first=a[0],last=a[-1],peak_count=max(r[1] for r in a),max_created=max(created or [0]),track_ids=len(set((r[1],r[2]) for r in tracks)),axis_drift_m=max(axisErr) if axisErr else None)
Path('validation.json').write_text(json.dumps(report,indent=2))
print(report)

