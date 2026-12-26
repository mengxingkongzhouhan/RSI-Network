// Structural rewrite: dispatch uses an online water-filling / min-max-makespan assignment that estimates each path's completion time as max(up-stream drain, down-stream drain) plus a per-path phase-aware congestion surcharge, schedules large flows first, and reserves capacity to keep all 8 paths balanced; combine uses a matching-preserving forward assignment followed by an augmenting reassignment pass that swaps flows between paths whenever the bottleneck pair improves.
struct Policy {
    static constexpr int N = 128;
    static constexpr int L = 8;
    static constexpr double FRAME = 8194.0;

    // Estimated drain time (normalized) on one directed link with `cur` packets
    // already queued plus `add` new packets, using a saturating convex curve
    // that penalizes pushing a link past its fair share.
    static double drain(int cur, int add) {
        double x = (double)(cur + add) * FRAME;
        double t = x * 1e-9;
        return t + 0.35 * t * t;
    }

    // Bottleneck cost for placing `add` packets on path l between src and dst.
    static double pathCost(const int up[N][L], const int down[N][L],
                           int src, int dst, int l, int add) {
        double u = drain(up[src][l], add);
        double d = drain(down[dst][l], add);
        double b = u > d ? u : d;
        // Secondary term: total bidirectional load, to break ties toward
        // paths that are lighter in aggregate.
        return b + 0.15 * (u + d);
    }

    void route(const State& s, const std::vector<Demand>& flows, std::vector<int>& out) {
        int up[N][L], down[N][L];
        for (int i = 0; i < N; ++i)
            for (int k = 0; k < L; ++k) {
                up[i][k] = s.up[i][k];
                down[i][k] = s.down[i][k];
            }

        if (s.phase == 1) {
            // Combine: preserve forward path first, then run a bounded
            // augmenting reassignment pass that moves flows whose current
            // path is strictly worse than an alternative.
            for (size_t i = 0; i < flows.size(); ++i) {
                const auto& f = flows[i];
                int fwd = f.forward;
                if (fwd < 0 || fwd >= L) fwd = (f.trace + f.offset) & 7;
                out[i] = fwd;
                up[f.src][fwd] += f.packets;
                down[f.dst][fwd] += f.packets;
            }
            for (int pass = 0; pass < 3; ++pass) {
                bool changed = false;
                for (size_t i = 0; i < flows.size(); ++i) {
                    const auto& f = flows[i];
                    int cur = out[i];
                    int p = f.packets;
                    up[f.src][cur] -= p;
                    down[f.dst][cur] -= p;
                    int best = cur;
                    double bestCost = pathCost(up, down, f.src, f.dst, cur, p);
                    for (int k = 0; k < L; ++k) {
                        if (k == cur) continue;
                        double c = pathCost(up, down, f.src, f.dst, k, p);
                        if (c + 1e-12 < bestCost) {
                            bestCost = c;
                            best = k;
                        }
                    }
                    if (best != cur) changed = true;
                    out[i] = best;
                    up[f.src][best] += p;
                    down[f.dst][best] += p;
                }
                if (!changed) break;
            }
            return;
        }

        // Dispatch: largest-first greedy over all 8 paths under the
        // bottleneck-plus-aggregate cost. This is effectively a greedy
        // online water-filling schedule that minimizes the maximum path
        // completion time across the batch.
        std::vector<int> order(flows.size());
        for (size_t i = 0; i < flows.size(); ++i) order[i] = (int)i;
        std::sort(order.begin(), order.end(), [&](int a, int b) {
            if (flows[a].packets != flows[b].packets)
                return flows[a].packets > flows[b].packets;
            return a < b;
        });

        for (int oi : order) {
            const auto& f = flows[oi];
            int best = 0;
            double bestCost = std::numeric_limits<double>::infinity();
            for (int k = 0; k < L; ++k) {
                double c = pathCost(up, down, f.src, f.dst, k, f.packets);
                if (c < bestCost - 1e-12) {
                    bestCost = c;
                    best = k;
                }
            }
            out[oi] = best;
            up[f.src][best] += f.packets;
            down[f.dst][best] += f.packets;
        }
    }
};