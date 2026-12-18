"""ADRS/OpenEvolve evaluate(program_path) adapter. No external model calls here."""
import hashlib
import json
import os
from pathlib import Path
import time
from network_rsi.metrics import average, metrics
from network_rsi.policy import weight
from network_rsi.simulator import simulate_batch

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE / "scenarios.json"


def experiment(code, split, backend=simulate_batch):
    spec = json.loads(SCENARIOS.read_text(encoding="utf8"))[split]
    jobs = [(case, seed, weight(code, case)) for case in spec["cases"] for seed in spec["seeds"]]
    results = backend(jobs)
    rows = []
    for (case, seed, w), raw in zip(jobs, results, strict=True):
        if len(raw["flow_rx"]) != case["flows"]:
            raise ValueError("wrong ns-3 result")
        rows.append(dict(case=case["name"], seed=seed, weight_a=w,
                         raw=raw, metrics=metrics(raw)))
    return {"metrics":average(rows), "observations":rows}


def evaluate(program_path):
    code = Path(program_path).read_text(encoding="utf-8")
    token = hashlib.sha256(code.encode()).hexdigest()[:12]
    data = dict(source=code, candidate=token, split="development")
    try:
        # Invalid proposals get zero. Backend errors must never look like normal scores.
        for c in json.loads(SCENARIOS.read_text())["development"]["cases"]:
            weight(code,c)
    except (SyntaxError, ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        data.update(metrics={"combined_score":0.0, "valid":0.0}, rejection=str(exc))
    else:
        data.update(experiment(code, "development"))
        data["metrics"]["valid"] = 1.0
    if directory := os.getenv("RSI_RUN"):
        folder = Path(directory) / "trials"
        folder.mkdir(exist_ok=True, parents=True)
        (folder / f"{time.time_ns()}-{token}.json").write_text(
            json.dumps(data,indent=2,ensure_ascii=False),encoding="utf8")
    return data["metrics"]
