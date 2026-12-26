"""Generate an offline EP128 comparison from the immutable experiment observations."""

import csv
import json
import sys
from pathlib import Path
from statistics import fmean

LABELS = {"baseline": "DCQCN", "initial": "HPCC", "timely": "TIMELY"}


def read(path):
    return json.loads(path.read_bytes())


def export(folder, out):
    archive = read(folder / "observations.json")
    cases = []
    rows = []
    timelines = {}
    guests = set()
    for label, name in LABELS.items():
        for split in ("development", "validation"):
            run = archive["timings"][label][split]
            assert run["protocol"] == name.lower()
            guests.add(run["guest_sha256"])
            for row in archive["observations"][label][split]:
                case = row["name"]
                if case not in cases:
                    cases.append(case)
                path = folder / "sim" / label / split / case / "batches.csv"
                with path.open(encoding="utf8") as f:
                    events = list(csv.DictReader(f))
                with (path.parent / "expert_times.csv").open(encoding="utf8") as f:
                    experts = [
                        {k: int(v) for k, v in e.items()} for e in csv.DictReader(f)
                    ]
                timelines.setdefault(case, {})[name] = []
                for i, batch in enumerate(events):
                    last = max(
                        (e for e in experts if e["batch"] == i),
                        key=lambda e: e["done_ns"],
                    )
                    release = int(batch["release_ns"])
                    assert last["done_ns"] == int(batch["compute_done_ns"])
                    timelines[case][name].append(
                        [
                            last["expert"],
                            last["inputs_ready_ns"] - release,
                            last["start_ns"] - last["inputs_ready_ns"],
                            last["done_ns"] - release,
                            int(batch["elapsed_ns"]),
                        ]
                    )
                assert (
                    list(map(lambda r: int(r["elapsed_ns"]), events))
                    == row["elapsed_ns"]
                )
                rows.append(
                    dict(
                        protocol=name,
                        case=case,
                        split=split,
                        seed=row["seed"],
                        batches=row["batches"],
                        mean_ns=fmean(row["elapsed_ns"]),
                        worst_ns=max(row["elapsed_ns"]),
                        payload_bytes=row["payload_bytes"],
                        **row["rdma"],
                        elapsed_ns=row["elapsed_ns"],
                    )
                )
    assert len(guests) == 1 and len(rows) == 3 * len(cases)
    stress = {}
    for name in LABELS.values():
        path = out / "incast" / (name.lower() + ".json")
        if path.exists():
            data = read(path)
            stress[name] = dict(
                finish_ns=data["batches"][0]["finish_ns"], **data["rdma"]
            )
    out.mkdir(parents=True, exist_ok=True)
    data = dict(
        run=folder.name,
        guest_sha256=guests.pop(),
        cases=cases,
        rows=rows,
        timelines=timelines,
        stress=stress,
    )
    (out / "summary.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf8"
    )
    with (out / "results.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    template = Path(__file__).with_name("qp_report.html").read_text(encoding="utf8")
    (out / "index.html").write_text(
        template.replace("__DATA__", json.dumps(data).replace("<", r"\u003c")),
        encoding="utf8",
    )


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]))
