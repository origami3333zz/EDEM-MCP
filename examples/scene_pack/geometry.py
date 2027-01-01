"""五种小型教学装配。设计长度 mm，仅演示参数，不代表在用设备。"""
import math
from pathlib import Path
import gmsh as g

occ=g.model.occ
def cut(tag,*holes):
    result,_=occ.cut([(3,tag)],[(3,h) for h in holes])
    if len(result)!=1:raise ValueError('切除后主体应保持连通')
    return result[0][1]

def union(tag,*others):
    result,_=occ.fuse([(3,tag)],[(3,i) for i in others])
    if len(result)!=1:raise ValueError('合并后主体应保持连通')
    return result[0][1]

def cyl(r,z,h,x=0,y=0):
    return occ.addCylinder(x,y,z,0,0,h,r)
def hopper():
    # 内半径随高度从 25 增到 115。切除体向上下各多伸 2 mm。
    wall=occ.addCone(0,0,0,0,0,180,30,120)
    return {'fixed':cut(wall,occ.addCone(0,0,-2,0,0,184,24,116))}
def drum():
    shell=occ.addCylinder(-155,0,0,310,0,0,105)
    cavity=occ.addCylinder(-150,0,0,300,0,0,100)
    return {'rotor':cut(shell,cavity)}
def mixer():
    pot=cut(cyl(110,-65,180),cyl(105,-60,180))
    shaft=cyl(10,-45,180)
    rotor=union(shaft,occ.addBox(-94,-6,-42,188,12,22),occ.addBox(-6,-94,-4,12,188,22))
    return {'fixed':pot,'rotor':rotor}
def seeder():
    holes=[cyl(7,-2,10,65*math.cos(i*math.tau/12),65*math.sin(i*math.tau/12)) for i in range(12)]
    disk=cut(cyl(85,0,6),*holes)
    plate=cut(cyl(90,-8,6),cyl(10,-10,10,0,65))
    return {'fixed':plate,'rotor':disk}
def auger():
    # 三圈右旋带，螺距 80。转轴沿 +X，教学工况给负转速向 +X 推料。
    stations=[]
    for i in range(97):
        a=math.tau*i/32
        x=-120+i*80/32
        pts=[occ.addPoint(x+dx,r*math.cos(a),r*math.sin(a)) for dx,r in [(-2,9),(-2,54),(2,54),(2,9)]]
        stations.append(occ.addWire([occ.addLine(j,k) for j,k in zip(pts,pts[1:]+pts[:1])],checkClosed=True))
    ribbon=occ.addThruSections(stations,makeSolid=True,makeRuled=True)
    if len(ribbon)!=1 or ribbon[0][0]!=3:raise ValueError('螺带成型失败')
    rotor=union(occ.addCylinder(-132,0,0,264,0,0,12),ribbon[0][1])
    trough=cut(occ.addBox(-145,-65,-65,265,130,130),occ.addBox(-140,-60,-60,265,120,130))
    return {'fixed':trough,'rotor':rotor}

def make(name,folder):
    path=Path(folder)/(name+'.step')
    if path.exists():raise FileExistsError(path)
    g.initialize([],readConfigFiles=False)
    try:
        g.option.setNumber('General.Terminal',0)
        g.model.add(name)
        parts={'hopper':hopper,'drum':drum,'mixer':mixer,'seeder':seeder,'auger':auger}[name]()
        occ.synchronize()
        if {tag for dim,tag in g.model.getEntities(3)}!=set(parts.values()):raise ValueError('几何数量不符')
        out={}
        for label,i in parts.items():
            bounds=[round(z/1000,5) for z in occ.getBoundingBox(3,i)]
            volume=occ.getMass(3,i)*1e-9
            if volume<=0:raise ValueError('非正体积')
            out[label]=dict(bounds_m=[bounds[:3],bounds[3:]],volume_m3=volume)
        g.write(str(path))
        return out
    finally:g.finalize()

