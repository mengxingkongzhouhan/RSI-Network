"""ns-3 backends. The orchestrator receives observations, not fitness."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from statistics import fmean

from network_rsi import algorithms
from network_rsi.algorithms import whole_policy as cc
from network_rsi.core import Executor, InvalidCandidate
from network_rsi.core.paths import ALGORITHM_DIR
from network_rsi.executors import simulator
from network_rsi.executors.runtime_lb import Router
from network_rsi.scenarios import moe


def check_ns3():
    if not simulator.engine().exists():
        raise RuntimeError("ns-3 is unavailable")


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


def simulate(path, params, output):
    target = output / path.name
    if isinstance(params, Router):
        seed = json.loads((path / "case.json").read_text(encoding="utf8"))["seed"]

        def backend(data):
            return params.replay(data, seed)
    elif isinstance(params, bytes):
        from network_rsi.executors.guest import run_guest

        def backend(data):
            return run_guest([["-2"]], moe_data=b"0 0 " + data, controller=params)[0]
    else:
        prefix = ("0 " + " ".join(map(str, params)) + "\n").encode() if params else b""

        def backend(data):
            payload = prefix + data
            try:
                return simulator.replay_moe(payload)
            except RuntimeError as exc:
                # Only repeat a failed built-in guest job. Never reuse partial JSON,
                # repeat a generated program, or send a second model request.
                if not str(exc).startswith("Linux VM failed") or "Segmentation fault" not in str(
                    exc
                ):
                    raise
                target.mkdir(parents=True, exist_ok=True)
                (target / "guest_failure.txt").write_text(str(exc), encoding="utf8")
                logging.warning("Guest crashed on %s, retrying once in a new VM", path.name)
                return simulator.replay_moe(payload)

    summary = moe.replay(path, target, backend=backend)
    result = json.loads((target / "replay.json").read_text(encoding="utf8"))
    case = json.loads((path / "case.json").read_text(encoding="utf8"))
    elapsed = [
        b["finish_ns"] - t for t, b in zip(case["releases_ns"], result["batches"], strict=True)
    ]
    if params:
        counters = result["iacc"]
        if (
            counters["acks"] != result["sent"]
            or counters["qps"] != summary["flows"]
            or (summary["flows"] and not counters["refreshes"])
        ):
            raise ValueError("incomplete IACC feedback")
        summary.update(counters)
    return dict(**summary, seed=case["seed"], mean_ns=fmean(elapsed), elapsed_ns=elapsed)


def measure(paths, params, output):
    # Independent guests. No concurrent candidate evaluation or shared simulation state.
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lambda path: simulate(path, params, output), paths))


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

    params = algorithms.parse((ALGORITHM_DIR / "iacc_seed.py").read_text(encoding="utf8"))
    output.mkdir(parents=True, exist_ok=True)
    save(output / "routing.json", dict(iacc_x1000=params, interface="lb.global.v1"))

    def build(code):
        return Router(cc.compile_policy(code, routing=True), params)

    return execute_moe(source, paths, output, compile_fn=build)


RUNTIME_LB = Executor(
    frozenset({"lb.global.v1"}), "moe_ep128", "batch_times", cc.check_environment, route_runtime
)


def route_moe(tree, paths, output):
    from network_rsi.core import save
    from network_rsi.executors import moe_balance

    # Fixed native IACC for every routing policy, including the trace baseline.
    params = algorithms.parse((ALGORITHM_DIR / "iacc_seed.py").read_text(encoding="utf8"))
    start = time.monotonic()
    prepared = [moe_balance.prepare(tree, path, output) for path in paths]
    save(
        output / "routing.json",
        dict(iacc_x1000=params, window_us=moe_balance.WINDOW_US),
    )
    placed = time.monotonic()
    rows = measure([p for p, _ in prepared], params, output)
    for row, (_, stats) in zip(rows, prepared, strict=True):
        if sum(stats["l1_dispatch_packets"]) != row["cross_assignments"]:
            raise ValueError("L1 volume mismatch")
        row["placement"] = stats
    return rows, dict(
        placement_seconds=placed - start, simulation_seconds=time.monotonic() - placed
    )


FABRIC_BALANCE = Executor(
    frozenset({"lb.ep128.v1"}), "moe_ep128", "batch_times", check_ns3, route_moe
)
ROUTING = Executor(frozenset({"lb.weight.v1"}), "two_path", "flow_counts", check_ns3, route)
MOE = Executor(
    frozenset({"cc.global.v1"}),
    "moe_ep128",
    "batch_times",
    cc.check_environment,
    execute_moe,
)
IACC = Executor(
    frozenset({"cc.iacc.params.v1"}), "moe_ep128", "batch_times", check_ns3, execute_moe
)
