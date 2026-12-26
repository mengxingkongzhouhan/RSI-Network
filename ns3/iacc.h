// IACC (arXiv:2611.32083v1), single-hop and two-hop directed paths.
// Seconds, wire bits and bit/s. Each QP delivers one required consumer input.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <set>
#include <queue>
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
    int second = -1; // optional second directed link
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

// Algorithm 2. Each link/group row has its own residual capacity. The next
// normalized level is the minimum over rows and endpoint caps. When a flow
// freezes, subtract its grant and weight from BOTH rows on its path.
struct Row {
    std::vector<int> ids;
    double work = 0, budget = 0, slope = 0;
    bool recipient = false;
};

inline std::vector<double> fill(const std::vector<Qp>& qps, const std::vector<double>& weights,
                                std::vector<Row>& rows, const std::vector<std::array<int,2>>& paths) {
    using Item = std::pair<double,int>;
    std::priority_queue<Item,std::vector<Item>,std::greater<Item>> heap;
    std::vector<double> rates(qps.size());
    std::vector<bool> frozen(qps.size());
    for (int j = 0; j < int(rows.size()); ++j) {
        Row& row = rows[j];
        if (row.slope > 0) heap.emplace(row.budget / row.slope, j);
    }
    for (int i = 0; i < int(qps.size()); ++i)
        if (qps[i].unsent) heap.emplace(qps[i].limit / weights[i], -1-i);
    auto freeze = [&](int i, double level, int binding) {
        if (frozen[i]) return;
        frozen[i] = true;
        rates[i] = std::min(qps[i].limit, level * weights[i]);
        for (int j : paths[i]) {
            if (j < 0 || j == binding) continue;
            Row& row = rows[j];
            row.budget = std::max(0., row.budget - rates[i]);
            row.slope -= weights[i];
            if (row.slope > 1e-9)
                heap.emplace(row.budget / row.slope, j);
        }
    };
    while (!heap.empty()) {
        auto [level, j] = heap.top();
        heap.pop();
        if (j < 0) {
            freeze(-1-j, level, -1);
        } else {
            Row& row = rows[j];
            if (row.slope <= 1e-9 || level != row.budget / row.slope) continue;
            row.slope = 0;
            for (int i : row.ids) freeze(i, level, j);
        }
    }
    return rates;
}

class Allocator {
    struct History { int blocked = -1, continuity = -1; };
    std::map<Groups, History> history;

public:
    template<class Capacities, class Readiness>
    std::vector<double> allocate(double now, const Config& cfg, const Capacities& cap,
                                 const Readiness& ready, const std::vector<Qp>& qps,
                                 int packetBits = wireBits) {
        std::vector<std::map<int,int>> byLink(cap.size());
        std::vector<Row> rows;
        std::vector<std::array<int,2>> paths(qps.size(), {-1,-1});
        std::vector<double> weights(qps.size(), 1);
        std::map<int, Groups> blocked;
        std::map<int, double> earliest, drain;
        std::map<int,int> parent;
        for (int i = 0; i < int(qps.size()); ++i) {
            const Qp& q = qps[i];
            if (!q.unsent && !q.outstanding) continue;
            double r = ready.at(q.consumer);
            if (!earliest.count(q.group) || r < earliest[q.group]) earliest[q.group] = r;
            if (cfg.enabled && r <= now) blocked[q.group].insert(q.consumer);
            if (q.unsent) {
                parent.emplace(q.group, q.group);
                if (cfg.enabled) weights[i] = q.unsent / (r <= now ? 1.0 : cfg.beta);
            }
            int hop = 0;
            for (int e : {q.link, q.second}) {
                if (e < 0) continue;
                auto [pos, fresh] = byLink.at(e).emplace(q.group, int(rows.size()));
                if (fresh) rows.emplace_back();
                int j = pos->second;
                paths[i][hop++] = j;
                Row& row = rows[j];
                row.work += double(packetBits) * (q.unsent + q.outstanding);
                if (!q.unsent) continue;
                row.ids.push_back(i);
                row.slope += weights[i];
                row.recipient |= cfg.enabled && r <= now;
            }
        }

        // Algorithm 1: union all groups sharing any directed edge. Outstanding
        // data contributes to drain time but cannot claim a new grant on its own.
        auto root = [&](int g) {
            while (parent.at(g) != g) g = parent[g] = parent.at(parent.at(g));
            return g;
        };
        for (int e = 0; e < int(byLink.size()); ++e) {
            auto& link = byLink[e];
            for (auto it = link.begin(); it != link.end(); )
                if (rows[it->second].ids.empty()) it = link.erase(it);
                else ++it;
            for (auto [g,j] : link) {
                drain[g] = std::max(drain[g], rows[j].work * link.size() / cap[e]);
                parent[root(g)] = root(link.begin()->first);
            }
        }
        std::map<int,Groups> components;
        for (auto [g,_] : parent) components[root(g)].insert(g);
        std::map<Groups,History> next;
        std::map<int,History> selected;
        auto score = [&](int g) { return blocked.at(g).size() / std::max(1e-6, drain[g]); };
        for (const auto& [key,component] : components) {
            History h = history[component];
            if (!component.count(h.continuity))
                h.continuity = *std::min_element(component.begin(), component.end(),
                    [&](int a,int b) { return drain[a] < drain[b]; });
            if (!blocked.count(h.blocked)) {
                h.blocked = -1;
                for (int g : component)
                    if (blocked.count(g) && (h.blocked < 0 || score(g) > score(h.blocked)))
                        h.blocked = g;
            }
            next[component] = selected[key] = h;
        }
        history.swap(next);
        for (int e = 0; e < int(byLink.size()); ++e) {
            const auto& link = byLink[e];
            if (link.empty()) continue;
            auto h = selected.at(root(link.begin()->first));
            int recipients = 0;
            for (auto [g,j] : link) recipients += rows[j].recipient;
            int winner = h.blocked >= 0 ? h.blocked : h.continuity;
            bool boost = cfg.enabled && link.count(winner) && (h.blocked < 0 || recipients);
            double share = cap[e] / (link.size() + (boost ? cfg.alpha - 1 : 0));
            double donated = 0, total = 0;
            for (auto [g,j] : link) {
                Row& row = rows[j];
                double initial = share * (boost && winner == g ? cfg.alpha : 1);
                row.budget = initial;
                double horizon = earliest.at(g) - now - cfg.guard;
                if (recipients && !blocked.count(g) && horizon > drain[g]) {
                    double keep = std::max(row.work / horizon, cfg.rho * initial);
                    row.budget = std::min(initial, keep);
                    donated += initial - row.budget;
                }
            }
            for (auto [g,j] : link) {
                if (rows[j].recipient) rows[j].budget += donated / recipients;
                total += rows[j].budget;
            }
            if (std::abs(total - cap[e]) > cap[e] * 1e-9)
                throw std::logic_error("IACC budget conservation failed");
        }
        auto rates = fill(qps, weights, rows, paths);
        for (int e = 0; e < int(byLink.size()); ++e) {
            double total = 0;
            for (auto [g,j] : byLink[e])
                for (int i : rows[j].ids) total += rates[i];
            if (total > cap[e] * (1 + 1e-9))
                throw std::logic_error("IACC path constraint failed");
        }
        return rates;
    }
};
} // namespace iacc
