/* Fluent 3D 双精度、瞬态、单计算进程、静态网格。必须预留 6 个独占 UDM。 */
#include "udf.h"
#include "settings.h"
#if !RP_3D || !RP_DOUBLE
#error Requires 3D double precision
#endif
#if !RP_HOST
#include <windows.h>
#include "exchange.h"
static HMODULE lib=NULL;
static int (*arm_fn)(double);
static int (*stage_fn)(EMCell*,int,double,double,double*,int*);
static int (*finish_fn)(double,double*);
static int (*close_fn)(void);
static int state=0,last_step=-1,particles=0,ncells=0;
static double balance=0,staged_time=0;
static void fail_link(int code){
    state=-1;
    Error("EDEM coupling stopped (code %d). Check both clocks before any restart.\n",code);
}
#endif
DEFINE_ON_DEMAND(em_connect){
#if !RP_HOST
    int rc;
#if RP_NODE
    if(compute_node_count!=1){fail_link(101);return;}
#endif
    if(N_UDM<6 || state!=0 || !Data_Valid_P()){fail_link(102);return;}
    lib=LoadLibraryA(ED_DLL);
    if(!lib){fail_link(103);return;}
    arm_fn=(int (*)(double))GetProcAddress(lib,"em_arm");
    stage_fn=(int (*)(EMCell*,int,double,double,double*,int*))GetProcAddress(lib,"em_stage");
    finish_fn=(int (*)(double,double*))GetProcAddress(lib,"em_finish");
    close_fn=(int (*)(void))GetProcAddress(lib,"em_close");
    if(!arm_fn || !stage_fn || !finish_fn || !close_fn){fail_link(104);return;}
    rc=arm_fn(CURRENT_TIME);
    if(rc){fail_link(rc);return;}
    state=1;last_step=-1;Message("EDEM connected; awaiting CFD step.\n");
#endif
}
DEFINE_ADJUST(em_stage_forces,domain){
#if !RP_HOST
    int i=0,rc,k,n=0;
    Thread *t;cell_t c;EMCell *cells;
    if(state==2 && N_TIME==last_step && fabs(CURRENT_TIME-staged_time)<=ED_EPS)return;
    if(state!=1 || N_TIME==last_step || N_UDM<6 || !Data_Valid_P()){fail_link(105);return;}
    thread_loop_c(t,domain){
        if(!FLUID_THREAD_P(t))continue;
        begin_c_loop_int(c,t){++n;}end_c_loop_int(c,t)
    }
    if(n<1){fail_link(106);return;}
    cells=(EMCell*)calloc((size_t)n,sizeof(EMCell));
    if(!cells){fail_link(107);return;}
    thread_loop_c(t,domain){
        if(!FLUID_THREAD_P(t))continue;
        begin_c_loop_int(c,t){
            real x[ND_ND];C_CENTROID(x,c,t);
            for(k=0;k<3;k++)cells[i].x[k]=x[k];
            cells[i].u[0]=C_U(c,t);cells[i].u[1]=C_V(c,t);cells[i].u[2]=C_W(c,t);
            cells[i].rho=C_R(c,t);cells[i].mu=C_MU_L(c,t);cells[i].volume=C_VOLUME(c,t);++i;
        }end_c_loop_int(c,t)
    }
    rc=stage_fn(cells,n,CURRENT_TIME,CURRENT_TIMESTEP,&balance,&particles);
    if(rc){free(cells);fail_link(rc);return;}
    i=0;
    thread_loop_c(t,domain){
        if(!FLUID_THREAD_P(t))continue;
        begin_c_loop_int(c,t){
            for(k=0;k<3;k++){C_UDMI(c,t,k)=cells[i].source[k];C_UDMI(c,t,k+3)=0.;}
            ++i;
        }end_c_loop_int(c,t)
    }
    free(cells);ncells=n;state=2;last_step=N_TIME;staged_time=CURRENT_TIME;
#endif
}
static real em_source(cell_t c,Thread* t,real* dS,int eqn,int k){
    dS[eqn]=0.;
#if !RP_HOST
    if(state!=2 || N_TIME!=last_step){fail_link(108);return 0.;}
    C_UDMI(c,t,k+3)=1.;return C_UDMI(c,t,k);
#else
    return 0.;
#endif
}
DEFINE_SOURCE(em_x,c,t,dS,eqn){return em_source(c,t,dS,eqn,0);}
DEFINE_SOURCE(em_y,c,t,dS,eqn){return em_source(c,t,dS,eqn,1);}
DEFINE_SOURCE(em_z,c,t,dS,eqn){return em_source(c,t,dS,eqn,2);}
DEFINE_EXECUTE_AT_END(em_sync){
#if !RP_HOST
    int n=0,rc;Thread* t;cell_t c;Domain* domain=Get_Domain(1);
    double actual=0;FILE* fp;
    if(state!=2 || !domain || last_step!=N_TIME || fabs(CURRENT_TIME-staged_time)>ED_EPS){fail_link(109);return;}
    thread_loop_c(t,domain){
        if(!FLUID_THREAD_P(t))continue;
        begin_c_loop_int(c,t){
            if(C_UDMI(c,t,3)==1. && C_UDMI(c,t,4)==1. && C_UDMI(c,t,5)==1.)++n;
        }end_c_loop_int(c,t)
    }
    if(n!=ncells){fail_link(110);return;}
    fp=fopen(ED_LOG,"a");
    if(!fp){fail_link(111);return;}
    rc=finish_fn(CURRENT_TIME,&actual);
    if(fprintf(fp,"%d,%.17g,%.17g,%d,%d,%.17g,%d\n",N_TIME,(double)CURRENT_TIME,actual,particles,n,balance,rc)<0){fclose(fp);fail_link(112);return;}
    if(fclose(fp)!=0){fail_link(112);return;}
    if(rc){fail_link(rc);return;}
    state=1;
#endif
}
DEFINE_ON_DEMAND(em_disconnect){
#if !RP_HOST
    if(state==2){fail_link(113);return;}
    if(close_fn)close_fn();
    if(lib)FreeLibrary(lib);
    lib=NULL;close_fn=NULL;state=0;last_step=-1;
#endif
}
