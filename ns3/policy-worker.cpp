// Built separately from ns-3. The candidate has no simulator objects.
#include "policy-api.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <limits>
#include <map>
#include <numeric>
#include <queue>
#include <set>
#include <stdexcept>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>

namespace candidate {
using namespace cc;
#include "candidate.inc"
}

int main() {
    candidate::Policy policy;
    cc::Header h;
    while (std::fread(&h,sizeof(h),1,stdin)==1) {
        cc::Snapshot s{h.now,h.capacity,h.packetBits};
        s.ports.resize(h.ports);
        s.flows.resize(h.flows);
        if (std::fread(s.ports.data(),sizeof(cc::Port),h.ports,stdin)!=h.ports ||
            std::fread(s.flows.data(),sizeof(cc::Demand),h.flows,stdin)!=h.flows) return 2;
        cc::Decision d;
        d.grants.resize(h.flows);
        policy.decide(s,d);
        if (d.grants.size()!=h.flows) return 3;
        if (std::fwrite(&d.refresh,sizeof(d.refresh),1,stdout)!=1 ||
            std::fwrite(&d.combineDelayNs,sizeof(d.combineDelayNs),1,stdout)!=1 ||
            std::fwrite(d.grants.data(),sizeof(cc::Grant),h.flows,stdout)!=h.flows ||
            std::fflush(stdout)) return 4;
    }
}
