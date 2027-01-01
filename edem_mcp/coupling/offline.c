/* 仅校验交换数学，不连接 EDEM，也不推进时间。 */
#include "exchange.h"
__declspec(dllexport) int replay_exchange(EMCell* cells,int nc,const EMParticle* particles,int n,double* f,double max_dist,double* err){
    return em_exchange(cells,nc,particles,n,f,max_dist,err);
}
