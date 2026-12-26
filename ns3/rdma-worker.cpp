#include "rdma-api.h"
#include <algorithm>
#include <cmath>
#include <array>
#include <cstdio>
#include <limits>
#include <map>
namespace candidate {
using rdma::Event;
using rdma::Action;
#include "candidate.inc"
}

int main() {
    std::map<uint64_t, candidate::Policy> policies;
    rdma::Request req;
    while (std::fread(&req, sizeof(req), 1, stdin) == 1) {
        const auto& e = req.event;
        rdma::Action a{double(e.rate_bps)};
        policies[req.id].on_event(e, a);
        if (std::fwrite(&a, sizeof(a), 1, stdout) != 1 || std::fflush(stdout)) return 2;
    }
}
