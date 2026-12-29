"""Validate the actual ns-3 port adjacencies and export the L0/L1 wiring."""
import csv
import json
from pathlib import Path

L0, L1, GROUP = 128, 8, 8
RATE = 400_000_000_000


def name(i):
    return f"L0-{i}" if i < L0 else f"L1-{i-L0}"


def validate(result):
    peers = result["peers"]
    if len(peers) != L0 + L1 or result["port_bps"] != RATE:
        raise ValueError("unexpected node count or port speed")
    for i, neighbors in enumerate(peers):
        if i < L0:
            first = i // GROUP * GROUP
            expected = [j for j in range(first, first + GROUP) if j != i]
            expected.extend(range(L0, L0 + L1))
        else:
            expected = list(range(L0))
        if neighbors != expected or any(type(j) is not int for j in neighbors):
            raise ValueError(f"incorrect port mapping on {name(i)}")
    mesh = L0 * (GROUP - 1) // 2
    uplinks = L0 * L1
    if (result["sent"] != 2 * mesh + uplinks or result["rx"] != result["sent"]
            or result["transmissions"] != 2 * (mesh + uplinks)):
        raise ValueError("incomplete bidirectional port coverage")
    return dict(l0_nodes=L0, l1_nodes=L1, groups=L0 // GROUP, group_size=GROUP,
                mesh_links=mesh, interlayer_links=uplinks, physical_links=mesh + uplinks,
                ports=sum(map(len, peers)), port_gbps=RATE // 10**9)


def export(folder: Path, backend=None):
    if backend is None:
        from network_rsi.executors.simulator import run_batch as backend
    result, = backend([["-1"]])
    summary = validate(result)
    peers = result["peers"]
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "links.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["node_a", "port_a", "node_b", "port_b", "gbps_per_direction"])
        for i, neighbors in enumerate(peers):
            for port, j in enumerate(neighbors):
                if i < j:
                    writer.writerow([name(i), port, name(j), peers[j].index(i), summary["port_gbps"]])
    data = dict(summary=summary, **result)
    (folder / "topology.json").write_text(json.dumps(data, indent=2), encoding="utf8")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    html = template.replace("/*PORT_MAP*/", json.dumps(peers))
    (folder / "topology.html").write_text(html, encoding="utf8")
    print(f"{L0} L0 + {L1} L1 | {summary['physical_links']} links | "
          f"{summary['ports']} ports at {summary['port_gbps']} Gb/s")
    print(f"ns-3 probes delivered: {result['rx']}/{result['sent']}")
    print(f"Results: {folder / 'topology.html'}")
