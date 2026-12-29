"""High-level experiment execution: spec -> sources -> stages -> archive -> score."""

import re
from datetime import datetime
from pathlib import Path

from network_rsi.core.archive import RunArchive
from network_rsi.core.catalog import CATALOG, Catalog
from network_rsi.core.experiment import run_experiment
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

    def run(self, spec: ExperimentSpec, *, live=False, key=None) -> tuple[Path, dict]:
        if live and spec.mode != "evolve":
            raise ValueError("only evolve mode supports --live")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        label = ("deepseek" if live else "offline") if spec.mode == "evolve" else spec.mode
        folder = self.root / "runs" / f"{stamp}-{label}-{spec.task}"
        exp = self.catalog.experiment(folder, spec)
        sources = self.sources(spec)
        for code in sources.values():
            exp.algorithm.parse(code)
        search = None
        if spec.mode == "evolve":
            from network_rsi.evolution.search import build_search

            search = build_search(spec, live, key)
        folder.mkdir(parents=True)
        print(f"Experiment: {folder}", flush=True)
        archive = RunArchive(folder)
        archive.save_settings(experiment_to_dict(spec))
        record = run_experiment(exp, spec, sources, search)
        results = rescore(record)
        archive.save_scores(results)
        return folder, results


__all__ = ["ExperimentRunner"]
