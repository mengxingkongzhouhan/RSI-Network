// IACC (arXiv:2611.32083v1), specialized to RSI's two directed links.
// Seconds, wire bits and bit/s. Each QP delivers one required consumer input.
// QPs are pinned to a single link; a collective may span both links.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <set>
#include <stdexcept>
#include <vector>

namespace iacc {
constexpr int payload = 1200;
constexpr int wireBits = (payload + 2) * 8;  // PointToPoint PPP header
using Links = std::array<double, 2>;
using Groups = std::set<int>;

struct Config {
    bool enabled;
    double alpha, beta, rho, eta, guard, refresh;
};

struct Qp {
    int group, consumer, link, unsent;  // fixed-size packets
    double limit;
    int outstanding = 0;
};

struct Observation {
    double time = -1, effective = 0;

    // Eqs. 6-7. A missing/expired observation falls back to nominal capacity.
    void update(double now, double capacity, double measured, double queueBits, double horizon) {
        time = now;
        double load = std::max(1.0, measured / capacity);
        double queued = queueBits / (capacity * horizon);
        effective = std::max(1.0, std::floor(capacity / (load + queued)));
    }

    double budget(double now, double capacity, double eta) const {
        return eta * (time < 0 || now - time > 0.001 ? capacity : effective);
    }
};

// Algorithm 2. With one path edge per QP, the link/group rows are disjoint.
// Raise the normalized rate until the group budget or an endpoint cap binds.
inline void fill(const std::vector<Qp>& qps, std::vector<int> active, double budget,
                 const std::vector<double>& weight, std::vector<double>& rate) {
    while (!active.empty()) {
        double sum = 0, used = 0;
        for (int q : active) sum += weight[q];
        const double level = budget / sum;
        std::vector<int> next;
        for (int q : active) {
            rate[q] = std::min(qps[q].limit, level * weight[q]);
            if (rate[q] == qps[q].limit) used += rate[q];
            else next.push_back(q);
        }
        if (active.size() == next.size()) break;
        budget = std::max(0.0, budget - used);
        active.swap(next);
    }
}

class Allocator {
    // Component membership is the identity of the contention component.
    struct History { int blocked = -1, continuity = -1; };
    std::map<Groups, History> history;

public:
    std::vector<double> allocate(double now, const Config& cfg, const Links& cap,
                                 const std::map<int, double>& ready,
                                 const std::vector<Qp>& qps) {
        std::array<Groups, 2> members;
        std::array<std::map<int, std::vector<int>>, 2> rows;
        std::array<std::map<int, double>, 2> work;
        std::map<int, double> drain;
        std::vector<double> weight(qps.size(), 1), rate(qps.size(), 0);
        std::map<int, Groups> blocked;
        std::map<int, double> earliest;
        for (int i = 0; i < int(qps.size()); ++i) {
            const Qp& q = qps[i];
            // Charge in-flight packets even when the QP awaits its final ACK.
            work[q.link][q.group] += double(wireBits) * (q.unsent + q.outstanding);
            if (q.unsent || q.outstanding) {
                double r = ready.at(q.consumer);
                if (!earliest.count(q.group) || r < earliest[q.group]) earliest[q.group] = r;
                if (cfg.enabled && r <= now) blocked[q.group].insert(q.consumer);
            }
            if (!q.unsent) continue;
            members[q.link].insert(q.group);
            rows[q.link][q.group].push_back(i);
            if (cfg.enabled) {
                bool waiting = ready.at(q.consumer) <= now;
                weight[i] = q.unsent / (waiting ? 1.0 : cfg.beta);
            }
        }
        // Eq. 10. A group spanning both links connects their components.
        bool joined = false;
        for (int e : {0, 1}) {
            for (int g : members[e]) {
                drain[g] = std::max(drain[g], work[e][g] * members[e].size() / cap[e]);
                if (members[1-e].count(g)) joined = true;
            }
        }
        auto components = members;
        if (joined) {
            components[0].insert(members[1].begin(), members[1].end());
            components[1] = components[0];
        }
        std::map<Groups, History> next;
        for (int e : {0, 1}) {
            if (members[e].empty()) continue;
            const Groups& component = components[e];
            History h = history[component];
            // Eq. 11. Ordered group IDs break ties, tau0 = 1 microsecond.
            auto score = [&](int g) { return blocked.at(g).size() / std::max(1e-6, drain[g]); };
            if (!component.count(h.continuity)) {
                h.continuity = *std::min_element(component.begin(), component.end(),
                    [&](int a, int b) { return drain[a] < drain[b]; });
            }
            if (!blocked.count(h.blocked)) {
                h.blocked = -1;
                for (int g : component) {
                    if (blocked.count(g) && (h.blocked < 0 || score(g) > score(h.blocked))) {
                        h.blocked = g;
                    }
                }
            }
            next[component] = h;
            Groups recipients;
            for (const auto& [g, ids] : rows[e]) {
                for (int i : ids) {
                    if (cfg.enabled && ready.at(qps[i].consumer) <= now) recipients.insert(g);
                }
            }
            int winner = h.blocked >= 0 ? h.blocked : h.continuity;
            bool boost = cfg.enabled && members[e].count(winner) &&
                         (h.blocked < 0 || !recipients.empty());
            double share = cap[e] / (members[e].size() + (boost ? cfg.alpha - 1 : 0));
            std::map<int, double> budgets;
            double donated = 0;
            for (int g : members[e]) {
                double initial = share * (boost && winner == g ? cfg.alpha : 1);
                budgets[g] = initial;
                double horizon = earliest.at(g) - now - cfg.guard;
                if (!recipients.empty() && !blocked.count(g) && horizon > drain[g]) {
                    double keep = std::max(work[e][g] / horizon, cfg.rho * initial);
                    budgets[g] = std::min(initial, keep);
                    donated += initial - budgets[g];
                }
            }
            for (int g : recipients) budgets[g] += donated / recipients.size();
            double total = 0;
            for (auto [g, b] : budgets) {
                total += b;
                fill(qps, rows[e][g], b, weight, rate);
            }
            if (std::abs(total - cap[e]) > cap[e] * 1e-9)
                throw std::logic_error("IACC budget conservation failed");
        }
        history.swap(next);
        return rate;
    }
};
} // namespace iacc
