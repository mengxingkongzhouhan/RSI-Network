"""Evolve a UB plugin using the configured model API (may incur charges)."""

import argparse
from pathlib import Path

from network_rsi.core.specs import DEFAULT_EXPERIMENT, load_experiment


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--experiment",
        type=Path,
        default=DEFAULT_EXPERIMENT,
        help="UB YAML config (default: experiments/network.yaml)",
    )
    parser.add_argument(
        "--iterations", type=int, help="override the configured search budget"
    )
    parser.add_argument("--model-config", type=Path, help="override the model YAML")
    args = parser.parse_args()

    from network_rsi.evolution.runner import evolve

    spec = load_experiment(args.experiment, iterations=args.iterations)
    folder, scores = evolve(spec, model_config=args.model_config)
    print(f"Validation score: {scores['validation']['winner']['combined_score']:.6f}")
    print(f"Winner: {folder / 'frozen.cc'}")
    print(f"Results: {folder / 'scores.json'}")


if __name__ == "__main__":
    main()
