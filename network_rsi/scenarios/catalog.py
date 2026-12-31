"""Prepare immutable experiment inputs once and resolve splits from the run snapshot."""

import re
import shutil
from hashlib import file_digest
from pathlib import Path

from network_rsi.core import SPLITS, Scenario, read, save
from network_rsi.scenarios import moe

HERE = Path(__file__).resolve().parent


def manifest(folder, ids, files):
    dev, val = (ids[k] for k in SPLITS)
    for group in (dev, val):
        if not group or len(group) != len(set(map(tuple, group))):
            raise ValueError("expected nonempty, unique case/seed pairs")
    if {seed for _, seed in dev} & {seed for _, seed in val}:
        raise ValueError("expected disjoint development and validation seeds")
    hashes = {}
    for path in files:
        with path.open("rb") as stream:
            hashes[path.relative_to(folder).as_posix()] = file_digest(stream, "sha256").hexdigest()
    return dict(splits=ids, sha256=hashes)


def prepare_routes(source, folder):
    path = folder / "scenarios.json"
    shutil.copyfile(source, path)
    spec = read(path)
    ids = {
        split: [
            [c["name"], seed]
            for c in spec[split]["cases"]
            for seed in spec[split]["seeds"]
        ]
        for split in SPLITS
    }
    return manifest(folder, ids, [path])


def prepare_moe(source, folder):
    path = folder / "moe.json"
    shutil.copyfile(source, path)
    spec = read(path)
    workloads = spec.pop("cases")
    if len({c["name"] for c in workloads}) != len(workloads):
        raise ValueError("expected unique MoE cases")
    ids = {key: [] for key in SPLITS}
    for c in workloads:
        if c["split"] not in ids:
            raise ValueError("unknown MoE split")
        moe.check({**spec, **c})
        ids[c["split"]].append([c["name"], c["seed"]])
    for c in workloads:
        moe.generate(folder / "inputs" / c["name"], {**spec, **c})
    return manifest(folder, ids, [path, *sorted((folder / "inputs").glob("*/*"))])


def route_cases(folder, split):
    return read(folder / "scenarios.json")[split]


def cases(folder, split):
    spec = read(folder / "moe.json")
    return [folder / "inputs" / c["name"] for c in spec["cases"] if c["split"] == split]


ROUTES = Scenario("two_path", prepare_routes, route_cases)
MOE = Scenario("moe_ep128", prepare_moe, cases)


def incast_trace(case):
    n, count, via = (case[k] for k in ("senders", "activations", "via"))
    if not all(type(v) is int for v in (n, count, via, case["seed"])) or not (
        1 <= n <= 120
        and 1 <= count <= 256
        and 0 <= via < 8
        and 0 < case["seed"] < 2**31
    ):
        raise ValueError("invalid incast dimensions")
    header = f"1 200\n0 {n}\n" + "0 " * 127 + "1000\n"
    return (header + "".join(f"{i} 127 {via} {count}\n" for i in range(n))).encode()


def prepare_incast(source, folder):
    path = folder / "incast.json"
    shutil.copyfile(source, path)
    ids = {k: [] for k in SPLITS}
    files = [path]
    for case in read(path)["cases"]:
        name, split = case["name"], case["split"]
        if split not in ids or not re.fullmatch("[a-z][a-z0-9_-]*", name):
            raise ValueError("invalid incast scenario")
        target = folder / "inputs" / name
        target.mkdir(parents=True)
        save(target / "case.json", case)
        (target / "moe.dat").write_bytes(incast_trace(case))
        ids[split].append([name, case["seed"]])
        files.extend([target / "case.json", target / "moe.dat"])
    return manifest(folder, ids, files)


def incast_cases(folder, split):
    return [
        folder / "inputs" / c["name"]
        for c in read(folder / "incast.json")["cases"]
        if c["split"] == split
    ]


INCAST = Scenario("incast_ep128", prepare_incast, incast_cases)
