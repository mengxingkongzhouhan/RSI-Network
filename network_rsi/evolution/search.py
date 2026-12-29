"""ADRS integration: model configuration, prompts, budget, selection and handoff."""

import asyncio
import os
import shutil
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from network_rsi.algorithms import cpp_controller as cc
from network_rsi.algorithms.policy import MAX_CHARS
from network_rsi.core import read, save
from network_rsi.evolution import offline, prompts
from network_rsi.evolution.feedback import install_feedback

HERE = Path(__file__).resolve().parent


def offline_controller(i):
    name = ("direct", "pressure", "residual")[i]
    return (cc.NS3 / "examples" / (name + ".cpp")).read_text(encoding="utf8")


def offline_router(i):
    name = ("least", "rotate", "dest")[i]
    return (cc.NS3 / "examples" / ("lb-" + name + ".cpp")).read_text(encoding="utf8")


def offline_candidate(i):
    vector = [(2, 1, 0.1, 1, 0.2, 1), (4, 2, 0.4, 0.99, 0.5, 2), (1, 1, 1, 1, 0, 0.5)][
        i
    ]
    return f"def iacc_params():\n    return {vector}\n"


def duplicate_weight(trial):
    return (
        f"Duplicate of {trial['candidate']} (score {trial['metrics']['combined_score']:.5f}). "
        "Change the formula, not just names or formatting."
    )


@dataclass(frozen=True)
class Profile:
    kind: str
    generator: Callable
    duplicate: Callable
    prompt: str
    length: int
    tokens: int


PROFILES = {
    "cc.rdma.policy.v1": Profile(
        "whole",
        None,
        lambda _: "Duplicate or literals-only change. Redesign the state machine.",
        prompts.RDMA,
        cc.LIMIT,
        4096,
    ),
    "lb.global.v1": Profile(
        "whole",
        offline_router,
        lambda _: "Duplicate or constants-only change. Redesign the routing algorithm.",
        prompts.ROUTER,
        cc.LIMIT,
        4096,
    ),
    "lb.ep128.v1": Profile(
        "fabric",
        offline.example,
        duplicate_weight,
        prompts.FABRIC_BALANCE,
        MAX_CHARS,
        1200,
    ),
    "cc.global.v1": Profile(
        "whole",
        offline_controller,
        lambda _: "Duplicate algorithm or constants-only change. Redesign the logic.",
        prompts.CONTROLLER,
        cc.LIMIT,
        8192,
    ),
    "cc.iacc.params.v1": Profile(
        "moe",
        offline_candidate,
        lambda _: "Duplicate IACC parameters",
        prompts.PARAMETERS,
        MAX_CHARS,
        500,
    ),
    "lb.weight.v1": Profile(
        "routing", offline.example, duplicate_weight, "", MAX_CHARS, 900
    ),
}


def configure(folder, rounds, model, profile, islands, interval, diff=False):
    import yaml

    cfg = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf8"))
    cfg.update(
        max_iterations=rounds,
        max_code_length=profile.length,
        diff_based_evolution=diff,
    )
    cfg["database"].update(num_islands=islands, migration_interval=interval)
    if islands > 1:
        cfg["database"].update(
            migration_rate=0.2,
            population_size=100,
            archive_size=40,
            exploration_ratio=0.3,
            exploitation_ratio=0.6,
        )
    cfg["evaluator"].update(parallel_evaluations=1, timeout=360)
    if profile.prompt:
        names = []
        if (folder / "moe.json").exists():
            names = [
                c["name"]
                for c in read(folder / "moe.json")["cases"]
                if c["split"] == "development"
            ]
        prompt = profile.prompt
        if diff:
            prompt = prompt.replace(
                prompts.REWRITE,
                "Use OpenEvolve SEARCH/REPLACE diffs on the C++17 program.",
            )
        if names:
            prompt = prompt.replace(
                "uniform prefill, hotspot prefill, local prefill and small decode",
                ", ".join(names),
            ).replace(
                "uniform prefill, hot experts, group-local routing, small decode",
                ", ".join(names),
            )
        cfg["prompt"]["system_message"] = prompt
    if profile.kind == "whole":
        cfg["language"] = "cpp"
        cfg["prompt"]["num_top_programs"] = 1
    cfg["llm"] = dict(
        models=[dict(name=model, weight=1.0)],
        retries=0,
        timeout=240 if profile.kind == "whole" else 120,
        max_tokens=profile.tokens,
    )
    if model != "offline":
        cfg["random_seed"] = None
        cfg["llm"]["api_base"] = "https://api.deepseek.com"
    (folder / "config.yaml").write_text(
        yaml.safe_dump(cfg, sort_keys=False), encoding="utf8"
    )
    (folder / "prompt.txt").write_text(cfg["prompt"]["system_message"], encoding="utf8")


