// SPDX-License-Identifier: GPL-2.0-only
// Included by ub-routing-process.cc before namespace ns3.
#pragma once
#include "rsi-ub-lb-api.h"
#include "ns3/node-list.h"
#include "ns3/ub-port.h"
#include "ns3/ub-queue-manager.h"
#include "ns3/ub-switch.h"
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <vector>

namespace ns3 {
namespace {
struct RsiRouter {
    decltype(&rsi_select_port) select = nullptr;
    uint64_t calls = 0, multipath = 0, peak = 0;

    RsiRouter() {
        const char* path = std::getenv("RSI_UB_LB_PLUGIN");
        if (!path || !*path) return;
        void* lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
        if (lib) select = reinterpret_cast<decltype(select)>(dlsym(lib, "rsi_select_port"));
        if (!select) {
            std::fprintf(stderr, "UB load balancer failed: %s\n", dlerror());
            std::exit(2);
        }
    }

    ~RsiRouter() {
        if (select)
            std::fprintf(stderr, "RSI_LB %llu %llu %llu\n",
                         (unsigned long long)calls, (unsigned long long)multipath,
                         (unsigned long long)peak);
    }

    int route(uint32_t nodeId, const RoutingKey& key, uint16_t ingress,
              const UbRoutingCandidateView& view, bool& shortest) {
        const auto node = NodeList::GetNode(nodeId);
        const auto sw = node->GetObject<UbSwitch>();
        const auto queues = sw ? sw->GetQueueManager() : nullptr;
        std::vector<RsiPort> ports;
        auto append = [&](auto candidates, bool minimal) {
            for (auto id : candidates) {
                if (id == view.excludedPort) continue;
                uint64_t bytes = 0;
                if (queues) {
                    bytes = queues->GetOutPortBufferUsed(id, key.priority);
                    auto port = DynamicCast<UbPort>(node->GetDevice(id));
                    bytes += port->GetUbQueue()->GetCurrentBytes();
                }
                if (bytes > peak) peak = bytes;
                ports.push_back({id, minimal, bytes});
            }
        };
        append(view.shortest, true);
        append(view.nonShortest, false);
        if (ports.empty()) return -1;

        ++calls;
        if (ports.size() > 1) ++multipath;
        RsiFlow flow{nodeId, key.sip, key.dip, key.sport, key.dport, ingress, key.priority};
        const auto index = select(flow, ports.data(), ports.size());
        if (index >= ports.size()) {
            std::fprintf(stderr, "Invalid rsi_select_port index %u for %zu candidates\n",
                         index, ports.size());
            std::exit(2);
        }
        shortest = ports[index].shortest;
        return ports[index].id;
    }
};
} // namespace
} // namespace ns3
