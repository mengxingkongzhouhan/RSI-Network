"""Preserve the original report formats for the legacy CLI entry points."""

import csv
import json

from network_rsi.algorithms import NAMES
from network_rsi.core import read
from network_rsi.core import save as dump
from network_rsi.evaluation import flows
from network_rsi.executors.simulator import VM, engine
from network_rsi.reports.report import save_report


def export(exp, plan, archive, results, live, unpaced):
    search = read(exp.folder / "search.json")
    if plan["task"] == "lb.weight.v1":
        routing(exp.folder, search, archive, "deepseek" if live else "offline")
    else:
        finish(exp.folder, search, plan["task"] == "cc.global.v1", archive, results, unpaced)


def routing(folder, search, archive, mode):
    rounds = search["rounds"]
    trials = [
        json.loads(f.read_text(encoding="utf8")) for f in sorted((folder / "trials").glob("*.json"))
    ]
    # The ADRS population may evict older trials. Count the run log instead.
    valid = [t for t in trials[1:] if t["metrics"].get("valid")]
    duplicates = sum("duplicate_of" in t for t in trials[1:])
    rejected = sum("rejection" in t and "duplicate_of" not in t for t in trials[1:])
    print(f"Unique valid: {len(valid)}, duplicates: {duplicates}, rejected: {rejected}", flush=True)
    if not trials or not trials[0]["metrics"].get("valid") or not valid:
        raise SystemExit(f"No valid child. See {folder} for logs and trial rejections.")
    if mode == "offline" and len(valid) != rounds:
        raise SystemExit(f"Expected {rounds} valid children, got {len(valid)}")
    ref = archive["observations"]["baseline"]["validation"]
    comparison = {k: flows(v["validation"], ref) for k, v in archive["observations"].items()}
    dump(folder / "validation.json", comparison)
    summary = dict(
        mode=mode,
        engine="ns-3.37 Linux guest" if engine() == VM else str(engine()),
        rounds=rounds,
        evaluated_children=len(trials) - 1,
        valid_children=len(valid),
        duplicate_children=duplicates,
        rejected_children=rejected,
        best_id=search["best_id"],
        development={
            "baseline": trials[0]["metrics"],
            "winner": trials[search["best_round"]]["metrics"],
        },
        validation={k: v["metrics"] for k, v in comparison.items()},
    )
    dump(folder / "summary.json", summary)
    with (folder / "observations.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = None
        for label, item in [(f"dev-{i}", t) for i, t in enumerate(trials)] + list(comparison.items()):
            for row in item.get("observations", []):
                flat = dict(
                    stage=label,
                    case=row["case"],
                    seed=row["seed"],
                    weight_a=row["weight_a"],
                    flows_a=row["raw"]["flows_a"],
                    **row["metrics"],
                )
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(flat))
                    writer.writeheader()
                writer.writerow(flat)
    for split in ("development", "validation"):
        a, b = (summary[split][k] for k in ("baseline", "winner"))
        print(
            f"{split}: score {a['combined_score']:.4f} -> {b['combined_score']:.4f}, "
            f"loss {a['loss']:.2%} -> {b['loss']:.2%}, "
            f"mean P99 {a['p99_ms']:.3f} -> {b['p99_ms']:.3f} ms"
        )
    save_report(folder, summary, comparison, trials)
    print(f"Results: {folder / 'report.html'}")
    if len(valid) < rounds:
        print(f"Warning: {len(valid)}/{rounds} iterations produced a valid child. See logs.")


def finish(folder, search, whole, archive, results, unpaced):
    trials = [read(p) for p in sorted((folder / "trials").glob("*.json"))]
    winner = trials[search["best_round"]]
    print(f"Frozen trial {search['best_round']}: {winner['candidate']}", flush=True)
    if whole:
        programs = folder / "programs"
        programs.mkdir(exist_ok=True)
        for i, t in enumerate(trials):
            (programs / f"{i:03d}.cpp").write_text(t["source"], encoding="utf8")
    validation = {k: v["validation"] for k, v in archive["observations"].items()}
    validation["unpaced"] = unpaced["validation"]
    summary = dict(
        **search,
        search="controller" if whole else "parameters",
        development=winner["metrics"],
        validation=results["validation"]["winner"],
    )
    if not whole:
        summary["parameters"] = winner["parameters"]
    dump(folder / "validation.json", validation)
    dump(folder / "summary.json", summary)
    dump(folder / "unpaced.json", unpaced["development"])
    with (folder / "rounds.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        columns = ("candidate", "build_seconds", "simulation_seconds") if whole else NAMES
        w.writerow(
            [
                "round",
                *columns,
                "score",
                "rejection",
                *(r["name"] + "_ns" for r in trials[0]["observations"]),
            ]
        )
        for i, t in enumerate(trials):
            values = t if whole else t.get("parameters", {})
            w.writerow(
                [
                    i,
                    *(values.get(n) for n in columns),
                    t["metrics"]["combined_score"],
                    t.get("rejection", ""),
                    *(r["mean_ns"] for r in t.get("observations", [])),
                ]
            )
    from network_rsi.reports.moe_report import save_report

    save_report(folder)
    print(json.dumps(summary, indent=2), flush=True)
    print(f"Results: {folder}", flush=True)
