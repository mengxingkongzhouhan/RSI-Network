"""The single program_path callback for OpenEvolve, including Windows spawn."""

import os
from pathlib import Path

from network_rsi.algorithms.cpp_fingerprint import fingerprints
from network_rsi.algorithms.ub_cc import check_source
from network_rsi.core import InvalidCandidate, read, save
from network_rsi.core.experiment import Simulation
from network_rsi.core.specs import LB, experiment_from_dict, get_task
from network_rsi.evolution.trials import record, trials_dir


def development(exp, source, duplicate, *, cpp_dedup="structure"):
    folder = trials_dir()
    previous = sorted(folder.glob("*.json")) if folder else []
    try:
        check_source(source, routing=exp.task == LB)
        shape, parameters = fingerprints(source)
        info = dict(structure_fingerprint=shape, parameter_fingerprint=parameters)
        tuning = cpp_dedup == "parameters"
        key = parameters if tuning else shape
        change = "structure" if previous else "seed"
        for path in previous:
            trial = read(path)
            if not trial["metrics"].get("valid"):
                continue
            if trial.get("structure_fingerprint") == shape:
                change = "parameters"
            if trial.get("fingerprint") == key:
                return record(
                    source,
                    fingerprint=key,
                    **info,
                    rejection=(
                        "Duplicate C++ logic and parameters. Change the values or logic."
                        if tuning
                        else duplicate
                    ),
                    duplicate_of=trial["candidate"],
                )
        ref = read(exp.folder / "reference.json")
        if not previous and source == (exp.folder / "baseline.cc").read_text(
            encoding="utf8"
        ):
            rows = ref
        else:
            rows = exp.execute(exp.build(source), "development", key[:12])
    except InvalidCandidate as exc:
        return record(source, rejection=str(exc)[:800])
    result = exp.assess(rows, ref)
    return record(
        source,
        fingerprint=key,
        change_kind=change,
        raw_observations=rows,
        **info,
        **result,
    )


def evaluate(program_path):
    root = Path(os.environ["RSI_RUN"])
    spec = experiment_from_dict(read(root / "experiment.json"))
    try:
        exp = Simulation(root, spec.task, spec.evaluation)
        profile = get_task(spec.task).evolution
        return development(
            exp,
            Path(program_path).read_text(encoding="utf8"),
            profile.duplicate,
            cpp_dedup=spec.search.cpp_dedup,
        )
    except Exception as exc:
        # OpenEvolve may catch worker exceptions. Never silently select on a broken run.
        save(
            root / "execution_error.json",
            {"error": type(exc).__name__, "detail": str(exc)[:1000]},
        )
        raise
