"""Run the same UB cases and CC/LB plugins on Linux and in the Windows guest."""

import csv
import json
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from network_rsi import native
from network_rsi.core import InvalidCandidate
from network_rsi.executors.guest import VM, boot_text, cpio

GUEST_IMAGE = VM / "ns3ub_cc.cpio"

INIT = """#!/bin/busybox sh
export LD_LIBRARY_PATH=/lib
{plugin_env}cd /case
/lib/ld-linux-x86-64.so.2 /ub-quick-example --case-path=/case --stop-ms={stop_ms} --rng-run={seed} > /tmp/ub.out 2>&1
code=$?
echo "RSI_UB_EXIT=$code"
/bin/busybox grep '^RSI_LB ' /tmp/ub.out
/bin/busybox awk -F, 'FNR==1{{next}} $2=="WQE Starts"{{if (!($3 in start)) start[$3]=$1}} $2=="WQE Completes"{{if (!($3 in finish) || $1>finish[$3]) finish[$3]=$1}} END{{for (t in start) if (t in finish) printf "RSI_TASK %s %s %s\\n", t, start[t], finish[t]}}' /case/runlog/TaskTrace_node_*.csv
if [ $code -ne 0 ]; then /bin/busybox tail -n 30 /tmp/ub.out; fi
echo "RSI_UB_DONE"
/bin/busybox reboot -f
"""


@dataclass(frozen=True)
class UbPlugins:
    cc: bytes
    lb: bytes


def check_ub():
    if native.ENABLED:
        native.require("ub-quick-example")
        return
    if not GUEST_IMAGE.is_file():
        raise RuntimeError(
            "ns3_ub UB guest image is missing; run tools/build_ns3_ub.py first"
        )


def _routing_stats(artifact, output):
    if not isinstance(artifact, UbPlugins):
        return {}
    match = re.search(r"(?m)^RSI_LB (\d+) (\d+) (\d+)\s*$", output)
    if not match:
        raise RuntimeError(
            "Missing UB routing measurements. Rebuild ns-3-UB with the LB hook."
        )
    calls, multipath, peak = map(int, match.groups())
    if not calls or multipath > calls:
        raise RuntimeError("Invalid UB routing measurements")
    return dict(route_calls=calls, multipath_calls=multipath, sampled_queue_bytes=peak)


def _native_times(case, artifact):
    # The UB runner replaces runlog in its case directory. Work on a private
    # copy to keep archived inputs immutable and concurrent runs independent.
    with tempfile.TemporaryDirectory(dir=native.WORK) as td:
        folder = Path(td) / "case"
        folder.mkdir()
        for path in Path(case["path"]).iterdir():
            if path.is_file():
                shutil.copyfile(path, folder / path.name)
        plugin = None
        options = {}
        if isinstance(artifact, UbPlugins):
            lb = Path(td) / "lb.so"
            lb.write_bytes(artifact.lb)
            options["lb_plugin"] = lb
        if artifact is not None:
            plugin = Path(td) / "policy.so"
            plugin.write_bytes(
                artifact.cc if isinstance(artifact, UbPlugins) else artifact
            )
        args = [
            f"--case-path={folder}",
            f"--stop-ms={int(case.get('stop_ms', 5))}",
            f"--rng-run={int(case['seed'])}",
        ]
        started = time.monotonic()
        output = native.execute(
            "ub-quick-example",
            args,
            folder,
            plugin=plugin,
            rejected=InvalidCandidate,
            **options,
        )
        elapsed = time.monotonic() - started
        logs = sorted((folder / "runlog").glob("TaskTrace_node_*.csv"))
        if not logs:
            raise RuntimeError(
                "No UB task trace generated. Check UB_TASK_TRACE_ENABLE."
            )
        starts, ends = {}, {}
        for log in logs:
            with log.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    event = row["event"]
                    if event not in ("WQE Starts", "WQE Completes"):
                        continue
                    tid, stamp = int(row["task_id"]), int(row["time_ps"])
                    if event == "WQE Starts":
                        starts.setdefault(tid, stamp)
                    else:
                        ends[tid] = max(ends.get(tid, stamp), stamp)
        times = [(i, t, ends[i]) for i, t in starts.items() if i in ends]
        return times, elapsed, _routing_stats(artifact, output)


