"""Build the ns-3-UB fork as the second isolated simulation backend.

The fork (ns-3.44 + UnifiedBus) is compiled for x86-64 Linux with Zig's C++
compiler, linked against its core/network/stats/point-to-point libraries, and
packaged into a dedicated guest initramfs.  It does not replace the existing
ns-3.37 guest image.

Prerequisites:
  * ``python tools/build_windows.py`` has populated ``.local/linux`` and
    ``.local/guest/kernel``
  * CMake, Ninja and Zig are available (the Windows build uses the bundled Zig;
    install cmake/ninja in the active environment if they are missing)

Usage:
  python tools/build_ns3_ub.py --ns3-home <ns-3-ub source directory>
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from network_rsi.executors.guest import boot, cpio, VM  # noqa: E402

BUILD = ROOT / ".local/linux"
ZIG = BUILD / "ziglang/zig.exe"
OUT = ROOT / ".local/ns3-ub"
TOOLCHAIN = OUT / "toolchain"
TOOLCHAIN_FILE = OUT / "zig-linux-toolchain.cmake"
GUEST_IMAGE = VM / "ns3ub.cpio"

INIT = b"""#!/bin/busybox sh
export LD_LIBRARY_PATH=/lib
ok=1
while read -r args; do
    /lib/ld-linux-x86-64.so.2 /scenario $args || { ok=0; break; }
done < /jobs
if [ "$ok" = 1 ]; then echo BATCH_OK; fi
/bin/busybox reboot -f
"""


def run(command, *, cwd=None, env=None, timeout=1800):
    print("+", " ".join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), cwd=cwd, env=env, check=True, timeout=timeout)


def find_cmake():
    candidates = [Path(sys.executable).parent / "cmake.exe"]
    candidates += [Path(sys.executable).parent / "cmake"]
    found = shutil.which("cmake")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit("cmake is required: pip install cmake ninja")


def find_ninja():
    candidates = [Path(sys.executable).parent / "ninja.exe"]
    candidates += [Path(sys.executable).parent / "ninja"]
    found = shutil.which("ninja")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit("ninja is required: pip install cmake ninja")


def ensure_python3_alias():
    """ns-3's dependency probe looks for a literal ``python3`` executable."""

    alias = Path(sys.executable).with_name("python3.exe" if os.name == "nt" else "python3")
    if not alias.exists():
        try:
            os.link(sys.executable, alias)
        except OSError:
            shutil.copyfile(sys.executable, alias)
    return alias


def toolchain_environment():
    TOOLCHAIN.mkdir(parents=True, exist_ok=True)
    zig = str(ZIG)
    wrappers = {
        "zig-cc": f'@echo off\n"{zig}" cc -target x86_64-linux-gnu %*\n',
        "zig-cxx": f'@echo off\n"{zig}" c++ -target x86_64-linux-gnu %*\n',
        "zig-ar": f'@echo off\n"{zig}" ar %*\n',
        "zig-ranlib": f'@echo off\n"{zig}" ranlib %*\n',
    }
    for name, text in wrappers.items():
        (TOOLCHAIN / (name + ".cmd")).write_text(text, encoding="ascii")
    python_wrapper = f'@"{sys.executable}" %*\n'
    (TOOLCHAIN / "python3.cmd").write_text(python_wrapper, encoding="ascii")
    cmake_dir = str(TOOLCHAIN).replace("\\", "/")
    TOOLCHAIN_FILE.write_text(
        "set(CMAKE_SYSTEM_NAME Linux)\n"
        "set(CMAKE_SYSTEM_PROCESSOR x86_64)\n"
        f'set(CMAKE_C_COMPILER "{cmake_dir}/zig-cc.cmd")\n'
        f'set(CMAKE_CXX_COMPILER "{cmake_dir}/zig-cxx.cmd")\n'
        f'set(CMAKE_AR "{cmake_dir}/zig-ar.cmd")\n'
        f'set(CMAKE_RANLIB "{cmake_dir}/zig-ranlib.cmd")\n'
        "set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)\n",
        encoding="utf8",
    )
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), str(TOOLCHAIN), env.get("PATH", "")]
    )
    env["CMAKE_TOOLCHAIN_FILE"] = str(TOOLCHAIN_FILE)
    env["CMAKE_GENERATOR"] = "Ninja"
    return env


