"""Experiment contracts and lifecycle. No model, workload or simulator imports."""

import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Callable

from network_rsi.core.specs import ExperimentSpec, experiment_to_dict

SPLITS = ("development", "validation")


class InvalidCandidate(ValueError):
    """Only candidate errors may become negative search feedback."""


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf8"
    )
    tmp.replace(path)


def digest(source):
    return sha256(source.encode()).hexdigest()


@dataclass(frozen=True)
class Program:
    payload: object
    fingerprint: str
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Algorithm:
    interface: str
    suffix: str
    parse: Callable[[str], Program]


@dataclass(frozen=True)
class Scenario:
    format: str
    prepare: Callable[[Path, Path], dict]  # source, run directory -> split manifest
    cases: Callable[[Path, str], object]


@dataclass(frozen=True)
class Environment:
    interfaces: frozenset
    scenario_format: str
    observation_format: str
    check: Callable[[], None]
    run: Callable[[object, object, Path], tuple[list, dict]]


@dataclass(frozen=True)
class Objective:
    observation_format: str
    score: Callable[[list, list], dict]


@dataclass(frozen=True)
class Experiment:
    folder: Path
    algorithm: Algorithm
    scenario: Scenario
    environment: Environment
    objective: Objective

    def __post_init__(self):
        if self.algorithm.interface not in self.environment.interfaces:
            raise ValueError(f"Unsupported algorithm interface: {self.algorithm.interface}")
        if self.scenario.format != self.environment.scenario_format:
            raise ValueError(f"Incompatible workload: {self.scenario.format}")
        if self.environment.observation_format != self.objective.observation_format:
            raise ValueError(f"Incompatible observations: {self.environment.observation_format}")

    def execute(self, program, split, label):
        if split not in SPLITS:
            raise ValueError("unknown split")
        cases = self.scenario.cases(self.folder, split)
        target = self.folder / "sim" / label / split
        rows, timing = self.environment.run(program.payload, cases, target)
        if not rows:
            raise RuntimeError("executor returned no observations")
        manifest = self.folder / "manifest.json"
        if manifest.exists():
            check_rows(rows, split, read(manifest))
        return rows, {**program.metadata, **timing}

    def assess(self, rows, reference):
        return self.objective.score(rows, reference)


def check_rows(rows, split, manifest):
    """Each plugin must return exactly one row per requested case and seed."""
    ids = [[r.get("case", r.get("name")), r["seed"]] for r in rows]
    if (
        not rows
        or ids != manifest["splits"][split]
        or any(row.get("split", split) != split for row in rows)
    ):
        raise ValueError(f"incomplete or mismatched {split} observations")


def run_experiment(exp, spec: ExperimentSpec, sources, search=None):
    """Run fixed candidates or freeze a development winner before validation."""
    from network_rsi.core.archive import RunArchive

    sources = dict(sources)
    root = exp.folder
    archive = RunArchive(root)
    exp.environment.check()
    manifest = exp.scenario.prepare(spec.scenario.path, root)
    archive.save_experiment(experiment_to_dict(spec))
    archive.save_manifest(manifest)
    for label, source in sources.items():
        (root / (label + exp.algorithm.suffix)).write_text(source, encoding="utf8")
    records = {}
    timings = {}

    def collect(label, split):
        source = sources[label]
        # Exact source equality only. A search fingerprint may ignore constants.
        for other, parts in records.items():
            if split in parts and sources[other] == source:
                rows = parts[split]
                break
        else:
            rows, elapsed = exp.execute(exp.algorithm.parse(source), split, label)
            timings.setdefault(label, {})[split] = elapsed
        records.setdefault(label, {})[split] = rows
        return rows

    reference = "initial" if spec.mode == "run" else "baseline"
    baseline = collect(reference, "development")
    exp.assess(baseline, baseline)
    archive.save_reference(baseline)
    if search is not None:
        # The optimizer receives development feedback only. It never runs validation.
        winner = search(exp, spec, sources["initial"])
        sources["winner"] = winner["source"]
        (root / ("frozen" + exp.algorithm.suffix)).write_text(winner["source"], encoding="utf8")
        records["winner"] = {"development": winner.get("raw_observations", winner["observations"])}
        sources.pop("initial")
    for split in SPLITS:
        for label in sources:
            if split not in records.get(label, {}):
                collect(label, split)
    record = dict(
        version=1,
        reference=reference,
        objective=spec.evaluation.objective,
        observation_format=exp.environment.observation_format,
        manifest=manifest,
        programs={k: digest(v) for k, v in sources.items()},
        evaluation_weights=spec.evaluation.weights,
        observations=records,
        timings=timings,
    )
    archive.save_observations(record)
    return record
