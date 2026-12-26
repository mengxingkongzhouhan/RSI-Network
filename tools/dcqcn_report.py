"""Publish only measured observations, code and model replies from a completed run."""

from pathlib import Path
import csv
import json
import hashlib
import sys
from statistics import geometric_mean
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_bytes())


def sha(src):
    return hashlib.sha256(src.encode()).hexdigest()


def export(folder, out):
    out.mkdir(parents=True, exist_ok=True)
    archive = read(folder / "observations.json")
    search = read(folder / "search.json")
    trials = [read(p) for p in sorted((folder / "trials").glob("*.json"))]
    responses = [
        json.loads(s)
        for s in (folder / "responses.jsonl").read_text(encoding="utf8").splitlines()
    ]
    migrations = (
        read(folder / "migrations.json")
        if (folder / "migrations.json").exists()
        else []
    )
    if len(trials) != search["rounds"] + 1 or len(responses) != search["rounds"]:
        raise ValueError("incomplete model run")
    if not all(
        t.get("split") == "development"
        and all(r["split"] == "development" for r in t.get("observations", []))
        for t in trials
    ):
        raise ValueError("unexpected evaluation data in development")
    records = archive["observations"]
    best = trials[search["best_round"]]
    if (
        sha(best["source"]) != archive["programs"]["winner"]
        or best["source"] != (folder / "frozen.cpp").read_text(encoding="utf8")
        or best["metrics"]["combined_score"]
        != max(t["metrics"]["combined_score"] for t in trials)
    ):
        raise ValueError("failed winner integrity check")
    for rel, digest in archive["manifest"]["sha256"].items():
        if hashlib.sha256((folder / rel).read_bytes()).hexdigest() != digest:
            raise ValueError(f"input changed: {rel}")
    comparison = []
    for split in ("development", "validation"):
        baseline = records["baseline"][split]
        winner = records.get("best_child", records["winner"])[split]
        for ref, row in zip(baseline, winner, strict=True):
            if any(
                ref[k] != row[k]
                for k in ("name", "seed", "packets", "payload_bytes", "flows")
            ):
                raise ValueError("unpaired measurements")
            item = dict(
                split=split,
                name=row["name"],
                seed=row["seed"],
                payload_bytes=row["payload_bytes"],
            )
            for algorithm, obs in (("baseline", ref), ("winner", row)):
                r = obs["rdma"]
                if (
                    r["acks"] != r["data_packets"]
                    or r["data_packets"] * 2048 != obs["payload_bytes"]
                ):
                    raise ValueError("incomplete transmission")
                for k in ("dispatch_ns", "combine_ns", "mean_ns"):
                    item[algorithm + "_" + k] = obs[k]
                for k in (
                    "qps",
                    "data_packets",
                    "acks",
                    "peak_queue_bytes",
                    "ecn",
                    "rate_decreases",
                    "packets_below_line_rate",
                ):
                    item[algorithm + "_" + k] = r[k]
            item["speedup"] = ref["mean_ns"] / row["mean_ns"]
            item["latency_reduction_pct"] = 100 * (1 - 1 / item["speedup"])
            comparison.append(item)
    rounds = []
    for i, t in enumerate(trials):
        stats = t["metrics"]
        rounds.append(
            dict(
                iteration=i,
                candidate=t["candidate"],
                valid=bool(stats["valid"]),
                score=stats["combined_score"],
                latency_speedup=stats.get("latency_speedup"),
                queue_ratio=stats.get("queue_ratio"),
                rejection=t.get("rejection"),
                results=[
                    dict(
                        case=r["name"],
                        time_ns=r["mean_ns"],
                        queue=r["rdma"]["peak_queue_bytes"],
                    )
                    for r in t.get("observations", [])
                ],
            )
        )
    summary = dict(
        run=folder.name,
        search=search,
        migrations=migrations,
        rounds=rounds,
        comparison=comparison,
        scores=read(folder / "scores.json"),
        winner_sha256=sha(best["source"]),
    )
    for split in ("development", "validation"):
        speedup = geometric_mean(
            c["speedup"] for c in comparison if c["split"] == split
        )
        print(
            split,
            "geometric speedup",
            speedup,
            "time reduction (%)",
            100 * (1 - 1 / speedup),
        )
    with (out / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(comparison[0]))
        w.writeheader()
        w.writerows(comparison)
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf8"
    )
    template = Path(__file__).with_name("dcqcn_report.html").read_text(encoding="utf8")
    (out / "index.html").write_text(
        template.replace("__DATA__", json.dumps(summary).replace("<", r"\u003c")),
        encoding="utf8",
    )
    if (folder / "best_child.cpp").exists():
        (out / "best_child.cpp").write_bytes((folder / "best_child.cpp").read_bytes())
    for src, dst in (
        ("frozen.cpp", "winner.cpp"),
        ("initial.cpp", "dcqcn.cpp"),
        ("rdma-api.h", "rdma-api.h"),
    ):
        (out / dst).write_text(
            (folder / src).read_text(encoding="utf8"), encoding="utf8", newline="\n"
        )
    # Explicit allowlist. Do not include logs, account configuration or process snapshots.
    with zipfile.ZipFile(
        out / "experiment.zip", "w", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for rel in (
            "experiment.json",
            "settings.json",
            "manifest.json",
            "observations.json",
            "scores.json",
            "incast.json",
            "reference.json",
            "search.json",
            "migrations.json",
            "resume.json",
            "initial.cpp",
            "frozen.cpp",
            "best_child.cpp",
            "rdma-api.h",
            "prompt.txt",
            "responses.jsonl",
        ):
            if (folder / rel).exists():
                z.write(folder / rel, rel)
        for rel in (
            "trials/*.json",
            "inputs/*/moe.dat",
            "inputs/*/case.json",
            "sim/*/*/*/replay.json",
        ):
            for path in sorted(folder.glob(rel)):
                z.write(path, path.relative_to(folder))
        for i, t in enumerate(trials):
            z.writestr(f"programs/{i:02}.cpp", t["source"])


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
