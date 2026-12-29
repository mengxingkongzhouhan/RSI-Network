"""Paired, deterministic IACC experiments on the local ns-3 backend."""
import json
import math
from pathlib import Path
from statistics import fmean

from network_rsi.executors.simulator import run_batch

DEFAULT = Path(__file__).with_name("iacc.json")
PARAMETERS = {"alpha": (1, 32), "beta": (1, 32), "rho": (.01, 1), "eta": (.01, 1),
              "guard_us": (0, 100000), "refresh_us": (0, 100000)}


def number(value, lo, hi, integer=False):
    if (type(value) not in (int, float) or not lo <= value <= hi
            or (integer and type(value) is not int)):
        raise ValueError(f"expected {'integer' if integer else 'number'} in [{lo}, {hi}], got {value!r}")
    return value


def job(case, params, enabled):
    capacity, delay = case["capacity_mbps"], case["delay_us"]
    if len(capacity) != 2 or len(delay) != 2 or set(params) != set(PARAMETERS):
        raise ValueError("expected two links and the six IACC parameters")
    fields = [0, *(number(x, 1, 1000) for x in capacity),
              *(number(x, 0, 10000) for x in delay), int(enabled),
              *(number(params[key], *bounds) for key, bounds in PARAMETERS.items())]
    count = 0
    for consumer, c in enumerate(case["consumers"]):
        if not c["inputs"]:
            raise ValueError("each consumer needs at least one QP")
        for q in c["inputs"]:
            link = number(q["link"], 0, 1, integer=True)
            fields.extend([number(c["group"], 0, 9999, integer=True), consumer, link,
                           number(q["packets"], 1, 10000, integer=True),
                           number(c["ready_us"], 0, 1e6),
                           number(q.get("limit_mbps", capacity[link]), 1, capacity[link])])
            count += 1
    if not 1 <= count <= 32:
        raise ValueError("expected 1 to 32 QPs per case")
    return list(map(str, fields))


def metrics(case, raw):
    consumers = case["consumers"]
    qps = [q for c in consumers for q in c["inputs"]]
    expected = sum(q["packets"] for q in qps)
    if not (raw["sent"] == raw["rx"] == raw["acks"] == expected):
        raise ValueError("IACC packet conservation failed")
    if set(raw["finish_us"]) != {str(i) for i in range(len(consumers))}:
        raise ValueError("incomplete consumer records")
    targets = raw["first_targets_mbps"]
    for q, rate in zip(qps, targets, strict=True):
        limit = q.get("limit_mbps", case["capacity_mbps"][q["link"]])
        if not 0 <= rate <= limit + 1e-8:
            raise ValueError("invalid first QP target")
    for link, cap in enumerate(case["capacity_mbps"]):
        if sum(x for q, x in zip(qps, targets) if q["link"] == link) > cap + 1e-8:
            raise ValueError("first rate allocation exceeds link capacity")
    rows = []
    for i, c in enumerate(consumers):
        ready, finish = c["ready_us"], raw["finish_us"][str(i)]
        if not math.isfinite(finish) or finish <= 0:
            raise ValueError("invalid arrival time")
        rows.append(dict(consumer=i, group=c["group"], ready_us=ready, finish_us=finish,
                         start_us=max(ready, finish), wait_us=max(0, finish-ready)))
    return dict(mean_wait_us=fmean(r["wait_us"] for r in rows),
                last_start_us=max(r["start_us"] for r in rows), consumers=rows)


def experiment(spec, backend=run_batch):
    cases = spec["cases"]
    if not cases or len({c["name"] for c in cases}) != len(cases):
        raise ValueError("provide nonempty, uniquely named cases")
    modes = ("equal", "iacc")
    pairs = [(c, mode) for c in cases for mode in modes]
    jobs = [job(c, spec["parameters"], mode == "iacc") for c, mode in pairs]
    results = backend(jobs)
    rows = []
    for (case, mode), raw in zip(pairs, results, strict=True):
        rows.append(dict(case=case["name"], mode=mode, raw=raw, **metrics(case, raw)))
    return {"spec": spec, "observations": rows}


def benchmark(path, folder):
    result = experiment(json.loads(path.read_text(encoding="utf-8-sig")))
    folder.mkdir(parents=True)
    target = folder / "iacc-results.json"
    target.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf8")
    print("Case                  Mode    Mean wait (us)   Last start (us)")
    for row in result["observations"]:
        print(f"{row['case']:<21} {row['mode']:<6} {row['mean_wait_us']:15.3f} "
              f"{row['last_start_us']:17.3f}")
    print(f"Results: {target}")
