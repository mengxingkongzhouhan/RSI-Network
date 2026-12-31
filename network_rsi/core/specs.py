"""Typed experiment configuration and algorithm task contracts.

The YAML files are deliberately separated into three kinds:

* ``tasks/``         - what algorithm is evolved (interface, parser, prompt, seeds, limits)
* ``environments/``  - where it runs (simulator, guest VM, real network)
* ``experiments/``   - how one experiment combines a task, environment, workload and evaluation
"""

import json
import math
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import yaml

from network_rsi.core.paths import ROOT

TASK_DIR = ROOT / "tasks"
ENVIRONMENT_DIR = ROOT / "environments"
PRESET_DIR = ROOT / "presets"


def resource_path(value: str) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


@dataclass(frozen=True)
class SeedSpec:
    text: str

    def read(self) -> str:
        return self.text


@dataclass(frozen=True)
class EvolutionSpec:
    """Everything a search engine needs to know about one evolution task."""

    kind: str
    language: str
    max_code_length: int
    max_tokens: int
    timeout: int
    duplicate: str
    prompt: Path | None = None
    api_header: Path | None = None
    api_namespace: str | None = None
    api_stop: str | None = None
    workloads: str = ""
    rewrite: str = ""
    diff_rewrite: str = ""
    offline_sources: tuple[str, ...] = ()
    offline_formula: bool = False
    allow_diff: bool = False
    top_programs: int | None = None
    shared_budget: bool = False
    resume_env: str | None = None

    def duplicate_reason(self, trial: dict) -> str:
        return self.duplicate.format(
            candidate=trial.get("candidate", ""),
            score=trial.get("metrics", {}).get("combined_score", 0.0),
        )

    def offline_generator(self, initial=None) -> Callable[[int], str] | None:
        if self.offline_formula:
            from network_rsi.evolution.offline import example

            return example
        if self.offline_sources:
            sources = tuple(s for s in self.offline_sources if s != initial) or self.offline_sources

            def generate(index: int) -> str:
                return sources[index % len(sources)]

            return generate
        return None

    def prompt_text(
        self, named_workloads: tuple[str, ...] | list[str] = (), *, diff: bool = False,
        cpp_dedup: str = "structure",
    ) -> str:
        if self.prompt is None:
            return ""
        text = self.prompt.read_text(encoding="utf8")
        if "{{api_types}}" in text:
            if self.api_header is None:
                raise ValueError(f"{self.prompt.name} uses {{{{api_types}}}} without api_header")
            api = self.api_header.read_text(encoding="utf8")
            if self.api_namespace:
                marker = f"namespace {self.api_namespace} {{"
                if marker not in api:
                    raise ValueError(f"{self.api_header.name} has no {marker}")
                api = api.split(marker, 1)[1]
            if self.api_stop:
                if self.api_stop not in api:
                    raise ValueError(f"{self.api_header.name} has no {self.api_stop}")
                api = api.split(self.api_stop, 1)[0]
            text = text.replace("{{api_types}}", api.strip("\n"))
        workloads = ", ".join(named_workloads) if named_workloads else self.workloads
        if "{{workloads}}" in text and not workloads:
            raise ValueError(f"{self.prompt.name} uses {{{{workloads}}}} without names")
        text = text.replace("{{workloads}}", workloads)
        text = text.replace(
            "{{cpp_search}}",
            "Numeric tuning is allowed. Change meaningful parameters or redesign the logic."
            if cpp_dedup == "parameters" else
            "Make a structural change. Numeric-only edits are rejected.",
        )
        return text.replace("{{rewrite}}", self.diff_rewrite if diff else self.rewrite)


@dataclass(frozen=True)
class TaskSpec:
    """A declarative algorithm task; it never knows where it will be executed."""

    id: str
    suffix: str
    parser: str
    builder: str
    seeds: dict[str, SeedSpec]
    evolution: EvolutionSpec | None = None


@dataclass(frozen=True)
class ScenarioSpec:
    workload: str
    path: Path
    cases: dict[str, tuple[str, ...]] | None = None
    network: dict | None = None


@dataclass(frozen=True)
class EvaluationSpec:
    objective: str
    weights: dict[str, float] | None = None
    metrics: dict[str, float] | None = None


