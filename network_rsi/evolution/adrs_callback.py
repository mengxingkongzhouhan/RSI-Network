"""The single program_path callback for OpenEvolve, including Windows spawn."""

import os
from pathlib import Path

from network_rsi.core import InvalidCandidate, read, save
from network_rsi.core.catalog import CATALOG
from network_rsi.core.specs import experiment_from_dict, get_task
from network_rsi.evolution.trials import record, trials_dir


def development(exp, source, duplicate_reason, *, cpp_dedup="structure"):
    folder = trials_dir()
    previous = sorted(folder.glob("*.json")) if folder else []
    try:
        program = exp.algorithm.parse(source)
        shape = program.metadata.get("structure_fingerprint")
        tuning = shape is not None and cpp_dedup == "parameters"
        key = program.metadata["parameter_fingerprint"] if tuning else program.fingerprint
        change = "structure" if previous else "seed"
        for path in previous:
            trial = read(path)
            if not trial["metrics"].get("valid"):
                continue
            if shape is not None and trial.get("structure_fingerprint") == shape:
                change = "parameters"
            if trial.get("fingerprint") == key:
                return record(
                    source,
                    fingerprint=key,
                    **program.metadata,
                    rejection=("Duplicate C++ logic and parameters. Change the values or logic."
                               if tuning else duplicate_reason(trial)),
                    duplicate_of=trial["candidate"],
                )
        reference = exp.folder / "reference.json"
        ref = read(reference) if reference.exists() else None
        if (
            not previous
            and ref
            and source == (exp.folder / ("baseline" + exp.algorithm.suffix)).read_text(encoding="utf8")
        ):
            rows, info = ref, program.metadata
        else:
            rows, info = exp.execute(program, "development", key[:12])
    except InvalidCandidate as exc:
        return record(source, rejection=str(exc)[:800])
    # Direct callers without a manifest compare against the first development run.
    if ref is None:
        ref = read(previous[0]).get("observations", rows) if previous else rows
    result = exp.assess(rows, ref)
    if rows != result["observations"]:
        result["raw_observations"] = rows
    result["metrics"]["valid"] = 1.0
    if shape is not None:
        info = dict(info, change_kind=change)
    return record(source, fingerprint=key, **info, **result)


def evaluate(program_path):
    root = Path(os.environ["RSI_RUN"])
    spec = experiment_from_dict(read(root / "experiment.json"))
    try:
        exp = CATALOG.experiment(root, spec)
        profile = get_task(spec.task).evolution
        if profile is None:
            raise ValueError(f"{spec.task} has no evolution profile")
        return development(
            exp, Path(program_path).read_text(encoding="utf8"), profile.duplicate_reason,
            cpp_dedup=spec.search.cpp_dedup,
        )
    except Exception as exc:
        # OpenEvolve may catch worker exceptions. Never silently select on a broken run.
        save(root / "execution_error.json", {"error": type(exc).__name__, "detail": str(exc)[:1000]})
        raise
