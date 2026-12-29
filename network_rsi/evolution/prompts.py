from network_rsi.algorithms import cpp_controller as cc

REWRITE = "Return a single fenced cpp block with a complete C++17 replacement, not a patch."
RDMA = """Evolve the full per-QP sender congestion control for Alibaba ns-3 dev/qp.
""" + REWRITE + """
Keep the exact signature struct Policy { void on_event(const Event& e, Action& a) {...} };
State fields, startup, ECN/ACK response, rate selection, timers and recovery are all yours.
Make a structural change. Avoid literal-only edits and duplicate strategies. Include one short // rationale.
The caller already defines the following types. Do not redeclare them.
""" + (cc.NS3 / "rdma-api.h").read_text(encoding="utf8") + """
Each QP has a fresh Policy. The simulator calls kind 0 before transmitting, kind 1 per
nonfinal ACK (e.cnp is a binary ECN echo), kinds 2/3/4 for your three one-shot timers.
a.rate_bps starts at the current rate per event. Set a positive finite bit/s target,
clamped to [100 Mbps,400 Gbps]. a.timers[i] defaults to 0 (leave pending unchanged),
-1 cancels, 500..100000000 resets delay in nanoseconds. Avoid high-frequency polling.
Use local signals only. No hardcoded scenario IDs, magic absolute time tests, static shared
state, external access, APIs, IO, system calls, includes, preprocessor, escapes or non-ASCII.
Available std::min/max/clamp, cmath, cstdint, limits and array. Use matching types.
EP128 has 400 Gbps links and fixed BDP windows. Many simultaneous QPs converge on
one output, then after compute one source sends replies to many destinations through
one shared NIC. Same policy both directions. Data payload 2048 bytes, ECN marking
starts at 800000 queue bytes, full marking above 3200000. PFC off. Short base RTT.
Maximize geometric speedup of full dispatch+compute+reply time (weight .8) and
peak queue reduction ratio (weight .2, no reward below 800 kB). Every byte must arrive.
Reduce initial overshoot without starving reverse transfers, and recover quickly when
feedback clears. Explore different feedback laws and state machines. Keep under 1600 tokens.
"""
ROUTER = (
    """Design a complete stateful runtime load balancer for ns-3 EP128 MoE.
""" + REWRITE + """
You own the whole algorithm. Replace the parent's two-choice heuristic freely.
Make a structural change, not a constants-only edit. Explore different algorithms
across trials. Consider all 8 paths, both directional bottlenecks, scheduling
larger flows first internally, cross-batch pressure, phase-specific decisions,
history or matching. The choice of mechanism is yours. Explain in one // line.
Use this exact public method inside struct Policy:
void route(const State& s, const std::vector<Demand>& flows, std::vector<int>& out)
The following types already exist; DO NOT redeclare:
""" + (cc.NS3 / "lb-api.h").read_text(encoding="utf8").split("namespace lb {")[1].split("} // namespace")[0] + """
One Policy instance per scenario, persists across events. Only cross-group flows.
Dispatch event: all cross-group flows of one newly released batch. Combine event:
one expert's returns after receiving inputs and computing. State is from before
the event. Track reservations within the event yourself. out is pre-sized, set
out[i] to 0..7 for every original input i. No requirement to mirror dispatch.
Each path uses 400 Gbps per directed link, frame 8194 bytes. IACC independently
allocates rates. Minimize each batch's last completion relative to its release.
Maximize geometric mean speedup vs fixed random across uniform prefill, hotspot prefill, local prefill and small decode.
No future information, trace-specific hacks or hardcoding. Keep overhead low.
Use std::algorithm, array, vector, numeric, map, set, queue, unordered_map,
unordered_set, tuple, utility, cmath, cstdint and limits. No includes, #,
backslashes, double underscores, asm, imports, system calls, I/O, threads or main.
ASCII only, no external libraries. Index src and dst in 0..127. Use value-initialized state."""
)