@dataclass(frozen=True)
class SearchSpec:
    engine: str = "adrs"
    iterations: int = 1
    islands: int = 1
    migration_interval: int = 50
    diff_based_evolution: bool = False
    cpp_dedup: str = "structure"


@dataclass(frozen=True)
class EnvironmentSpec:
    id: str
    kind: str
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PromotionStage:
    name: str
    environment: str
    split: str = "validation"
    min_score: float = 1.0


@dataclass(frozen=True)
class ExperimentSpec:
    task: str
    mode: str
    scenario: ScenarioSpec
    environment: str
    evaluation: EvaluationSpec
    search: SearchSpec
    initial: str
    baseline: str | None = None
    candidates: dict[str, str] = field(default_factory=dict)
    base: Path = ROOT
    promotion: tuple[PromotionStage, ...] = ()
    fixed: str | None = None

    @property
    def fixed_task(self):
        if self.fixed is None:
            return None
        return "ub.dcqcn.v1" if self.task == "ub.lb.v1" else "ub.lb.v1"


def _require_mapping(value, what):
    if not isinstance(value, dict):
        raise ValueError(f"{what} must be a mapping")
    return value


def _check_fields(value, what, required, optional=()):
    if set(value) - set(required) - set(optional):
        raise ValueError(f"{what} has unknown fields: {sorted(set(value) - set(required) - set(optional))}")
    if not set(required) <= set(value):
        raise ValueError(f"{what} is missing fields: {sorted(set(required) - set(value))}")


def parse_scenario(data: dict, base: Path) -> ScenarioSpec:
    data = _require_mapping(data, "scenario")
    _check_fields(data, "scenario", ("type", "spec"), ("cases",))
    cases = data.get("cases")
    if cases is not None:
        if not isinstance(cases, dict) or set(cases) - {"development", "validation"}:
            raise ValueError("scenario.cases must map development/validation to case name lists")
        normalized = {}
        for split, names in cases.items():
            if not isinstance(names, list) or not names or any(type(n) is not str for n in names):
                raise ValueError(f"scenario.cases.{split} must be a nonempty list of strings")
            if len(set(names)) != len(names):
                raise ValueError(f"scenario.cases.{split} contains duplicate names")
            normalized[split] = tuple(names)
        cases = normalized
    return ScenarioSpec(workload=data["type"], path=(base / data["spec"]).resolve(), cases=cases)


def parse_search(data: dict | None) -> SearchSpec:
    if data is None:
        return SearchSpec()
    data = _require_mapping(data, "evolution")
    _check_fields(
        data,
        "evolution",
        (),
        ("engine", "iterations", "islands", "migration_interval", "diff_based_evolution", "cpp_dedup"),
    )
    engine = data.get("engine", "adrs")
    iterations = data.get("iterations", 1)
    islands = data.get("islands", 1)
    interval = data.get("migration_interval", 50)
    diff = data.get("diff_based_evolution", False)
    cpp_dedup = data.get("cpp_dedup", "structure")
    if cpp_dedup not in ("structure", "parameters"):
        raise ValueError("evolution.cpp_dedup must be structure or parameters")
    if not isinstance(engine, str) or not engine:
        raise ValueError("evolution.engine must be a nonempty string")
    for name, value, maximum in (
        ("iterations", iterations, 100),
        ("islands", islands, 100),
        ("migration_interval", interval, 10000),
    ):
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"evolution.{name} must be an integer in [1, {maximum}]")
    if type(diff) is not bool:
        raise ValueError("evolution.diff_based_evolution must be boolean")
    return SearchSpec(engine=engine, iterations=iterations, islands=islands,
                      migration_interval=interval, diff_based_evolution=diff, cpp_dedup=cpp_dedup)


UB_METRICS = {"mean_fct", "max_fct", "p99_fct", "throughput", "fairness", "queue_bytes"}
UB_TASKS = {"congestion_control": "ub.dcqcn.v1", "load_balancing": "ub.lb.v1"}


