"""Native Linux build and subprocess helpers. Only run trusted C++ sources."""

import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from network_rsi.core.paths import ROOT

ENABLED = sys.platform == "linux"
WORK = ROOT / ".local/native"
BUILD = WORK / "ns3-src/build"
INCLUDE = BUILD / "include"


def require(name):
    path = WORK / name
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RuntimeError(
            f"Missing native executable {path}. Run bash tools/setup_linux.sh first."
        )
    if not ENABLED or os.geteuid() == 0:
        raise RuntimeError("Run the simulation under an unprivileged account.")
    return path


def library(module):
    path = WORK / f"lib-{module}.so"
    if not path.is_file():
        raise RuntimeError(f"Missing {path}. Run bash tools/setup_linux.sh first.")
    return path.resolve()


def environment():
    return {
        "PATH": os.environ.get("PATH", os.defpath),
        "LC_ALL": "C",
        "LD_LIBRARY_PATH": str(library("core").parent),
    }


def compile_source(source, reject, flags):
    require("ub-quick-example")
    with tempfile.TemporaryDirectory(dir=WORK) as td:
        tmp = Path(td)
        unit = tmp / "candidate.cc"
        unit.write_text(source, encoding="ascii")
        output = tmp / "policy.so"
        cmd = [
            "g++",
            "-O2",
            "-fmax-errors=3",
            "-I",
            td,
            str(unit),
            *flags,
            "-o",
            str(output),
        ]
        p = subprocess.run(
            cmd,
            cwd=td,
            env=environment(),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=180,
        )
        if p.returncode:
            detail = p.stderr.decode(errors="replace")[-1600:]
            if p.returncode != 1 or "internal compiler error" in detail:
                raise RuntimeError(f"g++ failed ({p.returncode}): {detail}")
            raise reject(f"Native C++ compilation failed: {detail}")
        data = output.read_bytes()
        if not data.startswith(b"\x7fELF"):
            raise RuntimeError("Expected native ELF output")
        if len(data) > 8 * 1024 * 1024:
            raise reject("Compiled candidate exceeds 8 MiB")
        return data


def execute(
    name, args, cwd, plugin=None, timeout=300, rejected=RuntimeError, *, lb_plugin=None
):
    exe = require(name)
    env = environment()
    if plugin is not None:
        env["RSI_UB_CC_PLUGIN"] = str(plugin)
    if lb_plugin is not None:
        env["RSI_UB_LB_PLUGIN"] = str(lb_plugin)
    with subprocess.Popen(
        [str(exe), *args],
        cwd=cwd,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as proc:
        try:
            out = proc.communicate(timeout=timeout)[0].decode("utf8", "replace")
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise
    if proc.returncode:
        status = (
            f"signal {-proc.returncode}"
            if proc.returncode < 0
            else f"exit {proc.returncode}"
        )
        error = (
            RuntimeError if proc.returncode < 0 or proc.returncode >= 126 else rejected
        )
        raise error(f"{name} failed ({status}): {out[-2000:]}")
    return out
