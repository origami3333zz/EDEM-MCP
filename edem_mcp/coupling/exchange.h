/* 三维、单相、稀相颗粒。输入 SI。流体动量源与颗粒阻力反向。 */
#ifndef EM_EXCHANGE_H
#define EM_EXCHANGE_H
#include <math.h>
#include <stdlib.h>
#include <stdint.h>
#include <float.h>
typedef struct { double x[3],u[3],rho,mu,volume,source[3]; } EMCell;
typedef struct { double x[3],u[3],volume; } EMParticle;
typedef struct { int id,left,right; } EMNode;
static int em_valid(double x){return x==x && x<=DBL_MAX && x>=-DBL_MAX;}
static int em_tree(EMNode* a, const EMCell* c,int start,int end,int depth){
    if(start>=end)return -1;
    int dim=depth%3,mid=start+(end-start)/2,l=start,r=end-1;
    while(l<r){
        double pivot=c[a[l+(r-l)/2].id].x[dim];
        int i=l,j=r;
        while(i<=j){
            while(i<=r && c[a[i].id].x[dim]<pivot)++i;
            while(j>=l && c[a[j].id].x[dim]>pivot)--j;
            if(i<=j){int id=a[i].id;a[i].id=a[j].id;a[j].id=id;++i;--j;}
        }
        if(mid<=j)r=j;else if(mid>=i)l=i;else break;
    }
    a[mid].left=em_tree(a,c,start,mid,depth+1);
    a[mid].right=em_tree(a,c,mid+1,end,depth+1);
    return mid;
}
static void em_nearest(const EMNode* tree,const EMCell* c,int at,const double* p,int depth,int* best,double* d2){
    if(at<0)return;
    const EMNode* n=tree+at;
    int axis=depth%3,i;double d=0,delta=p[axis]-c[n->id].x[axis];
    for(i=0;i<3;++i){double v=p[i]-c[n->id].x[i];d+=v*v;}
    if(d<*d2 || (d==*d2 && n->id<*best)){*d2=d;*best=n->id;}
    em_nearest(tree,c,delta<=0?n->left:n->right,p,depth+1,best,d2);
    if(delta*delta<=*d2)em_nearest(tree,c,delta<=0?n->right:n->left,p,depth+1,best,d2);
}
/* 返回 0 表示成功，非零须丢弃本次交换。 */
static int em_exchange(EMCell* cells,int nc,const EMParticle* p,int np,double* forces,double distance,double* imbalance){
    int i,k,root,code=0;
    double sum[3]={0,0,0},norm=0;
    if(nc<1 || np<0 || !em_valid(distance) || distance<=0)return 1;
    EMNode* tree=(EMNode*)malloc(sizeof(EMNode)*(size_t)nc);
    if(!tree)return 2;
    for(i=0;i<nc;++i){
        EMCell* c=cells+i;
        tree[i].id=i;
        if(!(c->rho>0 && c->mu>0 && c->volume>0) || !em_valid(c->rho+c->mu+c->volume)){code=3;break;}
        for(k=0;k<3;++k){
            if(!em_valid(c->x[k]) || !em_valid(c->u[k]))code=3;
            c->source[k]=0;
        }
    }
    if(code){free(tree);return code;}
    root=em_tree(tree,cells,0,nc,0);
    for(i=0;i<np;++i){
        int id=-1;double d2=DBL_MAX,d,du[3],v2=0,re,factor;
        if(!em_valid(p[i].volume) || p[i].volume<=0){code=4;break;}
        for(k=0;k<3;++k)if(!em_valid(p[i].x[k])||!em_valid(p[i].u[k]))code=4;
        if(code)break;
        em_nearest(tree,cells,root,p[i].x,0,&id,&d2);
        if(id<0 || d2>distance*distance){code=5;break;}
        EMCell* c=cells+id;
        d=pow(6.*p[i].volume/3.141592653589793,1./3.);
        for(k=0;k<3;++k){du[k]=c->u[k]-p[i].u[k];v2+=du[k]*du[k];}
        re=c->rho*sqrt(v2)*d/c->mu;
        factor=3.*3.141592653589793*c->mu*d*(re<1000.?1.+.15*pow(re,.687):.44*re/24.);
        for(k=0;k<3;++k){
            double f=du[k]*factor;
            if(!em_valid(f)){code=6;break;}
            forces[(size_t)i*3+k]=f;c->source[k]-=f/c->volume;
            sum[k]+=f;norm+=fabs(f);
        }
        if(code)break;
    }
    free(tree);
    if(code)return code;
    for(i=0;i<nc;++i)for(k=0;k<3;++k)sum[k]+=cells[i].source[k]*cells[i].volume;
    *imbalance=(fabs(sum[0])+fabs(sum[1])+fabs(sum[2]))/(norm>0?norm:1.);
    return !em_valid(*imbalance)||*imbalance>1.e-9?7:0;
}
#endif
