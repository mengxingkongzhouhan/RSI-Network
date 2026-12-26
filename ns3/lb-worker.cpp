// The simulator never links the replaceable algorithm.
#include "lb-api.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <functional>
#include <limits>
#include <map>
#include <numeric>
#include <queue>
#include <set>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>
namespace candidate {
using namespace lb;
#include "candidate.inc"
}

int main() {
    candidate::Policy policy;
    lb::State s;
    while (std::fread(&s,sizeof(s),1,stdin)==1) {
        unsigned n;
        if (std::fread(&n,sizeof(n),1,stdin)!=1 || n>128*128) return 2;
        std::vector<lb::Demand> flows(n);
        if (std::fread(flows.data(),sizeof(lb::Demand),n,stdin)!=n) return 2;
        std::vector<int> routes(n,-1);
        policy.route(s,flows,routes);
        if (routes.size()!=n || std::fwrite(routes.data(),sizeof(int),n,stdout)!=n ||
            std::fflush(stdout)) return 3;
    }
}
