"""Compatibility API for the original two-path evaluator and offline scripts."""

from dataclasses import replace
from functools import partial
from pathlib import Path
import os

from network_rsi import algorithms, executors, evaluation, policy
from network_rsi.adrs_callback import development
from network_rsi.core import Experiment
from network_rsi.scenarios import HERE, ROUTES, route_cases
from network_rsi.simulator import simulate_batch
from network_rsi.trials import record, trials_dir

SCENARIOS = HERE / "scenarios.json"


def scenarios(split):
    return route_cases(HERE, split)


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
    from network_rsi.evolution import duplicate_weight

    folder = Path(os.environ.get("RSI_RUN", "."))
    workload = replace(ROUTES, cases=lambda root, split: scenarios(split))
    backend = replace(executors.ROUTING, run=partial(executors.route, backend=simulate_batch))
    exp = Experiment(
        folder, algorithms.BALANCE, workload, backend, evaluation.OBJECTIVES["routing_quality"]
    )
    return development(exp, Path(program_path).read_text(encoding="utf8"), duplicate_weight)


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
