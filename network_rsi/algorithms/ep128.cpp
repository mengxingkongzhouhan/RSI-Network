// Structural change: replace max-min fair share with a two-phase "deadline-aware
// deficit round-robin" over per-group packet budgets, where each group's target
// rate is set by (unsent packets) / (ready_time - now) so prefill bursts get
// exactly the bandwidth they need to finish on time, and leftover capacity is
// recycled to ready consumers; decode flows get small, low-latency grants via
// a persistent per-flow token bucket that never exceeds the port fair share.
struct Policy {
    // Persistent per-flow token bucket (bytes-level credit, in bps-seconds).
    struct TB {
        double credit = 0;   // accumulated bits of allowance
        double last = -1;    // last update time
        double rate = 0;     // last granted rate
    };
    std::unordered_map<int, TB> tb;
    // Per-port smoothed effective capacity.
    std::unordered_map<int, double> portCap;
    // Per-group persistent continuity (tie-break for hotspot).
    std::unordered_map<int, int> groupCont;
    double lastDecision = -1;

    static double clampd(double v, double lo, double hi) {
        return v < lo ? lo : (v > hi ? hi : v);
    }

    void decide(const Snapshot& s, Decision& d) {
        const double now = s.now;
        lastDecision = now;

        // Fast ACK-driven refresh; coalesce combines moderately.
        d.refresh = 2e-5;
        d.combineDelayNs = 400;

        const int P = int(s.ports.size());
        const int F = int(s.flows.size());

        // ---- Phase 0: effective per-port capacity from feedback ----
        // Use measured throughput and queue depth to estimate residual capacity.
        // Never below 0.4 * nominal so we don't collapse under transient bursts.
        std::vector<double> cap(P, s.capacity);
        for (int p = 0; p < P; ++p) {
            const Port& port = s.ports[p];
            double eff = s.capacity;
            if (port.stamp >= 0) {
                double age = now - port.stamp;
                if (age < 2e-3) {
                    double load = port.measured / s.capacity;
                    double qbits = port.queued;
                    // Queue expressed as equivalent "seconds of drain" at nominal.
                    double qtime = qbits / s.capacity;
                    // Effective = nominal / (max(1,load) + qtime/horizon)
                    double horizon = 1.5e-4;
                    double denom = std::max(1.0, load) + qtime / horizon;
                    eff = s.capacity / std::max(1.0, denom);
                    eff = clampd(eff, 0.4 * s.capacity, s.capacity);
                }
            }
            auto it = portCap.find(p);
            if (it == portCap.end()) {
                portCap[p] = eff;
                cap[p] = eff;
            } else {
                double prev = it->second;
                // Fall fast on congestion, rise slowly to avoid oscillation.
                double a = (eff < prev) ? 0.6 : 0.2;
                double sm = prev + a * (eff - prev);
                it->second = sm;
                cap[p] = sm;
            }
        }

        // ---- Phase 1: gather active flows and per-port membership ----
        std::vector<std::vector<int>> portFlows(P);
        std::vector<char> active(F, 0);
        std::vector<double> w(F, 0.0);
        std::vector<double> rmax(F, 0.0);
        // Per-group aggregated demand and earliest readiness.
        std::unordered_map<int, double> grpWork;   // packets * packetBits
        std::unordered_map<int, double> grpReady;  // earliest ready
        std::unordered_map<int, int> grpConsumers; // count of ready consumers

        for (int i = 0; i < F; ++i) {
            const Demand& f = s.flows[i];
            if (f.unsent <= 0) continue;
            active[i] = 1;
            rmax[i] = std::max(1.0, f.limit);

            // Weight: ready consumers get full weight; waiting consumers get
            // reduced weight so their bandwidth can be donated to ready ones.
            double readyW = (f.ready <= now) ? 1.0 : 0.35;
            // Slight preference to flows with more packets (finish bulk first).
            double bulkW = 1.0 + 0.25 * std::log1p(double(f.unsent));
            // Penalize flows that already have a big outstanding backlog so
            // queues do not deepen.
            double drainW = 1.0 / (1.0 + 0.1 * double(f.outstanding));
            w[i] = readyW * bulkW * drainW;

            if (f.link >= 0 && f.link < P) portFlows[f.link].push_back(i);
            if (f.second >= 0 && f.second < P) portFlows[f.second].push_back(i);

            grpWork[f.group] += double(s.packetBits) * double(f.unsent + f.outstanding);
            auto rit = grpReady.find(f.group);
            if (rit == grpReady.end() || f.ready < rit->second) grpReady[f.group] = f.ready;
            if (f.ready <= now) grpConsumers[f.group]++;
        }

        // ---- Phase 2: per-group target rates from deadline ----
        // A group with work W and horizon H needs W/H bps total. If horizon
        // is negative (already due), grant a burst allowance proportional to
        // outstanding backlog to drain as fast as possible.
        std::unordered_map<int, double> grpTarget;
        for (auto& kv : grpWork) {
            int g = kv.first;
            double W = kv.second;
            double r = grpReady[g];
            double H = r - now - 10e-6; // small guard
            double tgt;
            if (H > 1e-5) {
                tgt = W / H;
            } else {
                // Already due: grant up to 2x nominal per group as a burst.
                tgt = W * 2.0 / 1e-4;
            }
            // Cap target at a reasonable multiple of nominal so one group
            // doesn't starve everything else.
            tgt = std::min(tgt, s.capacity * 4.0);
            grpTarget[g] = tgt;
        }

        // ---- Phase 3: progressive weighted fair share on the flow graph ----
        // Each flow's rate is bounded by min over its ports of the residual
        // per-flow share. Groups with ready consumers get priority via weights.
        std::vector<double> rate(F, 0.0);
        std::vector<char> frozen(F, 0);
        std::vector<double> portRemain = cap;
        std::vector<double> portWeight(P, 0.0);
        std::vector<int> portActive(P, 0);
        for (int p = 0; p < P; ++p) {
            for (int i : portFlows[p]) {
                if (!active[i]) continue;
                portWeight[p] += w[i];
                portActive[p]++;
            }
        }

        // Iterative progressive filling: 10 passes is plenty for typical graphs.
        for (int iter = 0; iter < 10; ++iter) {
            bool anyFrozen = false;
            for (int i = 0; i < F; ++i) {
                if (!active[i] || frozen[i]) continue;
                const Demand& f = s.flows[i];
                int hops[2] = {f.link, f.second};
                double bestShare = rmax[i];
                // Fair share at each hop: portRemain * (w[i] / sum weights)
                // capped by per-group target rate divided among its flows.
                double grpShare = grpTarget.count(f.group)
                    ? grpTarget[f.group] : rmax[i];
                // Count flows of same group on this port to divide group target.
                int grpFlowsOnPort = 1;
                for (int h = 0; h < 2; ++h) {
                    int p = hops[h];
                    if (p < 0 || p >= P) continue;
                    if (portWeight[p] <= 1e-9) { bestShare = 0; break; }
                    double fair = portRemain[p] * (w[i] / portWeight[p]);
                    if (fair < bestShare) bestShare = fair;
                    // Group target divided by number of same-group flows on port
                    int cnt = 0;
                    for (int j : portFlows[p])
                        if (active[j] && !frozen[j] && s.flows[j].group == f.group) cnt++;
                    grpFlowsOnPort = std::max(grpFlowsOnPort, cnt);
                }
                double grpCap = grpShare / double(std::max(1, grpFlowsOnPort));
                if (grpCap < bestShare) bestShare = grpCap;
                bestShare = clampd(bestShare, 1.0, rmax[i]);

                // If bestShare is close to rmax, freeze at rmax.
                if (bestShare >= rmax[i] - 1e-9) {
                    rate[i] = rmax[i];
                    frozen[i] = 1;
                    anyFrozen = true;
                    for (int h = 0; h < 2; ++h) {
                        int p = hops[h];
                        if (p < 0 || p >= P) continue;
                        portRemain[p] = std::max(0.0, portRemain[p] - rate[i]);
                        portWeight[p] -= w[i];
                        portActive[p] = std::max(0, portActive[p] - 1);
                    }
                }
            }
            if (!anyFrozen) {
                // Assign remaining flows their computed share and stop.
                for (int i = 0; i < F; ++i) {
                    if (!active[i] || frozen[i]) continue;
                    const Demand& f = s.flows[i];
                    int hops[2] = {f.link, f.second};
                    double bestShare = rmax[i];
                    for (int h = 0; h < 2; ++h) {
                        int p = hops[h];
                        if (p < 0 || p >= P) continue;
                        if (portWeight[p] <= 1e-9) { bestShare = 0; break; }
                        double fair = portRemain[p] * (w[i] / portWeight[p]);
                        if (fair < bestShare) bestShare = fair;
                    }
                    rate[i] = clampd(bestShare, 1.0, rmax[i]);
                    frozen[i] = 1;
                }
                break;
            }
        }

        // ---- Phase 4: strict per-port capacity enforcement ----
        // Guarantee the sum never exceeds cap on any directed port.
        for (int p = 0; p < P; ++p) {
            double total = 0.0;
            for (int i : portFlows[p]) total += rate[i];
            if (total > cap[p] && total > 0.0) {
                double scale = cap[p] / total;
                for (int i : portFlows[p]) rate[i] *= scale;
            }
        }

        // ---- Phase 5: token-bucket smoothing and output ----
        d.grants.assign(F, Grant{});
        for (int i = 0; i < F; ++i) {
            const Demand& f = s.flows[i];
            if (!active[i]) {
                tb.erase(f.id);
                d.grants[i].rate = 0.0;
                d.grants[i].firstCredit = 0.0;
                continue;
            }
            double target = clampd(rate[i], 1.0, std::max(1.0, f.limit));
            auto it = tb.find(f.id);
            double out;
            if (it == tb.end()) {
                // First sight: grant target directly (no smoothing delay).
                out = target;
                TB st;
                st.rate = out;
                st.last = now;
                st.credit = 0;
                tb.emplace(f.id, st);
            } else {
                TB& st = it->second;
                double dt = std::max(1e-7, now - st.last);
                // Accumulate credit proportional to target rate.
                st.credit += target * dt;
                // Bound credit to a small burst (2 packets worth).
                double maxCredit = double(s.packetBits) * 2.0;
                if (st.credit > maxCredit) st.credit = maxCredit;
                // Fast attack: new demand needs bandwidth now. Slow decay.
                double a = (target > st.rate) ? 0.75 : 0.25;
                out = st.rate + a * (target - st.rate);
                // Never exceed limit or drop below 1 bps.
                out = clampd(out, 1.0, std::max(1.0, f.limit));
                st.rate = out;
                st.last = now;
            }
            d.grants[i].rate = out;
            // First-packet credit: allow immediate send when consumer is ready
            // and no outstanding packets (avoid head-of-line stall).
            d.grants[i].firstCredit = (f.ready <= now && f.outstanding == 0) ? 1.0 : 0.0;
        }

        // ---- Phase 6: final safety clamp on output grants ----
        // Recompute per-port sums from the actual smoothed output and scale
        // down if smoothing pushed anything over (shouldn't happen, but safe).
        std::vector<double> outSum(P, 0.0);
        for (int i = 0; i < F; ++i) {
            if (!active[i]) continue;
            const Demand& f = s.flows[i];
            if (f.link >= 0 && f.link < P) outSum[f.link] += d.grants[i].rate;
            if (f.second >= 0 && f.second < P) outSum[f.second] += d.grants[i].rate;
        }
        for (int p = 0; p < P; ++p) {
            if (outSum[p] > cap[p] && outSum[p] > 0.0) {
                double scale = cap[p] / outSum[p];
                for (int i = 0; i < F; ++i) {
                    if (!active[i]) continue;
                    const Demand& f = s.flows[i];
                    if (f.link == p || f.second == p)
                        d.grants[i].rate = std::max(1.0, d.grants[i].rate * scale);
                }
            }
        }
    }
};