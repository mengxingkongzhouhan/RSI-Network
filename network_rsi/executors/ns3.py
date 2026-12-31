"""ns-3 backends. The orchestrator receives observations, not fitness."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from statistics import fmean

from network_rsi import algorithms, native
from network_rsi.algorithms import whole_policy as cc
from network_rsi.core import Environment, InvalidCandidate
from network_rsi.executors import simulator
from network_rsi.executors.runtime_lb import Router
from network_rsi.scenarios import moe


def check_ns3():
    if native.ENABLED:
        native.require("network-rsi")
        return

    from network_rsi.executors.guest import DEFAULT_IMAGE

    if not DEFAULT_IMAGE.is_file():
        raise RuntimeError("ns-3 guest image is unavailable; run tools/build_ns3_ub.py first")


def routing_rows(jobs, results):
    rows = []
    for (case, seed, weight), raw in zip(jobs, results, strict=True):
        if len(raw["flow_rx"]) != case["flows"]:
            raise ValueError("wrong ns-3 result")
        rows.append(dict(case=case["name"], seed=seed, weight_a=weight, raw=raw))
    return rows


def route(tree, spec, output, backend=simulator.simulate_batch):
    jobs = algorithms.weights(tree, spec)
    return routing_rows(jobs, backend(jobs)), {}


def simulate(path, policy, output):
    target = output / path.name
    if isinstance(policy, Router):
        seed = json.loads((path / "case.json").read_text(encoding="utf8"))["seed"]

        def backend(data):
            return policy.replay(data, seed)
    elif isinstance(policy, bytes):
        def backend(data):
            return simulator.replay_moe(b"0 0 " + data, controller=policy)
    elif policy is None:
        def backend(data):
            try:
                return simulator.replay_moe(data)
            except RuntimeError as exc:
                # Record the failed guest job, but never retry or reuse partial JSON:
                # a guest SIGSEGV is an infrastructure failure, not a candidate score.
                if not str(exc).startswith("Linux VM failed") or "Segmentation fault" not in str(
                    exc
                ):
                    raise
                target.mkdir(parents=True, exist_ok=True)
                (target / "guest_failure.txt").write_text(str(exc), encoding="utf8")
                logging.error("Guest crashed on %s; aborting without retry", path.name)
                raise
    else:
        raise TypeError("expected a router, compiled controller or None")

    summary = moe.replay(path, target, backend=backend)
    result = json.loads((target / "replay.json").read_text(encoding="utf8"))
    case = json.loads((path / "case.json").read_text(encoding="utf8"))
    elapsed = [
        b["finish_ns"] - t for t, b in zip(case["releases_ns"], result["batches"], strict=True)
    ]
    if isinstance(policy, bytes):
        counters = result["control"]
        if (
            counters["acks"] != result["sent"]
            or counters["qps"] != summary["flows"]
            or (summary["flows"] and not counters["refreshes"])
        ):
            raise ValueError("incomplete controller feedback")
        summary.update(counters)
    return dict(**summary, seed=case["seed"], mean_ns=fmean(elapsed), elapsed_ns=elapsed)


def measure(paths, policy, output):
    # Independent processes. No concurrent candidate evaluation or shared simulation state.
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lambda path: simulate(path, policy, output), paths))


def execute_moe(controller, paths, output, *, compile_fn=cc.compile_policy, measure_fn=measure):
    start = time.monotonic()
    if isinstance(controller, str):
        try:
            controller = compile_fn(controller)
        except cc.Rejected as exc:
            raise InvalidCandidate(str(exc)) from exc
    built = time.monotonic()
    try:
        rows = measure_fn(paths, controller, output)
    except RuntimeError as exc:
        # A lost VM or a broken batch must not be scored as a bad algorithm.
        if any(
            s in str(exc)
            for s in (
                "policy returned invalid",
                "policy exceeded directed",
                "policy process failed or exceeded resource limits",
            )
        ):
            raise InvalidCandidate(str(exc)[:800]) from exc
        raise
    return rows, dict(build_seconds=built - start, simulation_seconds=time.monotonic() - built)


def route_runtime(source, paths, output):
    from network_rsi.core import save

    output.mkdir(parents=True, exist_ok=True)
    save(output / "routing.json", dict(pacing="unpaced", interface="lb.global.v1"))

    def build(code):
        return Router(cc.compile_policy(code, routing=True))

    return execute_moe(source, paths, output, compile_fn=build)


RUNTIME_LB = Environment(
    frozenset({"lb.global.v1"}), "moe_ep128", "batch_times", cc.check_environment, route_runtime
)


def route_moe(tree, paths, output):
    from network_rsi.core import save
    from network_rsi.executors import moe_balance

    start = time.monotonic()
    prepared = [moe_balance.prepare(tree, path, output) for path in paths]
    save(
        output / "routing.json",
        dict(pacing="unpaced", window_us=moe_balance.WINDOW_US),
    )
    placed = time.monotonic()
    rows = measure([p for p, _ in prepared], None, output)
    for row, (_, stats) in zip(rows, prepared, strict=True):
        if sum(stats["l1_dispatch_packets"]) != row["cross_assignments"]:
            raise ValueError("L1 volume mismatch")
        row["placement"] = stats
    return rows, dict(
        placement_seconds=placed - start, simulation_seconds=time.monotonic() - placed
    )


FABRIC_BALANCE = Environment(
    frozenset({"lb.ep128.v1"}), "moe_ep128", "batch_times", check_ns3, route_moe
)
ROUTING = Environment(frozenset({"lb.weight.v1"}), "two_path", "flow_counts", check_ns3, route)
MOE = Environment(
    frozenset({"cc.global.v1"}),
    "moe_ep128",
    "batch_times",
    cc.check_environment,
    execute_moe,
)
