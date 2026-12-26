"""Compatibility API for existing parameter-search and replay scripts."""

from dataclasses import replace
from functools import partial
import os
from pathlib import Path

from network_rsi import algorithms, executors, scenarios, whole_policy as cc
from network_rsi.adrs_callback import development
from network_rsi.algorithms import NAMES, BOUNDS, parse
from network_rsi.core import Experiment, Objective
from network_rsi.evaluation import scores
from network_rsi.executors import measure, simulate
from network_rsi.prompts import PARAMETERS as PROMPT
from network_rsi.scenarios import cases


def legacy_evaluate(program_path, algorithm, backend):
    from network_rsi.evolution import PROFILES

    def score(rows, reference):
        return dict(metrics=scores(rows, reference), observations=rows)

    run = partial(executors.execute_moe, compile_fn=cc.compile_policy, measure_fn=measure)
    exp = Experiment(
        Path(os.environ["RSI_RUN"]),
        algorithm,
        scenarios.MOE,
        replace(backend, run=run),
        Objective("batch_times", score),
    )
    return development(
        exp, Path(program_path).read_text(encoding="utf8"), PROFILES[algorithm.interface].duplicate
    )


def evaluate(program_path):
    return legacy_evaluate(program_path, algorithms.PARAMETERS, executors.IACC)


__all__ = ["NAMES", "BOUNDS", "parse", "cases", "measure", "simulate", "scores", "evaluate", "PROMPT"]
