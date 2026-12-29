"""Project locations."""

from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parent
ALGORITHM_DIR = PACKAGE / "algorithms"
SCENARIO_DIR = PACKAGE / "scenarios"
