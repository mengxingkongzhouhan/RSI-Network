"""Project locations and compatibility for pre-reorganization input paths."""

from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parent
ALGORITHM_DIR = PACKAGE / "algorithms"
SCENARIO_DIR = PACKAGE / "scenarios"

_LEGACY_INPUTS = {
    "initial_program.py": ALGORITHM_DIR,
    "iacc_seed.py": ALGORITHM_DIR,
    "moe.json": SCENARIO_DIR,
    "scenarios.json": SCENARIO_DIR,
    "incast.json": SCENARIO_DIR,
    "iacc.json": SCENARIO_DIR,
}


def input_path(path):
    """Resolve only old built-in paths. User files always take precedence."""
    path = Path(path)
    destination = _LEGACY_INPUTS.get(path.name)
    if destination and path.parent.resolve() == PACKAGE and not path.exists():
        return destination / path.name
    return path