def parse_evaluation(config: dict) -> EvaluationSpec:
    objective = config.get("evaluation")
    metrics = None
    if isinstance(objective, dict):
        _check_fields(objective, "evaluation", ("metrics",))
        metrics = objective["metrics"]
        if isinstance(metrics, list) and all(isinstance(k, str) for k in metrics):
            if len(set(metrics)) != len(metrics):
                raise ValueError("duplicate evaluation metrics")
            metrics = dict.fromkeys(metrics, 1.0)
        if not isinstance(metrics, dict) or not metrics or set(metrics) - UB_METRICS:
            raise ValueError(f"evaluation.metrics must select from {sorted(UB_METRICS)}")
        if any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0
               for v in metrics.values()):
            raise ValueError("metric weights must be positive and finite")
        objective = "ub_composite"
    elif objective == "ub_composite":
        raise ValueError("use evaluation.metrics to select UB metrics")
    if not isinstance(objective, str) or not objective:
        raise ValueError("evaluation must be a nonempty objective name")
    weights = config.get("evaluation_weights")
    if weights is not None:
        if not isinstance(weights, dict) or not weights:
            raise ValueError("evaluation_weights must be a nonempty case -> weight mapping")
        for name, value in weights.items():
            if type(name) is not str or type(value) not in (int, float) or value <= 0:
                raise ValueError("evaluation_weights values must be positive numbers")
            if value != value or value in (float("inf"), float("-inf")):
                raise ValueError("evaluation_weights values must be finite")
        weights = dict(weights)
    return EvaluationSpec(objective=objective, weights=weights, metrics=metrics)


def parse_experiment(config: dict, base: Path) -> ExperimentSpec:
    """Validate an experiment YAML mapping and return a typed specification."""

    config = _require_mapping(config, "experiment")
    _check_fields(
        config,
        "experiment",
        ("task", "mode", "algorithm", "evaluation"),
        ("evolution", "evaluation_weights", "promotion", "network", "scenario", "environment"),
    )
    mode = config["mode"]
    if mode not in ("run", "compare", "evolve"):
        raise ValueError("mode must be run, compare or evolve")
    algorithm = _require_mapping(config["algorithm"], "algorithm")
    task = UB_TASKS.get(config["task"], config["task"])
    fixed = None
    baseline = algorithm.get("baseline")
    if ("network" in config) == ("scenario" in config):
        raise ValueError("choose exactly one of network or scenario")
    if "network" in config:
        if task not in UB_TASKS.values():
            raise ValueError("network requires congestion_control or load_balancing")
        network = _require_mapping(config["network"], "network")
        _check_fields(network, "network", ("topology", "traffic"),
                      ("attributes", "stop_ms", "cases"))
        scenario = ScenarioSpec("ub_case", base.resolve(), network=network)
    else:
        scenario = parse_scenario(config["scenario"], base)
    if "cc" in algorithm or "lb" in algorithm:
        if task not in UB_TASKS.values() or scenario.workload != "ub_case":
            raise ValueError("paired CC/LB requires a UB task and UB scenario")
        _check_fields(algorithm, "algorithm", ("cc", "lb"), ("baseline", "candidates"))
        primary, other = ("lb", "cc") if task == "ub.lb.v1" else ("cc", "lb")
        initial, fixed = algorithm[primary], algorithm[other]
        if isinstance(baseline, dict):
            _check_fields(baseline, "algorithm.baseline", ("cc", "lb"))
            baseline = baseline[primary]
        if any(not isinstance(v, str) or not v for v in (initial, fixed)):
            raise ValueError("cc and lb must be seed names or source paths")
    else:
        _check_fields(algorithm, "algorithm", ("initial",), ("baseline", "candidates"))
        initial = algorithm["initial"]
        if task == "ub.lb.v1":
            fixed = "dcqcn"
        elif "network" in config:
            fixed = "ecmp"
    if baseline is not None and (not isinstance(baseline, str) or not baseline):
        raise ValueError("baseline must be a seed name or source path")
    candidates = algorithm.get("candidates") or {}
    if not isinstance(candidates, dict):
        raise ValueError("algorithm.candidates must be a mapping")
    environment = config.get("environment", "ns3_ub" if "network" in config else None)
    if not isinstance(environment, str) or not environment:
        raise ValueError("environment must be a nonempty string")
    stages = []
    for item in config.get("promotion") or []:
        _check_fields(item, "promotion stage", ("name", "environment"), ("split", "min_score"))
        if not isinstance(item["name"], str) or not item["name"]:
            raise ValueError("promotion stage name must be a nonempty string")
        if not isinstance(item["environment"], str) or not item["environment"]:
            raise ValueError("promotion stage environment must be a nonempty string")
        split = item.get("split", "validation")
        if split not in ("development", "validation"):
            raise ValueError("promotion stage split must be development or validation")
        score = item.get("min_score", 1.0)
        if type(score) not in (int, float) or not math.isfinite(score) or score <= 0:
            raise ValueError("promotion stage min_score must be positive and finite")
        stages.append(
            PromotionStage(
                name=item["name"],
                environment=item["environment"],
                split=split,
                min_score=float(score),
            )
        )
    names = [stage.name for stage in stages]
    if len(set(names)) != len(names):
        raise ValueError("promotion stage names must be unique")
    return ExperimentSpec(
        task=task,
        mode=mode,
        scenario=scenario,
        environment=environment,
        evaluation=parse_evaluation(config),
        search=parse_search(config.get("evolution")),
        initial=initial,
        fixed=fixed,
        baseline=baseline,
        candidates=dict(candidates),
        base=base,
        promotion=tuple(stages),
    )


