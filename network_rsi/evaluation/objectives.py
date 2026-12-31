"""Calculate absolute UB measurements and baseline-relative fitness."""

import math
from statistics import fmean, geometric_mean

from network_rsi.core.specs import UB_METRICS


def _geomean(ratios, weights=None):
    if not weights:
        return geometric_mean(ratios.values())
    total = 0.0
    value = 0.0
    for name, ratio in ratios.items():
        weight = weights.get(name, 1.0)
        if type(weight) not in (int, float) or not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"case weight for {name} must be a positive finite number")
        total += weight
        value += weight * math.log(ratio)
    if total <= 0:
        raise ValueError("case weights must have positive total")
    return math.exp(value / total)


def _ub_measurement(row):
    """Return the verified mean in ns and the set of measured task IDs."""
    count = row.get("total_tasks")
    if (
        type(count) is not int
        or count <= 0
        or type(row.get("completed")) is not int
        or row["completed"] != count
    ):
        raise ValueError("incomplete UB task completion")

    mean = row.get("mean_ns")
    if type(mean) not in (int, float) or not math.isfinite(mean) or mean <= 0:
        raise ValueError("UB task latency must be positive and finite")
    tasks = row.get("tasks")
    if not isinstance(tasks, list) or len(tasks) != count:
        raise ValueError("incomplete UB task details")
    ids = set()
    durations = []
    for task in tasks:
        if not isinstance(task, dict):
            raise ValueError("invalid UB task")
        task_id = task.get("task_id")
        if type(task_id) is not int or task_id < 0 or task_id in ids:
            raise ValueError("invalid or duplicate UB task ID")
        ids.add(task_id)
        start, finish = task.get("start_ps"), task.get("finish_ps")
        if type(start) is not int or type(finish) is not int or not 0 <= start < finish:
            raise ValueError("invalid UB task timestamps")
        duration = (finish - start) / 1000.0
        if "fct_ns" in task and task["fct_ns"] != duration:
            raise ValueError("UB task latency disagrees with timestamps")
        durations.append(duration)

    measured = fmean(durations)
    if not math.isclose(mean, measured, rel_tol=1e-12) or (
        "max_ns" in row and row["max_ns"] != max(durations)
    ):
        raise ValueError("UB latency summary disagrees with timestamps")
    return measured, ids


def _paired_ub(rows, baseline):
    seen = set()
    for row, ref in zip(rows, baseline, strict=True):
        if any(row[k] != ref[k] for k in ("name", "seed", "total_tasks")):
            raise ValueError("unpaired UB task completion")
        mean, ids = _ub_measurement(row)
        ref_mean, ref_ids = _ub_measurement(ref)
        if ids != ref_ids:
            raise ValueError("unpaired UB task IDs")
        if row["name"] in seen:
            raise ValueError("duplicate UB case")
        seen.add(row["name"])
        yield row, ref, mean, ref_mean


def _network_metrics(row, names, mean):
    """Absolute metrics from a completed task trace, independent of the policy."""
    tasks = row["tasks"]
    fct = sorted((t["finish_ps"] - t["start_ps"]) / 1000 for t in tasks)
    result = {
        "mean_fct": mean,
        "max_fct": fct[-1],
        "p99_fct": fct[math.ceil(0.99 * len(fct)) - 1],
    }
    if "queue_bytes" in names:
        peak = row.get("sampled_queue_bytes")
        if type(peak) is not int or peak < 0:
            raise ValueError("queue_bytes requires UB routing measurements")
        result["queue_bytes"] = peak
    if "throughput" in names or "fairness" in names:
        sizes = [t.get("payload_bytes") for t in tasks]
        if any(type(size) is not int or size <= 0 for size in sizes):
            raise ValueError("throughput and fairness require positive payload sizes")
        span = max(t["finish_ps"] for t in tasks) - min(t["start_ps"] for t in tasks)
        result["throughput"] = 8000 * sum(sizes) / span  # Gbit/s
        rates = [t["payload_bytes"] / (t["finish_ps"] - t["start_ps"]) for t in tasks]
        result["fairness"] = sum(rates) ** 2 / (len(rates) * sum(r * r for r in rates))
    return {name: result[name] for name in names}


def ub_composite(rows, baseline, weights=None, *, metrics):
    if not metrics or set(metrics) - UB_METRICS:
        raise ValueError("invalid UB metrics")
    ratios = {key: {} for key in metrics}
    observations = []

    def sizes(item):
        return {t["task_id"]: t.get("payload_bytes") for t in item["tasks"]}

    for row, ref, mean, ref_mean in _paired_ub(rows, baseline):
        current = _network_metrics(row, metrics, mean)
        reference = _network_metrics(ref, metrics, ref_mean)
        if sizes(row) != sizes(ref):
            raise ValueError("unpaired UB payloads")
        observations.append({**row, "measurements": current})
        for key, value in current.items():
            original = reference[key]
            if key in ("throughput", "fairness"):
                ratio = value / original
            elif key == "queue_bytes":
                ratio = (original + 1) / (value + 1)
            else:
                ratio = original / value
            ratios[key][row["name"]] = ratio
    summary = {key: _geomean(values, weights) for key, values in ratios.items()}
    return dict(
        metrics=dict(combined_score=_geomean(summary, metrics), valid=1.0, **summary),
        observations=observations,
    )


def measurements(rows, names):
    return {
        row["name"]: _network_metrics(row, names, _ub_measurement(row)[0])
        for row in rows
    }
