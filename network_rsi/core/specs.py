"""The two UB plugin roles and the shared experiment file."""

import math
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from network_rsi.core.paths import ROOT

DEFAULT_EXPERIMENT = ROOT / "experiments/network.yaml"
CC = "ub.dcqcn.v1"
LB = "ub.lb.v1"
TASKS = {"congestion_control": CC, "load_balancing": LB}
UB_METRICS = {"mean_fct", "max_fct", "p99_fct", "throughput", "fairness", "queue_bytes"}


@dataclass(frozen=True)
class EvolutionSpec:
    kind: str
    prompt: Path
    api_header: Path
    workloads: str
    rewrite: str
    diff_rewrite: str
    duplicate: str
    max_code_length: int
    max_tokens: int
    timeout: int
    top_programs: int = 2

    def prompt_text(self, names=(), *, diff=False, cpp_dedup="structure"):
        text = self.prompt.read_text(encoding="utf8")
        if "{{api_types}}" in text:
            text = text.replace(
                "{{api_types}}", self.api_header.read_text(encoding="utf8")
            )
        text = text.replace("{{workloads}}", ", ".join(names) or self.workloads)
        text = text.replace(
            "{{cpp_search}}",
            "Numeric tuning is allowed. Change meaningful parameters or redesign the logic."
            if cpp_dedup == "parameters"
            else "Make a structural change. Numeric-only edits are rejected.",
        )
        return text.replace("{{rewrite}}", self.diff_rewrite if diff else self.rewrite)


@dataclass(frozen=True)
class Task:
    seeds: dict[str, Path]
    evolution: EvolutionSpec

    def offline_generator(self, initial):
        alternatives = [p.read_text(encoding="utf8") for p in self.seeds.values()]
        choices = [code for code in alternatives if code != initial]
        if not choices:
            raise ValueError("no distinct offline candidates available")
        return lambda i: choices[i % len(choices)]


@lru_cache
def get_task(task):
    if task not in (CC, LB):
        raise ValueError(f"unknown UB task {task}")
    data = yaml.safe_load((ROOT / "tasks" / f"{task}.yaml").read_text(encoding="utf8"))
    profile = data["evolution"]
    if data["id"] != task or TASKS[profile["kind"]] != task:
        raise ValueError(f"inconsistent task definition for {task}")
    for k in ("prompt", "api_header"):
        profile[k] = ROOT / profile[k]
    return Task(
        {name: ROOT / path for name, path in data["seeds"].items()},
        EvolutionSpec(**profile),
    )


def source(value, task, base):
    path = get_task(task).seeds.get(value, base / value)
    return path.read_text(encoding="utf-8-sig")


@dataclass(frozen=True)
class EvaluationSpec:
    metrics: dict[str, float]
    weights: dict[str, float] | None = None


@dataclass(frozen=True)
class SearchSpec:
    iterations: int = 1
    islands: int = 1
    migration_interval: int = 50
    diff_based_evolution: bool = False
    cpp_dedup: str = "structure"


@dataclass(frozen=True)
class ExperimentSpec:
    task: str
    initial: str
    fixed: str
    baseline: str
    network: dict
    evaluation: EvaluationSpec
    search: SearchSpec
    base: Path

    @property
    def fixed_task(self):
        return CC if self.task == LB else LB


def _require_mapping(value, what):
    if not isinstance(value, dict):
        raise ValueError(f"{what} must be a mapping")
    return value


def _check_fields(value, what, required, optional=()):
    if set(value) - set(required) - set(optional):
        raise ValueError(
            f"{what} has unknown fields: {sorted(set(value) - set(required) - set(optional))}"
        )
    if not set(required) <= set(value):
        raise ValueError(
            f"{what} is missing fields: {sorted(set(required) - set(value))}"
        )