def load_preset(alias: str, *, iterations: int | None = None, three_islands: bool = False):
    """Load a CLI preset and apply run-time iteration/island overrides."""

    path = PRESET_DIR / f"{alias}.yaml"
    if not path.is_file():
        raise ValueError(f"unknown preset: {alias}")
    config = _require_mapping(yaml.safe_load(path.read_text(encoding="utf-8-sig")), path.name)
    evolution = dict(config.get("evolution") or {})
    if iterations is not None:
        evolution["iterations"] = iterations
    if three_islands:
        evolution.update(islands=3, migration_interval=5)
    else:
        evolution.setdefault("islands", 1)
        evolution.setdefault("migration_interval", 50)
    config["evolution"] = evolution
    return config, path.parent


def _task_from_yaml(path: Path) -> TaskSpec:
    raw = _require_mapping(yaml.safe_load(path.read_text(encoding="utf-8-sig")), path.name)
    _check_fields(raw, path.name, ("id", "suffix", "parser", "builder"), ("seeds", "evolution"))
    task_id = raw.get("id")
    if not isinstance(task_id, str) or not task_id or task_id != path.stem:
        raise ValueError(f"{path.name}: id must match the file name")
    seeds = {}
    for name, item in (raw.get("seeds") or {}).items():
        if not isinstance(item, dict):
            raise ValueError(f"{path.name}: seed {name} must be a mapping")
        if set(item) == {"file"}:
            text = resource_path(item["file"]).read_text(encoding="utf8")
        elif set(item) == {"json"}:
            text = json.dumps(item["json"]) + "\n"
        else:
            raise ValueError(f"{path.name}: seed {name} needs exactly file or json")
        seeds[name] = SeedSpec(text)
    profile = None
    if raw.get("evolution") is not None:
        item = raw["evolution"]
        offline = item.get("offline", [])
        formula = offline == "formula"
        if formula:
            sources = ()
        elif isinstance(offline, list):
            sources = tuple(resource_path(value).read_text(encoding="utf8") for value in offline)
        else:
            raise ValueError(f"{path.name}: offline must be a list of files or 'formula'")
        profile = EvolutionSpec(
            kind=item["kind"],
            language=item.get("language", "python"),
            max_code_length=int(item["max_code_length"]),
            max_tokens=int(item["max_tokens"]),
            timeout=int(item.get("timeout", 120)),
            duplicate=item["duplicate"],
            prompt=resource_path(item["prompt"]) if item.get("prompt") else None,
            api_header=resource_path(item["api_header"]) if item.get("api_header") else None,
            api_namespace=item.get("api_namespace"),
            api_stop=item.get("api_stop"),
            workloads=item.get("workloads", ""),
            rewrite=item.get("rewrite", ""),
            diff_rewrite=item.get("diff_rewrite", ""),
            offline_sources=sources,
            offline_formula=formula,
            allow_diff=bool(item.get("allow_diff", False)),
            top_programs=item.get("top_programs"),
            shared_budget=bool(item.get("shared_budget", False)),
            resume_env=item.get("resume_env"),
        )
    return TaskSpec(id=task_id, suffix=raw["suffix"], parser=raw["parser"],
                    builder=raw["builder"], seeds=seeds, evolution=profile)


