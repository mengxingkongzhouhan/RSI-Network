"""Synthetic Top-2 MoE traffic on the 128-rank L0/L1 fabric."""
import csv
import json
import random
import re
from collections import Counter
from pathlib import Path

from network_rsi.scenarios.topology import GROUP, L0, L1

DEFAULT = Path(__file__).with_suffix(".json")
ACTIVATION = 4096 * 2  # BF16, one entire vector per selected expert
ROUTES = ("batch", "src", "token", "expert_0", "expert_1")
EXPERTS = ("batch", "expert", "assignments", "local", "compute_ns")
FLOWS = ("batch", "phase", "src", "dst", "via_l1", "assignments", "payload_bytes")


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def read_csv(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        if tuple(next(reader, [])) != fields:
            raise ValueError(f"invalid header in {path}")
        for row in reader:
            yield tuple(x if k == "phase" else int(x) for k, x in zip(fields, row, strict=True))


def dump(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


def check(case):
    times = case["releases_ns"]
    if (not 1 <= len(times) <= 128 or any(type(t) is not int or not 0 <= t <= 10**9 for t in times)
            or sorted(times) != times):
        raise ValueError("expected 1..128 ordered batch releases in [0, 1e9] ns")
    size = case["tokens_per_rank"]
    if type(size) is not int or size < 1 or size * L0 * len(times) * 2 > 200000:
        raise ValueError("expected positive tokens_per_rank and at most 200000 assignments per case")
    if case["routing"] not in ("uniform", "hot", "local", "rotating") or not 0 <= case["bias"] <= 1:
        raise ValueError("invalid routing model or bias")
    if type(case["seed"]) is not int or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", case["name"]):
        raise ValueError("expected an integer seed and a simple lowercase case name")
    for field in ("propagation_ns", "expert_base_ns", "expert_per_assignment_ns"):
        if type(case[field]) is not int or not 0 <= case[field] <= 10**6:
            raise ValueError(f"invalid {field}")


def route(case):
    """Sample two distinct experts per token, without dropping local choices."""
    rng = random.Random(case["seed"])
    for batch in range(len(case["releases_ns"])):
        for src in range(L0):
            mode = case["routing"]
            # Hot experts span different physical groups. Rotate by one group per burst.
            hot = [(i * (L0 // 8) + (batch * GROUP if mode == "rotating" else 0)) % L0
                   for i in range(8)]
            pool = range(src // GROUP * GROUP, src // GROUP * GROUP + GROUP) if mode == "local" else hot
            for token in range(case["tokens_per_rank"]):
                choices = []
                while len(choices) < 2:
                    biased = mode != "uniform" and rng.random() < case["bias"]
                    expert = rng.choice(pool) if biased else rng.randrange(L0)
                    if expert not in choices:
                        choices.append(expert)
                yield batch, src, token, *choices


def generate(folder, case):
    check(case)
    folder.mkdir(parents=True)
    dump(folder / "case.json", case)
    write_csv(folder / "routes.csv", ROUTES, route(case))
    routes = read_csv(folder / "routes.csv", ROUTES)
    counts = Counter((b, s, e) for b, s, _, a, z in routes for e in (a, z))
    load = Counter()
    pairs = []
    paths = random.Random(case["seed"] ^ 0xC0FFEE)
    for (b, s, e), n in sorted(counts.items()):
        load[b, e] += n
        if s != e:
            via = -1 if s // GROUP == e // GROUP else paths.randrange(L1)
            pairs.append((b, s, e, via, n))
    write_csv(folder / "flows.csv", FLOWS, (
        (b, phase, src, dst, via, n, n * ACTIVATION)
        for b, s, e, via, n in pairs
        for phase, src, dst in (("dispatch", s, e), ("combine", e, s))))
    write_csv(folder / "experts.csv", EXPERTS, (
        (b, e, load[b, e], counts[b, e, e],
         case["expert_base_ns"] + case["expert_per_assignment_ns"] * load[b, e] if load[b, e] else 0)
        for b in range(len(case["releases_ns"])) for e in range(L0)))


def load_trace(folder):
    """Validate the three representations before packing the numeric guest input."""
    case = json.loads((folder / "case.json").read_text(encoding="utf8"))
    check(case)
    times, size = case["releases_ns"], case["tokens_per_rank"]
    seen, pairs, load = set(), Counter(), Counter()
    for b, s, t, a, z in read_csv(folder / "routes.csv", ROUTES):
        if (not 0 <= b < len(times) or not 0 <= s < L0 or not 0 <= t < size or
                (b, s, t) in seen or not 0 <= a < L0 or not 0 <= z < L0 or a == z):
            raise ValueError("invalid or duplicate token route")
        seen.add((b, s, t))
        for e in (a, z):
            pairs[b, s, e] += 1
            load[b, e] += 1
    if len(seen) != len(times) * size * L0:
        raise ValueError("incomplete token routes")
    compute, local = {}, 0
    for b, e, n, own, ns in read_csv(folder / "experts.csv", EXPERTS):
        if (not 0 <= b < len(times) or not 0 <= e < L0 or (b, e) in compute
                or n != load[b, e] or own != pairs[b, e, e]
                or not 0 <= ns <= 10**9 or (n > 0) != (ns > 0)):
            raise ValueError("inconsistent expert load or compute time")
        compute[b, e] = ns
        local += own
    if len(compute) != L0 * len(times):
        raise ValueError("incomplete expert table")

    flows = list(read_csv(folder / "flows.csv", FLOWS))
    directions = {"dispatch": {}, "combine": {}}
    batches = [[] for _ in times]
    direct, cross = 0, 0
    for b, phase, src, dst, via, n, payload in flows:
        key = (b, src, dst) if phase == "dispatch" else (b, dst, src)
        same_group = src // GROUP == dst // GROUP
        if (phase not in directions or key in directions[phase] or src == dst or n <= 0
                or n != pairs[key] or payload != n * ACTIVATION
                or not (via == -1 if same_group else 0 <= via < L1)):
            raise ValueError("invalid MoE flow or L1 path")
        directions[phase][key] = via
        if phase == "dispatch":
            batches[b].append((src, dst, max(via, 0), n))
            if same_group:
                direct += n
            else:
                cross += n
    if directions["dispatch"] != directions["combine"] or local + direct + cross != 2 * len(seen):
        raise ValueError("dispatch/combine mismatch or missing traffic")
    data = [f"{len(times)} {case['propagation_ns']}"]
    for b, release in enumerate(times):
        data.append(f"{release} {len(batches[b])}")
        data.append(" ".join(str(compute[b, e]) for e in range(L0)))
        data.extend(" ".join(map(str, row)) for row in batches[b])
    summary = dict(name=case["name"], split=case["split"], batches=len(times), tokens=len(seen),
                   local_assignments=local, direct_assignments=direct, cross_assignments=cross,
                   flows=len(flows), payload_bytes=2 * (direct + cross) * ACTIVATION,
                   peak_expert_assignments=max(load.values()))
    return case, flows, compute, summary, ("\n".join(data) + "\n").encode("ascii")


def replay(folder, output, backend=None):
    if backend is None:
        from network_rsi.executors.simulator import replay_moe as backend
    case, flows, compute, summary, data = load_trace(folder)
    result = backend(data)
    if "routes" in result:
        from network_rsi.executors.runtime_lb import decode
        flows, summary["routing"] = decode(flows, result)
    direct, cross = summary["direct_assignments"], summary["cross_assignments"]
    if not (result["rx"] == result["sent"] == 2 * (direct + cross)
            and result["hops"] == 2 * direct + 4 * cross):
        raise ValueError("packet or hop count mismatch")
    totals = Counter()
    for b, phase, _, _, _, n, _ in flows:
        if phase == "dispatch":
            totals[b] += n
    times = case["releases_ns"]
    events, batch_rows = [], []
    for b, (start, stats) in enumerate(zip(times, result["batches"], strict=True)):
        if stats["dispatch_rx"] != totals[b] or stats["combine_rx"] != totals[b]:
            raise ValueError("incomplete MoE stage")
        stages = stats["expert_times_ns"]
        batch_rows.append((b, start, totals[b] * ACTIVATION, max(t[0] for t in stages),
                           max(t[1] for t in stages), stats["finish_ns"], stats["finish_ns"] - start))
        for e, (ready, done) in zip(range(L0), stats["expert_times_ns"], strict=True):
            begin = done - compute[b, e]
            if not start <= ready <= begin <= done <= stats["finish_ns"]:
                raise ValueError("broken expert dependency")
            events.append((b, e, ready, begin, done))
    timed = []
    for row in flows:
        b, phase, src = row[:3]
        at = times[b] if phase == "dispatch" else result["batches"][b]["expert_times_ns"][src][1]
        timed.append((at, *row))
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "timed_flows.csv", ("release_ns", *FLOWS), sorted(timed, key=lambda r: r[0]))
    write_csv(output / "expert_times.csv", ("batch", "expert", "inputs_ready_ns", "start_ns", "done_ns"), events)
    write_csv(output / "batches.csv", ("batch", "release_ns", "bytes_per_network_phase",
              "dispatch_done_ns", "compute_done_ns", "finish_ns", "elapsed_ns"), batch_rows)
    dump(output / "replay.json", result)
    summary.update(packets=result["rx"], max_batch_ns=max(row[-1] for row in batch_rows))
    return summary


def run(spec, output, generate_only=False):
    config = json.loads(spec.read_text(encoding="utf-8-sig"))
    cases = config.pop("cases")
    if not cases or len({c["name"] for c in cases}) != len(cases):
        raise ValueError("expected unique MoE cases")
    rows = []
    for case in cases:
        folder = output / case["name"]
        generate(folder, {**config, **case})
        row = load_trace(folder)[3] if generate_only else replay(folder, folder)
        rows.append(row)
        print(f"{row['name']}: {row['flows']} flows, {row['payload_bytes']/2**20:.2f} MiB", flush=True)
    write_csv(output / "summary.csv", rows[0].keys(), (r.values() for r in rows))
    (output / "README.md").write_bytes(Path(__file__).with_suffix(".md").read_bytes())
    (output / "moe.json").write_bytes(spec.read_bytes())
    print(f"Results: {output}")
