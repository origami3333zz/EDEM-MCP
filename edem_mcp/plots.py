from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import matplotlib as mpl
mpl.use('Agg')
import numpy as np,matplotlib.pyplot as plt
from matplotlib import font_manager
font_manager.fontManager.addfont('C:/Windows/Fonts/msyh.ttc')
plt.rcParams.update({'font.family':'Microsoft YaHei','font.size':11,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#b9c9d5','axes.labelcolor':'#324e60','text.color':'#193647','xtick.color':'#526a76','ytick.color':'#526a76','axes.unicode_minus':False})
def fig(w,h):return plt.figure(figsize=(w,h),layout='constrained')
def save(f,k):
 f.savefig(k+'.png',dpi=155,bbox_inches='tight');plt.close(f)
def lines(ax,t,y,n):
 ax.plot(t,y,color='#167b88',lw=2);ax.set(xlabel='时间 (s)',ylabel=n);ax.grid(axis='y',alpha=.2)
def motion(folder):
 q=np.genfromtxt(folder+'/tracks.csv',delimiter=',',skip_header=1)
 f=fig(11,5.7);a=f.subplots();isTwin=folder.startswith('07')
 if isTwin:
  from twin import outline,axes
  a.plot(*zip(*(outline+[outline[0]])),c='#8197a4')
  for n,x,y,r,rpm in axes:a.add_patch(plt.Circle((x,y),r,ls='--',color='#5a8795',fill=False))
 else:a.plot([-.7,.9],[.5,-.3],color='#9daab5',lw=5,zorder=0)
 for j in np.unique(q[:,1]):
  g=q[q[:,1]==j];ids=np.unique(g[:,2]);label='大球  24 mm' if not j else '小球  14 mm'
  for k,i in enumerate(ids[:80]):
   b=g[g[:,2]==i];a.plot(b[:,3],b[:,4],color=['#008769','#e57d31'][int(j)],lw=.9,alpha=.36 if not isTwin else .22,label=('前 80 条轨迹' if isTwin else label) if k==0 else None)
 a.set_aspect('equal');a.legend(frameon=False);a.set(xlabel='X (m)',ylabel='Y (m)');a.set_title('双转子抛料  /  XY 投影' if isTwin else '斜坡落料  /  两种粒径的全时段轨迹',loc='left',pad=14)
 save(f,folder+'/paths')
if sys.argv[1]=='twin':
 motion('07_Twin');sys.exit()
motion('03_Slope')
f=fig(11,4.4);a,b=f.subplots(1,2)
for ax,k,label in zip([a,b],['01_Fill','02_Stir'],['装料','搅拌']):
 v=np.genfromtxt(k+'/metrics.csv',delimiter=',',skip_header=1)
 lines(ax,v[:,0],v[:,2],'平均速率 (m/s)');ax.set_title(label+'阶段',loc='left')
save(f,'speed')
q=np.load('02_Stir/frame8.npz');pos=q['pos'];vel=q['vel']
f=fig(11,4.2);a=f.subplots()
sel=np.abs(pos[:,2]-1.66)<.023
sc=a.scatter(pos[sel,0],pos[sel,1],s=13,c=np.linalg.norm(vel[sel],axis=1),cmap='turbo',vmin=0,vmax=1.6)
a.quiver(pos[sel,0][::9],pos[sel,1][::9],vel[sel,0][::9],vel[sel,1][::9],color='#132f44',scale=34,width=.0016)
f.colorbar(sc,ax=a,label='速率 (m/s)',shrink=.8,extend='max')
a.set_title('搅拌第 8 秒  /  中部颗粒速率与方向',loc='left');a.set_aspect('equal');a.set(xlabel='X (m)',ylabel='Y (m)')
save(f,'velocity')
f=fig(10,9);axs=f.subplots(3,1)
# 以每球内部等体积采样点近似球体落入各格的体积
u=(np.arange(10)+.5)/10*2-1
xyz=np.stack(np.meshgrid(u,u,u),-1).reshape(-1,3)
xyz=xyz[np.linalg.norm(xyz,axis=1)<1]*.01
vol=4*np.pi*.01**3/3
for h,a in zip([.05,.20,.35],axs):
 y=.09800366+h
 cand=pos[np.abs(pos[:,1]-y)<.035]
 hist=np.zeros((16,30))
 for start in range(0,len(cand),256):
  cloud=(cand[start:start+256,None,:]+xyz).reshape(-1,3)
  cut=cloud[np.abs(cloud[:,1]-y)<.025]
  hist+=np.histogram2d(cut[:,2],cut[:,0],bins=(16,30),range=((1.26,2.06),(-.716,.784)))[0]
 phi=hist*vol/len(xyz)/.05**3
 np.savetxt('02_Stir/solid_%02dcm.csv'%round(h*100),phi,delimiter=',')
 sc=a.imshow(phi,extent=[-.716,.784,1.26,2.06],origin='lower',aspect='auto',cmap='turbo',vmin=0,vmax=1,interpolation='nearest')
 a.set(ylabel='Z (m)');a.set_title('距槽底 %d cm    |    均值 %.3f    峰值 %.3f'%(h*100,phi.mean(),phi.max()),loc='left')
 print(h,phi.mean(),phi.max())
axs[-1].set_xlabel('X (m)');f.colorbar(sc,ax=axs,label='固相体积分数',shrink=.73);f.suptitle('搅拌第 8 秒    /    水平分层    /    50 mm 立方网格',fontsize=15)
save(f,'fraction')