def parse_search(data: dict | None) -> SearchSpec:
    if data is None:
        return SearchSpec()
    data = _require_mapping(data, "evolution")
    _check_fields(
        data,
        "evolution",
        (),
        (
            "iterations",
            "islands",
            "migration_interval",
            "diff_based_evolution",
            "cpp_dedup",
        ),
    )
    iterations = data.get("iterations", 1)
    islands = data.get("islands", 1)
    interval = data.get("migration_interval", 50)
    diff = data.get("diff_based_evolution", False)
    cpp_dedup = data.get("cpp_dedup", "structure")
    if cpp_dedup not in ("structure", "parameters"):
        raise ValueError("evolution.cpp_dedup must be structure or parameters")
    for name, value, maximum in (
        ("iterations", iterations, 100),
        ("islands", islands, 100),
        ("migration_interval", interval, 10000),
    ):
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"evolution.{name} must be an integer in [1, {maximum}]")
    if type(diff) is not bool:
        raise ValueError("evolution.diff_based_evolution must be boolean")
    return SearchSpec(
        iterations=iterations,
        islands=islands,
        migration_interval=interval,
        diff_based_evolution=diff,
        cpp_dedup=cpp_dedup,
    )


def _weights(values, field):
    if not isinstance(values, dict) or not values:
        raise ValueError(f"{field} requires a nonempty mapping")
    for key, weight in values.items():
        if (
            not isinstance(key, str)
            or type(weight) not in (int, float)
            or not math.isfinite(weight)
            or weight <= 0
        ):
            raise ValueError(f"{field} weights must be positive finite numbers")
    return values


def parse_evaluation(config):
    data = _require_mapping(config["evaluation"], "evaluation")
    _check_fields(data, "evaluation", ("metrics",))
    metrics = data["metrics"]
    if isinstance(metrics, list) and all(isinstance(k, str) for k in metrics):
        if len(set(metrics)) != len(metrics):
            raise ValueError("duplicate evaluation metrics")
        metrics = dict.fromkeys(metrics, 1.0)
    metrics = _weights(metrics, "evaluation.metrics")
    if set(metrics) - UB_METRICS:
        raise ValueError(f"expected metrics from {sorted(UB_METRICS)}")
    weights = config.get("evaluation_weights")
    return EvaluationSpec(
        metrics,
        _weights(weights, "evaluation_weights") if weights is not None else None,
    )


def parse_experiment(config, base):
    _require_mapping(config, "experiment")
    _check_fields(
        config,
        "experiment",
        ("task", "algorithm", "network", "evaluation"),
        ("evaluation_weights", "evolution"),
    )
    if config["task"] not in TASKS:
        raise ValueError("task must be congestion_control or load_balancing")
    task = TASKS[config["task"]]
    active, fixed = ("lb", "cc") if task == LB else ("cc", "lb")
    algorithm = _require_mapping(config["algorithm"], "algorithm")
    _check_fields(algorithm, "algorithm", ("cc", "lb"), ("baseline",))
    baseline = algorithm.get("baseline", algorithm[active])
    if isinstance(baseline, dict):
        _check_fields(baseline, "algorithm.baseline", ("cc", "lb"))
        baseline = baseline[active]
    if not all(
        isinstance(v, str) and v
        for v in (baseline, algorithm[active], algorithm[fixed])
    ):
        raise ValueError("algorithm values must be seed names or C++ paths")
    network = _require_mapping(config["network"], "network")
    _check_fields(
        network, "network", ("topology", "traffic"), ("cases", "attributes", "stop_ms")
    )
    return ExperimentSpec(
        task,
        algorithm[active],
        algorithm[fixed],
        baseline,
        network,
        parse_evaluation(config),
        parse_search(config.get("evolution")),
        base.resolve(),
    )


def load_experiment(path=DEFAULT_EXPERIMENT, *, iterations=None):
    config = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if iterations is not None:
        config.setdefault("evolution", {})["iterations"] = iterations
    return parse_experiment(config, path.parent)


def experiment_to_dict(spec):
    return {**asdict(spec), "base": str(spec.base)}


def experiment_from_dict(data):
    return ExperimentSpec(
        **{
            **data,
            "base": Path(data["base"]),
            "search": SearchSpec(**data["search"]),
            "evaluation": EvaluationSpec(**data["evaluation"]),
        }
    )
