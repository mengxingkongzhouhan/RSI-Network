"""ADRS integration: model configuration, prompts, budget, selection and handoff."""

import asyncio
import os
import shutil
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path

from network_rsi.core import read, save
from network_rsi.core.specs import ExperimentSpec, EvolutionSpec, get_task
from network_rsi.evolution import offline
from network_rsi.evolution.feedback import install_feedback
from network_rsi.evolution.model import load_model

HERE = Path(__file__).resolve().parent


def configure(folder, rounds, model, profile: EvolutionSpec, islands, interval, diff=False,
              *, cpp_dedup="structure", api_base=None, evaluation=None):
    import yaml

    cfg = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf8"))
    cfg.update(
        max_iterations=rounds,
        max_code_length=profile.max_code_length,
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
    names = []
    for snapshot in ("moe.json", "ub.json"):
        if not (folder / snapshot).exists():
            continue
        names = [
            c["name"]
            for c in read(folder / snapshot)["cases"]
            if c["split"] == "development"
        ]
        break
    prompt = profile.prompt_text(names, diff=diff, cpp_dedup=cpp_dedup)
    if profile.kind in ("congestion_control", "load_balancing"):
        metrics = (evaluation.metrics if evaluation else None) or {"mean_fct": 1}
        prompt += (
            "\nMaximize the weighted geometric mean of improvements over baseline. "
            f"Metric weights: {metrics}. Minimize FCT (ns) and sampled queue bytes. "
            "Maximize payload throughput (Gbit/s) and Jain fairness of task rates.\n"
        )
    if prompt:
        cfg["prompt"]["system_message"] = prompt
    cfg["language"] = profile.language
    if profile.top_programs is not None:
        cfg["prompt"]["num_top_programs"] = profile.top_programs
    cfg["llm"] = dict(
        models=[dict(name=model, weight=1.0)],
        retries=0,
        timeout=profile.timeout,
        max_tokens=profile.max_tokens,
    )
    if api_base is not None:
        cfg["random_seed"] = None
        cfg["llm"]["api_base"] = api_base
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
        RSI_LANGUAGE=profile.language,
        RSI_CODE_LIMIT=str(profile.max_code_length),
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


def adrs(exp, spec: ExperimentSpec, initial, *, live, key, endpoint=None):
    from openevolve import OpenEvolve
    from openevolve.config import LLMConfig, LLMModelConfig, load_config

    root = exp.folder
    profile = get_task(spec.task).evolution
    if profile is None:
        raise ValueError(f"{spec.task} has no evolution profile")
    opts = spec.search
    rounds = opts.iterations
    if live and endpoint is None:
        endpoint = load_model()
    model = endpoint.model if live else "offline"
    diff = opts.diff_based_evolution
    configure(
        root, rounds, model, profile, opts.islands, opts.migration_interval, diff,
        cpp_dedup=opts.cpp_dedup,
        api_base=endpoint.api_base if live else None,
        evaluation=spec.evaluation,
    )
    cfg = load_config(str(root / "config.yaml"))
    if profile.api_header:
        shutil.copy2(profile.api_header, root / profile.api_header.name)
    service = (
        nullcontext(endpoint.api_base)
        if live
        else offline.local_api(profile.offline_generator(initial), diff=diff)
    )
    with worker_context(root, profile, diff), service as url, ExitStack() as cleanup:
        # The key is added only in memory, never to the archived config.yaml.
        cfg.llm = LLMConfig(
            models=[LLMModelConfig(name=model)],
            api_base=url,
            api_key=(key or endpoint.credentials()) if live else "offline",
            extra_body=endpoint.extra_body if live else None,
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
        cleanup.callback(driver.close)
        # Spawned workers also record feedback for callers using the Python API.
        driver.worker_setup = install_feedback
        if profile.shared_budget:
            global_migrations(driver.database, root)
            if live and profile.resume_env and os.getenv(profile.resume_env):
                prior = Path(os.environ[profile.resume_env])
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
    summary = dict(
        model=model,
        rounds=rounds,
        responses=len(responses),
        best_round=trials.index(winner),
        valid_children=len(valid) - 1,
        candidate=winner["candidate"],
        best_id=best.id,
        diff_based_evolution=diff,
    )
    if profile.language == "cpp":
        summary.update(
            cpp_dedup=opts.cpp_dedup,
            structural_children=sum(t.get("change_kind") == "structure" for t in valid),
            parameter_children=sum(t.get("change_kind") == "parameters" for t in valid),
        )
    save(root / "search.json", summary)
    return winner


class AdrsSearch:
    name = "adrs"

    def __init__(self, *, live: bool, key, model_config=None):
        self.live = live
        self.endpoint = load_model(model_config) if live else None
        self.key = (key or self.endpoint.credentials()) if live else None

    def validate(self, spec: ExperimentSpec) -> None:
        opts = spec.search
        profile = get_task(spec.task).evolution
        if profile is None:
            raise ValueError(f"{spec.task} has no evolution profile")
        if not self.live and profile.offline_generator() is None:
            raise ValueError(
                f"{spec.task} has no offline candidates; use --live or --mode run"
            )
        if spec.evaluation.objective == "max_batch_latency":
            raise ValueError(
                "ADRS requires a prompt for the selected task and objective"
            )
        if opts.diff_based_evolution and not profile.allow_diff:
            raise ValueError(
                "diff_based_evolution must be boolean and requires a full C++ policy"
            )
        if opts.cpp_dedup == "parameters" and profile.language != "cpp":
            raise ValueError("evolution.cpp_dedup=parameters requires a C++ task")
        if not 1 <= opts.iterations <= (100 if self.live else 3):
            raise ValueError("iterations must be in [1,100] live or [1,3] offline")

    def run(self, exp, spec: ExperimentSpec, initial: str) -> dict:
        return adrs(exp, spec, initial, live=self.live, key=self.key, endpoint=self.endpoint)


ENGINES = {"adrs": AdrsSearch}


def build_search(spec: ExperimentSpec, live, key, *, model_config=None):
    engine = spec.search.engine
    if engine not in ENGINES:
        raise ValueError(f"Unknown search engine: {engine}")
    search = ENGINES[engine](live=live, key=key, model_config=model_config)
    search.validate(spec)
    return search
