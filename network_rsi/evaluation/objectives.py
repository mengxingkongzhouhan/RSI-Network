"""Pure scorers. Re-evaluate a saved experiment without an executor or optimizer."""

from statistics import fmean, geometric_mean

from network_rsi.core import SPLITS, Objective, check_rows
from network_rsi.evaluation.metrics import average, metrics


def scores(rows, baseline):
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
    return dict(combined_score=geometric_mean(ratios.values()), valid=1.0, **ratios)


def batches(rows, baseline):
    def normalize(row):
        times = row["elapsed_ns"]
        if len(times) != row["batches"] or not times or min(times) <= 0:
            raise ValueError("incomplete batch observations")
        if "acks" in row and row["acks"] != row["packets"]:
            raise ValueError("incomplete ACKs")
        return dict(row, mean_ns=fmean(times))

    normalized = list(map(normalize, rows))
    return dict(
        metrics=scores(normalized, list(map(normalize, baseline))),
        observations=normalized,
    )


def flows(rows, baseline):
    assessed = []
    for row, ref in zip(rows, baseline, strict=True):
        if (row["case"], row["seed"]) != (ref["case"], ref["seed"]):
            raise ValueError("unpaired routing observations")
        assessed.append(dict(row, metrics=metrics(row["raw"])))
    return dict(metrics=average(assessed), observations=assessed)


def worst_batch(rows, baseline):
    result = batches(rows, baseline)
    ratios = [
        max(ref["elapsed_ns"]) / max(row["elapsed_ns"])
        for row, ref in zip(rows, baseline, strict=True)
    ]
    result["metrics"] = dict(combined_score=geometric_mean(ratios), valid=1.0)
    return result


def incast(rows, baseline):
    result = batches(rows, baseline)
    metrics = result["metrics"]
    ratios = []
    for row, ref in zip(rows, baseline, strict=True):
        # No extra credit for reducing queues below the ECN marking threshold.
        q = max(800000, ref["rdma"]["peak_queue_bytes"]) / max(
            800000, row["rdma"]["peak_queue_bytes"]
        )
        ratios.append(q)
    metrics["latency_speedup"] = metrics["combined_score"]
    metrics["queue_ratio"] = geometric_mean(ratios)
    metrics["combined_score"] = (
        metrics["latency_speedup"] ** 0.8 * metrics["queue_ratio"] ** 0.2
    )
    return result


OBJECTIVES = {
    "incast_latency": Objective("batch_times", incast),
    "batch_latency": Objective("batch_times", batches),
    "max_batch_latency": Objective("batch_times", worst_batch),
    "routing_quality": Objective("flow_counts", flows),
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
    for split in SPLITS:
        reference = records[ref][split]
        result[split] = {}
        for label, parts in records.items():
            rows = parts[split]
            check_rows(rows, split, archive["manifest"])
            result[split][label] = objective.score(rows, reference)["metrics"]
    return dict(objective=name, **result)
