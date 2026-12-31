"""Build a replaceable C++ controller for native Linux or a disposable guest."""

import os
import subprocess
import tempfile
from pathlib import Path

from network_rsi import native
from network_rsi.algorithms.cpp_controller import (
    LIMIT,
    NS3,
    Rejected,
    check_source,
    seed,
)
from network_rsi.core.paths import ROOT

BUILD = ROOT / ".local/linux"
ZIG = BUILD / "ziglang/zig.exe"


def check_environment():
    if native.ENABLED:
        native.require("network-rsi")
        return

    from network_rsi.executors.simulator import VM

    if (
        not ZIG.is_file()
        or not (VM / "ns3ub.cpio").is_file()
    ):
        raise RuntimeError(
            "C++ evolution requires the ns3_ub guest and its Zig toolchain. "
            "Build the ns3_ub guest with tools/build_ns3_ub.py first."
        )


def compile_policy(source, *, routing=False, rdma=False):
    check_source(source)
    check_environment()
    stem = "rdma" if rdma else "lb" if routing else "policy"
    if native.ENABLED:
        return native.compile_source(source, stem, Rejected, ["-std=c++17"])
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR", "LOCALAPPDATA", "USERPROFILE"}
    }
    env.update(
        ZIG_LOCAL_CACHE_DIR=str(BUILD / "zig-local"), ZIG_GLOBAL_CACHE_DIR=str(BUILD / "zig-global")
    )
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        work = Path(tmp)
        (work / "candidate.inc").write_text(source, encoding="ascii")
        for name in (stem + "-api.h", stem + "-worker.cpp"):
            (work / name).write_bytes((NS3 / name).read_bytes())
        inc = BUILD / "sys/usr/include"
        headers = []
        for sub in ("c++/12", "x86_64-linux-gnu/c++/12", "x86_64-linux-gnu", ""):
            headers.extend(["-isystem", str(inc / sub)])
        libs = BUILD / "sys/usr/lib/x86_64-linux-gnu"
        glib = BUILD / "sys/lib/x86_64-linux-gnu"

        def cc(*args):
            p = subprocess.run(
                [ZIG, "cc", "-target", "x86_64-linux-gnu", *args],
                cwd=work,
                env=env,
                timeout=45,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            if p.returncode:
                message = (
                    p.stderr.decode("utf8", "replace").replace(str(work), "").replace(str(BUILD), "")
                )
                if p.returncode != 1:
                    raise RuntimeError(
                        f"C++ compiler exited abnormally ({p.returncode}): {message[:800]}"
                    )
                raise Rejected("C++ build failed: " + message[:800])

        cc(
            "-O2",
            "-std=c++17",
            "-nostdinc++",
            "-ferror-limit=2",
            *headers,
            "-c",
            stem + "-worker.cpp",
            "-o",
            "policy.o",
        )
        cc(
            "-nostdlib",
            "-no-pie",
            libs / "crt1.o",
            libs / "crti.o",
            "policy.o",
            libs / "libstdc++.so.6.0.30",
            glib / "libgcc_s.so.1",
            glib / "libm.so.6",
            glib / "libc.so.6",
            libs / "crtn.o",
            "-o",
            "controller",
        )
        binary = (work / "controller").read_bytes()
        if len(binary) > 8 * 1024 * 1024:
            raise Rejected("Controller exceeds 8 MiB")
        return binary


__all__ = ["seed", "LIMIT", "compile_policy", "check_source", "check_environment", "Rejected", "NS3"]
