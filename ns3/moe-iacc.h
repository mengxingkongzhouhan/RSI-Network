// A QP is one (batch, phase, source, destination) flow. Directed port
// constraints and the allocator are shared with the two-link IACC experiment.
#pragma once
#include "iacc.h"
#include "l0-l1.h"
#include "policy-client.h"
#include <functional>
#include <unordered_map>

namespace moe {
using namespace ns3;
constexpr unsigned activation = 8192;
constexpr unsigned frameBits = 8 * (activation + 2);
constexpr unsigned ports = fabric::l0 * (fabric::groupSize - 1 + 2 * fabric::l1);

inline int edge(Ptr<NetDevice> dev, const fabric::Topology& net) {
    unsigned n = net.index(dev->GetNode());
    constexpr unsigned degree = fabric::groupSize - 1 + fabric::l1;
    return (n < fabric::l0 ? n * degree : (degree + n - fabric::l0) * fabric::l0)
           + dev->GetIfIndex();
}

struct Flow { unsigned src, dst, via, count, index = 0; };

class Control {
    struct Sender {
        iacc::Qp qp;
        Flow flow;
        EventId event;
        double rate = 0, debt = frameBits, last = 0;
        double admitted = 0;
    };
    struct Hop { int link; double stamp, queued; uint64_t counter; };
    struct Sample { unsigned id, count = 0; std::array<Hop,2> hops{}; };
    struct Link {
        iacc::Observation obs;
        cc::Port telemetry;
        uint64_t transmitted = 0, previous = 0;
        double stamp = -1;
    };
    const fabric::Topology& net;
    const std::array<int64_t,fabric::l0>& freeAt;
    iacc::Config cfg;
    iacc::Allocator allocator;
    std::unique_ptr<cc::Client> policy;
    int combineDelayNs = 500;
    std::function<void(unsigned,unsigned,const Flow&,Ptr<Packet>)> emit;
    std::vector<Link> links = std::vector<Link>(ports);
    std::map<unsigned,Sender> active;
    std::unordered_map<uint64_t,Sample> samples;
    unsigned next = 0, updates = 0, acks = 0, observations = 0, twoHop = 0;
    double last = -1;
    unsigned delay;
    EventId admission;

    void pace(unsigned id, Sender& s, double rate) {
        double now = Simulator::Now().GetSeconds();
        s.debt = std::max(0., s.debt - (now-s.last)*s.rate);
        s.last = now;
        s.rate = rate;
        s.event.Cancel();
        auto wait = PicoSeconds(int64_t(std::ceil(1e12 * s.debt / rate)));
        s.event = Simulator::Schedule(wait, &Control::send, this, id);
    }

    void send(unsigned id) {
        auto& s = active.at(id);
        auto packet = Create<Packet>(activation);
        samples.emplace(packet->GetUid(), Sample{id});
        ++s.qp.outstanding;
        emit(s.qp.group/2, s.qp.group%2, s.flow, packet);
        if (--s.qp.unsent) {
            s.debt = frameBits;
            s.last = Simulator::Now().GetSeconds();
            pace(id, s, s.rate);
        }
    }

    void update() {
        admission.Cancel();
        last = Simulator::Now().GetSeconds();
        std::vector<iacc::Qp> qps;
        std::map<int,double> ready;
        bool demand = false;
        qps.reserve(active.size());
        for (const auto& [id,s] : active) {
            qps.push_back(s.qp);
            demand |= s.qp.unsent > 0;
            // Dispatch is gated by preceding work on this expert. Return
            // destinations can consume immediately in this single-layer trace.
            ready[s.qp.consumer] = s.qp.group%2 ? last : freeAt[s.flow.dst]*1e-9;
        }
        if (!demand) return;
        ++updates;
        if (policy) {
            cc::Snapshot state{last,double(fabric::portBps),int(frameBits),{},{}};
            state.ports.reserve(ports);
            for (const auto& l : links) state.ports.push_back(l.telemetry);
            state.flows.reserve(active.size());
            for (const auto& [id,s] : active) {
                const auto& q=s.qp;
                state.flows.push_back({int(id),q.group,q.consumer,q.link,q.second,q.unsent,
                    q.outstanding,int(s.flow.src),int(s.flow.dst),ready.at(q.consumer),
                    q.limit,s.rate,s.admitted});
            }
            auto d=policy->decide(state);
            cfg.refresh=d.refresh;
            combineDelayNs=d.combineDelayNs;
            unsigned i=0;
            for (auto& [id,s] : active) {
                auto grant=d.grants[i++];
                if (s.rate==0) s.debt *= 1-grant.firstCredit;
                double rate=std::floor(grant.rate);
                if (s.qp.unsent && rate!=s.rate) pace(id,s,rate);
            }
            return;
        }
        std::vector<double> cap(ports);
        for (unsigned e=0; e<ports; ++e)
            cap[e] = links[e].obs.budget(last, fabric::portBps, cfg.eta);
        auto rates = allocator.allocate(last, cfg, cap, ready, qps, frameBits);
        unsigned i = 0;
        for (auto& [id,s] : active) {
            double rate = std::max(1., std::floor(rates[i++]));
            if (s.qp.unsent && rate != s.rate) pace(id,s,rate);
        }
    }

