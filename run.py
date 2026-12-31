"""ADRS + ns-3 inner loop. Default is offline; only --live enables billing."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from network_rsi.core.paths import ROOT, SCENARIO_DIR


def install_feedback():
    from network_rsi.evolution.feedback import install_feedback as install

    install()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="use the configured model API (may incur charges)"
    )
    parser.add_argument(
        "--model-config", type=Path, metavar="YAML",
        help="live model settings (default: .local/model.yaml or model.yaml)",
    )
    parser.add_argument("--iterations", type=int, default=None)
    parser.add_argument(
        "--evaluate", type=Path, help="evaluate an arithmetic policy locally without ADRS"
    )
    parser.add_argument(
        "--topology",
        action="store_true",
        help="build, probe and export the 400 Gb/s L0/L1 fabric in ns-3",
    )
    workloads = parser.add_mutually_exclusive_group()
    workloads.add_argument(
        "--two-path", action="store_true", help="two-link weight-only experiment"
    )
    workloads.add_argument(
        "--moe",
        nargs="?",
        type=Path,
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
        "--three-islands",
        action="store_true",
        help="use 3 ADRS islands, migrating every 5 generations (total iterations shared)",
    )
    workloads.add_argument(
        "--moe-evaluate",
        type=Path,
        metavar="POLICY",
        help="replay a .cpp controller on all EP128 cases",
    )
    parser.add_argument("--generate-only", action="store_true", help="skip ns-3 for --moe")
    workloads.add_argument("--experiment", type=Path, help="run a modular YAML experiment")
    workloads.add_argument(
        "--rescore", type=Path, help="score a saved run directory without simulation"
    )
    parser.add_argument(
        "--mode", choices=["run", "compare", "evolve"], help="override experiment mode"
    )
    scorers = parser.add_mutually_exclusive_group()
    scorers.add_argument("--objective", help="alternative scorer for --rescore")
    scorers.add_argument("--evaluation-config", type=Path, metavar="YAML",
                         help="read only evaluation and evaluation_weights when rescoring")
    args = parser.parse_args()
    if args.model_config and not args.live:
        parser.error("--model-config requires --live")
    if args.mode and not args.experiment:
        parser.error("--mode requires --experiment")
    if (args.objective or args.evaluation_config) and not args.rescore:
        parser.error("--objective and --evaluation-config require --rescore")
    if args.experiment or args.rescore:
        if (
            args.topology
            or args.evaluate
            or args.three_islands
            or args.generate_only
            or args.rescore
            and (args.live or args.iterations is not None)
        ):
            parser.error("experiment and rescore cannot be combined with other modes")
        from network_rsi.core import read, save
        from network_rsi.evaluation import rescore

        if args.rescore:
            archive = read(args.rescore / "observations.json")
            if args.evaluation_config:
                import yaml

                from network_rsi.core.specs import parse_evaluation

                config = yaml.safe_load(args.evaluation_config.read_text(encoding="utf-8-sig"))
                scoring = parse_evaluation(config)
                archive.update(objective=scoring.objective, evaluation_weights=scoring.weights,
                               evaluation_metrics=scoring.metrics)
            result = rescore(archive, args.objective)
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
                model_config=args.model_config,
            )
            target = folder / "scores.json"
        print(json.dumps(result, indent=2))
        print(f"Results: {target}")
        return
    if args.three_islands and (args.two_path or args.moe or args.moe_replay):
        parser.error("--three-islands requires whole-program evolution")
    if args.moe_evolve and (args.topology or args.evaluate):
        parser.error("--moe-evolve is independent of other benchmarks")
    if args.generate_only and not args.moe:
        parser.error("--generate-only requires --moe")
    if args.moe_evaluate:
        if args.live or args.evaluate or args.topology or args.iterations is not None:
            parser.error("--moe-evaluate is an independent local replay")
        from network_rsi.executors.moe_eval import replay_policy

        replay_policy(
            ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-moe-eval"), args.moe_evaluate
        )
        return
    if args.moe or args.moe_replay:
        from network_rsi.scenarios import moe

        if args.live or args.evaluate or args.topology or args.iterations is not None:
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

        if args.live or args.evaluate or args.iterations is not None:
            parser.error("--topology runs independently of policy experiments")
        topology.export(ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f-topology"))
        return
    if args.evaluate:
        from network_rsi.executors.two_path import experiment

        print(
            json.dumps(
                experiment(args.evaluate.read_text(encoding="utf8"), "development"), indent=2
            )
        )
        return
    rounds = args.iterations if args.iterations is not None else (1 if args.live else 3)
    if not 1 <= rounds <= (100 if args.live else 3):
        parser.error("offline: 1-3 iterations, live: 1-100")
    from network_rsi.core.catalog import CATALOG
    from network_rsi.core.runner import ExperimentRunner
    from network_rsi.core.specs import load_preset, parse_experiment

    alias = "moe-evolve" if args.moe_evolve else "two-path" if args.two_path else "default"
    config, base = load_preset(alias, iterations=rounds, three_islands=args.three_islands)
    folder, _ = ExperimentRunner(CATALOG, ROOT).run(
        parse_experiment(config, base),
        live=args.live,
        model_config=args.model_config,
    )
    print(f"Results: {folder / 'scores.json'}")


if __name__ == "__main__":
    main()
