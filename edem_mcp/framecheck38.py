"""通过 HDF5 独立检查 CLI 写出的实际帧。"""
import h5py,json,sys,math
from pathlib import Path
end,interval,dt=map(float,sys.argv[1:])
times=[]
for file in sorted(Path('Lab_data').glob('*.h5'),key=lambda p:int(p.stem)):
    with h5py.File(file,'r') as h:
        for step in h['TimestepData'].values():
            t=float(step.attrs['time'])
            if not math.isfinite(t) or (times and t<=times[-1]):raise ValueError('non-monotone time')
            times.append(t)
            particles=sum(int(v.attrs['size']) for v in step['ParticleTypes'].values())
if len(times)<2 or times[-1]+dt*1.01<math.floor(end/interval+1e-8)*interval:
    raise ValueError('incomplete output')
print(json.dumps(dict(frames=len(times),end_s=times[-1],particles=particles)))
