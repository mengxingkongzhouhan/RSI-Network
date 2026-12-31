"""Compose UB inputs once. All policies and both runners consume the same files."""

import csv
import re
import shutil
from collections import defaultdict, deque
from hashlib import file_digest
from pathlib import Path

import yaml

from network_rsi.core import SPLITS, read, save

DEFAULT_ATTRS = Path(__file__).parent / "ub_cases/dcqcn_congested/network_attribute.txt"
DEFAULT_CASES = [
    {"name": "dev", "split": "development", "seed": 1},
    {"name": "val", "split": "validation", "seed": 2},
]


def _write(path, header, rows):
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header.split(","))
        writer.writerows(rows)


def _read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def _ids(value):
    first, _, last = value.partition("..")
    return range(int(first), int(last or first) + 1)


def _routes(graph, hosts):
    # Distances are in hops. Keep every equally short output, also on parallel links.
    for dst in sorted(hosts):
        distance = {dst: 0}
        queue = deque([dst])
        while queue:
            node = queue.popleft()
            for neighbor in graph[node]:
                if neighbor not in distance:
                    distance[neighbor] = distance[node] + 1
                    queue.append(neighbor)
        if len(distance) != len(graph):
            raise ValueError("disconnected network topology")
        for node, neighbors in sorted(graph.items()):
            if node != dst:
                ports = [
                    str(i)
                    for i, n in enumerate(neighbors)
                    if distance[n] < distance[node]
                ]
                yield (
                    node,
                    dst,
                    0,
                    " ".join(ports),
                    " ".join([str(distance[node])] * len(ports)),
                )


def _topology(base, target, topology, attributes):
    rate = None
    if not isinstance(topology, str) or not topology:
        raise ValueError("network.topology must point to a YAML file or UB directory")
    path = base / topology
    if path.is_dir():
        for name in ("node.csv", "topology.csv", "routing_table.csv"):
            _copy_text(path / name, target / name)
        if attributes is None and (path / "network_attribute.txt").is_file():
            attributes = path / "network_attribute.txt"
        topology = None
    else:
        topology = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        if not isinstance(topology, dict):
            raise ValueError("expected a topology mapping")
    if topology is not None:
        if not isinstance(topology, dict) or set(topology) - {
            "hosts",
            "links",
            "bandwidth",
            "delay",
        }:
            raise ValueError("invalid topology fields")
        count, links = topology.get("hosts"), topology.get("links")
        if (
            type(count) is not int
            or count < 2
            or not isinstance(links, list)
            or not links
        ):
            raise ValueError("topology requires hosts >= 2 and links")
        graph = defaultdict(list)
        rows = []
        rate = topology.get("bandwidth", "40Gbps")
        delay = topology.get("delay", "100ns")
        for link in links:
            if not isinstance(link, list) or len(link) not in (2, 3, 4):
                raise ValueError("expected link [node, node, bandwidth?, delay?]")
            a, b = link[:2]
            if a == b or any(type(n) is not int or n < 0 for n in (a, b)):
                raise ValueError("invalid link endpoints")
            speed = link[2] if len(link) >= 3 else rate
            latency = link[3] if len(link) == 4 else delay
            if not all(re.fullmatch(r"[1-9]\d*[MG]bps", str(v)) for v in (speed, rate)):
                raise ValueError("expected bandwidth such as 40Gbps")
            if not re.fullmatch(r"\d+(ns|us|ms)", str(latency)):
                raise ValueError("invalid link delay")
            rows.append((a, len(graph[a]), b, len(graph[b]), speed, latency))
            graph[a].append(b)
            graph[b].append(a)
        if sorted(graph) != list(range(len(graph))) or count > len(graph):
            raise ValueError(
                "node IDs must be contiguous from zero and include all hosts"
            )
        hosts = range(count)
        if any(len(graph[h]) != 1 for h in hosts):
            raise ValueError("YAML topologies require one access link per host")
        _write(
            target / "node.csv",
            "nodeId,nodeType,portNum,allocationDelay,forwardDelay",
            [
                (n, "DEVICE" if n < count else "SWITCH", len(graph[n]), "1ns", "")
                for n in sorted(graph)
            ],
        )
        _write(
            target / "topology.csv",
            "nodeId1,portId1,nodeId2,portId2,bandwidth,delay",
            rows,
        )
        _write(
            target / "routing_table.csv",
            "nodeId,dstNodeId,dstPortId,outPorts,metrics",
            _routes(graph, hosts),
        )
    source = base / attributes if attributes else DEFAULT_ATTRS
    text = source.read_text(encoding="utf-8-sig")
    if rate and not attributes:
        text = re.sub(
            r'(::(?:UbDataRate|LineRate|InitialRate) )"[^"]+"', rf'\1"{rate}"', text
        )
    for key in ("UB_CC_ENABLED", "UB_TRACE_ENABLE", "UB_TASK_TRACE_ENABLE"):
        if not re.search(rf'(?m)^global\s+{key}\s+"true"\s*$', text):
            raise ValueError(f"network attributes require {key} enabled")
    (target / "network_attribute.txt").write_bytes(text.encode("utf8"))


