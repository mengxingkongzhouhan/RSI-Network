"""Composition root for the CLI and for ADRS worker processes."""

import re
from datetime import datetime

from network_rsi import algorithms, executors, scenarios
from network_rsi.algorithms import cpp_controller as controller
from network_rsi.core import Experiment, run_experiment, save
from network_rsi.core.paths import ALGORITHM_DIR, PACKAGE, input_path
from network_rsi.evaluation import OBJECTIVES, rescore
from network_rsi.executors import qp_backend

HERE = PACKAGE
ALGORITHMS = {
    a.interface: a
    for a in (
        algorithms.CONTROLLER,
        algorithms.PARAMETERS,
        algorithms.BALANCE,
        algorithms.FABRIC_BALANCE,
        algorithms.RUNTIME_LB,
        algorithms.RDMA,
        algorithms.RDMA_POLICY,
    )
}
SCENARIOS = {s.format: s for s in (scenarios.MOE, scenarios.ROUTES, scenarios.INCAST)}
EXECUTORS = {
    ("ns3", interface): backend
    for backend in (
        executors.ROUTING,
        executors.MOE,
        executors.IACC,
        executors.FABRIC_BALANCE,
        executors.RUNTIME_LB,
    )
    for interface in backend.interfaces
}
EXECUTORS["alibaba_qp", algorithms.RDMA.interface] = qp_backend.RDMA
EXECUTORS["alibaba_qp", algorithms.RDMA_POLICY.interface] = qp_backend.POLICY
SEEDS = {
    **{name: (algorithms.RDMA.interface, lambda n=name: f'"{n}"\n') for name in algorithms.RDMA_MODES},
    "two_choice": (
        "lb.global.v1",
        lambda: (controller.NS3 / "examples/lb-legacy.cpp").read_text(encoding="utf8"),
    ),
    "random_l1": (
        "lb.global.v1",
        lambda: (controller.NS3 / "examples/lb-random.cpp").read_text(encoding="utf8"),
    ),
    "trace_random": (
        "lb.ep128.v1",
        lambda: "def weight_a(cap_a, cap_b, bg_a, bg_b, delay_a, delay_b, offered):\n    return 1.0\n",
    ),
    "iacc": ("cc.global.v1", controller.seed),
    "iacc_parameters": (
        "cc.iacc.params.v1",
        lambda: (ALGORITHM_DIR / "iacc_seed.py").read_text(encoding="utf8"),
    ),
    "equal_split": (
        "lb.weight.v1",
        lambda: (ALGORITHM_DIR / "initial_program.py").read_text(encoding="utf8"),
    ),
}


def assemble(folder, plan):
    task = plan["task"]
    try:
        return Experiment(
            folder,
            ALGORITHMS[task],
            SCENARIOS[plan["workload"]],
            EXECUTORS[plan["executor"], task],
            OBJECTIVES[plan["evaluation"]],
        )
    except KeyError as exc:
        raise ValueError(f"unknown plugin or unsupported backend: {exc}") from exc


def source(value, task, base):
    if value in SEEDS:
        interface, make = SEEDS[value]
        if task != interface:
            raise ValueError(f"{value} requires {interface}")
        return make()
    return input_path(base / value).read_text(encoding="utf-8-sig")


def validate_options(config, allowed, required=()):
    if not isinstance(config, dict) or not set(required) <= set(config) <= set(allowed):
        raise ValueError(
            f"expected fields {required} with optional fields {set(allowed) - set(required)}"
        )


def launch(root, config, base, *, live=False, key=None, legacy=False):
    fields = ("task", "mode", "algorithm", "scenario", "executor", "evaluation")
    validate_options(config, (*fields, "evolution"), fields)
    mode, task = config["mode"], config["task"]
    if mode not in ("run", "compare", "evolve") or (live and mode != "evolve"):
        raise ValueError("choose run, compare or evolve; only evolve supports --live")
    data, algo = config["scenario"], config["algorithm"]
    validate_options(data, ("type", "spec"), ("type", "spec"))
    validate_options(algo, ("initial", "baseline", "candidates"), ("initial",))
    evolution = config.get("evolution", {})
    validate_options(
        evolution, ("engine", "iterations", "islands", "migration_interval", "diff_based_evolution")
    )
    plan = dict(
        task=task,
        mode=mode,
        scenario=str(input_path(base / data["spec"]).resolve()),
        workload=data["type"],
        executor=config["executor"],
        evaluation=config["evaluation"],
        evolution=evolution,
    )
    label = ("deepseek" if live else "offline") if mode == "evolve" else mode
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder = root / "runs" / f"{stamp}-{label}-{task}"
    exp = assemble(folder, plan)
    sources = {"initial": source(algo["initial"], task, base)}
    if mode != "run":
        sources["baseline"] = source(algo.get("baseline", algo["initial"]), task, base)
    if mode == "compare":
        for name, value in algo.get("candidates", {}).items():
            if (
                not re.fullmatch("[a-z][a-z0-9_-]{0,48}", name)
                or name
                in {
                    "baseline",
                    "initial",
                    "frozen",
                    "winner",
                    "iacc_seed",
                    "initial_program",
                    "con",
                    "prn",
                    "aux",
                    "nul",
                }
                or re.fullmatch("(com|lpt)[1-9]", name)
            ):
                raise ValueError(f"invalid or reserved candidate label {name!r}")
            sources[name] = source(value, task, base)
        if len(set(sources.values())) < 2:
            raise ValueError("compare requires at least two different algorithms")
    for code in sources.values():
        exp.algorithm.parse(code)
    search = None
    if mode == "evolve":
        from network_rsi.evolution.search import build_search

        search = build_search(plan, live, key)
    folder.mkdir(parents=True)
    print(f"Experiment: {folder}", flush=True)
    save(folder / "settings.json", config)
    archive = run_experiment(exp, plan, sources, search)
    results = rescore(archive)
    save(folder / "scores.json", results)
    if legacy:
        from network_rsi.reports.legacy_reports import export

        unpaced = {}
        if exp.scenario.format == "moe_ep128":
            for split, path in (
                ("validation", folder / "validation" / "unpaced"),
                ("development", folder / "reference-unpaced"),
            ):
                unpaced[split] = executors.measure(exp.scenario.cases(folder, split), None, path)
        export(exp, plan, archive, results, live, unpaced)
    return folder, results


def defaults(task, rounds, three_islands=False):
    seed = next(k for k, (interface, _) in SEEDS.items() if interface == task)
    balance = task == "lb.weight.v1"
    return dict(
        mode="evolve",
        task=task,
        algorithm=dict(initial=seed, baseline="random_l1")
        if task == "lb.global.v1"
        else dict(initial=seed),
        scenario=dict(
            type="two_path" if balance else "moe_ep128",
            spec="scenarios/scenarios.json" if balance else "scenarios/moe.json",
        ),
        executor="ns3",
        evaluation="routing_quality" if balance else "batch_latency",
        evolution=dict(
            engine="adrs",
            iterations=rounds,
            islands=3 if three_islands else 1,
            migration_interval=5 if three_islands else 50,
        ),
    )
