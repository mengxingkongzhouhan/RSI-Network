// Closed-loop packet experiment. Forward traffic uses ns-3 devices and queues;
// feedback is an event delayed by one reverse propagation time, not RDMA.
#pragma once
#include "iacc.h"
#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-module.h"
#include <iomanip>
#include <iostream>
#include <string>

namespace iacc {
using namespace ns3;

struct Sender {
    EventId event;
    double rate = 0, debt = 0, last = 0;
    double previousAck = -1, stamp = 0;
    uint64_t counter = 0;
};

struct Sample {
    int id;
    double stamp = 0, queued = 0;
    uint64_t counter = 0;
};

class Experiment {
    Config cfg;
    Links capacity, delay, minBudget;
    std::array<Ptr<PointToPointNetDevice>, 2> devices;
    std::array<uint64_t, 2> transmitted{};
    std::array<Observation, 2> observed;
    std::map<int, double> ready, finish;
    std::map<uint64_t, Sample> packets;
    std::vector<Qp> qps;
    std::vector<Sender> senders;
    Allocator controller;
    std::vector<double> initial;
    double refreshed = -1;
    int sent = 0, received = 0, acks = 0, updates = 0, samples = 0;

    // Debt in wire bits, integrated at the OLD rate before rescheduling.
    // Repeated ACKs must not keep pushing a slow QP's next send into the future.
    void pace(int i, double rate) {
        Sender& s = senders[i];
        double now = Simulator::Now().GetSeconds();
        s.debt = std::max(0.0, s.debt - s.rate * (now - s.last));
        s.last = now;
        s.rate = rate;
        s.event.Cancel();
        auto wait = NanoSeconds(int64_t(std::ceil(1e9 * s.debt / s.rate)));
        s.event = Simulator::Schedule(wait, &Experiment::send, this, i);
    }

    void send(int i) {
        Qp& q = qps[i];
        auto p = Create<Packet>(payload);
        packets.emplace(p->GetUid(), Sample{i});
        auto dev = devices[q.link];
        if (!dev->Send(p, dev->GetBroadcast(), 0x0800))
            throw std::runtime_error("IACC queue overflow; no retransmission model");
        ++sent;
        ++q.outstanding;
        if (--q.unsent) {
            auto& s = senders[i];
            s.last = Simulator::Now().GetSeconds();
            s.debt = wireBits;
            pace(i, s.rate);
        }
    }

    // Sample the real device queue at serialization, not at packet creation.
    void onTx(Ptr<const Packet> p) {
        Sample& sample = packets.at(p->GetUid());
        int e = qps[sample.id].link;
        sample.stamp = Simulator::Now().GetSeconds();
        sample.queued = 8.0 * devices[e]->GetQueue()->GetNBytes();
        sample.counter = (transmitted[e] += p->GetSize() * 8);
    }

    bool onRx(Ptr<NetDevice>, Ptr<const Packet> p, uint16_t, const Address&) {
        Sample sample = packets.at(p->GetUid());
        packets.erase(p->GetUid());
        const Qp& q = qps[sample.id];
        finish[q.consumer] = Simulator::Now().GetSeconds();
        ++received;
        Simulator::Schedule(Seconds(delay[q.link]), &Experiment::onAck, this, sample);
        return true;
    }

