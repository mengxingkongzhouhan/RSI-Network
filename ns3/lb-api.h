#pragma once
#include <vector>
#include <cstdint>

namespace lb {
// All flows in one callback become eligible at the same simulator timestamp.
// Trace randomness is optional. Every flow can choose ANY L1 in [0,7].
struct Demand {
    int src, dst, packets;
    int trace, offset; // original random L1 and independent integer in [1,7]
    int forward;      // dispatch L1 on Combine, -1 on Dispatch
    double draw;      // uniform [0,1), paired with dispatch on Combine
};
struct State {
    int batch, phase; // 0 dispatch, 1 combine
    int hopNs;        // propagation per hop
    int64_t nowNs;
    // Global outstanding data packets assigned at earlier events, including
    // unsent. Decremented on delivery, includes overlapping batches.
    int up[128][8];   // [source][L1]
    int down[128][8]; // [destination][L1]
};
} // namespace lb
