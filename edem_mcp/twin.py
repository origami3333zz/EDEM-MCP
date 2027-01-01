import math
axes=[('Knife',-.33686,.3125,.246,600),('Paddle',.208,.604,.166,300)]
outline=[(-.65,0.),(-.025,0.),(-.025,.367),(.034,.401),(.35,.395),(.785,.16),(.785,.58),(.39,.824),(-.025,.847),(-.025,.605),(-.46,.605),(-.65,.485)]
def profile(x,y,r,n):
 # 用多边形直边刻画刀片和轴套
 count=6 if n=='Knife' else 4
 pts=[]
 for i in range(count):
  a=2*math.pi*i/count
  for b,l in [(-.36,.048),(-.075,.048),(-.075,r),(.075,r),(.075,.048),(.36,.048)]:
   pts.append((x+l*math.cos(a+b),y+l*math.sin(a+b)))
 return pts
def extrude(poly,skip,cap=False):
 pts=[(x,y,z) for z in [0.,2.2] for x,y in poly];tr=[];m=len(poly)
 for i in range(m):
  if i in skip:continue
  j=(i+1)%m
  tr.extend([[i,j,j+m],[i,j+m,i+m]])
 if cap:
  for z in [0,1]:
   for i in range(m):tr.append([len(pts),i+z*m,(i+1)%m+z*m])
   pts.append(tuple(sum(a[k] for a in poly)/m for k in range(2))+(2.2*z,))
 return pts,tr
def blades(x,y,r,n):return extrude(profile(x,y,r,n),[],True)
def shell():
 pts,tr=extrude(outline,[0,5])
 # 耳切法构造两侧端板
 ids=list(range(len(outline)))
 def cross(a,b,c):
  x,y=outline[a];u,v=outline[b];w,h=outline[c]
  return (u-x)*(h-y)-(v-y)*(w-x)
 while len(ids)>2:
  for j,b in enumerate(ids):
   a=ids[j-1];c=ids[(j+1)%len(ids)]
   if cross(a,b,c)>0 and all(min(cross(a,b,i),cross(b,c,i),cross(c,a,i))<0 for i in ids if i not in [a,b,c]):
    tr.extend([[a,c,b],[a+12,b+12,c+12]]);ids.pop(j);break
  else:raise ValueError('polygon')
 return pts,tr

