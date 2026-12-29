"""Run the same C++ ns-3 scenario on Linux, WSL, Windows, or a local Linux VM."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from network_rsi.core.paths import ROOT

LOCAL = ROOT / ".local"
VM = LOCAL / "guest"
PARAMETERS = ("cap_a", "cap_b", "delay_a", "delay_b", "bg_a", "bg_b",
              "offered", "flows", "queue")


def engine():
    if os.environ.get("NS3_BINARY"):
        return Path(os.environ["NS3_BINARY"]).resolve()
    if sys.platform == "win32" and (VM / "kernel").exists():
        return VM
    return LOCAL / ("network-rsi.exe" if os.name == "nt" else "network-rsi")


def simulate_batch(jobs):
    args = [[str(c[k]) for k in PARAMETERS] + [str(seed), str(w)] for c,seed,w in jobs]
    return run_batch(args)


def replay_moe(data):
    """Pass a numeric workload file outside the shell argument list."""
    binary = engine()
    if binary == VM:
        from network_rsi.executors.guest import run_guest
        return run_guest([["-2"]], moe_data=data)[0]
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "moe.dat").write_bytes(data)
        return run_batch([["-2"]], cwd=folder, timeout=120)[0]


def run_batch(args, *, cwd=None, timeout=12):
    binary = engine()
    if not binary.exists():
        raise FileNotFoundError("Build the ns-3 scenario first or set NS3_BINARY")
    if binary == VM:
        from network_rsi.executors.guest import run_guest
        return run_guest(args)
    env = {k:v for k,v in os.environ.items() if k.upper() in
           {"SYSTEMROOT","PATH","TEMP","TMP","LD_LIBRARY_PATH","WINDIR"}}
    out = []
    for a in args:
        result = subprocess.run([str(binary), *a], env=env, cwd=cwd or binary.parent,
                                capture_output=True, text=True, timeout=timeout)
        if result.returncode:
            raise RuntimeError(f"Simulator exit {result.returncode}: {result.stderr[-500:]}")
        out.append(json.loads(result.stdout))
    return out
