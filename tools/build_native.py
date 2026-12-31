"""Fetch pinned ns-3-UB sources and build both native Linux simulators."""

import argparse
import os
import platform
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from network_rsi.native import WORK  # noqa: E402
from tools.build_ns3_ub import install_cc_plugin_hook, install_lb_plugin_hook  # noqa: E402

UPSTREAM = "https://gitcode.com/open-usim/ns-3-ub.git"
REVISION = "b8a004745bae2995c8c6b927bf618e5547560419"
SOURCE = WORK / "ns3-src"
ELF_MACHINE = {"aarch64": 183, "x86_64": 62}


def checkout(source, upstream):
    """Only patch the private checkout, never the user's upstream clone."""
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", source], check=True)
    if not (source / ".git").is_dir():
        raise SystemExit(f"Expected a private Git checkout in {source}")

    git = ["git", "-C", source]
    head = subprocess.run([*git, "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
    if head.returncode:
        subprocess.run([*git, "fetch", "--depth=1", upstream, REVISION], check=True)
        subprocess.run([*git, "checkout", "--detach", REVISION], check=True)
    elif head.stdout.strip() != REVISION:
        raise SystemExit(f"Unexpected revision in {source}. Move it aside and rerun setup.")


def append_once(path, line):
    if line not in path.read_text(encoding="utf8").splitlines():
        with path.open("a", encoding="utf8") as stream:
            stream.write(f"\n{line}\n")


def prepare(source):
    install_cc_plugin_hook(source)
    install_lb_plugin_hook(source)
    append_once(
        source / "src/unified-bus/CMakeLists.txt",
        "target_link_libraries(unified-bus PRIVATE ${CMAKE_DL_LIBS})",
    )
    append_once(source / "scratch/CMakeLists.txt", 'include("${RSI_NATIVE_CMAKE}")')


def link_targets(manifest, work, arch):
    for row in manifest.read_text(encoding="utf8").splitlines():
        name, path = row.split("=", 1)
        src = Path(path).resolve(strict=True)
        with src.open("rb") as stream:
            header = stream.read(20)
        if (
            header[:6] != b"\x7fELF\x02\x01"
            or len(header) < 20
            or struct.unpack_from("<H", header, 18)[0] != ELF_MACHINE[arch]
        ):
            raise SystemExit(f"Expected a native {arch} ELF binary: {src}")
        link = work / name
        if link.is_symlink():
            link.unlink()
        link.symlink_to(src)
        print(f"{arch} OK: {name} -> {src}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    arch = platform.machine()
    if sys.platform != "linux" or arch not in ELF_MACHINE:
        parser.error("requires Linux aarch64 or x86_64")
    if os.geteuid() == 0 or args.jobs < 1:
        parser.error("run as a regular user with --jobs >= 1")
    checkout(SOURCE, os.getenv("NS3_UB_REPOSITORY", UPSTREAM))
    prepare(SOURCE)
    cache = SOURCE / "cmake-cache"
    subprocess.run(
        [
            "cmake",
            "-S",
            SOURCE,
            "-B",
            cache,
            "-G",
            "Unix Makefiles",
            f"-DRSI_NATIVE_CMAKE={ROOT / 'tools/native.cmake'}",
            "-DCMAKE_C_COMPILER=gcc",
            "-DCMAKE_CXX_COMPILER=g++",
            "-DNS3_ENABLED_MODULES=network;core;stats;point-to-point;unified-bus",
            "-DNS3_EXAMPLES=OFF",
            "-DNS3_TESTS=OFF",
            "-DNS3_WARNINGS_AS_ERRORS=OFF",
            "-DNS3_PRECOMPILE_HEADERS=OFF",
            "-DNS3_PYTHON_BINDINGS=OFF",
            "-DCMAKE_BUILD_TYPE=Release",
        ],
        check=True,
    )
    subprocess.run(
        [
            "cmake",
            "--build",
            cache,
            "--parallel",
            str(args.jobs),
            "--target",
            "scratch_network-rsi",
            "scratch_ub-quick-example",
        ],
        check=True,
    )
    link_targets(cache / "rsi-targets.txt", WORK, arch)


if __name__ == "__main__":
    main()
