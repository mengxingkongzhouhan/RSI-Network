// Physical L0/L1 fabric, independent of the two-link rate-control experiment.
#pragma once
#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-module.h"
#include <iostream>
#include <map>
#include <stdexcept>
#include <vector>

namespace fabric {
using namespace ns3;
constexpr unsigned l0 = 128, l1 = 8, groupSize = 8;
constexpr uint64_t portBps = 400'000'000'000ULL;
static_assert(l0 % groupSize == 0);

class Topology {
    NodeContainer nodes;

public:
    explicit Topology(Time propagation = NanoSeconds(0)) {
        nodes.Create(l0 + l1);
        PointToPointHelper link;
        link.SetDeviceAttribute("DataRate", DataRateValue(DataRate(portBps)));
        link.SetChannelAttribute("Delay", TimeValue(propagation));
        // Install each unordered pair once. L0 ports 0..6 follow peer order.
        for (unsigned first = 0; first < l0; first += groupSize)
            for (unsigned a = first; a < first + groupSize; ++a)
                for (unsigned b = a + 1; b < first + groupSize; ++b)
                    link.Install(nodes.Get(a), nodes.Get(b));
        // L0 port 7+s connects to port i of L1 switch s.
        for (unsigned i = 0; i < l0; ++i)
            for (unsigned s = 0; s < l1; ++s)
                link.Install(nodes.Get(i), nodes.Get(l0 + s));
    }

    Ptr<Node> node(unsigned i) const { return nodes.Get(i); }
    unsigned index(Ptr<Node> n) const { return n->GetId() - node(0)->GetId(); }

    // Select a direct mesh edge or an explicit L1 intermediate. No IP stack.
    Ptr<NetDevice> egress(unsigned src, unsigned dst, unsigned via) const {
        if (src >= l0 || dst >= l0 || src == dst || via >= l1)
            throw std::invalid_argument("invalid L0 route");
        if (src / groupSize == dst / groupSize)
            return node(src)->GetDevice(dst % groupSize - (dst > src));
        return node(src)->GetDevice(groupSize - 1 + via);
    }
};

// Exercise every physical port once in each direction. Each L1 forwards a
// permutation (i -> i+8 mod 128), so no probe contends for the same output.
class Probe {
    Topology net;
    struct Route { unsigned dst, via; bool forwarded; };
    std::map<uint64_t, Route> pending;
    unsigned sent = 0, received = 0, transmissions = 0;
    std::vector<std::vector<int>> peers{l0 + l1};

    void transmit(Ptr<NetDevice> dev, Ptr<Packet> packet) {
        if (!dev->Send(packet, dev->GetBroadcast(), 0x0800))
            throw std::runtime_error("fabric probe dropped");
        ++transmissions;
    }

    void start(unsigned src, unsigned dst, unsigned via) {
        auto packet = Create<Packet>(998); // 1000 bytes with PPP, 20 ns at 400 Gb/s
        pending.emplace(packet->GetUid(), Route{dst, via, false});
        ++sent;
        transmit(net.egress(src, dst, via), packet);
    }

    bool receive(Ptr<NetDevice> dev, Ptr<const Packet> packet, uint16_t, const Address&) {
        unsigned here = net.index(dev->GetNode());
        auto channel = dev->GetChannel();
        auto peer = channel->GetDevice(channel->GetDevice(0) == dev ? 1 : 0);
        int& entry = peers.at(here).at(dev->GetIfIndex());
        if (entry != -1) throw std::runtime_error("duplicate port traversal");
        entry = net.index(peer->GetNode());
        Route& r = pending.at(packet->GetUid());
        if (here >= l0) {
            if (here != l0 + r.via || r.forwarded)
                throw std::runtime_error("unexpected intermediate switch");
            r.forwarded = true;
            transmit(net.node(here)->GetDevice(r.dst), packet->Copy());
        } else {
            if (here != r.dst || Simulator::Now() != NanoSeconds(r.forwarded ? 40 : 20))
                throw std::runtime_error("unexpected probe destination or serialization time");
            ++received;
            pending.erase(packet->GetUid());
        }
        return true;
    }

public:
    int run() {
        for (unsigned i = 0; i < l0 + l1; ++i) {
            auto n = net.node(i);
            peers[i].resize(n->GetNDevices(), -1);
            for (unsigned port = 0; port < n->GetNDevices(); ++port) {
                auto dev = n->GetDevice(port);
                DataRateValue rate;
                dev->GetAttribute("DataRate", rate);
                if (rate.Get().GetBitRate() != portBps || dev->GetChannel()->GetNDevices() != 2)
                    throw std::runtime_error("invalid point-to-point port");
                dev->SetReceiveCallback(MakeCallback(&Probe::receive, this));
            }
        }
        for (unsigned src = 0; src < l0; ++src) {
            unsigned first = src / groupSize * groupSize;
            for (unsigned dst = first; dst < first + groupSize; ++dst)
                if (src != dst) start(src, dst, 0);
            for (unsigned s = 0; s < l1; ++s)
                start(src, (src + groupSize) % l0, s);
        }
        Simulator::Run();
        Simulator::Destroy();
        if (!pending.empty() || sent != received) return 3;
        std::cout << "{\"sent\":" << sent << ",\"rx\":" << received
                  << ",\"transmissions\":" << transmissions << ",\"port_bps\":" << portBps
                  << ",\"peers\":[";
        for (size_t i = 0; i < peers.size(); ++i) {
            std::cout << (i ? ",[" : "[");
            for (size_t p = 0; p < peers[i].size(); ++p)
                std::cout << (p ? "," : "") << peers[i][p];
            std::cout << "]";
        }
        std::cout << "]}\n";
        return 0;
    }
};
} // namespace fabric