    void tx(Ptr<const Packet> p) {
        auto& sample = samples.at(p->GetUid());
        auto& qp = active.at(sample.id).qp;
        int e = sample.count ? qp.second : qp.link;
        auto& l = links.at(e);
        l.transmitted += p->GetSize()*8;
        auto& h = sample.hops.at(sample.count++);
        h = {e, Simulator::Now().GetSeconds(), double(devices[e]->GetQueue()->GetNBytes())*8,
             l.transmitted};
    }

    void ack(Sample sample) {
        ++acks;
        double now = Simulator::Now().GetSeconds();
        for (unsigned j=0; j<sample.count; ++j) {
            auto& h = sample.hops[j];
            auto& l = links.at(h.link);
            // Different reverse paths may reorder observations on a shared port.
            if (h.stamp <= l.stamp) continue;
            if (l.stamp >= 0 && h.stamp-l.stamp <= 0.0001) {
                double measured = (h.counter-l.previous) / (h.stamp-l.stamp);
                l.telemetry = {now, measured, h.queued};
                l.obs.update(now, fabric::portBps, measured, h.queued, 0.0001);
                ++observations;
            }
            l.previous = h.counter;
            l.stamp = h.stamp;
        }
        auto& q = active.at(sample.id).qp;
        if (--q.outstanding == 0 && q.unsent == 0) active.erase(sample.id);
        if (!active.empty() && now-last >= cfg.refresh) update();
    }

    std::array<Ptr<PointToPointNetDevice>,ports> devices;
public:
    Control(const fabric::Topology& n, const std::array<int64_t,fabric::l0>& ready,
            unsigned propagation, iacc::Config config, decltype(emit) callback, bool external)
        : net(n), freeAt(ready), cfg(config), emit(callback), delay(propagation) {
        if (external) policy = std::make_unique<cc::Client>();
    }

    void attach(Ptr<PointToPointNetDevice> dev) {
        devices.at(edge(dev,net)) = dev;
        if (!dev->TraceConnectWithoutContext("PhyTxBegin", MakeCallback(&Control::tx,this)))
            throw std::runtime_error("missing IACC telemetry");
    }

    void admit(unsigned id, unsigned phase, const Flow& f) {
        auto src = net.egress(f.src,f.dst,f.via);
        int g = int(2*id+phase);
        int consumer = int(g*fabric::l0+f.dst);
        iacc::Qp q{g,consumer,edge(src,net),int(f.count),double(fabric::portBps)};
        if (f.src/fabric::groupSize != f.dst/fabric::groupSize) {
            q.second = edge(net.node(fabric::l0+f.via)->GetDevice(f.dst),net);
            ++twoHop;
        }
        auto it=active.emplace(next++,Sender{q,f,EventId()}).first;
        it->second.admitted=Simulator::Now().GetSeconds();
        // Use the last decision's admission delay for newly ready returns.
        if (admission.IsExpired())
            admission = Simulator::Schedule(NanoSeconds(phase ? combineDelayNs : 0), &Control::update, this);
    }

    void delivered(uint64_t uid) {
        auto sample = samples.at(uid);
        samples.erase(uid);
        if (sample.count != (active.at(sample.id).qp.second < 0 ? 1u : 2u))
            throw std::runtime_error("missing IACC hop");
        Simulator::Schedule(NanoSeconds(delay*sample.count), &Control::ack, this, sample);
    }

    void report(unsigned sent) const {
        if (acks != sent || !active.empty() || !samples.empty())
            throw std::runtime_error("IACC did not drain");
        std::cout << ",\"iacc\":{\"acks\":" << acks << ",\"refreshes\":" << updates
                  << ",\"samples\":" << observations << ",\"two_hop_qps\":" << twoHop
                  << ",\"qps\":" << next << "}";
    }
};
} // namespace moe
