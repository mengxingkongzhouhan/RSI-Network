"""Compatibility entry points for legacy MoE commands."""

import shutil

from network_rsi.algorithms import whole_policy as cc
from network_rsi.core.paths import ALGORITHM_DIR, PACKAGE, SCENARIO_DIR
from network_rsi.evolution.search import (
    PROFILES,
    configure,
    offline_candidate,
    offline_controller,
)
from network_rsi.legacy import moe_evaluator as ev
from network_rsi.scenarios import moe, prepare_moe


def prepare(folder):
    folder.mkdir(parents=True)
    shutil.copy2(ALGORITHM_DIR / "iacc_seed.py", folder / "iacc_seed.py")
    prepare_moe(SCENARIO_DIR / "moe.json", folder)


def replay_policy(folder, path):
    source = path.read_text(encoding="utf-8-sig")
    whole = path.suffix.lower() in (".cpp", ".cc", ".cxx")
    params = cc.compile_policy(source) if whole else ev.parse(source)
    prepare(folder)
    (folder / ("frozen.cpp" if whole else "frozen.py")).write_text(source, encoding="utf8")
    paths = ev.cases(folder, "development") + ev.cases(folder, "validation")
    rows = ev.measure(paths, params, folder / "sim")
    moe.dump(folder / "replay.json", rows)
    for row in rows:
        print(f"{row['name']} {row['mean_ns'] / 1000:.4f} us")
    print(f"Results: {folder}")


def save_config(folder, rounds, model, whole=False, *, three_islands=False):
    profile = PROFILES["cc.global.v1" if whole else "cc.iacc.params.v1"]
    configure(folder, rounds, model, profile, 3 if three_islands else 1, 5 if three_islands else 50)


def run(root, live, rounds, key, *, whole=True, three_islands=False):
    from network_rsi.core.registry import defaults, launch

    task = "cc.global.v1" if whole else "cc.iacc.params.v1"
    return launch(root, defaults(task, rounds, three_islands), PACKAGE, live=live, key=key, legacy=True)


__all__ = ["offline_controller", "offline_candidate", "prepare", "replay_policy", "run", "save_config"]
