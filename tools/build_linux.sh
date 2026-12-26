#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .local
if [[ -n "${NS3_HOME:-}" ]]; then
    ns="$(cd "$NS3_HOME" && pwd)"
    cp ns3/network-rsi.cc "$ns/scratch/network-rsi.cc"
    cp ns3/iacc.h ns3/iacc-scenario.h ns3/l0-l1.h ns3/moe-*.h ns3/lb-api.h ns3/policy-*.h "$ns/scratch/"
    (cd "$ns" && ./ns3 configure --enable-modules=point-to-point,network,core --disable-examples --disable-tests && ./ns3 build network-rsi -j 4)
    exe=$(find "$ns/build/scratch" -maxdepth 1 -type f -name '*-network-rsi*' -executable -print -quit)
    test -n "$exe"
    ln -sfn "$exe" .local/network-rsi
else
    # Debian 12 packages: g++ pkg-config libns3-dev libgsl-dev python3-dev
    g++ -std=c++17 -O2 ns3/network-rsi.cc -o .local/network-rsi \
        $(pkg-config --cflags --libs ns3-point-to-point ns3-network ns3-core)
fi
.local/network-rsi 100 100 100 200 70 20 95 48 48 17 0.5
