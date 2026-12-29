"""Alibaba dev/qp executor. Inputs are numeric only and each VM runs one case."""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from statistics import fmean

from network_rsi.core import Executor, InvalidCandidate, read, save
from network_rsi.executors.guest import VM, boot, cpio
from network_rsi.scenarios import moe

BINARY = VM.parent / "qp/qp-ep128"
SYSROOT = VM.parent / "linux/sys"
INIT = b"""#!/bin/busybox sh
export LD_LIBRARY_PATH=/lib
/lib/ld-linux-x86-64.so.2 /qp-sim && echo BATCH_OK
/bin/busybox reboot -f
"""


def check():
    for p in (
        BINARY,
        SYSROOT / "bin/busybox",
        VM / "kernel",
        VM / "qemu/qemu-system-x86_64.exe",
    ):
        if not p.is_file():
            raise RuntimeError(
                f"Missing {p}. Run tools/build_windows.py and tools/build_qp.py"
            )


def image(controller=None):
    entries = [
        ("lib", 0o040755, b""),
        ("bin", 0o040755, b""),
        ("init", 0o100755, INIT),
        ("bin/busybox", 0o100755, (SYSROOT / "bin/busybox").read_bytes()),
        ("qp-sim", 0o100755, BINARY.read_bytes()),
    ]
    for name in (
        "libstdc++.so.6",
        "libgcc_s.so.1",
        "libc.so.6",
        "libm.so.6",
        "ld-linux-x86-64.so.2",
    ):
        path = next(SYSROOT.glob("**/x86_64-linux-gnu/" + name + "*"))
        entries.append(("lib/" + name, 0o100755, path.read_bytes()))
    if controller is not None:
        if not controller.startswith(b"\x7fELF"):
            raise ValueError("expected compiled RDMA controller")
        entries.append(("controller", 0o100555, controller))
    return cpio(entries)


def run_case(base, mode, seed, data):
    payload = f"{mode} {seed}\n".encode() + data
    if not re.fullmatch(rb"[0-9 \n]+", payload) or mode not in (1, 3, 7):
        raise ValueError("invalid RDMA input")
    return boot(base + cpio([("moe.dat", 0o100400, payload)]), 1, 600, 512)[0]


def simulate(path, mode, base, output):
    case = read(path / "case.json")
    target = output / path.name
    seed = case["seed"]
    summary = moe.replay(path, target, lambda data: run_case(base, mode, seed, data))
    result = read(target / "replay.json")
    stats = result["rdma"]
    if (
        stats["mode"] != mode
        or stats["qps"] != summary["flows"]
        or stats["data_packets"] * stats["mtu"] != summary["payload_bytes"]
        or stats["acks"] != stats["data_packets"]
        or stats["handle_ack"] != stats["acks"] - stats["qps"]
        or stats["forwarded"] * stats["mtu"]
        != 2 * summary["cross_assignments"] * moe.ACTIVATION
    ):
        raise ValueError("RDMA counters disagree with trace")
    elapsed = [
        b["finish_ns"] - t
        for t, b in zip(case["releases_ns"], result["batches"], strict=True)
    ]
    return dict(
        **summary, seed=seed, mean_ns=fmean(elapsed), elapsed_ns=elapsed, rdma=stats
    )


def execute(mode, paths, output):
    start = time.monotonic()
    base = image()
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda p: simulate(p, mode, base, output), paths))
    return rows, dict(
        simulation_seconds=time.monotonic() - start,
        guest_sha256=sha256(base).hexdigest(),
    )


RDMA = Executor(frozenset({"cc.rdma.v1"}), "moe_ep128", "batch_times", check, execute)


def incast_case(path, base, output):
    case = read(path / "case.json")
    result = run_case(base, 1, case["seed"], (path / "moe.dat").read_bytes())
    target = output / path.name
    target.mkdir(parents=True, exist_ok=True)
    save(target / "replay.json", result)
    rdma = result["rdma"]
    n = case["senders"] * case["activations"]
    (batch,) = result["batches"]
    ready, done = batch["expert_times_ns"][127]
    elapsed = batch["finish_ns"]
    if not (
        result["rx"] == result["sent"] == n * 2
        and result["hops"] == n * 4
        and batch["dispatch_rx"] == batch["combine_rx"] == n
        and rdma["data_packets"] == rdma["acks"] == rdma["forwarded"] == n * 8
        and rdma["qps"] == 2 * case["senders"]
        and rdma["handle_ack"] == n * 8 - rdma["qps"]
        and done - ready == 1000
        and 0 < ready < done < elapsed
    ):
        raise ValueError("incomplete RDMA incast")
    return dict(
        name=case["name"],
        seed=case["seed"],
        split=case["split"],
        flows=rdma["qps"],
        packets=n * 8,
        payload_bytes=n * 2 * moe.ACTIVATION,
        batches=1,
        elapsed_ns=[elapsed],
        mean_ns=elapsed,
        dispatch_ns=ready,
        combine_ns=elapsed - done,
        rdma=rdma,
    )


def run_policy(source, paths, output):
    import subprocess

    from network_rsi.algorithms import whole_policy as cc

    start = time.monotonic()
    try:
        controller = cc.compile_policy(source, rdma=True)
    except cc.Rejected as exc:
        raise InvalidCandidate(str(exc)) from exc
    base = image(controller)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(lambda p: incast_case(p, base, output), paths))
    except subprocess.TimeoutExpired as exc:
        raise InvalidCandidate("RDMA policy exceeded simulation time budget") from exc
    except RuntimeError as exc:
        if any(
            msg in str(exc)
            for msg in (
                "invalid RDMA policy",
                "policy process failed",
                "invalid EP128 replay",
            )
        ):
            raise InvalidCandidate(str(exc)[:500]) from exc
        raise
    return rows, dict(
        simulation_seconds=time.monotonic() - start,
        controller_sha256=sha256(controller).hexdigest(),
    )


POLICY = Executor(
    frozenset({"cc.rdma.policy.v1"}), "incast_ep128", "batch_times", check, run_policy
)
