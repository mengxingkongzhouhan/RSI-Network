"""UB (UnifiedBus) case directories as an RSI scenario."""

import re
import shutil
from pathlib import Path

from network_rsi.core import SPLITS, Scenario, read, save
from network_rsi.scenarios.catalog import manifest

DEFAULT = Path(__file__).with_suffix(".json")


def check_cases(spec):
    cases = spec.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("UB scenario needs a nonempty cases list")
    names = set()
    by_split = {split: [] for split in SPLITS}
    for case in cases:
        name = case.get("name")
        split = case.get("split")
        seed = case.get("seed")
        directory = case.get("dir")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
            raise ValueError("invalid UB case name")
        if name in names:
            raise ValueError(f"duplicate UB case name: {name}")
        if split not in by_split:
            raise ValueError(f"invalid UB case split: {split}")
        if type(seed) is not int or seed < 0:
            raise ValueError("UB case seed must be a nonnegative integer")
        if not isinstance(directory, str) or not directory:
            raise ValueError("UB case needs a dir")
        if type(case.get("stop_ms", 5)) is not int or case.get("stop_ms", 5) <= 0:
            raise ValueError("UB case stop_ms must be positive")
        names.add(name)
        by_split[split].append((name, seed))
    for split, items in by_split.items():
        if not items:
            raise ValueError(f"UB scenario has no {split} cases")
    dev_seeds = {seed for _, seed in by_split["development"]}
    val_seeds = {seed for _, seed in by_split["validation"]}
    if dev_seeds & val_seeds:
        raise ValueError("UB development and validation seeds must be disjoint")
    return cases


def prepare_ub(source, folder, *, spec=None):
    path = folder / "ub.json"
    if spec is None:
        shutil.copyfile(source, path)
        spec = read(path)
    else:
        save(path, spec)
    cases = check_cases(spec)
    ids = {split: [] for split in SPLITS}
    files = [path]
    for case in cases:
        name = case["name"]
        case_dir = source.parent / case["dir"]
        if not case_dir.is_dir():
            raise ValueError(f"missing UB case directory: {case_dir}")
        target = folder / "inputs" / name
        shutil.copytree(case_dir, target)
        ids[case["split"]].append([name, case["seed"]])
        files.extend(p for p in sorted(target.glob("*")) if p.is_file())
    return manifest(folder, ids, files)


def cases_ub(folder, split):
    spec = read(folder / "ub.json")
    return [
        {
            "name": case["name"],
            "seed": case["seed"],
            "path": folder / "inputs" / case["name"],
            "stop_ms": case.get("stop_ms", 5),
        }
        for case in spec["cases"]
        if case["split"] == split
    ]


UB = Scenario("ub_case", prepare_ub, cases_ub)

__all__ = ["UB", "DEFAULT"]
