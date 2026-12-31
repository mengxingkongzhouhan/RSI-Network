"""UB DCQCN plugin contracts and task-latency scoring."""

import subprocess
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from network_rsi.algorithms import ub_cc
from network_rsi.core import InvalidCandidate, save
from network_rsi.core.experiment import Simulation
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import source as read_source
from network_rsi.evaluation.objectives import ub_composite


class UbDcqcnTests(unittest.TestCase):
    def test_build_failures_keep_their_error_type(self):
        sim = Simulation(ROOT, "ub.dcqcn.v1", None)
        program = read_source("dcqcn", "ub.dcqcn.v1", ROOT)
        for error in (
            OSError("disk unavailable"),
            subprocess.TimeoutExpired("zig", 120),
            InvalidCandidate("bad C++"),
        ):
            with (
                self.subTest(error=error),
                patch("network_rsi.core.experiment.compile_plugin", side_effect=error),
            ):
                with self.assertRaises(type(error)):
                    sim.build(program)

    @patch("network_rsi.native.ENABLED", False)
    def test_missing_ub_build_is_an_environment_failure(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        info = folder / "build.json"
        source = read_source("dcqcn", "ub.dcqcn.v1", ROOT)
        with patch.object(ub_cc, "BUILD_INFO", info):
            with self.assertRaises(RuntimeError):
                ub_cc.compile_plugin(source)
            info.write_text('{"ns3_home": "missing-headers"}')
            with self.assertRaises(RuntimeError):
                ub_cc.compile_plugin(source)

    @patch("network_rsi.native.ENABLED", False)
    def test_compiler_crash_is_distinct_from_source_error(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        info = folder / "build.json"
        save(info, {"ns3_home": str(folder)})
        include = folder / "build/include/ns3"
        include.mkdir(parents=True)
        for name in (
            "ub-switch",
            "ub-transport",
            "ub-port",
            "ub-dcqcn",
            "ub-congestion-control",
        ):
            (include / (name + ".h")).touch()
        for subdir in ("c++/12", "x86_64-linux-gnu/c++/12"):
            (folder / "usr/include" / subdir).mkdir(parents=True)
        self.enterContext(
            patch.multiple(
                ub_cc, BUILD_INFO=info, BUILD=folder, ZIG=info, SYSROOT=folder
            )
        )
        source = read_source("dcqcn", "ub.dcqcn.v1", ROOT)
        for code, error in (
            (-9, RuntimeError),
            (0xC0000005, RuntimeError),
            (1, InvalidCandidate),
        ):
            result = subprocess.CompletedProcess(
                [], code, stderr=b"candidate.cc:1: error"
            )
            with (
                self.subTest(code=code),
                patch.object(subprocess, "run", return_value=result),
            ):
                with self.assertRaises(error):
                    ub_cc.compile_plugin(source)
        (include / "ub-dcqcn.h").unlink()
        with self.assertRaisesRegex(RuntimeError, "headers"):
            ub_cc.compile_plugin(source)

    @patch("network_rsi.native.ENABLED", False)
    def test_guest_signal_exit_is_an_environment_failure_not_a_candidate_rejection(
        self,
    ):
        from network_rsi.executors import ub as ub_exec

        folder = Path(self.enterContext(TemporaryDirectory()))
        case = folder / "case"
        case.mkdir()
        output = folder / "out"
        image = folder / "ns3ub_cc.cpio"
        image.touch()
        self.enterContext(patch.object(ub_exec, "GUEST_IMAGE", image))
        detail = "RSI_UB_EXIT=139\nSegmentation fault\nRSI_UB_DONE\n"
        with patch.object(ub_exec, "boot_text", return_value=(0, detail, b"")):
            with self.assertRaises(RuntimeError) as raised:
                ub_exec.run_ub_plugin(
                    b"ELF", [dict(name="case", seed=1, path=case)], output
                )
        self.assertNotIsInstance(raised.exception, InvalidCandidate)
        self.assertIn("signal", str(raised.exception).lower())

    @patch("network_rsi.native.ENABLED", False)
    def test_guest_ordinary_failure_is_still_a_candidate_error(self):
        from network_rsi.executors import ub as ub_exec

        folder = Path(self.enterContext(TemporaryDirectory()))
        case = folder / "case"
        case.mkdir()
        image = folder / "ns3ub_cc.cpio"
        image.touch()
        self.enterContext(patch.object(ub_exec, "GUEST_IMAGE", image))
        detail = "RSI_UB_EXIT=1\nmake_cc failed\nRSI_UB_DONE\n"
        with patch.object(ub_exec, "boot_text", return_value=(0, detail, b"")):
            with self.assertRaises(InvalidCandidate):
                ub_exec.run_ub_plugin(
                    b"ELF", [dict(name="case", seed=1, path=case)], folder / "out"
                )

    def test_task_timestamps_and_summaries_must_agree(self):
        first = dict(task_id=0, start_ps=500, finish_ps=1500, fct_ns=1.0)
        last = dict(task_id=1, start_ps=1000, finish_ps=4000, fct_ns=3.0)
        row = dict(
            name="a",
            seed=1,
            completed=2,
            total_tasks=2,
            mean_ns=2.0,
            max_ns=3.0,
            tasks=[first, last],
        )
        score = partial(ub_composite, metrics={"mean_fct": 1})
        faster = dict(
            row,
            tasks=[first, dict(last, finish_ps=2000, fct_ns=1.0)],
            mean_ns=1.0,
            max_ns=1.0,
        )
        self.assertEqual(score([faster], [row])["metrics"]["combined_score"], 2.0)
        for update in (
            {"mean_ns": 1.0},
            {"mean_ns": float("nan")},
            {"max_ns": 4},
            {"tasks": []},
            {"tasks": [first]},
            {"tasks": None},
            {"tasks": [first, dict(last, task_id=0)]},
            {"tasks": [first, dict(last, task_id=2)]},
            {"tasks": [first, dict(last, fct_ns=1)]},
            {"tasks": [first, dict(last, finish_ps=500)]},
            {"tasks": [first, dict(last, start_ps=-1)]},
            {"tasks": [first, dict(last, finish_ps=5000)]},
        ):
            with self.subTest(update=update):
                bad = dict(row, **update)
                with self.assertRaises(ValueError):
                    score([bad], [row])
                with self.assertRaises(ValueError):
                    score([row], [bad])

    def test_summary_only_data_cannot_be_scored(self):
        row = dict(name="a", seed=1, completed=1, total_tasks=1, mean_ns=4.0)
        with self.assertRaises(ValueError):
            ub_composite([row], [row], metrics={"mean_fct": 1})

    def test_seed_is_a_valid_plugin_source(self):
        source = (ROOT / "network_rsi/algorithms/ub_dcqcn_seed.cc").read_text(
            encoding="utf8"
        )
        program = ub_cc.check_source(source)
        self.assertEqual(program, source)
        with self.assertRaises(ValueError):
            ub_cc.check_source(
                source.replace('#include "ns3/ub-dcqcn.h"', "#include <fstream>")
            )
        with self.assertRaises(ValueError):
            ub_cc.check_source(source.replace("rsi_create_cc", "other_create"))

    def test_source_filter_rejects_escapes_assembly_and_pragmas(self):
        source = "int rsi_create_cc();\n"
        for fragment in ("\\", 'asm("nop");', '_Pragma("once")', "\x00"):
            with self.subTest(fragment=fragment):
                with self.assertRaises(InvalidCandidate):
                    ub_cc.check_source(source + fragment)

    def test_task_latency_ratio(self):
        def row(name, ns):
            return dict(
                name=name,
                seed=1,
                completed=1,
                total_tasks=1,
                mean_ns=ns,
                tasks=[dict(task_id=0, start_ps=0, finish_ps=ns * 1000)],
            )

        baseline = [row("a", 200), row("b", 100)]
        candidate = [row("a", 100), row("b", 100)]
        score = partial(ub_composite, metrics={"mean_fct": 1})
        self.assertAlmostEqual(
            score(candidate, baseline)["metrics"]["combined_score"], 2**0.5
        )
        candidate[0]["completed"] = 0
        with self.assertRaises(ValueError):
            score(candidate, baseline)
