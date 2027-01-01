// EDEM 2024 Coupling Interface v4。仅由显式启用的 Fluent 回调调用。
#include <cmath>
#include <memory>
#include <vector>
#include <algorithm>
#include "IEDEMCoupling.h"
#include "exchange.h"
#include "settings.h"
using Client=NApiEDEM::IEDEMCoupling;
static std::unique_ptr<Client> client;
static std::vector<double> force,torque;
static std::vector<int> ids;
static double clock_s=0.0;
static int phase=0;
static bool same(double a,double b){return std::isfinite(a)&&std::isfinite(b)&&std::abs(a-b)<=ED_EPS;}
#define EXPOSE extern "C" __declspec(dllexport) int
EXPOSE em_close(){
    try {
        if(client)client->disconnectCoupling();
        client.reset();force.clear();torque.clear();ids.clear();phase=0;
        return 0;
    }catch(...){phase=-1;return 90;}
}
EXPOSE em_arm(double current){
    if(phase!=0 || !same(current,ED_START))return 10;
    phase=-1;
    try{
        client.reset(new Client);
        NApi::CCouplingFeatureFlags flags;
        flags.enableFeature(NApi::CCouplingFeatureFlags::EFlags::eGetParticleData);
        flags.enableFeature(NApi::CCouplingFeatureFlags::EFlags::eSetParticleForces);
        client->disableConnectionMsgs();
        if(!client->initialiseCoupling() || !client->connectCoupling(&flags,false,"127.0.0.1"))return 11;
        double step=0;
        if(!client->getEDEMTime(clock_s) || !client->getEDEMTimeStep(step) ||
           !same(step,ED_DT) || !same(clock_s,current))return 12;
        phase=1;return 0;
    }catch(...){return 91;}
}
EXPOSE em_stage(EMCell* cells,int nc,double next,double dt,double* balance,int* count){
    if(phase!=1)return 20;
    phase=-1;
    try{
        double current=0,step=0;
        if(!same(next,clock_s+CFD_DT) || !same(dt,CFD_DT) || next>ED_END+ED_EPS ||
           !client->getEDEMTime(current) || !same(current,clock_s) ||
           !client->getEDEMTimeStep(step) || !same(step,ED_DT))return 21;
        int n=client->getNumParticles();
        if(n<0 || n>10000000)return 22;
        std::vector<NApiCfd::CDiscreteElement> raw(n);
        if(n && !client->getParticleData(raw.data()))return 23;
        std::vector<EMParticle> p(n);
        ids.resize(n);force.resize(size_t(3)*n);torque.assign(force.size(),0.);
        for(int i=0;i<n;++i){
            auto x=raw[i].getPosition(),v=raw[i].getVelocity();
            ids[i]=raw[i].getElemID();
            p[i]={{x.x(),x.y(),x.z()},{v.x(),v.y(),v.z()},raw[i].getVolume()};
        }
        int rc=em_exchange(cells,nc,p.data(),n,force.data(),ED_DISTANCE,balance);
        if(rc)return 30+rc;
        *count=n;phase=2;return 0;
    }catch(...){return 92;}
}
EXPOSE em_finish(double next,double* actual){
    if(phase!=2)return 40;
    phase=-1;
    try{
        double current=0;
        if(!same(next,clock_s+CFD_DT) || !client->getEDEMTime(current) || !same(current,clock_s))return 41;
        int n=client->getNumParticles();
        if(n<0 || size_t(n)!=ids.size())return 42;
        if(n){
            std::vector<int> check(n);int cap=n;
            if(!client->getParticleElementIDs(check.data(),cap) || cap!=n || check!=ids)return 43;
            if(!client->setForceAndTorque(n,force.data(),torque.data()))return 44;
        }
        if(!client->simulate((int)ED_SUBSTEPS) || !client->getEDEMTime(*actual) || !same(*actual,next))return 45;
        clock_s=*actual;phase=1;return 0;
    }catch(...){return 93;}
}
