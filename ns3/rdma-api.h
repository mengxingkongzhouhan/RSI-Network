#pragma once
#include <cstdint>
namespace rdma {
struct Event {
    uint64_t now_ns, rate_bps, max_bps, min_bps, base_rtt_ns, sent_bytes, acked_bytes;
    int kind; // 0 start, 1 non-final ACK, 2..4 timer 0..2
    bool cnp;
};
struct Action {
    double rate_bps;
    int64_t timers[3]{}; // 0 keep, -1 cancel, positive delay in ns (one shot)
};
struct Request { uint64_t id; Event event; };
}
