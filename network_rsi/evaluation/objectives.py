"""Pure scorers. Re-evaluate a saved experiment without an executor or optimizer."""

import math
from statistics import fmean, geometric_mean

from network_rsi.core import SPLITS, Objective, check_rows
from network_rsi.core.specs import UB_METRICS
from network_rsi.evaluation.metrics import average, metrics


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


def scores(rows, baseline, weights=None):
    ratios = {}
    for row, ref in zip(rows, baseline, strict=True):
        if any(
            row[k] != ref[k]
            for k in ("name", "seed", "packets", "payload_bytes", "flows")
        ):
            raise ValueError("unpaired simulation")
        if row["name"] in ratios:
            raise ValueError("duplicate workload")
        ratios[row["name"]] = ref["mean_ns"] / row["mean_ns"]
    return dict(combined_score=_geomean(ratios, weights), valid=1.0, **ratios)


def batches(rows, baseline, weights=None):
    def normalize(row):
        times = row["elapsed_ns"]
        if len(times) != row["batches"] or not times or min(times) <= 0:
            raise ValueError("incomplete batch observations")
        if "acks" in row and row["acks"] != row["packets"]:
            raise ValueError("incomplete ACKs")
        return dict(row, mean_ns=fmean(times))

    normalized = list(map(normalize, rows))
    return dict(
        metrics=scores(normalized, list(map(normalize, baseline)), weights),
        observations=normalized,
    )


def flows(rows, baseline, weights=None):
    assessed = []
    for row, ref in zip(rows, baseline, strict=True):
        if (row["case"], row["seed"]) != (ref["case"], ref["seed"]):
            raise ValueError("unpaired routing observations")
        assessed.append(dict(row, metrics=metrics(row["raw"])))
    if not weights:
        return dict(metrics=average(assessed), observations=assessed)
    total = 0.0
    combined = {}
    for row in assessed:
        weight = weights.get(row["case"], 1.0)
        if type(weight) not in (int, float) or not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"case weight for {row['case']} must be a positive finite number")
        total += weight
        for key, value in row["metrics"].items():
            combined[key] = combined.get(key, 0.0) + weight * value
    if total <= 0:
        raise ValueError("case weights must have positive total")
    return dict(metrics={key: value / total for key, value in combined.items()}, observations=assessed)


def worst_batch(rows, baseline, weights=None):
    result = batches(rows, baseline, weights)
    ratios = {
        row["name"]: max(ref["elapsed_ns"]) / max(row["elapsed_ns"])
        for row, ref in zip(rows, baseline, strict=True)
    }
    result["metrics"] = dict(combined_score=_geomean(ratios, weights), valid=1.0)
    return result


def incast(rows, baseline, weights=None):
    result = batches(rows, baseline, weights)
    metrics = result["metrics"]
    latency = {row["name"]: metrics[row["name"]] for row in rows}
    ratios = {}
    for row, ref in zip(rows, baseline, strict=True):
        # No extra credit for reducing queues below the ECN marking threshold.
        q = max(800000, ref["rdma"]["peak_queue_bytes"]) / max(
            800000, row["rdma"]["peak_queue_bytes"]
        )
        ratios[row["name"]] = q
    metrics["latency_speedup"] = _geomean(latency, weights)
    metrics["queue_ratio"] = _geomean(ratios, weights)
    metrics["combined_score"] = (
        metrics["latency_speedup"] ** 0.8 * metrics["queue_ratio"] ** 0.2
    )
    return result


def _ub_measurement(row):
    """Return the verified mean in ns and the set of measured task IDs."""
    count = row.get("total_tasks")
    if (type(count) is not int or count <= 0 or type(row.get("completed")) is not int
            or row["completed"] != count):
        raise ValueError("incomplete UB task completion")

    mean = row.get("mean_ns")
    if type(mean) not in (int, float) or not math.isfinite(mean) or mean <= 0:
        raise ValueError("UB task latency must be positive and finite")
    if "tasks" not in row and "max_ns" not in row:
        # Direct callers can still compare two summary-only measurements.
        return mean, None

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


def ub_tasks(rows, baseline, weights=None):
    ratios = {row["name"]: ref_mean / mean
              for row, _, mean, ref_mean in _paired_ub(rows, baseline)}
    return dict(
        metrics=dict(combined_score=_geomean(ratios, weights), valid=1.0, **ratios),
        observations=rows,
    )


def _network_metrics(row, names, mean):
    """Absolute metrics from a completed task trace, independent of the policy."""
    if "tasks" not in row:
        raise ValueError("network metrics require raw UB tasks")
    tasks = row["tasks"]
    fct = sorted((t["finish_ps"] - t["start_ps"]) / 1000 for t in tasks)
    result = {"mean_fct": mean, "max_fct": fct[-1],
              "p99_fct": fct[math.ceil(0.99 * len(fct)) - 1]}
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
    return dict(metrics=dict(combined_score=_geomean(summary, metrics), valid=1.0, **summary),
                observations=observations)


OBJECTIVES = {
    "incast_latency": Objective("batch_times", incast),
    "batch_latency": Objective("batch_times", batches),
    "max_batch_latency": Objective("batch_times", worst_batch),
    "routing_quality": Objective("flow_counts", flows),
    "ub_task_latency": Objective("ub_tasks", ub_tasks),
    "ub_composite": Objective("ub_tasks", ub_composite),
}


def rescore(archive, name=None):
    name = name or archive["objective"]
    objective = OBJECTIVES[name]
    if (
        archive["version"] != 1
        or archive["observation_format"] != objective.observation_format
    ):
        raise ValueError("incompatible observation archive or objective")
    records = archive["observations"]
    ref = archive.get("reference", "baseline")
    if set(records) != set(archive["programs"]) or ref not in records:
        raise ValueError("missing algorithm records")
    result = {}
    measurements = {}
    weights = archive.get("evaluation_weights")
    for split in SPLITS:
        reference = records[ref][split]
        result[split] = {}
        for label, parts in records.items():
            rows = parts[split]
            check_rows(rows, split, archive["manifest"])
            if objective.observation_format == "ub_tasks" and any("tasks" not in r for r in rows):
                raise ValueError("UB archives require raw task observations")
            options = {"metrics": archive.get("evaluation_metrics")} if name == "ub_composite" else {}
            assessed = objective.score(rows, reference, weights, **options)
            result[split][label] = assessed["metrics"]
            if name == "ub_composite":
                measurements.setdefault(split, {})[label] = {
                    row["name"]: row["measurements"] for row in assessed["observations"]
                }
    if measurements:
        result["measurements"] = measurements
    return dict(objective=name, **result)
