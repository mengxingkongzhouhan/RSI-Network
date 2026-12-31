"""Evolve a UB congestion-control or load-balancing plugin. Only --live uses a model."""

import argparse
from pathlib import Path

from network_rsi.core.specs import DEFAULT_EXPERIMENT, load_experiment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--experiment",
        type=Path,
        default=DEFAULT_EXPERIMENT,
        help="UB YAML config (default: experiments/network.yaml)",
    )
    parser.add_argument(
        "--iterations", type=int, help="override the configured search budget"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="use the configured model API (may incur charges)",
    )
    parser.add_argument("--model-config", type=Path, help="model YAML for --live")
    args = parser.parse_args()
    if args.model_config and not args.live:
        parser.error("--model-config requires --live")

    from network_rsi.evolution.runner import evolve

    spec = load_experiment(args.experiment, iterations=args.iterations)
    folder, scores = evolve(spec, live=args.live, model_config=args.model_config)
    print(f"Validation score: {scores['validation']['winner']['combined_score']:.6f}")
    print(f"Winner: {folder / 'frozen.cc'}")
    print(f"Results: {folder / 'scores.json'}")


if __name__ == "__main__":
    main()