def configure_and_build(home: Path, jobs: int, env, cmake: Path, *, reconfigure=False):
    cache = home / "cmake-cache"
    if reconfigure or not (cache / "CMakeCache.txt").is_file():
        if cache.exists():
            shutil.rmtree(cache)
        run(
            [
                sys.executable,
                home / "ns3",
                "configure",
                "--enable-modules=network;core;stats;point-to-point",
                "--disable-examples",
                "--disable-tests",
                "--disable-werror",
                "--disable-precompiled-headers",
                "-d",
                "release",
                "-G",
                "Ninja",
            ],
            cwd=home,
            env=env,
        )
    run(
        [
            cmake,
            "--build",
            cache,
            "--parallel",
            str(jobs),
            "--target",
            "core",
            "network",
            "stats",
            "point-to-point",
        ],
        env=env,
    )
    libs = []
    for module in ("core", "network", "stats", "point-to-point"):
        matches = sorted((home / "build/lib").glob(f"libns3.*-{module}.so"))
        if not matches:
            raise SystemExit(f"missing library for module {module}")
        libs.append(matches[0])
    return libs


def compile_scenario(home: Path, libs, env):
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "network-rsi"
    run(
        [
            ZIG,
            "c++",
            "-target",
            "x86_64-linux-gnu",
            "-O2",
            "-DRSI_GUEST",
            "-std=c++20",
            f"-I{home / 'build/include'}",
            ROOT / "ns3/network-rsi.cc",
            *libs,
            "-o",
            target,
        ],
        cwd=ROOT,
        env=env,
    )
    return target


def syslib(name):
    matches = list((BUILD / "sys").glob("**/x86_64-linux-gnu/" + name + "*"))
    if not matches:
        raise SystemExit(f"missing sysroot library: {name}")
    return matches[0]


def make_guest_image(scenario: Path, libs):
    VM.mkdir(parents=True, exist_ok=True)
    entries = [
        ("lib", 0o040755, b""),
        ("bin", 0o040755, b""),
        ("init", 0o100755, INIT),
        ("bin/busybox", 0o100755, (BUILD / "sys/bin/busybox").read_bytes()),
        ("scenario", 0o100755, scenario.read_bytes()),
    ]
    runtime = (
        "libstdc++.so.6",
        "libgcc_s.so.1",
        "libc.so.6",
        "libm.so.6",
        "ld-linux-x86-64.so.2",
        "libdl.so.2",
        "libpthread.so.0",
    )
    for name in runtime:
        entries.append(("lib/" + name, 0o100755, syslib(name).read_bytes()))
    for lib in libs:
        entries.append(("lib/" + lib.name, 0o100755, lib.read_bytes()))
    GUEST_IMAGE.write_bytes(cpio(entries))
    return GUEST_IMAGE


def smoke(image: Path):
    job = b"100 100 100 200 70 20 95 48 48 17 0.5\n"
    rows = boot(image.read_bytes() + cpio([("jobs", 0o100400, job)]), 1, 180, memory=1024)
    if len(rows) != 1 or rows[0].get("sent", 0) <= 0:
        raise SystemExit("ns3_ub guest smoke test failed")
    print(
        f"ns3_ub smoke test OK: sent={rows[0]['sent']} rx={rows[0]['rx']} "
        f"flows={rows[0]['flows_a']}"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ns3-home", default=os.environ.get("NS3_UB_HOME"))
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    parser.add_argument("--reconfigure", action="store_true")
    parser.add_argument("--skip-smoke", action="store_true")
    args = parser.parse_args()
    if not args.ns3_home:
        parser.error("--ns3-home or NS3_UB_HOME is required")
    home = Path(args.ns3_home).resolve()
    if not (home / "CMakeLists.txt").is_file() or not (home / "ns3").is_file():
        raise SystemExit(f"not an ns-3 source tree: {home}")
    if not ZIG.is_file():
        raise SystemExit("missing .local/linux/ziglang/zig.exe; run tools/build_windows.py first")
    if not (VM / "kernel").is_file():
        raise SystemExit("missing .local/guest/kernel; run tools/build_windows.py first")
    cmake, _ninja = find_cmake(), find_ninja()
    ensure_python3_alias()
    env = toolchain_environment()
    started = time.time()
    libs = configure_and_build(
        home, args.jobs, env, cmake, reconfigure=args.reconfigure
    )
    scenario = compile_scenario(home, libs, env)
    image = make_guest_image(scenario, libs)
    if not args.skip_smoke:
        smoke(image)
    (OUT / "build.json").write_text(
        json.dumps(
            {
                "ns3_home": str(home),
                "libraries": [lib.name for lib in libs],
                "scenario": str(scenario),
                "guest_image": str(image),
                "seconds": round(time.time() - started, 1),
            },
            indent=2,
        )
        + "\n",
        encoding="utf8",
    )
    print(f"Ready: {image}")


if __name__ == "__main__":
    main()