@contextmanager
def worker_context(folder, profile, diff=False):
    from openevolve.llm import ensemble

    old_llm = ensemble.OpenAILLM
    env = dict(
        RSI_RUN=str(folder),
        RSI_TASK=profile.kind,
        RSI_DIFF=str(int(diff)),
        PYTHONUTF8="1",
    )
    before = {k: os.getenv(k) for k in (*env, "NO_PROXY")}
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


def global_migrations(database, root):
    """One budget is shared by all islands. Keep OpenEvolve's ring migration."""
    migrate = database.migrate_programs
    events = []

    def due():
        n = sum(database.island_generations)
        return (
            len(database.islands) > 1 and n > 0 and n % database.migration_interval == 0
        )

    def perform():
        before = list(map(len, database.islands))
        migrate()
        events.append(
            dict(
                iteration=sum(database.island_generations),
                generations=list(database.island_generations),
                before=before,
                after=list(map(len, database.islands)),
            )
        )
        save(root / "migrations.json", events)

    database.should_migrate = due
    database.migrate_programs = perform


def adrs(exp, plan, initial, *, live, key):
    from openevolve import OpenEvolve
    from openevolve.config import LLMConfig, LLMModelConfig, load_config

    root = exp.folder
    profile = PROFILES[plan["task"]]
    opts = plan["evolution"]
    rounds = opts["iterations"]
    model = (
        load_config(str(HERE / "config.yaml")).llm.models[0].name if live else "offline"
    )
    diff = opts.get("diff_based_evolution", False)
    configure(
        root, rounds, model, profile, opts["islands"], opts["migration_interval"], diff
    )
    cfg = load_config(str(root / "config.yaml"))
    if profile.kind == "whole":
        api = "lb-api.h" if plan["task"] == "lb.global.v1" else "policy-api.h"
        if plan["task"] == "cc.rdma.policy.v1":
            api = "rdma-api.h"
        shutil.copy2(cc.NS3 / api, root / api)
    if profile.kind == "routing":
        (root / "initial_program.py").write_text(initial, encoding="utf8")
    service = (
        nullcontext("https://api.deepseek.com")
        if live
        else offline.local_api(profile.generator, diff=diff)
    )
    with worker_context(root, profile, diff), service as url:
        cfg.llm = LLMConfig(
            models=[LLMModelConfig(name=model)],
            api_base=url,
            api_key=key if live else "offline",
            retries=0,
            timeout=cfg.llm.timeout,
            max_tokens=cfg.llm.max_tokens,
            system_message=cfg.prompt.system_message,
        )
        driver = OpenEvolve(
            str(root / ("initial" + exp.algorithm.suffix)),
            str(HERE / "adrs_callback.py"),
            config=cfg,
            output_dir=str(root),
        )
        if plan["task"] == "cc.rdma.policy.v1":
            global_migrations(driver.database, root)
            if live and os.getenv("RSI_RESUME_RDMA_FIRST"):
                prior = Path(os.environ["RSI_RESUME_RDMA_FIRST"])
                for name in (
                    "manifest.json",
                    "initial.cpp",
                    "prompt.txt",
                    "settings.json",
                    "reference.json",
                ):
                    if (prior / name).read_bytes() != (root / name).read_bytes():
                        raise RuntimeError("incompatible first round snapshot")
                lines = (
                    (prior / "responses.jsonl").read_text(encoding="utf8").splitlines()
                )
                if len(lines) != 1:
                    raise RuntimeError("expected exactly one interrupted response")
                save(root / "resume.json", dict(source=prior.name, reused=1))
                shutil.copyfile(prior / "responses.jsonl", root / "first_response.json")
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
    save(
        root / "search.json",
        dict(
            model=model,
            rounds=rounds,
            responses=len(responses),
            best_round=trials.index(winner),
            valid_children=len(valid) - 1,
            candidate=winner["candidate"],
            best_id=best.id,
            diff_based_evolution=diff,
        ),
    )
    return winner


ENGINES = {"adrs": adrs}


def build_search(plan, live, key):
    from functools import partial

    opts = plan["evolution"]
    engine = opts.setdefault("engine", "adrs")
    if engine not in ENGINES:
        raise ValueError(f"Unknown search engine: {engine}")
    if engine == "adrs":
        if plan["task"] == "cc.rdma.policy.v1" and not live:
            raise ValueError(
                "Use --live for RDMA OpenEvolve or --mode run for the local seed"
            )
        if plan["task"] not in PROFILES or plan["evaluation"] == "max_batch_latency":
            raise ValueError(
                "ADRS requires a prompt for the selected task and objective"
            )
        diff = opts.setdefault("diff_based_evolution", False)
        if type(diff) is not bool or (diff and PROFILES[plan["task"]].kind != "whole"):
            raise ValueError(
                "diff_based_evolution must be boolean and requires a full C++ policy"
            )
        for name, default, maximum in (
            ("iterations", 1, 100 if live else 3),
            ("islands", 1, 100),
            ("migration_interval", 50, 10000),
        ):
            value = opts.setdefault(name, default)
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} must be an integer in [1,{maximum}]")
    return partial(ENGINES[engine], live=live, key=key)
