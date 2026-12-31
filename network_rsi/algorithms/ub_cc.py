"""Validation and compilation of ns-3-UB congestion-control replacement plugins."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from network_rsi import native
from network_rsi.core import InvalidCandidate
from network_rsi.core.paths import ROOT

LIMIT = 64000
BUILD = ROOT / ".local/linux"
ZIG = BUILD / "ziglang/zig.exe"
SYSROOT = BUILD / "sys"
BUILD_INFO = ROOT / ".local/ns3-ub/build.json"
UB_HEADERS = {
    "ns3/ub-dcqcn.h",
    "ns3/ub-congestion-control.h",
    "ns3/ub-port.h",
    "ns3/ub-transport.h",
    "ns3/ub-switch.h",
}
ALLOWED_INCLUDES = {f'#include "{header}"' for header in UB_HEADERS}


def check_source(source, *, routing=False):
    entry = "rsi_select_port" if routing else "rsi_create_cc"
    if not isinstance(source, str) or not source.isascii():
        raise InvalidCandidate("UB plugin must be ASCII C++ source")
    if not 1 <= len(source) <= LIMIT:
        raise InvalidCandidate(f"UB plugin must be 1..{LIMIT} characters")
    if entry not in source:
        raise InvalidCandidate(f"UB plugin must export {entry}")
    for line in source.splitlines():
        if line.lstrip().startswith("#"):
            if routing or line.strip() not in ALLOWED_INCLUDES:
                raise InvalidCandidate(f"unsupported preprocessor directive: {line.strip()[:120]}")
    if re.search(r"\\|\x00|\b(?:asm|_Pragma)\b|__", source):
        raise InvalidCandidate("unsupported compiler escape, extension or double-underscore identifier")
    return source


def compile_plugin(source, *, routing=False):
    check_source(source, routing=routing)
    if routing:
        api = (ROOT / "ns3/ub-lb-api.h").read_text(encoding="ascii")
        source = api.replace("#pragma once", "") + "\n" + source
    if native.ENABLED:
        if any(not (native.INCLUDE / header).is_file() for header in UB_HEADERS):
            raise RuntimeError("Missing ns-3-UB headers. Run bash tools/setup_linux.sh first.")
        return native.compile_source(source, "plugin", InvalidCandidate, [
            "-std=c++20", "-DNS3_BUILD_PROFILE_RELEASE", "-DNDEBUG", "-D__LINUX__",
            "-fPIC", "-shared", "-I", str(native.INCLUDE), "-Wl,-z,defs",
            *(str(native.library(name)) for name in ("unified-bus", "network", "core")),
        ])
    if not BUILD_INFO.is_file():
        raise RuntimeError("ns3_ub is not built; run tools/build_ns3_ub.py first")
    info = json.loads(BUILD_INFO.read_text(encoding="utf8"))
    ns3_home = Path(info["ns3_home"])
    include = ns3_home / "build/include"
    inc = SYSROOT / "usr/include"
    if not ZIG.is_file():
        raise RuntimeError("ns3_ub Zig compiler is unavailable")
    if any(not (include / header).is_file() for header in UB_HEADERS) or not (
        (inc / "c++/12").is_dir() and (inc / "x86_64-linux-gnu/c++/12").is_dir()
    ):
        raise RuntimeError("ns3_ub build headers are unavailable")
    flags = [
        "-stdlib=libstdc++",
        "-nostdinc++",
        "-isystem", str(inc / "c++/12"),
        "-isystem", str(inc / "x86_64-linux-gnu/c++/12"),
        "-isystem", str(inc / "x86_64-linux-gnu"),
        "-isystem", str(inc),
    ]
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        work = Path(tmp)
        (work / "candidate.cc").write_text(source, encoding="ascii")
        target = work / "policy.so"
        command = [
            str(ZIG), "c++", "-target", "x86_64-linux-gnu", "-shared", "-fPIC",
            "-O2", "-std=c++20", *flags, f"-I{include}",
            str(work / "candidate.cc"), "-o", str(target),
        ]
        result = subprocess.run(
            command, cwd=work, capture_output=True, timeout=120, stdin=subprocess.DEVNULL
        )
        if result.returncode:
            detail = result.stderr.decode("utf8", "replace")[-1200:]
            if result.returncode != 1:
                raise RuntimeError(f"UB compiler exited abnormally ({result.returncode}): {detail}")
            raise InvalidCandidate("UB plugin build failed: " + detail)
        binary = target.read_bytes()
    if len(binary) > 8 * 1024 * 1024:
        raise InvalidCandidate("UB plugin exceeds 8 MiB")
    return binary


__all__ = ["check_source", "compile_plugin"]
