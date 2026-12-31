"""ADRS integration: model configuration, prompts, budget, selection and handoff."""

import asyncio
import os
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path

from network_rsi.core import read, save
from network_rsi.core.specs import ExperimentSpec, get_task
from network_rsi.evolution.feedback import install_feedback
from network_rsi.evolution.model import ModelConfig

HERE = Path(__file__).resolve().parent


def configure(folder, spec: ExperimentSpec, endpoint: ModelConfig):
    import yaml

    profile = get_task(spec.task).evolution
    opts = spec.search
    cfg = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf8"))
    cfg.update(
        max_iterations=opts.iterations,
        max_code_length=profile.max_code_length,
        diff_based_evolution=opts.diff_based_evolution,
    )
    cfg["database"].update(
        num_islands=opts.islands, migration_interval=opts.migration_interval
    )
    if opts.islands > 1:
        cfg["database"].update(
            migration_rate=0.2,
            population_size=100,
            archive_size=40,
            exploration_ratio=0.3,
            exploitation_ratio=0.6,
        )
    cfg["evaluator"].update(parallel_evaluations=1, timeout=360)
    snapshot = folder / "ub.json"
    names = (
        [c["name"] for c in read(snapshot)["cases"] if c["split"] == "development"]
        if snapshot.exists()
        else []
    )
    prompt = profile.prompt_text(
        names, diff=opts.diff_based_evolution, cpp_dedup=opts.cpp_dedup
    )
    cfg["prompt"]["system_message"] = prompt + (
        "\nMaximize the weighted geometric mean of improvements over baseline. "
        f"Metric weights: {spec.evaluation.metrics}. Minimize FCT (ns) and sampled queue bytes. "
        "Maximize payload throughput (Gbit/s) and Jain fairness of task rates.\n"
    )
    cfg["prompt"]["num_top_programs"] = profile.top_programs
    cfg["llm"] = dict(
        models=[dict(name=endpoint.model, weight=1.0)],
        api_base=endpoint.api_base,
        retries=0,
        timeout=profile.timeout,
        max_tokens=profile.max_tokens,
    )
    (folder / "config.yaml").write_text(
        yaml.safe_dump(cfg, sort_keys=False), encoding="utf8"
    )
    (folder / "prompt.txt").write_text(cfg["prompt"]["system_message"], encoding="utf8")
    return cfg


@contextmanager
def worker_context(folder, profile, diff=False):
    from openevolve.llm import ensemble

    old_llm = ensemble.OpenAILLM
    env = dict(
        RSI_RUN=str(folder),
        RSI_CODE_LIMIT=str(profile.max_code_length),
        RSI_DIFF=str(int(diff)),
        PYTHONUTF8="1",
    )
    before = {k: os.getenv(k) for k in env}
    try:
        os.environ.update(env)
        install_feedback()
        yield
    finally:
        ensemble.OpenAILLM = old_llm
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def adrs(exp, spec: ExperimentSpec, initial, *, endpoint: ModelConfig, key):
    from openevolve import OpenEvolve
    from openevolve.config import Config

    root = exp.folder
    profile = get_task(spec.task).evolution
    opts = spec.search
    rounds = opts.iterations
    diff = opts.diff_based_evolution
    config = configure(root, spec, endpoint)
    # Add credentials only in memory, after writing the public run settings.
    config["llm"].update(
        api_key=key,
        extra_body=endpoint.extra_body,
        system_message=config["prompt"]["system_message"],
    )
    cfg = Config.from_dict(config)
    cfg.llm.update_model_params({"system_message": cfg.prompt.system_message})
    shutil.copy2(profile.api_header, root / profile.api_header.name)
    with worker_context(root, profile, diff), ExitStack() as cleanup:
        driver = OpenEvolve(
            str(root / "initial.cc"),
            str(HERE / "adrs_callback.py"),
            config=cfg,
            output_dir=str(root),
        )
        cleanup.callback(driver.close)
        # Spawned workers also record feedback for callers using the Python API.
        driver.worker_setup = install_feedback
        best = asyncio.run(driver.run(iterations=rounds))
    if (root / "execution_error.json").exists():
        raise RuntimeError(read(root / "execution_error.json"))
    trials = [read(p) for p in sorted((root / "trials").glob("*.json"))]
    responses = (root / "responses.jsonl").read_text(encoding="utf8").splitlines()
    if (
        len(trials) != rounds + 1
        or len(responses) != rounds
        or trials[0]["source"] != initial
    ):
        raise RuntimeError(
            f"Expected seed + {rounds} responses and evaluations. Inspect {root}"
        )
    valid = [t for t in trials if t["metrics"].get("valid")]
    if not trials[0]["metrics"].get("valid") or len(valid) < 2:
        raise RuntimeError(f"Invalid seed or no valid child. Inspect {root}")
    winner = next((t for t in valid if best and t["source"] == best.code), None)
    if winner is None or winner["metrics"]["combined_score"] < max(
        t["metrics"]["combined_score"] for t in valid
    ):
        raise RuntimeError(
            f"ADRS selection disagrees with the development archive: {root}"
        )
    summary = dict(
        model=endpoint.model,
        rounds=rounds,
        responses=len(responses),
        best_round=trials.index(winner),
        valid_children=len(valid) - 1,
        candidate=winner["candidate"],
        best_id=best.id,
        diff_based_evolution=diff,
    )
    summary.update(
        cpp_dedup=opts.cpp_dedup,
        structural_children=sum(t.get("change_kind") == "structure" for t in valid),
        parameter_children=sum(t.get("change_kind") == "parameters" for t in valid),
    )
    save(root / "search.json", summary)
    return winner
