"""UB DCQCN plugin contracts and task-latency scoring."""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from network_rsi import algorithms, builders, evaluation
from network_rsi.algorithms import ub_cc
from network_rsi.core import InvalidCandidate, read, save
from network_rsi.core.catalog import CATALOG
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import ScenarioSpec
from network_rsi.scenarios import ub


class UbDcqcnTests(unittest.TestCase):
    def test_selected_cases_resolve_relative_to_original_spec(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        folder = root / "output"
        folder.mkdir()
        source = root / "custom.json"
        spec = read(ub.DEFAULT.with_name("ub_smoke.json"))
        for case in spec["cases"]:
            case["dir"] = "workload"
        spec["cases"].append(dict(name="excluded", split="development", seed=3, dir="missing"))
        save(source, spec)
        (root / "workload").mkdir()
        (root / "workload" / "traffic.csv").write_text("taskId\n0\n")
        selection = {"development": ("dcqcn-congested-dev",),
                     "validation": ("dcqcn-congested-val",)}
        scenario = CATALOG.scenario(ScenarioSpec("ub_case", source, selection))
        manifest = scenario.prepare(source, folder)
        for split, seed in (("development", 1), ("validation", 2)):
            name, = selection[split]
            self.assertEqual(manifest["splits"][split], [[name, seed]])
            case, = scenario.cases(folder, split)
            self.assertEqual((case["path"] / "traffic.csv").read_text(), "taskId\n0\n")
        self.assertEqual(read(source), spec)
        self.assertFalse((folder / "selected-spec.json").exists())

    def test_build_failures_keep_their_error_type(self):
        program = algorithms.PARSERS["ub_cc"](CATALOG.source("dcqcn", "ub.dcqcn.v1", ROOT))
        for error in (OSError("disk unavailable"), subprocess.TimeoutExpired("zig", 120),
                      InvalidCandidate("bad C++")):
            with self.subTest(error=error), patch.object(ub_cc, "compile_plugin", side_effect=error):
                with self.assertRaises(type(error)):
                    builders.ub_dcqcn_plugin(program)

    @patch("network_rsi.native.ENABLED", False)
    def test_missing_ub_build_is_an_environment_failure(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        info = folder / "build.json"
        source = CATALOG.source("dcqcn", "ub.dcqcn.v1", ROOT)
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
        for name in ("ub-switch", "ub-transport", "ub-port", "ub-dcqcn", "ub-congestion-control"):
            (include / (name + ".h")).touch()
        for subdir in ("c++/12", "x86_64-linux-gnu/c++/12"):
            (folder / "usr/include" / subdir).mkdir(parents=True)
        self.enterContext(patch.multiple(ub_cc, BUILD_INFO=info, BUILD=folder, ZIG=info, SYSROOT=folder))
        source = CATALOG.source("dcqcn", "ub.dcqcn.v1", ROOT)
        for code, error in ((-9, RuntimeError), (0xC0000005, RuntimeError), (1, InvalidCandidate)):
            result = subprocess.CompletedProcess([], code, stderr=b"candidate.cc:1: error")
            with self.subTest(code=code), patch.object(subprocess, "run", return_value=result):
                with self.assertRaises(error):
                    ub_cc.compile_plugin(source)
        (include / "ub-dcqcn.h").unlink()
        with self.assertRaisesRegex(RuntimeError, "headers"):
            ub_cc.compile_plugin(source)

    @patch("network_rsi.native.ENABLED", False)
    def test_guest_signal_exit_is_an_environment_failure_not_a_candidate_rejection(self):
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
                ub_exec.run_ub_plugin(b"ELF", [dict(name="case", seed=1, path=case)], output)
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
                ub_exec.run_ub_plugin(b"ELF", [dict(name="case", seed=1, path=case)], folder / "out")

    def test_task_timestamps_and_summaries_must_agree(self):
        first = dict(task_id=0, start_ps=500, finish_ps=1500, fct_ns=1.0)
        last = dict(task_id=1, start_ps=1000, finish_ps=4000, fct_ns=3.0)
        row = dict(name="a", seed=1, completed=2, total_tasks=2,
                   mean_ns=2.0, max_ns=3.0, tasks=[first, last])
        score = evaluation.OBJECTIVES["ub_task_latency"].score
        faster = dict(row, tasks=[first, dict(last, finish_ps=2000, fct_ns=1.0)],
                      mean_ns=1.0, max_ns=1.0)
        self.assertEqual(score([faster], [row])["metrics"]["combined_score"], 2.0)
        for update in (
            {"mean_ns": 1.0}, {"mean_ns": float("nan")}, {"max_ns": 4},
            {"tasks": []}, {"tasks": [first]}, {"tasks": None},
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

    def test_rescore_requires_raw_ub_tasks_even_for_self_comparison(self):
        row = dict(name="a", seed=1, completed=1, total_tasks=1, mean_ns=4.0)
        parts = {"development": [row], "validation": [dict(row, seed=2)]}
        archive = dict(version=1, objective="ub_task_latency", observation_format="ub_tasks",
                       programs={"baseline": "abc"}, observations={"baseline": parts},
                       manifest={"splits": {"development": [["a", 1]], "validation": [["a", 2]]}})
        with self.assertRaises(ValueError):
            evaluation.rescore(archive)

    def test_seed_is_a_valid_plugin_source(self):
        source = (ROOT / "network_rsi/algorithms/ub_dcqcn_seed.cc").read_text(encoding="utf8")
        program = algorithms.PARSERS["ub_cc"](source)
        self.assertEqual(program.payload, source)
        with self.assertRaises(ValueError):
            algorithms.PARSERS["ub_cc"](source.replace('#include "ns3/ub-dcqcn.h"', '#include <fstream>'))
        with self.assertRaises(ValueError):
            algorithms.PARSERS["ub_cc"](source.replace("rsi_create_cc", "other_create"))

    def test_source_filter_rejects_escapes_assembly_and_pragmas(self):
        source = "int rsi_create_cc();\n"
        for fragment in ("\\", 'asm("nop");', '_Pragma("once")', "\x00"):
            with self.subTest(fragment=fragment):
                with self.assertRaises(InvalidCandidate):
                    ub_cc.check_source(source + fragment)

    def test_task_latency_ratio(self):
        baseline = [
            {"name": "a", "seed": 1, "completed": 4, "total_tasks": 4, "mean_ns": 200.0},
            {"name": "b", "seed": 2, "completed": 4, "total_tasks": 4, "mean_ns": 100.0},
        ]
        candidate = [
            {"name": "a", "seed": 1, "completed": 4, "total_tasks": 4, "mean_ns": 100.0},
            {"name": "b", "seed": 2, "completed": 4, "total_tasks": 4, "mean_ns": 100.0},
        ]
        result = evaluation.OBJECTIVES["ub_task_latency"].score(candidate, baseline)["metrics"]
        self.assertAlmostEqual(result["a"], 2.0)
        self.assertAlmostEqual(result["b"], 1.0)
        self.assertAlmostEqual(result["combined_score"], 2 ** 0.5)
        incomplete = [dict(candidate[0], completed=3), candidate[1]]
        with self.assertRaises(ValueError):
            evaluation.OBJECTIVES["ub_task_latency"].score(incomplete, baseline)


class UbEnvironmentRegistrationTests(unittest.TestCase):
    def test_task_and_environment_are_registered(self):
        from network_rsi.core import registry

        self.assertIn("ub.dcqcn.v1", registry.ALGORITHMS)
        self.assertIsNotNone(registry.ENVIRONMENTS.get(("ns3_ub", "ub.dcqcn.v1")))
        config = __import__("yaml").safe_load(
            (ROOT / "experiments/ub_dcqcn_run.yaml").read_text(encoding="utf8")
        )
        spec = registry.parse_experiment(config, ROOT / "experiments")
        self.assertEqual(spec.task, "ub.dcqcn.v1")
        self.assertEqual(spec.environment, "ns3_ub")


if __name__ == "__main__":
    unittest.main()