    void onAck(Sample sample) {
        ++acks;
        auto& q = qps[sample.id];
        --q.outstanding;
        auto& s = senders[sample.id];
        int e = q.link;
        double now = Simulator::Now().GetSeconds();
        double horizon = std::max(0.0001, 4 * (2 * delay[e] + wireBits / capacity[e]));
        if (s.previousAck >= 0 && now - s.previousAck <= horizon && sample.stamp > s.stamp) {
            double measured = (sample.counter - s.counter) / (sample.stamp - s.stamp);
            observed[e].update(now, capacity[e], measured, sample.queued, horizon);
            ++samples;
        }
        s.previousAck = now;
        s.stamp = sample.stamp;
        s.counter = sample.counter;

        // Algorithm 3: all flows are admitted at t=0. Between refreshes the
        // installed rate remains valid, so reapplying a cached grant is a no-op.
        if (refreshed >= 0 && now - refreshed < cfg.refresh) return;
        refreshed = now;
        ++updates;
        Links budgets;
        for (int j : {0, 1}) {
            budgets[j] = observed[j].budget(now, capacity[j], cfg.eta);
            minBudget[j] = std::min(minBudget[j], budgets[j]);
        }
        auto rates = controller.allocate(now, cfg, budgets, ready, qps);
        if (initial.empty()) initial = rates;
        for (int i = 0; i < int(qps.size()); ++i) {
            if (!qps[i].unsent) continue;
            double target = std::max(1.0, std::min(qps[i].limit, std::floor(rates[i])));
            if (target != senders[i].rate) pace(i, target);
        }
    }

public:
    int run(int argc, char** argv) {
        // Numeric guest protocol, version 0. Reject malformed jobs independently.
        if (argc < 19 || (argc-13)%6 || argc > 13+6*32) return 2;
        auto read = [&](int i, double lo, double hi, bool integer = false) {
            double x = std::stod(argv[i]);
            if (!(x >= lo && x <= hi) || (integer && x != std::floor(x)))
                throw std::invalid_argument("invalid IACC argument");
            return x;
        };
        capacity = {read(2,1,1000)*1e6, read(3,1,1000)*1e6};
        minBudget = capacity;
        delay = {read(4,0,10000)*1e-6, read(5,0,10000)*1e-6};
        cfg = {bool(read(6,0,1,true)), read(7,1,32), read(8,1,32), read(9,.01,1),
               read(10,.01,1), read(11,0,100000)*1e-6, read(12,0,100000)*1e-6};
        std::map<int, int> owners;
        for (int p = 13; p < argc; p += 6) {
            int g = int(read(p,0,9999,true)), id = int(read(p+1,0,9999,true));
            int e = int(read(p+2,0,1,true)), count = int(read(p+3,1,10000,true));
            double r = read(p+4,0,1e6)*1e-6;
            if (owners.count(id) && (owners[id] != g || ready[id] != r)) return 2;
            owners[id] = g;
            ready[id] = r;
            qps.push_back({g, id, e, count, read(p+5,1,capacity[e]/1e6)*1e6});
        }
        NodeContainer nodes;
        nodes.Create(2);
        for (int e : {0, 1}) {
            PointToPointHelper link;
            link.SetDeviceAttribute("DataRate", DataRateValue(DataRate(uint64_t(capacity[e]))));
            link.SetChannelAttribute("Delay", TimeValue(Seconds(delay[e])));
            link.SetQueue("ns3::DropTailQueue", "MaxSize", QueueSizeValue(QueueSize("512p")));
            auto pair = link.Install(nodes);
            devices[e] = DynamicCast<PointToPointNetDevice>(pair.Get(0));
            if (!devices[e]->TraceConnectWithoutContext("PhyTxBegin", MakeCallback(&Experiment::onTx, this)))
                throw std::runtime_error("missing ns-3 Tx trace");
            pair.Get(1)->SetReceiveCallback(MakeCallback(&Experiment::onRx, this));
        }
        senders.resize(qps.size());
        for (int i = 0; i < int(qps.size()); ++i) pace(i, qps[i].limit);
        Simulator::Run();
        Simulator::Destroy();
        if (received != sent || acks != sent || !packets.empty() || finish.size() != ready.size())
            return 3;
        std::cout << std::setprecision(12) << "{\"sent\":" << sent << ",\"rx\":" << received
                  << ",\"acks\":" << acks << ",\"refreshes\":" << updates
                  << ",\"samples\":" << samples << ",\"min_budget_mbps\":["
                  << minBudget[0]/1e6 << "," << minBudget[1]/1e6 << "]"
                  << ",\"first_targets_mbps\":[";
        for (size_t i=0; i<initial.size(); ++i)
            std::cout << (i ? "," : "") << initial[i]/1e6;
        std::cout << "],\"finish_us\":{";
        bool first = true;
        for (auto [id, t] : finish) {
            std::cout << (first ? "" : ",") << "\"" << id << "\":" << t*1e6;
            first = false;
        }
        std::cout << "}}\n";
        return 0;
    }
};
} // namespace iacc
