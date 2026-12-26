// Two parallel, one-way bottlenecks. Open-loop, fixed-rate flows are pinned
// to one device for their full lifetime. No IP stack, TCP or retransmission.
#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-module.h"
#include "iacc-scenario.h"
#include "l0-l1.h"
#include "moe-replay.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <map>
#include <numeric>
#include <random>
#include <stdexcept>
#include <vector>

using namespace ns3;

namespace {
constexpr uint32_t bytes = 1200;
constexpr int64_t windowNs = 300000000;
struct Tx {
    int flow;  // negative for background
    int64_t start;
};
std::map<uint64_t, Tx> inflight;
std::vector<int64_t> delays;
std::vector<uint32_t> delivered;
uint32_t sent = 0, bgSent = 0, bgRx = 0, dropped = 0;

bool Receive(Ptr<NetDevice>, Ptr<const Packet> packet, uint16_t, const Address&) {
    auto it = inflight.find(packet->GetUid());
    if (it == inflight.end()) throw std::runtime_error("unexpected packet");
    auto [flow, start] = it->second;
    inflight.erase(it);
    if (flow < 0) {
        ++bgRx;
    } else {
        ++delivered.at(flow);
        delays.push_back(Simulator::Now().GetNanoSeconds() - start);
    }
    return true;
}

void Send(Ptr<NetDevice> dev, Address dest, int flow) {
    auto p = Create<Packet>(bytes);
    auto id = p->GetUid();
    if (flow < 0) ++bgSent;
    else ++sent;
    inflight.emplace(id, Tx{flow, Simulator::Now().GetNanoSeconds()});
    // PointToPointNetDevice needs a supported PPP protocol number. The
    // destination callback consumes the opaque payload directly.
    if (!dev->Send(p, dest, 0x0800)) {
        ++dropped;
        inflight.erase(id);
    }
}

void Traffic(const NetDeviceContainer& devices, int flow, double mbps, int64_t phase) {
    if (mbps == 0) return;
    const auto step = std::max<int64_t>(1, std::llround(bytes * 8000.0 / mbps));
    for (int64_t t = phase; t < windowNs; t += step)
        Simulator::Schedule(NanoSeconds(t), &Send, devices.Get(0),
                            devices.Get(1)->GetAddress(), flow);
}
} // namespace

int main(int argc, char** argv) {
    if (argc == 2 && std::string(argv[1]) == "-2") {
        int status=moe::replay();
#ifdef RSI_GUEST
        // Replay, Simulator::Destroy and the policy process have finished. Avoid
        // shared-library teardown in the one-shot initramfs after a complete run.
        std::cout.flush();
        std::_Exit(std::cout ? status : 3);
#else
        return status;
#endif
    }
    if (argc == 2 && std::string(argv[1]) == "-1")
        return fabric::Probe().run();
    if (argc > 1 && std::string(argv[1]) == "0")
        return iacc::Experiment().run(argc, argv);
    if (argc != 12) {
        std::cerr << "usage: network-rsi capA capB delayA_us delayB_us bgA bgB offered flows queue_pkts seed weightA\n";
        return 2;
    }
    const double cap[] = {std::stod(argv[1]),std::stod(argv[2])};
    const double delay[] = {std::stod(argv[3]),std::stod(argv[4])};
    const double bg[] = {std::stod(argv[5]),std::stod(argv[6])};
    const double offered = std::stod(argv[7]);
    const int flows = std::stoi(argv[8]), limit = std::stoi(argv[9]);
    std::mt19937 rng(std::stoul(argv[10]));
    const double weight = std::stod(argv[11]);
    if (flows < 1 || flows > 256 || limit < 1 || limit > 1024 ||
        !(offered >= 1 && offered <= 1000 && weight >= 0 && weight <= 1)) return 2;
    NodeContainer nodes;
    nodes.Create(2);
    std::array<NetDeviceContainer, 2> links;
    for (int i = 0; i < 2; ++i) {
        if (!(cap[i] >= 1 && cap[i] <= 1000 && bg[i] >= 0 && bg[i] <= 1000 &&
              delay[i] >= 0 && delay[i] <= 100000)) return 2;
        PointToPointHelper link;
        link.SetDeviceAttribute("DataRate", DataRateValue(DataRate(uint64_t(cap[i]*1e6))));
        link.SetChannelAttribute("Delay", TimeValue(NanoSeconds(std::llround(delay[i]*1000))));
        link.SetQueue("ns3::DropTailQueue", "MaxSize",
                      QueueSizeValue(QueueSize(QueueSizeUnit::PACKETS, limit)));
        links[i] = link.Install(nodes);
        links[i].Get(1)->SetReceiveCallback(MakeCallback(&Receive));
        Traffic(links[i], -1, bg[i], 0);
    }
    delivered.resize(flows);
    int nA = 0;
    for (int f = 0; f < flows; ++f) {
        // Same hash and arrival pattern for every policy evaluated on this seed.
        const double hash = double(rng()) / 4294967296.0;
        const int path = hash < weight ? 0 : 1;
        nA += (path == 0);
        const double interval = bytes * 8000.0 * flows / offered;
        const auto phase = int64_t(double(rng()) / 4294967296.0 * interval);
        Traffic(links[path], f, offered / flows, phase);
    }
    Simulator::Run(); // drain both queues before counting losses
    Simulator::Destroy();
    if (!inflight.empty() || delays.empty() ||
        sent + bgSent != delays.size() + bgRx + dropped) return 3;
    std::sort(delays.begin(), delays.end());
    const auto p99 = delays[(99 * delays.size() + 99) / 100 - 1];
    std::cout << "{\"sent\":" << sent << ",\"rx\":" << delays.size()
              << ",\"background_sent\":" << bgSent << ",\"background_rx\":" << bgRx
              << ",\"queue_drops\":" << dropped << ",\"p99_ns\":" << p99
              << ",\"window_ns\":" << windowNs << ",\"packet_bytes\":" << bytes
              << ",\"flows_a\":" << nA << ",\"flow_rx\":[";
    for (size_t i=0; i<delivered.size(); ++i) std::cout << (i ? "," : "") << delivered[i];
    std::cout << "]}\n";
}
