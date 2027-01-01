"""存盘单球颗粒的物理半径并集、穿透及能量。仅用明确可解释的惯量。"""
from collections import defaultdict
import math,itertools
import numpy as np
from .core import require

def span(intervals):
    end=-math.inf
    total=0.
    for low,high in sorted(intervals):
        total+=max(0.,high-max(low,end))
        end=max(high,end)
    return total

def image_centers(point,r,low,high,axes):
    # 只构造与主单元相交的镜像。半径必须小于半个周期，禁止同一子球自相交。
    p=np.asarray(point,float).copy()
    shifts=[]
    for i,axis in enumerate('xyz'):
        distances=[0.]
        if axis in axes:
            length=high[i]-low[i]
            require(2*r<length,'直径达到周期长度，需扩大单元')
            p[i]=low[i]+(p[i]-low[i])%length
            if p[i]-r<low[i]:distances.append(length)
            if p[i]+r>high[i]:distances.append(-length)
        shifts.append(distances)
    for offset in itertools.product(*shifts):
        yield p+offset

def local_rotation(q):
    # 本机 EDEMpy 1.5 ParticleType.getRotationMatrix 的 wxyz 顺序。
    require(q is not None and len(q)==4 and abs(math.hypot(*q)-1)<1e-6,'多球缺单位姿态')
    w,x,y,z=np.asarray(q,float)/math.hypot(*q)
    K=np.array([[0.,-z,y],[z,0.,-x],[-y,x,0.]])
    return np.eye(3)+2*(w*K+K@K)

def solid_bounds(spheres,box,resolution,periodic=()):
    require(len(periodic)==len(set(periodic)) and set(periodic)<=set('xyz'),'周期方向无效')
    low,high=np.asarray(box,float)
    require(low.shape==high.shape==(3,) and np.isfinite([low,high]).all() and np.all(high>low),'盒体无效')
    expanded=[]
    for label,point,r in spheres:
        require(np.shape(point)==(3,) and math.isfinite(r) and r>0 and np.isfinite(point).all(),'球体坐标或半径无效')
        for center in image_centers(point,r,low,high,periodic):
            if math.dist(center,np.clip(center,low,high))<r:expanded.append((label,center,r))
        require(len(expanded)<=1500,'子球与镜像数超过单帧预算')
    return _bounds(expanded,box,resolution,periodic)

def _bounds(spheres,box,resolution,periodic):
    """XY 面分格。每格取球心最近点和最远点，沿 Z 合并内外两组线段并裁切。"""
    low,high=np.asarray(box,float)
    lengths=high-low
    require(np.isfinite(lengths).all() and min(lengths)>0 and 4<=resolution<=256,'分辨率或选区无效')
    dx,dy=lengths[:2]/resolution
    cells=defaultdict(list);balls=[];work=0
    for name,center,r in spheres:
        c=np.asarray(center,float)
        require(math.isfinite(r) and r>0 and np.isfinite(c).all(),'球体坐标或半径无效')
        if math.dist(c,np.clip(c,low,high))>=r:continue
        balls.append((name,c,r))
        x,y,z=c
        def grid(axis,step):
            a=(c[axis]-low[axis])/step
            return range(max(0,math.floor(a-r/step)), min(resolution,math.floor(a+r/step)+1))
        xs=grid(0,dx);ys=grid(1,dy)
        work+=len(xs)*len(ys)
        require(work<=600000,'相交网格超过预算，请缩小区域或降低分辨率')
        for i in xs:
            ax=abs(low[0]+(i+.5)*dx-x)
            for j in ys:
                ay=abs(low[1]+(j+.5)*dy-y)
                near=max(0.,ax-.5*dx)**2+max(0.,ay-.5*dy)**2
                far=(ax+.5*dx)**2+(ay+.5*dy)**2
                if near<r*r:cells[(i,j)].append((z,r*r-near,r*r-far))
    def estimate(index):
        return math.fsum(span((max(low[2],v[0]-math.sqrt(v[index])),min(high[2],v[0]+math.sqrt(v[index])))
                                  for v in group if v[index]>0) for group in cells.values())/(lengths[2]*resolution**2)
    lower=estimate(2);upper=estimate(1)
    require(-1e-12<=lower<=upper+1e-12<=1.00000001,'填充体积分数异常')
    pairs=set();borderline=set();peak=0.;example=None
    key=lambda name:tuple(name) if isinstance(name,list) else name
    require(len(balls)<=1500,'球对超过单帧预算')
    image_tol=[(i,8*max(math.ulp(low[i]),math.ulp(high[i]),math.ulp(lengths[i])))
               for i,axis in enumerate('xyz') if axis in periodic]
    for (name,p,r),(other,q,s) in itertools.combinations(balls,2):
        if key(name)==key(other):continue
        # Images tangent to a box face have zero volume and are absent
        # from balls. Use minimum-image separation for the pair audit.
        wrap_error=0.
        if image_tol:
            diff=p-q
            for i,err in image_tol:
                if abs(diff[i])>lengths[i]*.5:
                    diff[i]=math.remainder(diff[i],lengths[i])
                    wrap_error=max(wrap_error,err)
            distance=math.hypot(*diff)
        else:
            distance=math.dist(p,q)
        depth=r+s-distance
        require(math.isfinite(depth),'球对距离或半径和超出数值范围')
        # Keep near-tangencies separate from confirmed penetration. Account
        # for roundoff when periodic images are shifted into the box.
        tolerance=max(wrap_error,8*max(math.ulp(r+s),math.ulp(distance)))
        for i,err in image_tol:
            if p[i]!=q[i] and (min(p[i],q[i])<low[i] or max(p[i],q[i])>=high[i]):
                tolerance=max(tolerance,err)
        if abs(depth)<=tolerance:
            pair=frozenset((key(name),key(other)))
            if pair not in pairs:borderline.add(pair)
        elif depth>0:
            pair=frozenset((key(name),key(other)))
            pairs.add(pair)
            borderline.discard(pair)
            if depth>peak:peak=depth;example=[name,other]
    return dict(fraction_min=max(0.,min(1.,lower)),fraction_max=max(0.,min(1.,upper)),uncertainty_span=max(0.,upper-lower),
                intersecting_particles=len({key(v[0]) for v in balls}),sub_spheres_with_images=len(balls),periodic_axes=sorted(periodic),overlapping_pairs=len(pairs),peak_overlap_m=peak,peak_pair=example,
                borderline_pairs=len(borderline),resolution=resolution,
                scope='并集裁切到盒内。球对取与盒相交的整球，按粒型与 ID 去重，不计颗粒内部重叠。相切或舍入误差范围内单列 borderline_pairs。周期仅按显式选择的盒体周期化。')

