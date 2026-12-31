// Injected before the candidate source. Return an index in [0, count).
#pragma once
#include <cstdint>

struct RsiFlow {
    uint32_t node, src, dst;
    uint16_t sport, dport, ingress;
    uint8_t priority;
};

struct RsiPort {
    uint16_t id;
    bool shortest;
    uint64_t queue_bytes;
};

extern "C" uint32_t rsi_select_port(const RsiFlow& flow, const RsiPort* ports, uint32_t count);
