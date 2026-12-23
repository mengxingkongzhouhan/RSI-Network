"""ADRS/OpenEvolve evaluate(program_path) adapter. No external model calls here."""
import hashlib
import json
import os
from pathlib import Path
from network_rsi.metrics import average, metrics
from network_rsi.policy import evaluate_weight, fingerprint, parse_policy
from network_rsi.simulator import simulate_batch

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE / "scenarios.json"


def scenarios(split):
    return json.loads(SCENARIOS.read_text(encoding="utf8"))[split]


def prepare(code, spec):
    f, size = parse_policy(code)
    jobs = []
    for case in spec["cases"]:
        try:
            w = evaluate_weight(f, case)
        except (ValueError, TypeError, ArithmeticError) as exc:
            raise ValueError(f"{case['name']}: {exc}") from exc
        jobs.extend((case, seed, w) for seed in spec["seeds"])
    return f, size, jobs


def experiment(code, split, backend=simulate_batch):
    _, _, jobs = prepare(code, scenarios(split))
    return measure(jobs, backend(jobs))


def measure(jobs, results):
    rows = []
    for (case, seed, w), raw in zip(jobs, results, strict=True):
        if len(raw["flow_rx"]) != case["flows"]:
            raise ValueError("wrong ns-3 result")
        rows.append(dict(case=case["name"], seed=seed, weight_a=w,
                         raw=raw, metrics=metrics(raw)))
    return {"metrics":average(rows), "observations":rows}


def trials_dir():
    if directory := os.getenv("RSI_RUN"):
        folder = Path(directory) / "trials"
        folder.mkdir(exist_ok=True, parents=True)
        return folder


def record(code, **data):
    token = hashlib.sha256(code.encode()).hexdigest()[:12]
    data.update(source=code, candidate=token, split="development")
    if "rejection" in data:
        data["metrics"] = {"combined_score": 0.0, "valid": 0.0}
    folder = trials_dir()
    if folder:
        # Only completed simulations are indexed. The initial policy and worker
        # run in different processes but share this single-run directory.
        suffix = "-" + data["fingerprint"] if "observations" in data else ""
        # Single worker. Windows clocks can give consecutive rejections the
        # same timestamp, so order by evaluation number instead.
        index = sum(1 for _ in folder.glob("*.json"))
        path = folder / f"{index:06d}-{token}{suffix}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")
        tmp.replace(path)
    return data["metrics"]


def evaluate(program_path):
    code = Path(program_path).read_text(encoding="utf-8")
    spec = scenarios("development")
    try:
        f, size, jobs = prepare(code, spec)
    except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        return record(code, rejection=str(exc))

    key = fingerprint(f)
    folder = trials_dir()
    previous = next(folder.glob(f"*-{key}.json"), None) if folder else None
    if previous:
        original = json.loads(previous.read_text(encoding="utf8"))
        score = original["metrics"]["combined_score"]
        return record(code, ast_nodes=size, fingerprint=key, duplicate_of=original["candidate"],
                      rejection=f"Duplicate of {original['candidate']} (score {score:.5f}). "
                                "Change the formula, not just names or formatting.")

    # Infrastructure and packet accounting errors must not become policy feedback.
    result = measure(jobs, simulate_batch(jobs))
    result["metrics"]["valid"] = 1.0
    return record(code, ast_nodes=size, fingerprint=key, **result)
