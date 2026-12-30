"""Pure scorers. Re-evaluate a saved experiment without an executor or optimizer."""

import math
from statistics import fmean, geometric_mean

from network_rsi.core import SPLITS, Objective, check_rows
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


def ub_tasks(rows, baseline, weights=None):
    ratios = {}
    for row, ref in zip(rows, baseline, strict=True):
        if any(row[k] != ref[k] for k in ("name", "seed", "total_tasks")):
            raise ValueError("unpaired UB task completion")
        if row["completed"] != row["total_tasks"] or ref["completed"] != ref["total_tasks"]:
            raise ValueError("incomplete UB task completion")
        if row["mean_ns"] <= 0 or ref["mean_ns"] <= 0:
            raise ValueError("UB task latency must be positive")
        if row["name"] in ratios:
            raise ValueError("duplicate UB case")
        ratios[row["name"]] = ref["mean_ns"] / row["mean_ns"]
    return dict(
        metrics=dict(combined_score=_geomean(ratios, weights), valid=1.0, **ratios),
        observations=rows,
    )


OBJECTIVES = {
    "incast_latency": Objective("batch_times", incast),
    "batch_latency": Objective("batch_times", batches),
    "max_batch_latency": Objective("batch_times", worst_batch),
    "routing_quality": Objective("flow_counts", flows),
    "ub_task_latency": Objective("ub_tasks", ub_tasks),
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
    weights = archive.get("evaluation_weights")
    for split in SPLITS:
        reference = records[ref][split]
        result[split] = {}
        for label, parts in records.items():
            rows = parts[split]
            check_rows(rows, split, archive["manifest"])
            result[split][label] = objective.score(rows, reference, weights)["metrics"]
    return dict(objective=name, **result)
