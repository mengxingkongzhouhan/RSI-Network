"""Evaluate two-path weight formulas and provide their standalone ADRS callback."""

import os
from dataclasses import replace
from functools import partial
from pathlib import Path

from network_rsi import algorithms, evaluation, executors
from network_rsi.algorithms import policy
from network_rsi.builders import BUILDERS
from network_rsi.core import Experiment
from network_rsi.core.paths import PACKAGE as HERE
from network_rsi.core.paths import SCENARIO_DIR
from network_rsi.core.specs import get_task
from network_rsi.evolution.adrs_callback import development
from network_rsi.evolution.trials import record, trials_dir
from network_rsi.executors.simulator import simulate_batch
from network_rsi.scenarios import ROUTES, route_cases

SCENARIOS = SCENARIO_DIR / "scenarios.json"


def scenarios(split):
    return route_cases(SCENARIO_DIR, split)


def prepare(code, spec):
    tree, size = policy.parse_policy(code)
    return tree, size, algorithms.weights(tree, spec)


def experiment(code, split, backend=simulate_batch):
    _, _, jobs = prepare(code, scenarios(split))
    return measure(jobs, backend(jobs))


def measure(jobs, results):
    rows = executors.routing_rows(jobs, results)
    return evaluation.flows(rows, rows)


def evaluate(program_path):
    from network_rsi.core import registry

    folder = Path(os.environ.get("RSI_RUN", "."))
    workload = replace(ROUTES, cases=lambda root, split: scenarios(split))
    backend = replace(executors.ROUTING, run=partial(executors.route, backend=simulate_batch))
    exp = Experiment(
        folder,
        registry.ALGORITHMS["lb.weight.v1"],
        workload,
        backend,
        evaluation.OBJECTIVES["routing_quality"],
        BUILDERS["identity"],
    )
    return development(
        exp,
        Path(program_path).read_text(encoding="utf8"),
        get_task("lb.weight.v1").evolution.duplicate_reason,
    )


__all__ = [
    "record",
    "trials_dir",
    "evaluate",
    "experiment",
    "measure",
    "prepare",
    "scenarios",
    "HERE",
    "SCENARIOS",
]
