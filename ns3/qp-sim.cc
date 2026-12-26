// EP128 driver for the pinned Alibaba dev/qp build. No CC equations live here.
#include "ns3/rdma-hw.h"
#include "ns3/qbb-channel.h"
#include "ns3/switch-node.h"
#include "ns3/loopback-net-device.h"
#include "ns3/rng-seed-manager.h"
#include "ns3/boolean.h"
#include "ns3/uinteger.h"
#include "ns3/config.h"
#include "qp-adapter.h"
#include <fstream>
#include <map>
#include <vector>
#include <stdexcept>
using namespace ns3;
namespace {
using U = unsigned;
using Ns = uint64_t;
constexpr U N = 128, K = 8, A = 8192, MTU = 2048, PG = 3;
struct Flow { U src, dst, via, count; };
struct Expert {
    Ns work=0, ready=0, done=0;
    U pending=0;
    std::vector<Flow> replies;
};
struct Batch {
    Ns release=0, finish=0;
    U rx[2]={};
    Expert experts[N];
    std::vector<Flow> flows;
};
struct Message { U batch, phase, remaining, count; };
std::vector<Batch> batches;
std::map<Ns, Message> live;
Ptr<Node> hosts[N];
Ptr<RdmaHw> hw[N];
U ports[N][N], serial[N][N], expected[K][N][N];
Ns available[N];
U mode, delay, sent, received, submitted, completed, tx, rx, acks, feedback, marked, cnp,
    down, up, slowed, forwarded, peak;
Ns wire, maxTimelyRtt;
void check(bool ok) { if (!ok) throw std::runtime_error("invalid EP128 replay"); }
Ns now() { return Simulator::Now().GetNanoSeconds(); }
Ipv4Address ip(U id) { return Ipv4Address(0x0b000001u + (id << 8)); }
Ns key(U src, U dst, U port) { return (Ns(src)<<32) | (dst<<16) | port; }
void noop() {}
void ignore(Ptr<RdmaQueuePair>) {}
void finish(Ptr<RdmaQueuePair> qp, uint64_t) {
    check(!live.count(key(qp->m_src,qp->m_dest,qp->sport)));
    ++completed;
    hw[qp->m_dest]->DeleteRxQp(qp->sip.Get(),PG,qp->sport);
    hw[qp->m_src]->QpComplete(qp);
}
void sendFlow(U id, U phase, Flow f) {
    U s=f.src, d=f.dst, via=f.via;
    U port = 8 * (++serial[s][d]) + via;
    check(port <= 65535 && f.count);
    bool cross = s/K != d/K;
    if (cross) expected[via][s][d] += f.count*(A/MTU);
    live.emplace(key(s,d,port), Message{id,phase,A*f.count,f.count});
    ++submitted;
    sent += f.count;
    U hops = cross ? 2 : 1;
    // Propagation plus serialization of one full data frame and an ACK per hop.
    U ih = IntHeader::GetStaticSize();
    U rtt = hops * (2*delay + (MTU+52+ih+25)/50 + (std::max(60u,50+ih)+25)/50);
    hw[s]->AddQueuePair(s,d,id,A*f.count,PG,ip(s),ip(d),port,4791,50*rtt,rtt,
                        MakeCallback(&noop),MakeCallback(&noop));
}
void combine(U id, U rank) {
    auto& b=batches[id];
    b.finish=std::max(b.finish,now());
    for(auto f:b.experts[rank].replies) sendFlow(id,1,f);
}
void compute(U id, U rank) {
    auto& e=batches[id].experts[rank];
    e.ready=now();
    e.done=e.ready;
    if (!e.work) return;
    e.done=std::max(e.ready,available[rank])+e.work;
    available[rank]=e.done;
    Simulator::Schedule(NanoSeconds(e.done-e.ready), &combine,id,rank);
}
void dispatch(U id) {
    auto& b=batches[id];
    b.finish=now();
    for(auto f:b.flows) sendFlow(id,0,f);
    for(U i=0;i<N;i++) if(!b.experts[i].pending) compute(id,i);
}
void connectPair(Ptr<Node> a, Ptr<Node> b) {
    auto channel=CreateObject<QbbChannel>();
    channel->SetAttribute("Delay",TimeValue(NanoSeconds(delay)));
    for(auto node:{a,b}) {
        auto nic=CreateObject<QbbNetDevice>();
        nic->SetAddress(Mac48Address::Allocate());
        nic->SetDataRate(DataRate(400000000000ULL));
        node->AddDevice(nic);
        nic->SetQueue(CreateObject<BEgressQueue>());
        check(nic->Attach(channel));
    }
}
void fabric() {
    IntHeader::mode = mode==3 ? IntHeader::NORMAL : mode==7 ? IntHeader::TS : IntHeader::NONE;
    for(auto& h:hosts) {
        h=CreateObject<Node>();
        h->AddDevice(CreateObject<LoopbackNetDevice>());
    }
    for(U i=0;i<N;i++) for(U j=i+1;j<(i/K+1)*K;j++) {
        ports[i][j]=hosts[i]->GetNDevices();
        ports[j][i]=hosts[j]->GetNDevices();
        connectPair(hosts[i],hosts[j]);
    }
    for(U via=0;via<K;via++) {
        auto sw=CreateObject<SwitchNode>();
        sw->SetAttribute("EcnEnabled",BooleanValue(true));
        sw->SetAttribute("PfcEnabled",BooleanValue(false));
        sw->SetAttribute("CcMode",UintegerValue(mode));
        sw->AddDevice(CreateObject<LoopbackNetDevice>());
        sw->m_mmu->ConfigBufferSize(32*1024*1024);
        for(U i=0;i<N;i++) {
            check(hosts[i]->GetNDevices()==K+via);
            connectPair(hosts[i],sw);
            auto addr=ip(i);
            sw->AddTableEntry(addr,i+1);
            sw->m_mmu->ConfigHdrm(i+1,32000);
            sw->m_mmu->pfc_a_shift[i+1]=3;
            sw->m_mmu->ConfigEcn(i+1,800,3200,0.2);
        }
        sw->m_mmu->ConfigNPort(N);
    }
    for(U i=0;i<N;i++) {
        auto h=hw[i]=CreateObject<RdmaHw>();
        h->SetNode(hosts[i]);
        h->SetAttribute("CcMode",UintegerValue(mode));
        h->SetAttribute("Mtu",UintegerValue(MTU));
        h->SetAttribute("L2AckInterval",UintegerValue(1));
        check(hosts[i]->GetNDevices()==16);
        for(U p=0;p<16;p++) {
            auto nic=DynamicCast<QbbNetDevice>(hosts[i]->GetDevice(p));
            h->m_nic.emplace_back(nic);
            h->m_nic.back().qpGrp=CreateObject<RdmaQueuePairGroup>();
        }
        h->Setup(MakeCallback(&ignore),MakeCallback(&ignore),MakeCallback(&finish));
        for(U j=0;j<N;j++) if(i!=j) {
            auto addr=ip(j);
            if(i/K==j/K) h->AddTableEntry(addr,ports[i][j],false);
            else for(U p=K;p<16;p++) h->AddTableEntry(addr,p,false);
        }
    }
}
}
namespace ns3 {
void RsiReceive(U dst,U sip,U port,U bytes,U ecn,U size) {
    auto k=key((sip>>8)&65535,dst,port);
    auto& m=live.at(k);
    check(bytes==MTU && m.remaining>=bytes);
    rx++; wire+=size; marked+=ecn!=0;
    m.remaining-=bytes;
    if (m.remaining) return;
    auto& b=batches[m.batch];
    b.rx[m.phase]+=m.count;
    received+=m.count;
    if(m.phase) b.finish=std::max(b.finish,now());
    else if(!--b.experts[dst].pending) compute(m.batch,dst);
    live.erase(k);
}
void RsiSwitch(U sw,U in,U out,U queued) {
    check(sw>=N && sw<N+K && in>=1 && in<=N && out>=1 && out<=N);
    check(expected[sw-N][in-1][out-1]-- != 0);
    ++forwarded;
    peak=std::max(peak,queued);
}
void RsiSent(bool slow) { tx++; slowed+=slow; }
void RsiAck(bool last,bool flag,Ns rtt) {
    acks++; feedback+=!last; cnp+=flag;
    if (!last) maxTimelyRtt=std::max(maxTimelyRtt,rtt);
}
void RsiRate(bool decrease) { if(decrease) down++; else up++; }
}
int main() {
    std::ifstream in("/moe.dat");
    U seed,n;
    check((in>>mode>>seed>>n>>delay) && (mode==1 || mode==3 || mode==7) && n && n<=128);
    RngSeedManager::SetSeed(seed);
    if (mode==1 && std::ifstream("/controller").good())
        peer = std::make_unique<cc::Client>();
    fabric();
    batches.resize(n);
    for(U i=0;i<n;i++) {
        auto& b=batches[i];
        U count;
        check((in>>b.release>>count) && count<=N*N);
        for(auto& e:b.experts) in>>e.work;
        b.flows.resize(count);
        for(auto& f:b.flows) {
            check((in>>f.src>>f.dst>>f.via>>f.count) && f.src<N && f.dst<N &&
                  f.via<K && f.src!=f.dst && f.count && f.count<=200000);
            auto& e=b.experts[f.dst];
            e.pending++;
            e.replies.push_back({f.dst,f.src,f.via,f.count});
        }
        Simulator::Schedule(NanoSeconds(b.release), &dispatch,i);
    }
    Simulator::Stop(Seconds(2));
    Simulator::Run();
    std::cerr<<"QP "<<completed<<"/"<<submitted<<" packets "<<tx<<"/"<<rx<<" ACK "<<acks<<std::endl;
    check(live.empty() && completed==submitted && rx==tx && acks==tx && rx*MTU==received*A);
    std::cout<<"{\"sent\":"<<sent<<",\"rx\":"<<received<<",\"hops\":"<<received+forwarded/(A/MTU)
             <<",\"rdma\":{\"mode\":"<<mode<<",\"mtu\":"<<MTU<<",\"qps\":"<<completed
             <<",\"data_packets\":"<<tx<<",\"data_bytes_with_headers\":"<<wire
             <<",\"forwarded\":"<<forwarded<<",\"acks\":"<<acks<<",\"handle_ack\":"<<feedback
             <<",\"ecn\":"<<marked<<",\"cnp_flags\":"<<cnp<<",\"rate_decreases\":"<<down
             <<",\"rate_increases\":"<<up<<",\"packets_below_line_rate\":"<<slowed
             <<",\"timely_max_feedback_rtt_ns\":"<<maxTimelyRtt
             <<",\"peak_queue_bytes\":"<<peak<<"},\"batches\":[";
    for(U i=0;i<n;i++) {
        auto& b=batches[i];
        std::cout<<(i?",":"")<<"{\"dispatch_rx\":"<<b.rx[0]<<",\"combine_rx\":"<<b.rx[1]
                 <<",\"finish_ns\":"<<b.finish<<",\"expert_times_ns\":[";
        for(U j=0;j<N;j++) {
            auto& e=b.experts[j];
            std::cout<<(j?",":"")<<"["<<e.ready<<","<<e.done<<"]";
        }
        std::cout<<"]}";
    }
    std::cout<<"]}"<<std::endl;
    Simulator::Destroy();
}
