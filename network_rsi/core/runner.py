"""High-level experiment execution: spec -> sources -> stages -> archive -> score."""

import math
import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from network_rsi.core.archive import RunArchive
from network_rsi.core.catalog import CATALOG, Catalog
from network_rsi.core.deployment import deployment
from network_rsi.core.experiment import check_rows, read, run_experiment
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import ExperimentSpec, experiment_to_dict
from network_rsi.evaluation import rescore


class ExperimentRunner:
    """Run one typed experiment, including its search stages and final archive."""

    def __init__(self, catalog: Catalog = CATALOG, root: Path = ROOT):
        self.catalog = catalog
        self.root = root

    def sources(self, spec: ExperimentSpec) -> dict[str, str]:
        sources = {"initial": self.catalog.source(spec.initial, spec.task, spec.base)}
        if spec.mode != "run":
            sources["baseline"] = self.catalog.source(
                spec.baseline or spec.initial, spec.task, spec.base
            )
        if spec.mode == "compare":
            for name, value in spec.candidates.items():
                if (
                    not re.fullmatch("[a-z][a-z0-9_-]{0,48}", name)
                    or name in {
                        "fixed",
                        "baseline", "initial", "frozen", "winner",
                        "initial_program", "con", "prn", "aux", "nul",
                    }
                    or re.fullmatch("(com|lpt)[1-9]", name)
                ):
                    raise ValueError(f"invalid or reserved candidate label {name!r}")
                sources[name] = self.catalog.source(value, spec.task, spec.base)
            if len(set(sources.values())) < 2:
                raise ValueError("compare requires at least two different algorithms")
        return sources

    def run(
        self, spec: ExperimentSpec, *, live=False, key=None, model_config=None
    ) -> tuple[Path, dict]:
        if live and spec.mode != "evolve":
            raise ValueError("only evolve mode supports --live")
        if spec.promotion and spec.mode != "evolve":
            raise ValueError("promotion stages require evolve mode")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        label = ("live" if live else "offline") if spec.mode == "evolve" else spec.mode
        folder = self.root / "runs" / f"{stamp}-{label}-{spec.task}"
        if spec.fixed is not None:
            # Freeze the companion before creating either the local builder or
            # the ADRS workers. Both read the same archived source file.
            fixed = self.catalog.source(spec.fixed, spec.fixed_task, spec.base)
            folder.mkdir(parents=True)
            snapshot = folder / "fixed.cc"
            snapshot.write_text(fixed, encoding="utf8")
            spec = replace(spec, fixed=str(snapshot.resolve()))
        exp = self.catalog.experiment(folder, spec)
        sources = self.sources(spec)
        for code in sources.values():
            exp.algorithm.parse(code)
        search = None
        if spec.mode == "evolve":
            from network_rsi.evolution.search import build_search

            search = build_search(spec, live, key, model_config=model_config)
        if spec.fixed is None:
            folder.mkdir(parents=True)
        print(f"Experiment: {folder}", flush=True)
        archive = RunArchive(folder)
        archive.save_settings(experiment_to_dict(spec))
        record = run_experiment(exp, spec, sources, search)
        results = rescore(record)
        archive.save_scores(results)
        if spec.promotion:
            self._promote(spec, exp, folder, sources)
        return folder, results

    def _promote(self, spec: ExperimentSpec, exp, folder: Path, sources) -> None:
        """Validate the frozen winner through explicit shadow/canary stages.

        Each stage compares the candidate against the same baseline on the
        target environment.  A failed measurement or a score below
        ``min_score`` rolls the deployment back before moving on.
        """

        winner = folder / ("frozen" + exp.algorithm.suffix)
        if not winner.is_file():
            raise RuntimeError("promotion requires a frozen winner")
        manifest = read(folder / "manifest.json")
        candidate = exp.builder.build(exp.algorithm.parse(winner.read_text(encoding="utf8")))
        baseline_source = sources.get("baseline") or sources["initial"]
        baseline = exp.builder.build(exp.algorithm.parse(baseline_source))
        archive = RunArchive(folder)
        outcomes = []
        for stage in spec.promotion:
            environment = self.catalog.environment(stage.environment, spec.task)
            if (
                environment.scenario_format != exp.scenario.format
                or environment.observation_format != exp.objective.observation_format
            ):
                raise ValueError(
                    f"promotion environment {stage.environment} is incompatible with {spec.task}"
                )
            cases = exp.scenario.cases(folder, stage.split)
            target = folder / "promotion" / stage.name
            entry = dict(
                name=stage.name,
                environment=stage.environment,
                split=stage.split,
                min_score=stage.min_score,
            )
            outcomes.append(entry)
            try:
                environment.check()
                with deployment(
                    environment,
                    baseline.payload,
                    cases,
                    target / "baseline",
                    stage=stage.name + "-baseline",
                ) as active:
                    baseline_rows, baseline_timing = environment.collect(active)
                    check_rows(baseline_rows, stage.split, manifest)
                with deployment(
                    environment,
                    candidate.payload,
                    cases,
                    target / "candidate",
                    stage=stage.name,
                ) as active:
                    rows, timing = environment.collect(active)
                    check_rows(rows, stage.split, manifest)
                    metrics = exp.objective.score(rows, baseline_rows)["metrics"]
                    if not math.isfinite(metrics["combined_score"]):
                        raise ValueError("promotion score must be finite")
                    entry.update(
                        score=metrics["combined_score"],
                        metrics=metrics,
                        timing={**baseline_timing, **timing},
                    )
                    if metrics["combined_score"] < stage.min_score:
                        raise RuntimeError(
                            f"promotion stage {stage.name}: score "
                            f"{metrics['combined_score']:.4f} < {stage.min_score}"
                        )
            except Exception as exc:
                entry["error"] = str(exc)[:800]
                archive.write("promotion.json", outcomes)
                raise
            entry["passed"] = True
            archive.write("promotion.json", outcomes)


__all__ = ["ExperimentRunner"]
