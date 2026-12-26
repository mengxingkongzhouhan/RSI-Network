// One synthetic MoE layer. The trace specifies dispatch, not a predicted
// completion time. Each expert releases its reverse flows after computation.
#pragma once
#include "moe-iacc.h"
#include "moe-routing.h"
#include <array>
#include <fstream>
#include <unordered_map>

namespace moe {
using namespace ns3;
using fabric::l0;

struct Expert {
    unsigned computeNs = 0, pending = 0;
    int64_t readyNs = 0, doneNs = 0;
    std::vector<Flow> returns;
};

struct Batch {
    int64_t releaseNs = 0, finishNs = 0;
    std::array<Expert, l0> experts;
    std::vector<Flow> dispatch;
    unsigned sent[2]{}, rx[2]{};
};

struct Transit {
    unsigned batch, dst, via, phase, src, slot;
};

class Replay {
    fabric::Topology net;
    std::vector<Batch> batches;
    std::array<int64_t, l0> freeAt{};
    std::unique_ptr<Control> control;
    std::unique_ptr<Routing> routing;
    std::unordered_map<uint64_t, Transit> packets;
    unsigned sent = 0, rx = 0, hops = 0;

    // Publish integer nanosecond timestamps without releasing a dependency early.
    static int64_t nowNs() { return (Simulator::Now().GetPicoSeconds() + 999) / 1000; }

    void send(Ptr<NetDevice> dev, Ptr<Packet> packet) {
        if (!dev->Send(packet, dev->GetBroadcast(), 0x0800))
            throw std::runtime_error("MoE queue overflow, replay has no retransmission");
        ++hops;
    }

    void emit(unsigned id, unsigned phase, const Flow& f, Ptr<Packet> p) {
        if (!packets.emplace(p->GetUid(), Transit{id, f.dst, f.via, phase, f.src, 2*f.index+phase}).second)
            throw std::runtime_error("duplicate packet ID in flight");
        ++sent;
        ++batches[id].sent[phase];
        send(net.egress(f.src, f.dst, f.via), p);
    }

    void issue(unsigned id, unsigned phase, const Flow& f) {
        if (control) return control->admit(id, phase, f);
        for (unsigned k = 0; k < f.count; ++k)
            emit(id, phase, f, Create<Packet>(activation));
    }

    void combine(unsigned id, unsigned rank) {
        auto& b = batches[id];
        if (routing) routing->assign(id,1,nowNs(),b.experts[rank].returns);
        for (const auto& f : b.experts[rank].returns) issue(id, 1, f);
        // Local assignments require compute but no physical transmission.
        b.finishNs = std::max(b.finishNs, nowNs());
    }

    void compute(unsigned id, unsigned rank) {
        auto& e = batches[id].experts[rank];
        e.readyNs = nowNs();
        if (!e.computeNs) {
            e.doneNs = e.readyNs;
            return;
        }
        // One FIFO compute resource per expert, shared by overlapping batches.
        e.doneNs = std::max(e.readyNs, freeAt[rank]) + e.computeNs;
        freeAt[rank] = e.doneNs;
        Simulator::Schedule(NanoSeconds(e.doneNs) - Simulator::Now(), &Replay::combine, this, id, rank);
    }

    void dispatch(unsigned id) {
        auto& b = batches[id];
        b.finishNs = b.releaseNs;
        if (routing) routing->assign(id,0,nowNs(),b.dispatch);
        for (const auto& f : b.dispatch) issue(id, 0, f);
        for (unsigned i = 0; i < l0; ++i)
            if (!b.experts[i].pending) compute(id, i);
    }

    bool receive(Ptr<NetDevice> dev, Ptr<const Packet> packet, uint16_t, const Address&) {
        auto route = packets.at(packet->GetUid());
        unsigned here = net.index(dev->GetNode());
        if (here >= l0) {
            if (here != l0 + route.via) throw std::runtime_error("wrong L1");
            send(net.node(here)->GetDevice(route.dst), packet->Copy());
            return true;
        }
        if (here != route.dst) throw std::runtime_error("wrong L0");
        if (routing) routing->delivered(route.src,route.dst,route.via,route.slot);
        if (control) control->delivered(packet->GetUid());
        packets.erase(packet->GetUid());
        auto& b = batches[route.batch];
        ++rx;
        ++b.rx[route.phase];
        if (route.phase == 0) {
            if (--b.experts[here].pending == 0) compute(route.batch, here);
        } else {
            b.finishNs = std::max(b.finishNs, nowNs());
        }
        return true;
    }

public:
    Replay(unsigned delayNs, iacc::Config cfg, bool external, bool lb) : net(NanoSeconds(delayNs)) {
        if (lb) routing=std::make_unique<Routing>(delayNs);
        if (cfg.enabled)
            control = std::make_unique<Control>(net, freeAt, delayNs, cfg,
                [this](unsigned b,unsigned phase,const Flow& f,Ptr<Packet> p){ emit(b,phase,f,p); },external);
    }