def _guest_times(case, artifact):
    case_path = Path(case["path"])
    entries = [("case", 0o040755, b"")]
    for path in sorted(case_path.iterdir()):
        if path.is_file():
            entries.append(("case/" + path.name, 0o100644, path.read_bytes()))
    plugin_env = ""
    if artifact is not None:
        cc = artifact.cc if isinstance(artifact, UbPlugins) else artifact
        entries.append(("policy.so", 0o100755, cc))
        plugin_env = "export RSI_UB_CC_PLUGIN=/policy.so\n"
        if isinstance(artifact, UbPlugins):
            entries.append(("lb.so", 0o100755, artifact.lb))
            plugin_env += "export RSI_UB_LB_PLUGIN=/lb.so\n"
    init = INIT.format(
        plugin_env=plugin_env,
        stop_ms=int(case.get("stop_ms", 5)),
        seed=int(case["seed"]),
    ).encode("ascii")
    entries.append(("init", 0o100755, init))
    image = GUEST_IMAGE.read_bytes() + cpio(entries)
    started = time.monotonic()
    code, output, stderr = boot_text(image, 300, memory=2048)
    elapsed = time.monotonic() - started
    if code or "RSI_UB_DONE" not in output:
        raise RuntimeError(
            f"UB guest failed ({code}): {output[-1200:]} {stderr[-300:]!r}"
        )
    marker = "RSI_UB_EXIT="
    exit_match = re.search(r"(?m)^RSI_UB_EXIT=(\d+)\s*$", output)
    exit_code = int(exit_match.group(1)) if exit_match else None
    if marker not in output or exit_code != 0:
        detail = (
            output[output.find("RSI_UB_EXIT=") :][-1600:]
            if marker in output
            else output[-1200:]
        )
        if exit_code is not None and exit_code >= 128:
            raise RuntimeError(
                f"UB guest terminated by signal {exit_code - 128}: " + detail
            )
        raise InvalidCandidate("UB simulation failed: " + detail)
    times = []
    for line in output.splitlines():
        if line.startswith("RSI_TASK "):
            _, task_id, start_ps, finish_ps = line.split()
            times.append((int(task_id), int(start_ps), int(finish_ps)))
    return times, elapsed, _routing_stats(artifact, output)


def _run_case(case, artifact: bytes | UbPlugins | None) -> tuple[dict, float]:
    runner = _native_times if native.ENABLED else _guest_times
    times, elapsed, stats = runner(case, artifact)
    with (Path(case["path"]) / "traffic.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        sizes = {}
        for row in csv.DictReader(stream):
            task = int(row["taskId"])
            if task in sizes:
                raise ValueError("duplicate UB task IDs")
            sizes[task] = int(row.get("dataSize(Byte)", 0))
    ids = sizes.keys()
    expected = len(ids)
    if sorted(i for i, _, _ in times) != sorted(ids):
        raise InvalidCandidate(
            f"UB case {case['name']} completed {len(times)}/{expected} tasks or mismatched IDs"
        )
    tasks = [
        dict(
            task_id=i,
            start_ps=start,
            finish_ps=end,
            fct_ns=(end - start) / 1000.0,
            payload_bytes=sizes[i],
        )
        for i, start, end in times
    ]
    fcts = [task["fct_ns"] for task in tasks]
    if not fcts or min(fcts) < 0:
        raise InvalidCandidate(f"invalid task completion times in {case['name']}")
    row = dict(
        name=case["name"],
        seed=case["seed"],
        completed=len(tasks),
        total_tasks=expected,
        mean_ns=sum(fcts) / len(fcts),
        max_ns=max(fcts),
        tasks=tasks,
        **stats,
    )
    return row, elapsed


def run_ub_plugin(artifact, cases, output):
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    timings = []
    for case in cases:
        row, elapsed = _run_case(case, artifact)
        rows.append(row)
        timings.append(elapsed)
        (output / (case["name"] + ".json")).write_text(
            json.dumps(row, indent=2), encoding="utf8"
        )
    return rows, {"simulation_seconds": sum(timings)}
