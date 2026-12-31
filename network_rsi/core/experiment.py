"""Shared UB simulation. No search engine, model or replay dependencies."""

from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path

from network_rsi.algorithms.ub_cc import check_source, compile_plugin
from network_rsi.core import SPLITS, read, save
from network_rsi.core.specs import LB, EvaluationSpec, experiment_to_dict, source
from network_rsi.evaluation.objectives import ub_composite
from network_rsi.executors.ub import UbPlugins, check_ub, run_ub_plugin
from network_rsi.scenarios.network import cases_ub, prepare_network


def new_folder(parent, task):
    folder = parent / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{task}"
    folder.mkdir(parents=True)
    return folder


def prepare(spec, folder):
    check_ub()
    fixed = source(spec.fixed, spec.fixed_task, spec.base)
    check_source(fixed, routing=spec.fixed_task == LB)
    manifest = prepare_network(spec.base, folder, network=spec.network)
    save(folder / "manifest.json", manifest)
    save(folder / "experiment.json", experiment_to_dict(spec))
    (folder / "fixed.cc").write_text(fixed, encoding="utf8")
    return Simulation(folder, spec.task, spec.evaluation)


@dataclass
class Simulation:
    folder: Path
    task: str
    evaluation: EvaluationSpec

    @cached_property
    def fixed(self):
        return compile_plugin(
            (self.folder / "fixed.cc").read_text(encoding="utf8"),
            routing=self.task != LB,
        )

    def build(self, code):
        routing = self.task == LB
        candidate = compile_plugin(code, routing=routing)
        return (
            UbPlugins(self.fixed, candidate)
            if routing
            else UbPlugins(candidate, self.fixed)
        )

    def execute(self, plugins, split, label):
        if split not in SPLITS:
            raise ValueError("unknown split")
        cases = cases_ub(self.folder, split)
        rows, _ = run_ub_plugin(plugins, cases, self.folder / "sim" / label / split)
        expected = read(self.folder / "manifest.json")["splits"][split]
        if not rows or [[r["name"], r["seed"]] for r in rows] != expected:
            raise ValueError(f"incomplete or mismatched {split} observations")
        return rows

    def assess(self, rows, baseline):
        return ub_composite(
            rows, baseline, self.evaluation.weights, metrics=self.evaluation.metrics
        )
