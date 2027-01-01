// 独立刚体运动采样。每角度计算三角面间距离，不调用 EDEM。
using System;
using System.IO;
using System.Collections.Generic;
using System.Globalization;
struct V {
    public double x,y,z;
    public V(double a,double b,double c){x=a;y=b;z=c;}
    public static V operator +(V u,V v){return new V(u.x+v.x,u.y+v.y,u.z+v.z);}
    public static V operator -(V u,V v){return new V(u.x-v.x,u.y-v.y,u.z-v.z);}
    public static V operator *(V u,double k){return new V(u.x*k,u.y*k,u.z*k);}
    public double Dot(V v){return x*v.x+y*v.y+z*v.z;}
    public V Cross(V v){return new V(y*v.z-z*v.y,z*v.x-x*v.z,x*v.y-y*v.x);}
    public double D2(){return Dot(this);}
    public double Get(int i){return i==0?x:i==1?y:z;}
    public static V Min(V u,V v){return new V(Math.Min(u.x,v.x),Math.Min(u.y,v.y),Math.Min(u.z,v.z));}
    public static V Max(V u,V v){return new V(Math.Max(u.x,v.x),Math.Max(u.y,v.y),Math.Max(u.z,v.z));}
    public override string ToString(){return x.ToString("R")+","+y.ToString("R")+","+z.ToString("R");}
}
class Tri {
    public V[] p=new V[3]; public V lo,hi; public int id;
    public void Box(){lo=V.Min(p[0],V.Min(p[1],p[2]));hi=V.Max(p[0],V.Max(p[1],p[2]));}
}
class Gap {
    static List<Tri> wall=new List<Tri>(),rotor=new List<Tri>();
    static double best;static V point1,point2;static int moving,fixedPart;
    V lo,hi; Gap left,right; int i,j;
    Gap(int a,int b){
        i=a;j=b;lo=wall[a].lo;hi=wall[a].hi;
        for(int k=a+1;k<b;k++){lo=V.Min(lo,wall[k].lo);hi=V.Max(hi,wall[k].hi);}
        if(b-a>6){
            V dim=hi-lo; int axis=dim.x>=dim.y?0:1;if(dim.z>dim.Get(axis))axis=2;
            wall.Sort(a,b-a,Comparer<Tri>.Create((u,v)=>(u.lo+u.hi).Get(axis).CompareTo((v.lo+v.hi).Get(axis))));
            int m=(a+b)/2;left=new Gap(a,m);right=new Gap(m,b);
        }
    }
    static double Sep(double a,double b,double c,double d){double h=Math.Max(0,Math.Max(a-d,c-b));return h*h;}
    static double Bound(Tri t,V a,V b){return Sep(t.lo.x,t.hi.x,a.x,b.x)+Sep(t.lo.y,t.hi.y,a.y,b.y)+Sep(t.lo.z,t.hi.z,a.z,b.z);}
    void Visit(Tri t){
        if(best==0 || Bound(t,lo,hi)>=best)return;
        if(left!=null){
            if(Bound(t,left.lo,left.hi)<Bound(t,right.lo,right.hi)){left.Visit(t);right.Visit(t);}
            else{right.Visit(t);left.Visit(t);}
            return;
        }
        for(int k=i;k<j;k++){
            Tri w=wall[k];if(Bound(t,w.lo,w.hi)>=best)continue;
            double old=best;
            for(int a=0;a<3 && best>0;a++){
                V p=t.p[a],q=t.p[(a+1)%3],r=w.p[a],s=w.p[(a+1)%3];
                Face(p,q,w,false);Face(r,s,t,true);
                for(int b=0;b<3;b++)Edges(p,q,w.p[b],w.p[(b+1)%3]);
            }
            if(best<old){moving=t.id;fixedPart=w.id;}
        }
    }
    static void Record(V a,V b){double d=(a-b).D2();if(d<best){best=d;point1=a;point2=b;}}
    static double Clamp(double a){return Math.Max(0,Math.Min(1,a));}
    static void Edges(V p,V q,V r,V s){
        V u=q-p,v=s-r,w=p-r;double a=u.D2(),b=u.Dot(v),c=v.D2(),d=u.Dot(w),e=v.Dot(w);
        double det=a*c-b*b;
        double m=det>0?Clamp((b*e-c*d)/det):0;
        double n=c>0?(b*m+e)/c:0;
        if(n<0 || c==0){n=0;m=a>0?Clamp(-d/a):0;}
        else if(n>1){n=1;m=a>0?Clamp((b-d)/a):0;}
        Record(p+u*m,r+v*n);
    }
    static bool Inside(V p,Tri t,V normal){
        for(int k=0;k<3;k++)if((t.p[(k+1)%3]-t.p[k]).Cross(p-t.p[k]).Dot(normal)<0)return false;
        return true;
    }
    static void Face(V p,V q,Tri t,bool flip){
        V norm=(t.p[1]-t.p[0]).Cross(t.p[2]-t.p[0]);double nn=norm.D2();
        if(nn==0)return;
        double a=(p-t.p[0]).Dot(norm),b=(q-t.p[0]).Dot(norm);
        if(a*b<=0 && a!=b){
            V z=p+(q-p)*(a/(a-b));if(Inside(z,t,norm)){Record(z,z);return;}
        }
        if(a*a>=best*nn)return;
        V y=p-norm*(a/nn);if(Inside(y,t,norm)){if(flip)Record(y,p);else Record(p,y);}
    }
    static V Read(BinaryReader f){return new V(f.ReadDouble(),f.ReadDouble(),f.ReadDouble());}
    static V Apply(double[] t,V v){
        return new V(t[0]*v.x+t[1]*v.y+t[2]*v.z+t[3],t[4]*v.x+t[5]*v.y+t[6]*v.z+t[7],t[8]*v.x+t[9]*v.y+t[10]*v.z+t[11]);
    }
    static void Main(string[] args){
        CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
        using(var f=new BinaryReader(File.OpenRead(args[0]))){
            V origin=Read(f),axis=Read(f);int count=f.ReadInt32();
            while(f.BaseStream.Position<f.BaseStream.Length){
                int group=f.ReadInt32(),id=f.ReadInt32(),n=f.ReadInt32();
                for(int i=0;i<n;i++){
                    Tri t=new Tri();t.id=id;
                    for(int j=0;j<3;j++)t.p[j]=Read(f);
                    t.Box();(group==1?rotor:wall).Add(t);
                }
            }
            Gap tree=new Gap(0,wall.Count);Tri moved=new Tri();
            if(args.Length==2){
                // 采样时把运动组变换到参照组初始坐标，复用静态树。
                using(var pose=new BinaryReader(File.OpenRead(args[1]))){
                    int n=pose.ReadInt32();
                    for(int i=0;i<count;i++){
                        var a=new Dictionary<int,double[]>();
                        for(int k=0;k<n;k++){
                            int id=pose.ReadInt32();double[] t=new double[12];
                            for(int b=0;b<12;b++)t[b]=pose.ReadDouble();
                            a.Add(id,t);
                        }
                        best=double.PositiveInfinity;
                        foreach(Tri t in rotor){
                            moved.id=t.id;
                            for(int j=0;j<3;j++)moved.p[j]=Apply(a[t.id],t.p[j]);
                            moved.Box();tree.Visit(moved);if(best==0)break;
                        }
                        Console.WriteLine("{0},{1},{2},{3:R},{4},{5}",i,moving,fixedPart,Math.Sqrt(best),point1,point2);
                    }
                }
                return;
            }
            for(int i=0;i<count;i++){
                best=double.PositiveInfinity;double rad=i*2*Math.PI/count,c=Math.Cos(rad),s=Math.Sin(rad);
                foreach(Tri t in rotor){
                    moved.id=t.id;
                    for(int j=0;j<3;j++){
                        V v=t.p[j]-origin;
                        moved.p[j]=origin+v*c+axis.Cross(v)*s+axis*(axis.Dot(v)*(1-c));
                    }
                    moved.Box();tree.Visit(moved);if(best==0)break;
                }
                Console.WriteLine("{0:R},{1},{2},{3:R},{4},{5}",i*360.0/count,moving,fixedPart,Math.Sqrt(best),point1,point2);
            }
        }
    }
}
