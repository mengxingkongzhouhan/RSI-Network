// Shared wire types for the simulator and its separate policy process.
#pragma once
#include <vector>

namespace cc {
struct Port {
    double stamp = -1, measured = 0, queued = 0;
};
struct Demand {
    int id, group, consumer, link, second, unsent, outstanding, src, dst;
    double ready, limit, rate, admitted;
};
struct Snapshot {
    double now, capacity;
    int packetBits;
    std::vector<Port> ports;
    std::vector<Demand> flows;
};
struct Grant {
    double rate = 0, firstCredit = 0;
};
struct Decision {
    double refresh = 1e-6;
    int combineDelayNs = 500;
    std::vector<Grant> grants;
};
struct Header {
    double now, capacity;
    int packetBits;
    unsigned ports, flows;
};
} // namespace cc
