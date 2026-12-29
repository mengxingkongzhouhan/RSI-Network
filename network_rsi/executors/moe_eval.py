"""Replay one complete controller on every default MoE case."""

from network_rsi.core.paths import SCENARIO_DIR
from network_rsi.scenarios import moe, prepare_moe


def replay_policy(folder, path):
    if path.suffix.lower() not in (".cpp", ".cc", ".cxx"):
        raise ValueError("only complete C++ controllers can be replayed")
    source = path.read_text(encoding="utf-8-sig")
    folder.mkdir(parents=True, exist_ok=True)
    prepare_moe(SCENARIO_DIR / "moe.json", folder)
    (folder / "frozen.cpp").write_text(source, encoding="utf8")
    from network_rsi.executors.ns3 import execute_moe
    from network_rsi.scenarios import cases

    paths = cases(folder, "development") + cases(folder, "validation")
    rows, _ = execute_moe(source, paths, folder / "sim")
    moe.dump(folder / "replay.json", rows)
    for row in rows:
        print(f"{row['name']} {row['mean_ns'] / 1000:.4f} us")
    print(f"Results: {folder}")