def _copy_text(source, destination):
    # ns-3's raw text config reader requires LF even on a Windows checkout.
    with (
        source.open(encoding="utf-8-sig") as src,
        destination.open("w", encoding="utf8", newline="\n") as dst,
    ):
        shutil.copyfileobj(src, dst)


def _traffic(base, target, traffic):
    path = target / "traffic.csv"
    if not isinstance(traffic, str) or Path(traffic).suffix.lower() != ".csv":
        raise ValueError("network.traffic must point to an existing traffic CSV")
    _copy_text(base / traffic, path)

    hosts = {
        i
        for row in _read(target / "node.csv")
        if row["nodeType"] == "DEVICE"
        for i in _ids(row["nodeId"])
    }
    routes = {
        (int(r["nodeId"]), dst): min(map(int, r["metrics"].split()))
        for r in _read(target / "routing_table.csv")
        if r["dstPortId"] == "0"
        for dst in _ids(r["dstNodeId"])
    }
    channels = {}
    seen = set()
    for row in _read(path):
        tid, src, dst, size, priority = (
            int(row[k])
            for k in ("taskId", "sourceNode", "destNode", "dataSize(Byte)", "priority")
        )
        if tid in seen or tid < 0 or size <= 0 or not 0 <= priority < 16:
            raise ValueError(f"invalid or duplicate traffic task {tid}")
        if not re.fullmatch(r"\d+(ns|us|ms|s)", row["delay"]):
            raise ValueError("invalid flow start delay")
        if (
            src == dst
            or not {src, dst} <= hosts
            or (src, dst) not in routes
            or (dst, src) not in routes
        ):
            raise ValueError(
                f"unreachable flow {src} -> {dst}, check hosts and routing table"
            )
        seen.add(tid)
        # A UB transport channel is bidirectional. Reuse it for repeated tasks.
        key = (min(src, dst), max(src, dst), priority)
        if key not in channels:
            i = len(channels)
            channels[key] = (src, 0, i, dst, 0, i, priority, routes[src, dst])
    if not channels:
        raise ValueError("empty traffic")
    _write(
        target / "transport_channel.csv",
        "nodeId1,portId1,tpn1,nodeId2,portId2,tpn2,priority,metric",
        channels.values(),
    )


def prepare_network(base, folder, *, network):
    cases = network.get("cases", DEFAULT_CASES)
    if not isinstance(cases, list):
        raise ValueError("network.cases requires a list")
    resolved = []
    for case in cases:
        if not isinstance(case, dict) or set(case) - {
            "name",
            "split",
            "seed",
            "topology",
            "traffic",
            "attributes",
            "stop_ms",
        }:
            raise ValueError("invalid network case")
        resolved.append(
            {k: case.get(k) for k in ("name", "seed", "split")}
            | {
                "dir": f"inputs/{case.get('name')}",
                "stop_ms": case.get("stop_ms", network.get("stop_ms", 20)),
            }
        )
    spec = {"cases": resolved}
    check_cases(spec)
    ids = {s: [] for s in SPLITS}
    files = [folder / "ub.json"]
    for item, case in zip(resolved, cases, strict=True):
        options = network | case
        target = folder / item["dir"]
        target.mkdir(parents=True)
        _topology(base, target, options["topology"], options.get("attributes"))
        _traffic(base, target, options["traffic"])
        ids[item["split"]].append([item["name"], item["seed"]])
        files.extend(sorted(target.iterdir()))
    save(files[0], spec)
    return manifest(folder, ids, files)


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


def manifest(folder, ids, files):
    hashes = {}
    for path in files:
        with path.open("rb") as stream:
            hashes[path.relative_to(folder).as_posix()] = file_digest(
                stream, "sha256"
            ).hexdigest()
    return dict(splits=ids, sha256=hashes)
