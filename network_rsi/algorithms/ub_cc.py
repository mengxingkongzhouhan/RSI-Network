"""Validation and compilation of ns-3-UB congestion-control replacement plugins."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from network_rsi.core import InvalidCandidate
from network_rsi.core.paths import ROOT

LIMIT = 64000
BUILD = ROOT / ".local/linux"
ZIG = BUILD / "ziglang/zig.exe"
SYSROOT = BUILD / "sys"
BUILD_INFO = ROOT / ".local/ns3-ub/build.json"
ALLOWED_INCLUDES = {
    '#include "ns3/ub-dcqcn.h"',
    '#include "ns3/ub-congestion-control.h"',
    '#include "ns3/ub-port.h"',
    '#include "ns3/ub-transport.h"',
    '#include "ns3/ub-switch.h"',
}


def check_source(source):
    if not isinstance(source, str) or not source.isascii():
        raise InvalidCandidate("UB congestion plugin must be ASCII C++ source")
    if not 1 <= len(source) <= LIMIT:
        raise InvalidCandidate(f"UB congestion plugin must be 1..{LIMIT} characters")
    if "rsi_create_cc" not in source:
        raise InvalidCandidate("UB congestion plugin must export rsi_create_cc")
    for line in source.splitlines():
        if line.lstrip().startswith("#"):
            if line.strip() not in ALLOWED_INCLUDES:
                raise InvalidCandidate(f"unsupported preprocessor directive: {line.strip()[:120]}")
    if re.search(r"\\\\|\\x00|\\b(?:asm|_Pragma)\\b|__", source):
        raise InvalidCandidate("unsupported compiler escape, extension or double-underscore identifier")
    return source


def compile_plugin(source):
    check_source(source)
    if not BUILD_INFO.is_file():
        raise InvalidCandidate("ns3_ub is not built; run tools/build_ns3_ub.py first")
    info = json.loads(BUILD_INFO.read_text(encoding="utf8"))
    ns3_home = Path(info["ns3_home"])
    include = ns3_home / "build/include"
    if not include.is_dir() or not ZIG.is_file():
        raise InvalidCandidate("ns3_ub build headers or Zig are unavailable")
    inc = SYSROOT / "usr/include"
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
            raise InvalidCandidate("UB congestion plugin build failed: " + detail)
        binary = target.read_bytes()
    if len(binary) > 8 * 1024 * 1024:
        raise InvalidCandidate("UB congestion plugin exceeds 8 MiB")
    return binary


__all__ = ["check_source", "compile_plugin"]
