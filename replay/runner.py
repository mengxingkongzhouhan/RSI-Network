"""Replay one algorithm pair on a configured workload or a frozen run snapshot."""

import shutil
from hashlib import sha256
from pathlib import Path

from network_rsi.core import SPLITS, read, save
from network_rsi.core.experiment import Simulation, new_folder, prepare
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import (
    CC,
    LB,
    EvaluationSpec,
    load_experiment,
    source,
)
from network_rsi.evaluation.objectives import measurements
from network_rsi.executors.ub import check_ub
from network_rsi.scenarios.network import check_cases, manifest

DEFAULT_EXPERIMENT = ROOT / "experiments/ub_lb_evolve.yaml"


def restore(run, output):
    """Use only the archived sources and inputs, even after moving the run."""
    config = read(run / "experiment.json")
    task = config["task"]
    if task not in (CC, LB):
        raise ValueError("expected a UB evolution run")
    frozen = run / "frozen.cc"
    fixed = run / "fixed.cc"
    if not frozen.is_file() or not fixed.is_file():
        raise ValueError(
            "replay requires frozen.cc and fixed.cc from a completed UB evolution"
        )
    expected = read(run / "manifest.json")
    folder = new_folder(output, task)
    shutil.copyfile(run / "ub.json", folder / "ub.json")
    files = [folder / "ub.json"]
    splits = {s: [] for s in SPLITS}
    for case in check_cases(read(files[0])):
        name = case["name"]
        splits[case["split"]].append([name, case["seed"]])
        dest = folder / "inputs" / name
        dest.mkdir(parents=True)
        for original in (run / "inputs" / name).iterdir():
            if original.is_file():
                files.append(shutil.copyfile(original, dest / original.name))
    if manifest(folder, splits, files) != expected:
        raise ValueError("UB input files no longer match the saved manifest")
    save(folder / "manifest.json", expected)
    save(folder / "experiment.json", config)
    shutil.copyfile(fixed, folder / "fixed.cc")
    code = frozen.read_text(encoding="utf8")
    # New runs record hashes of both plugins. Older paired runs stored the winner only.
    if (run / "programs.json").exists():
        programs = read(run / "programs.json")
        hashes = {
            "fixed": sha256((folder / "fixed.cc").read_bytes()).hexdigest(),
            "frozen": sha256(frozen.read_bytes()).hexdigest(),
        }
    else:
        programs = read(run / "observations.json")["programs"]
        hashes = {"winner": sha256(code.encode()).hexdigest()}
    if any(programs.get(name) != digest for name, digest in hashes.items()):
        raise ValueError("saved UB algorithm source changed")
    evaluation = config["evaluation"]
    check_ub()
    return Simulation(
        folder,
        task,
        EvaluationSpec(
            evaluation.get("metrics") or {"mean_fct": 1}, evaluation.get("weights")
        ),
    ), code


def replay(*, experiment=None, run=None, algorithm=None, output=ROOT / "replays"):
    if run is not None:
        if experiment is not None or algorithm is not None:
            raise ValueError(
                "a frozen replay takes its policies and inputs from the run"
            )
        sim, code = restore(run, output)
    else:
        spec = load_experiment(experiment or DEFAULT_EXPERIMENT)
        code = source(
            algorithm or spec.initial, spec.task, Path.cwd() if algorithm else spec.base
        )
        sim = prepare(spec, new_folder(output, spec.task))
    (sim.folder / "algorithm.cc").write_text(code, encoding="utf8")
    plugins = sim.build(code)
    rows = {split: sim.execute(plugins, split, "replay") for split in SPLITS}
    summary = {
        split: measurements(data, sim.evaluation.metrics)
        for split, data in rows.items()
    }
    save(sim.folder / "observations.json", rows)
    save(sim.folder / "measurements.json", summary)
    return sim.folder, summary
