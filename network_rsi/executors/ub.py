"""Run ns-3-UB cases in the isolated guest with a candidate congestion-control plugin."""

import csv
import json
import re
import time
from pathlib import Path

from network_rsi.core import Environment, InvalidCandidate
from network_rsi.executors import simulator
from network_rsi.executors.guest import VM, boot_text, cpio

GUEST_IMAGE = VM / "ns3ub_cc.cpio"

INIT = """#!/bin/busybox sh
export LD_LIBRARY_PATH=/lib
{plugin_env}cd /case
/lib/ld-linux-x86-64.so.2 /ub-quick-example --case-path=/case --stop-ms={stop_ms} --rng-run={seed} > /tmp/ub.out 2>&1
code=$?
echo "RSI_UB_EXIT=$code"
/bin/busybox awk -F, 'FNR==1{{next}} $2=="WQE Starts"{{if (!($3 in start)) start[$3]=$1}} $2=="WQE Completes"{{if (!($3 in finish) || $1>finish[$3]) finish[$3]=$1}} END{{for (t in start) if (t in finish) printf "RSI_TASK %s %s %s\\n", t, start[t], finish[t]}}' /case/runlog/TaskTrace_node_*.csv
if [ $code -ne 0 ]; then /bin/busybox tail -n 30 /tmp/ub.out; fi
echo "RSI_UB_DONE"
/bin/busybox reboot -f
"""


def check_ub_guest():
    if simulator.engine() != VM:
        raise RuntimeError("ns3_ub UB cases require the isolated Windows guest; unset NS3_BINARY")
    if not GUEST_IMAGE.is_file():
        raise RuntimeError("ns3_ub UB guest image is missing; run tools/build_ns3_ub.py first")


def _task_count(case_path: Path) -> int:
    with (case_path / "traffic.csv").open(encoding="utf-8-sig", newline="") as stream:
        return sum(1 for _ in csv.DictReader(stream))


def _run_case(case, artifact: bytes | None) -> tuple[dict, float]:
    case_path = Path(case["path"])
    entries = [("case", 0o040755, b"")]
    for path in sorted(case_path.iterdir()):
        if path.is_file():
            entries.append(("case/" + path.name, 0o100644, path.read_bytes()))
    plugin_env = ""
    if artifact is not None:
        entries.append(("policy.so", 0o100755, artifact))
        plugin_env = "export RSI_UB_CC_PLUGIN=/policy.so\n"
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
        raise RuntimeError(f"UB guest failed ({code}): {output[-1200:]} {stderr[-300:]!r}")
    marker = "RSI_UB_EXIT="
    exit_match = re.search(r"(?m)^RSI_UB_EXIT=(\d+)\s*$", output)
    exit_code = int(exit_match.group(1)) if exit_match else None
    if marker not in output or exit_code != 0:
        detail = output[output.find("RSI_UB_EXIT="):][-1600:] if marker in output else output[-1200:]
        if exit_code is not None and exit_code >= 128:
            raise RuntimeError(
                f"UB guest terminated by signal {exit_code - 128}: " + detail
            )
        raise InvalidCandidate("UB simulation failed: " + detail)
    tasks = []
    for line in output.splitlines():
        if line.startswith("RSI_TASK "):
            _, task_id, start_ps, finish_ps = line.split()
            start_ps, finish_ps = int(start_ps), int(finish_ps)
            tasks.append(
                dict(
                    task_id=int(task_id),
                    start_ps=start_ps,
                    finish_ps=finish_ps,
                    fct_ns=(finish_ps - start_ps) / 1000.0,
                )
            )
    expected = _task_count(case_path)
    if len(tasks) != expected:
        raise InvalidCandidate(
            f"UB case {case['name']} completed {len(tasks)}/{expected} tasks: {output[-1200:]}"
        )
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


DCQCN = Environment(
    frozenset({"ub.dcqcn.v1"}), "ub_case", "ub_tasks", check_ub_guest, run_ub_plugin
)

__all__ = ["DCQCN", "GUEST_IMAGE", "run_ub_plugin"]