@lru_cache(maxsize=1)
def load_tasks() -> dict[str, TaskSpec]:
    files = sorted(TASK_DIR.glob("*.yaml"))
    if not files:
        raise ValueError(f"no task definitions in {TASK_DIR}")
    tasks = {}
    for path in files:
        task = _task_from_yaml(path)
        if task.id in tasks:
            raise ValueError(f"duplicate task definition: {task.id}")
        tasks[task.id] = task
    return tasks


def get_task(task_id: str) -> TaskSpec:
    return load_tasks()[task_id]


@lru_cache(maxsize=1)
def load_environments() -> dict[str, EnvironmentSpec]:
    files = sorted(ENVIRONMENT_DIR.glob("*.yaml"))
    environments = {}
    for path in files:
        raw = _require_mapping(yaml.safe_load(path.read_text(encoding="utf-8-sig")), path.name)
        _check_fields(raw, path.name, ("id", "kind"), ("options", "description"))
        if raw["id"] != path.stem:
            raise ValueError(f"{path.name}: id must match the file name")
        spec = EnvironmentSpec(id=raw["id"], kind=raw["kind"], options=dict(raw.get("options") or {}))
        if spec.id in environments:
            raise ValueError(f"duplicate environment definition: {spec.id}")
        environments[spec.id] = spec
    return environments


def experiment_to_dict(spec: ExperimentSpec) -> dict:
    cases = spec.scenario.cases
    return {
        "task": spec.task,
        "mode": spec.mode,
        "scenario": {
            "workload": spec.scenario.workload,
            "path": str(spec.scenario.path),
            "network": spec.scenario.network,
            "cases": {split: list(names) for split, names in cases.items()} if cases else None,
        },
        "environment": spec.environment,
        "evaluation": {
            "objective": spec.evaluation.objective,
            "weights": spec.evaluation.weights,
            "metrics": spec.evaluation.metrics,
        },
        "search": asdict(spec.search),
        "initial": spec.initial,
        "fixed": spec.fixed,
        "baseline": spec.baseline,
        "candidates": dict(spec.candidates),
        "base": str(spec.base),
        "promotion": [
            {
                "name": stage.name,
                "environment": stage.environment,
                "split": stage.split,
                "min_score": stage.min_score,
            }
            for stage in spec.promotion
        ],
    }


def experiment_from_dict(data: dict) -> ExperimentSpec:
    scenario = data["scenario"]
    cases = scenario.get("cases")
    evaluation = data["evaluation"]
    return ExperimentSpec(
        task=data["task"],
        mode=data["mode"],
        scenario=ScenarioSpec(
            workload=scenario["workload"],
            path=Path(scenario["path"]),
            network=scenario.get("network"),
            cases={k: tuple(v) for k, v in cases.items()} if cases else None,
        ),
        environment=data["environment"],
        evaluation=EvaluationSpec(
            objective=evaluation["objective"],
            metrics=evaluation.get("metrics"),
            weights=dict(evaluation["weights"]) if evaluation.get("weights") else None,
        ),
        search=SearchSpec(**data["search"]),
        initial=data["initial"],
        fixed=data.get("fixed"),
        baseline=data.get("baseline"),
        candidates=dict(data.get("candidates") or {}),
        base=Path(data.get("base", ROOT)),
        promotion=tuple(PromotionStage(**stage) for stage in data.get("promotion", [])),
    )


__all__ = [
    "EnvironmentSpec",
    "EvaluationSpec",
    "EvolutionSpec",
    "ExperimentSpec",
    "PRESET_DIR",
    "PromotionStage",
    "ScenarioSpec",
    "SearchSpec",
    "SeedSpec",
    "TASK_DIR",
    "TaskSpec",
    "load_environments",
    "load_preset",
    "load_tasks",
    "parse_experiment",
    "experiment_to_dict",
    "experiment_from_dict",
    "get_task",
    "resource_path",
]
