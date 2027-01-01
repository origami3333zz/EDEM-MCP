import h5py,numpy as np,json,glob
f=h5py.File('Lab_data/0.h5')
g=f['CreatorData/0']
for v in g['GeometryGroups'].values():
 print(v.attrs['name'],len(v['triangle nodes']),list(v['Factories']),list(v['Kinematics']))
 for m in v['Kinematics'].values():print({k:v for k,v in m.attrs.items() if 'velocity' in k or 'point' in k})
print(list(g['ParticleTypes']),g.attrs.get('gravity'))
print(len(glob.glob('Lab_data/*.h5')))

