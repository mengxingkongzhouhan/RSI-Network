#pragma once
#include "moe-control.h"

namespace moe {
// Owns only the observable state, action validation and audit log.
class Routing {
    cc::Client client;
    lb::State state{};
    struct Noise { int offset; double draw; };
    std::vector<Noise> noise;
    std::vector<unsigned> remaining;
    std::string paths;
    unsigned calls = 0;

public:
    explicit Routing(unsigned delay) { state.hopNs=delay; }

    void load(std::istream& input, unsigned n) {
        for (unsigned i=0; i<n; ++i) {
            int offset;
            uint64_t bits;
            if (!(input>>offset>>bits) || offset<1 || offset>7 || bits>=(1ULL<<53))
                throw std::runtime_error("missing routing randomness");
            noise.push_back({offset,double(bits)/(1ULL<<53)});
        }
        paths.assign(2*n,'-');
        remaining.assign(2*n,0);
    }

    void assign(unsigned batch, int phase, int64_t now, std::vector<Flow>& flows) {
        std::vector<lb::Demand> requests;
        for (const auto& f : flows) {
            if (f.src/fabric::groupSize == f.dst/fabric::groupSize) continue;
            const auto& r=noise.at(f.index);
            int forward=phase ? paths.at(2*f.index)-'0' : -1;
            requests.push_back({int(f.src),int(f.dst),int(f.count),int(f.via),
                                r.offset,forward,r.draw});
        }
        if (requests.empty()) return;
        state.batch=batch;
        state.phase=phase;
        state.nowNs=now;
        auto choices=client.route(state,requests);
        ++calls;
        unsigned i=0;
        for (auto& f : flows) {
            if (f.src/fabric::groupSize == f.dst/fabric::groupSize) continue;
            f.via=choices.at(i++);
            const unsigned slot=2*f.index+phase;
            if (paths.at(slot)!='-') throw std::runtime_error("duplicate routing event");
            paths[slot]=char('0'+f.via);
            remaining[slot]=f.count;
            state.up[f.src][f.via]+=f.count;
            state.down[f.dst][f.via]+=f.count;
        }
    }

    void delivered(unsigned src, unsigned dst, unsigned via, unsigned slot) {
        if (src/fabric::groupSize == dst/fabric::groupSize) return;
        auto& left=remaining.at(slot);
        auto& up=state.up[src][via];
        auto& down=state.down[dst][via];
        if (!left || paths.at(slot)!=char('0'+via) || up<=0 || down<=0) {
            throw std::runtime_error("inconsistent route delivery: slot="+std::to_string(slot)
                +" src="+std::to_string(src)+" via="+std::to_string(via)+" dst="+std::to_string(dst)
                +" flow_left="+std::to_string(left)+" up="+std::to_string(up)+" down="+std::to_string(down));
        }
        --left;
        --up;
        --down;
    }

    void report() const {
        for (unsigned left : remaining)
            if (left) throw std::runtime_error("incomplete routed flow");
        for (unsigned i=0;i<128;++i)
            for (unsigned k=0;k<8;++k)
                if (state.up[i][k] || state.down[i][k])
                    throw std::runtime_error("routing counters did not drain");
        if (paths.find('-')!=std::string::npos)
            throw std::runtime_error("missing routing decision");
        std::cout << ",\"route_calls\":" << calls << ",\"routes\":\"" << paths << "\"";
    }
};
} // namespace moe
