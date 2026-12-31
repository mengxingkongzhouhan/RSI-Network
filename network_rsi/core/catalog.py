"""Plugin catalog: resolves typed task/experiment specs to concrete objects."""

from dataclasses import replace
from functools import partial

from network_rsi import builders as builder_registry
from network_rsi import scenarios as scenario_defs
from network_rsi.algorithms import formats
from network_rsi.core.experiment import (
    SPLITS,
    Algorithm,
    Environment,
    Experiment,
    Objective,
    read,
    save,
)
from network_rsi.core.specs import (
    EvaluationSpec,
    ExperimentSpec,
    ScenarioSpec,
    load_environments,
    load_tasks,
)
from network_rsi.evaluation import OBJECTIVES
from network_rsi.executors import ns3_ub
from network_rsi.executors import ub as ub_exec


def filter_spec(spec, selection):
    """Return a scenario spec restricted to the selected case names."""

    if not isinstance(selection, dict):
        raise ValueError("scenario.cases must map each split to a list of case names")
    unknown = set(selection) - set(SPLITS)
    if unknown:
        raise ValueError(f"unknown scenario split {sorted(unknown)}")
    if isinstance(spec.get("cases"), list):
        cases = spec["cases"]
        for split, names in selection.items():
            if not isinstance(names, list) or not names or len(set(names)) != len(names):
                raise ValueError(f"scenario.cases.{split} must be a nonempty unique list")
            existing = {c["name"] for c in cases if c["split"] == split}
            missing = set(names) - existing
            if missing:
                raise ValueError(f"unknown {split} case {sorted(missing)}")
            keep = set(names)
            cases = [c for c in cases if c["split"] != split or c["name"] in keep]
        spec["cases"] = cases
        return spec
    if all(isinstance(spec.get(split), dict) for split in SPLITS):
        for split, names in selection.items():
            if not isinstance(names, list) or not names or len(set(names)) != len(names):
                raise ValueError(f"scenario.cases.{split} must be a nonempty unique list")
            cases = spec[split]["cases"]
            existing = {c["name"] for c in cases}
            missing = set(names) - existing
            if missing:
                raise ValueError(f"unknown {split} case {sorted(missing)}")
            keep = set(names)
            spec[split]["cases"] = [c for c in cases if c["name"] in keep]
        return spec
    raise ValueError("scenario.cases is not supported by this scenario format")


def selected_scenario(scenario, selection):
    def prepare(source, folder):
        spec = filter_spec(read(source), selection)
        if scenario is scenario_defs.UB:
            # UB directories are relative to the original JSON, not the run directory.
            return scenario.prepare(source, folder, spec=spec)
        selected = folder / "selected-spec.json"
        save(selected, spec)
        try:
            return scenario.prepare(selected, folder)
        finally:
            selected.unlink(missing_ok=True)

    return replace(scenario, prepare=prepare)


class Catalog:
    """All plugins and task definitions known to the current process."""

    def __init__(self, tasks=None, environment_specs=None):
        self.tasks = dict(tasks or load_tasks())
        self.environment_specs = dict(environment_specs or load_environments())
        self.algorithms = {
            task.id: Algorithm(task.id, task.suffix, formats.PARSERS[task.parser])
            for task in self.tasks.values()
        }
        self.builders = {
            task.id: builder_registry.BUILDERS[task.builder]
            for task in self.tasks.values()
        }
        self.scenarios = {s.format: s for s in (scenario_defs.MOE, scenario_defs.ROUTES,
                                                scenario_defs.INCAST, scenario_defs.UB)}
        self.seeds = {}
        for task in self.tasks.values():
            for name, seed in task.seeds.items():
                if name in self.seeds:
                    raise ValueError(f"duplicate seed name {name!r}")
                self.seeds[name] = (task.id, seed.read)
        self.adapters = {}
        adapter_groups = {
            "ns3_ub": (*ns3_ub.ADAPTERS, ub_exec.DCQCN),
        }
        for environment, backend in adapter_groups.items():
            for adapter in backend:
                for interface in adapter.interfaces:
                    self.adapters[environment, interface] = adapter
        for environment_spec in self.environment_specs.values():
            if environment_spec.kind == "real_network":
                from network_rsi.executors.real_network import build_environments

                for interface, adapter in build_environments(environment_spec).items():
                    self.adapters[environment_spec.id, interface] = adapter

    def source(self, value, task, base):
        if value in self.seeds:
            interface, make = self.seeds[value]
            if task != interface:
                raise ValueError(f"{value} requires {interface}")
            return make()
        return (base / value).read_text(encoding="utf-8-sig")

    def scenario(self, spec: ScenarioSpec):
        if spec.network is not None:
            from network_rsi.scenarios.network import prepare_network

            return replace(scenario_defs.UB, prepare=partial(prepare_network, network=spec.network))
        try:
            scenario = self.scenarios[spec.workload]
        except KeyError as exc:
            raise ValueError(f"unknown scenario format: {spec.workload}") from exc
        if spec.cases:
            scenario = selected_scenario(scenario, {s: list(v) for s, v in spec.cases.items()})
        return scenario

    def objective(self, spec: EvaluationSpec) -> Objective:
        try:
            objective = OBJECTIVES[spec.objective]
        except KeyError as exc:
            raise ValueError(f"unknown objective: {spec.objective}") from exc
        if spec.weights:
            objective = replace(objective, score=partial(objective.score, weights=spec.weights))
        if spec.metrics:
            objective = replace(objective, score=partial(objective.score, metrics=spec.metrics))
        return objective

    def environment(self, name, task) -> Environment:
        if name not in self.environment_specs:
            raise ValueError(f"unknown environment: {name}")
        try:
            return self.adapters[name, task]
        except KeyError as exc:
            raise ValueError(f"environment {name} does not support algorithm {task}") from exc

    def experiment(self, folder, spec: ExperimentSpec) -> Experiment:
        try:
            algorithm = self.algorithms[spec.task]
        except KeyError as exc:
            raise ValueError(f"unknown task: {spec.task}") from exc
        builder = self.builders[spec.task]
        if spec.fixed is not None:
            other = spec.fixed_task
            source = self.source(spec.fixed, other, spec.base)
            builder = builder_registry.paired_builder(
                builder, self.builders[other], self.algorithms[other].parse(source),
                optimize_lb=spec.task == "ub.lb.v1",
            )
        elif spec.evaluation.metrics and "queue_bytes" in spec.evaluation.metrics:
            raise ValueError("queue_bytes requires paired cc and lb plugins")
        return Experiment(
            folder,
            algorithm,
            self.scenario(spec.scenario),
            self.environment(spec.environment, spec.task),
            self.objective(spec.evaluation),
            builder,
        )


CATALOG = Catalog()


__all__ = ["CATALOG", "Catalog", "filter_spec", "selected_scenario"]
