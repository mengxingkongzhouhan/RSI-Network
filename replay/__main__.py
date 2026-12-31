"""Replay an existing UB plugin pair on fixed CSV traffic. No model calls."""

import argparse
import json
from pathlib import Path

from .runner import replay


def main():
    parser = argparse.ArgumentParser(prog="python -m replay", description=__doc__)
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument(
        "--experiment",
        type=Path,
        help="UB YAML (default: experiments/ub_lb_evolve.yaml)",
    )
    sources.add_argument(
        "--run",
        type=Path,
        help="completed evolution directory with frozen.cc and fixed.cc",
    )
    parser.add_argument(
        "--algorithm", help="override the active plugin with a seed name or C++ path"
    )
    args = parser.parse_args()
    if args.run and args.algorithm:
        parser.error("--run requires the archived algorithm pair")
    folder, summary = replay(**vars(args))
    print(json.dumps(summary, indent=2))
    print(f"Results: {folder / 'measurements.json'}")


if __name__ == "__main__":
    main()