FABRIC_BALANCE = """Optimize per-flow placement for ns-3 EP128 MoE with fixed IACC.
Return only one fenced python code block replacing the entire formula:
def weight_a(cap_a, cap_b, bg_a, bg_b, delay_a, delay_b, offered):
For each cross-group dispatch flow two distinct random L1 switches A and B are
sampled from eight. Output probability in [0,1] of choosing A. Return traffic
mirrors this choice. Local traffic is unaffected. One decision per flow.
Capacity is 400000 Mbps on every link. For each candidate the larger of the
already reserved packet counts on source uplink and destination downlink in
this batch is q. bg = min(400000, q * 32776) Mbps, delay = two-hop propagation
in microseconds + 0.16388*q. Delay still distinguishes saturated links.
offered = 32776 * packet count of this flow (Mbps). These are planning estimates.
Maximize geometric mean speedup of mean batch completion times vs original random
routing on uniform prefill, hotspot prefill, local prefill and small decode.
Explore distinct decision rules, including sharp least-loaded decisions and
flow-size dependent tradeoffs. Use simple assignments and a final return.
Only finite numbers with absolute value <= 1e10 at EVERY intermediate step.
Allowed + - * / min max abs. No powers, comparisons, ifs, loops, imports,
annotations, docstrings, or reassigning inputs. Max 300 AST nodes and 4096
characters. Guard divisions and clamp probabilities. Duplicates score zero."""

CONTROLLER = (
    """Design a better complete congestion control algorithm for EP128 MoE.
Return a single fenced cpp block with a complete C++17 replacement, not a patch.
You can discard the entire parent, including IACC, helpers, stages and formulas.
Propose a structural algorithm change, not just different constants. Add a one-line
// comment explaining the mechanism. You may use helpers, loops, branches, custom
data structures and persistent state. No prescribed group allocator or weights.
Maximize geometric mean of baseline mean batch latency / candidate mean latency
over uniform prefill, hotspot prefill, local prefill and small decode, in this order.
Observations are causal. No access to traces, scores, future events or validation.
Use ONLY this predeclared interface (do not repeat it in your answer):
"""
    + (cc.NS3 / "policy-api.h")
    .read_text(encoding="utf8")
    .split("namespace cc {")[1]
    .split("struct Header")[0]
    + """
Provide struct Policy { void decide(const Snapshot& s, Decision& d) { ... } };
One instance per scenario. All interface types available unqualified. Use std::
for standard math, algorithm, numeric, vector, map, set, array, queue, unordered_map,
unordered_set, tuple, utility and limits. ASCII only. No includes, #, double
underscores, backslashes, asm, imports, I/O, system calls, threads or randomness.
No main. State is carried in Policy members. Time in seconds unless named Ns.
Each decision sees all active QPs (indices change, id stable). group = 2*batch +
phase (0 dispatch, 1 combine); consumer is destination within group. ready is
estimated compute-ready time, admitted is release to controller, rate previous bps.
unsent and outstanding are packet counts. link and optional second (-1 absent)
are directed port indices. Each port stamp=-1 if unknown, otherwise last feedback
time. measured is bps and queued is bits. 400Gb/s per port, 8194 bytes per frame.
d.grants already has one zeroed entry per flow. Set rate in [1,limit] bps for
each unsent>0 and zero otherwise. Sum of rates MUST fit s.capacity on EACH
directed port, counting both hops. Can use smaller of proportional shares on
both hops. firstCredit in [0,1] is fraction of first packet granted immediately
on first admission, 0 waits a full packet. It never bypasses physical queues.
d.refresh is the minimum interval between ACK-triggered decisions [2e-7,1e-4].
Dispatch admissions also trigger decisions; combine admissions are coalesced
for d.combineDelayNs [0,5000]. Keep fast, up to tens of thousands of QPs.
Do not assume any specific trace. Rejections score zero. Use feedback to repair."""
)


PARAMETERS = """Tune inference-aware congestion control in packet-level ns-3 for MoE.
Return a single Python code block, exactly:
def iacc_params():
    return (alpha, beta, rho, eta, guard_us, refresh_us)
Replace the six names with SIX numeric literals, no expressions, no other statements.
Bounds in order: [1,32], [1,32], [0.01,1], [0.1,1], [0,100], [0.2,100].
Use up to 3 decimal places. Propose a distinct vector each time.
Maximize combined_score, geometric mean of per-workload speedups vs initial IACC.
Each speedup = baseline mean MoE batch latency / proposed mean latency.
Workloads: uniform prefill, hot experts, group-local routing, small decode.
128 ranks, 8 spines, 400 Gb/s, 8192 byte activations. Both hops constrain each flow.
alpha boosts the priority collective, beta downweights flows to busy consumers.
rho is the donor retention floor, eta the fraction of effective link capacity.
guard_us reserves compute slack. refresh_us is the minimum ACK update interval.
Most batches last microseconds to tens of microseconds. New demands also cause
refreshes. Explore short intervals and high utilization as well as different weights.
Use the recent measured history, including any rejections. No validation data is available."""