def stored_properties(particles,snapshot,reference,box,resolution,periodic=()):
    spheres=[];rot=[];pot=[];reasons=set();complete=True;orbit=[];spin=[]
    g=snapshot['gravity']
    for r in particles:
        label=r['type']
        shape=snapshot['shapes'].get(label,{})
        scale=r['scale'];mass=r['mass'];pos=r['position']
        if pos is not None and mass is not None and reference is not None:
            pot.append(-mass*math.fsum(y*(x-z) for x,y,z in zip(pos,g,reference,strict=True)))
        parts=shape.get('spheres',[])
        if reference is not None and pos is not None and mass and r.get('velocity') is not None:
            orbit.append(np.cross(np.subtract(pos,reference),np.asarray(r['velocity'])*mass))
        if not parts or shape.get('particle type')!=0 or not scale or scale<=0 or pos is None:
            reasons.add(label+' 非球簇或缺位置、缩放')
            complete=False
            continue
        single=len(parts)==1 and not any(parts[0]['center_m'])
        if resolution:
            try:
                R=np.eye(3) if single else local_rotation(r.get('orientation'))
            except ValueError:
                complete=False;reasons.add(label+' 缺可靠姿态');continue
            require(len(spheres)+len(parts)<=50000,'单帧子球数量超限')
            for part in parts:
                center=pos+R@np.asarray(part['center_m'])*scale
                spheres.append(([label,r['id']],center,part['radius_m']*scale))
        if not single:
            reasons.add(label+' 多球主惯量轴未经验证，未计自转能与自转角动量')
            continue
        inertia=shape.get('raw inertia') or []
        if r['omega'] is not None and len(inertia)==3 and min(inertia)>0 and math.isclose(min(inertia),max(inertia),rel_tol=1e-10) and mass and math.isclose(shape['raw mass']*scale**3,mass,rel_tol=1e-6):
            spin.append(np.asarray(r['omega'])*inertia[0]*scale**5)
            rot.append(.5*inertia[0]*scale**5*math.fsum(w*w for w in r['omega']))
        else:reasons.add(label+' 缺角速度、各向同性惯量或质量缩放对照')
    res={}
    if resolution:
        res['clipped_union']=solid_bounds(spheres,box,resolution,periodic) if complete else None
    if reference is not None:
        def total(v):
            return [math.fsum(a[i] for a in v) for i in range(3)] if len(v)==len(particles) else None
        res['orbital_kg_m2_s']=total(orbit)
        res['spin_kg_m2_s']=total(spin)
        res['angular_momentum_kg_m2_s']=total([x+y for x,y in zip(orbit,spin)])
        res['rotational_J']=math.fsum(rot) if len(rot)==len(particles) else None
        res['potential_J']=math.fsum(pot) if len(pot)==len(particles) else None
        if len(pot)!=len(particles):reasons.add('势能缺质量或位置')
    res['limitations']=sorted(reasons)
    return res

