"""ADRS + ns-3 inner loop. Default is offline; only --live enables billing."""

import argparse
import getpass
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from network_rsi.core.paths import ROOT, SCENARIO_DIR, input_path

ADRS = Path(os.getenv("ADRS_HOME", str(ROOT.parent / "ADRS-main"))).resolve()
if (ADRS / "openevolve").is_dir():
    sys.path.insert(0, str(ADRS))


def install_feedback():
    from network_rsi.evolution.feedback import install_feedback as install

    install()


def credentials(live):
    key = os.environ.pop("DEEPSEEK_API_KEY", "") if live else "offline"
    if not key and (ADRS / "deepseek.yaml").is_file():
        import yaml

        models = yaml.safe_load((ADRS / "deepseek.yaml").read_text(encoding="utf8"))["llm"][
            "models"
        ]
        key = next(
            (
                m["api_key"]
                for m in models
                if m.get("api_base", "").rstrip("/")
                in ("https://api.deepseek.com", "https://api.deepseek.com/v1")
                and str(m.get("api_key", "")).startswith("sk-")
            ),
            "",
        )
    if not key:
        key = getpass.getpass("DeepSeek API key (hidden, billable): ").strip()
    if not key:
        raise SystemExit("Missing API key")
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="use the official DeepSeek API (billable)"
    )
    parser.add_argument("--iterations", type=int, default=None)
    parser.add_argument(
        "--evaluate", type=input_path, help="evaluate an arithmetic policy locally without ADRS"
    )
    parser.add_argument(
        "--iacc",
        nargs="?",
        type=input_path,
        const=SCENARIO_DIR / "iacc.json",
        metavar="SPEC",
        help="compare IACC with equal sharing in ns-3 (optional JSON specification)",
    )
    parser.add_argument(
        "--topology",
        action="store_true",
        help="build, probe and export the 400 Gb/s L0/L1 fabric in ns-3",
    )
    workloads = parser.add_mutually_exclusive_group()
    workloads.add_argument(
        "--two-path", action="store_true", help="legacy two-link weight-only experiment"
    )
    workloads.add_argument(
        "--moe",
        nargs="?",
        type=input_path,
        const=SCENARIO_DIR / "moe.json",
        metavar="SPEC",
        help="generate synthetic MoE traffic and replay it on the L0/L1 fabric",
    )
    workloads.add_argument(
        "--moe-replay", type=Path, metavar="CASE_DIR", help="replay one existing MoE case from CSV"
    )
    workloads.add_argument(
        "--moe-evolve",
        action="store_true",
        help="evolve a complete C++ congestion controller on EP128 traffic",
    )
    parser.add_argument(
        "--params-only",
        action="store_true",
        help="use the legacy six-parameter IACC search with --moe-evolve",
    )
    parser.add_argument(
        "--three-islands",
        action="store_true",
        help="use 3 ADRS islands, migrating every 5 generations (total iterations shared)",
    )
    workloads.add_argument(
        "--moe-evaluate",
        type=input_path,
        metavar="POLICY",
        help="replay a .cpp controller or .py IACC parameter tuple on all EP128 cases",
    )
    parser.add_argument("--generate-only", action="store_true", help="skip ns-3 for --moe")
    workloads.add_argument("--experiment", type=Path, help="run a modular YAML experiment")
    workloads.add_argument(
        "--rescore", type=Path, help="score a saved run directory without simulation"
    )
    parser.add_argument(
        "--mode", choices=["run", "compare", "evolve"], help="override experiment mode"
    )
    parser.add_argument("--objective", help="alternative scorer for --rescore")
    args = parser.parse_args()
    if args.mode and not args.experiment or args.objective and not args.rescore:
        parser.error("--mode requires --experiment; --objective requires --rescore")
    if args.experiment or args.rescore:
        if (
            args.topology
            or args.iacc
            or args.evaluate
            or args.params_only
            or args.three_islands
            or args.generate_only
            or args.rescore
            and (args.live or args.iterations is not None)
        ):
            parser.error("experiment and rescore cannot be combined with legacy modes")
        from network_rsi.core import read, save
        from network_rsi.evaluation import rescore

        if args.rescore:
            result = rescore(read(args.rescore / "observations.json"), args.objective)
            target = args.rescore / ("rescore-" + result["objective"] + ".json")
            save(target, result)
        else:
            import yaml

            from network_rsi.core.registry import launch

            config = yaml.safe_load(args.experiment.read_text(encoding="utf-8-sig"))
            if args.mode:
                config["mode"] = args.mode
            if args.iterations is not None:
                config.setdefault("evolution", {})["iterations"] = args.iterations
            if config["mode"] != "evolve" and (args.live or args.iterations is not None):
                parser.error("--live and --iterations require evolve mode")
            folder, result = launch(
                ROOT,
                config,
                args.experiment.resolve().parent,
                live=args.live,
                key=credentials(args.live),
            )
            target = folder / "scores.json"
        print(json.dumps(result, indent=2))
        print(f"Results: {target}")
        return
    if args.three_islands and (args.two_path or args.params_only or args.moe or args.moe_replay):
        parser.error("--three-islands requires whole-program evolution")
    if args.moe_evolve and (args.topology or args.iacc or args.evaluate):
        parser.error("--moe-evolve is independent of other benchmarks")
    if args.params_only and not args.moe_evolve:
        parser.error("--params-only requires --moe-evolve")
    if args.generate_only and not args.moe:
        parser.error("--generate-only requires --moe")
    if args.moe_evaluate:
        if args.live or args.evaluate or args.iacc or args.topology or args.iterations is not None:
            parser.error("--moe-evaluate is an independent local replay")
        from network_rsi.legacy.moe_search import replay_policy

        replay_policy(
            ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-moe-eval"), args.moe_evaluate
        )
        return
    if args.moe or args.moe_replay:
        from network_rsi.scenarios import moe

        if args.live or args.evaluate or args.iacc or args.topology or args.iterations is not None:
            parser.error("MoE traffic runs independently of the other experiments")
        folder = ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-moe")
        if args.moe:
            moe.run(args.moe, folder, args.generate_only)
        else:
            print(moe.replay(args.moe_replay, folder))
            print(f"Results: {folder}")
        return
    if args.topology:
        from network_rsi.scenarios import topology

        if args.live or args.evaluate or args.iacc or args.iterations is not None:
            parser.error("--topology runs independently of policy and IACC experiments")
        topology.export(ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-topology"))
        return
    if args.iacc:
        from network_rsi.scenarios import iacc

        if args.live or args.evaluate or args.iterations is not None:
            parser.error("--iacc is a standalone local benchmark")
        iacc.benchmark(args.iacc, ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-iacc"))
        return
    if args.evaluate:
        from network_rsi.legacy.evaluator import experiment

        print(
            json.dumps(
                experiment(args.evaluate.read_text(encoding="utf8"), "development"), indent=2
            )
        )
        return
    rounds = args.iterations if args.iterations is not None else (1 if args.live else 3)
    if not 1 <= rounds <= (100 if args.live else 3):
        parser.error("offline: 1-3 iterations, live: 1-100")
    from network_rsi.core.registry import HERE, defaults, launch

    task = (
        "cc.iacc.params.v1"
        if args.params_only
        else "cc.global.v1"
        if args.moe_evolve
        else "lb.weight.v1"
        if args.two_path
        else "lb.global.v1"
    )
    folder, _ = launch(
        ROOT,
        defaults(task, rounds, args.three_islands),
        HERE,
        live=args.live,
        key=credentials(args.live),
        legacy=task != "lb.global.v1",
    )
    if task == "lb.global.v1":
        print(f"Results: {folder / 'scores.json'}")


if __name__ == "__main__":
    main()
elif __name__ == "__mp_main__" and os.getenv("RSI_RUN"):
    # Spawned workers import the launcher afresh on Windows.
    install_feedback()