    int run(std::istream& in, unsigned count) {
        batches.resize(count);
        unsigned total = 0, cross = 0;
        for (unsigned i = 0; i < count; ++i) {
            auto& b = batches[i];
            unsigned flows;
            if (!(in >> b.releaseNs >> flows) || b.releaseNs < 0 || b.releaseNs > 1'000'000'000 ||
                flows > l0*l0) return 2;
            for (auto& e : b.experts)
                if (!(in >> e.computeNs) || e.computeNs > 1'000'000'000) return 2;
            for (unsigned j = 0; j < flows; ++j) {
                Flow f;
                if (!(in >> f.src >> f.dst >> f.via >> f.count) || f.src >= l0 || f.dst >= l0 ||
                    f.src == f.dst || f.via >= fabric::l1 || !f.count || f.count > 200000-total)
                    return 2;
                total += f.count;
                auto& e = b.experts[f.dst];
                if (!e.computeNs) return 2;
                e.pending += f.count;
                if (f.src/fabric::groupSize!=f.dst/fabric::groupSize) f.index=cross++;
                e.returns.push_back({f.dst, f.src, f.via, f.count, f.index});
                b.dispatch.push_back(f);
            }
            Simulator::Schedule(NanoSeconds(b.releaseNs), &Replay::dispatch, this, i);
        }
        if (routing) routing->load(in,cross);
        for (unsigned i = 0; i < l0 + fabric::l1; ++i) {
            auto n = net.node(i);
            for (unsigned port = 0; port < n->GetNDevices(); ++port) {
                auto d = DynamicCast<PointToPointNetDevice>(n->GetDevice(port));
                d->SetMtu(9000);
                d->GetQueue()->SetMaxSize(QueueSize("2048p"));
                d->SetReceiveCallback(MakeCallback(&Replay::receive, this));
                if (control) control->attach(d);
            }
        }
        Simulator::Run();
        Simulator::Destroy();
        if (sent != 2*total || sent != rx || !packets.empty()) return 3;
        std::cout << "{\"sent\":" << sent << ",\"rx\":" << rx << ",\"hops\":" << hops;
        if (control) control->report(sent);
        if (routing) routing->report();
        std::cout << ",\"batches\":[";
        for (unsigned i = 0; i < count; ++i) {
            auto& b = batches[i];
            if (b.sent[0] != b.rx[0] || b.sent[1] != b.rx[1] || b.sent[0] != b.sent[1])
                return 3;
            std::cout << (i ? "," : "") << "{\"dispatch_rx\":" << b.rx[0]
                      << ",\"combine_rx\":" << b.rx[1] << ",\"finish_ns\":" << b.finishNs
                      << ",\"expert_times_ns\":[";
            for (unsigned j = 0; j < l0; ++j) {
                auto& e = b.experts[j];
                std::cout << (j ? "," : "") << "[" << e.readyNs << "," << e.doneNs << "]";
            }
            std::cout << "]}";
        }
        std::cout << "]}\n";
        return 0;
    }
};

inline int replay() {
    std::ifstream input("moe.dat");
    unsigned count, delay;
    iacc::Config cfg{};
    bool external=false, lb=false;
    if (!(input >> count)) return 2;
    if (!count) {
        // Optional numeric prefix: fixed point x1000, times in nanoseconds.
        unsigned a,b,r,e,g,t;
        if (!(input >> a)) return 2;
        if (!a) {
            if (!(input >> count)) return 2;
            lb=!count; // 0 0 0 precedes a fixed IACC config and the trace
            external=!lb;
            cfg.enabled=true;
            if (lb && !(input>>a)) return 2;
        }
        if (!external) {
            if (!(input >> b >> r >> e >> g >> t >> count) ||
                a < 1000 || a > 32000 || b < 1000 || b > 32000 || r < 10 || r > 1000 ||
                e < 100 || e > 1000 || g > 100000 || t < 200 || t > 100000) return 2;
            cfg = {true,a/1000.,b/1000.,r/1000.,e/1000.,g*1e-9,t*1e-9};
        }
    }
    if (!(input >> delay) || !count || count > 128 || delay > 1000000) return 2;
    Time::SetResolution(Time::PS);
    return Replay(delay,cfg,external,lb).run(input, count);
}
} // namespace moe
