"""Compatibility contracts for the package layout and file-based ADRS workers."""

import importlib
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from network_rsi.core import registry
from network_rsi.core.paths import (
    ALGORITHM_DIR,
    PACKAGE,
    ROOT,
    SCENARIO_DIR,
    input_path,
)


class PackageLayoutTests(unittest.TestCase):
    def test_flat_imports_share_module_state(self):
        for package, names in {
            "core": "registry",
            "algorithms": "policy whole_policy initial_program iacc_seed",
            "scenarios": "iacc moe topology",
            "executors": "guest simulator runtime_lb moe_balance qp_backend",
            "evaluation": "metrics",
            "evolution": "adrs_callback feedback offline prompts trials",
            "legacy": "evaluator moe_evaluator whole_evaluator moe_search",
            "reports": "report moe_report legacy_reports",
        }.items():
            for name in names.split():
                with self.subTest(name=name):
                    self.assertIs(
                        importlib.import_module(f"network_rsi.{name}"),
                        importlib.import_module(f"network_rsi.{package}.{name}"),
                    )
        self.assertIs(
            importlib.import_module("network_rsi.controller"),
            importlib.import_module("network_rsi.algorithms.cpp_controller"),
        )

    def test_adrs_loads_callbacks_by_filename(self):
        for filename in (
            "adrs_callback.py",
            "evolution/adrs_callback.py",
            "evaluator.py",
            "moe_evaluator.py",
            "whole_evaluator.py",
        ):
            with self.subTest(filename=filename):
                spec = importlib.util.spec_from_file_location("evaluation_module", PACKAGE / filename)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertTrue(callable(module.evaluate))

    def test_old_builtin_paths_and_custom_inputs(self):
        for name in ("moe.json", "scenarios.json", "incast.json", "iacc.json"):
            self.assertEqual(input_path(PACKAGE / name), SCENARIO_DIR / name)
        for name, task in (
            ("initial_program.py", "lb.weight.v1"),
            ("iacc_seed.py", "cc.iacc.params.v1"),
        ):
            source = registry.source("../network_rsi/" + name, task, ROOT / "experiments")
            self.assertEqual(source, (ALGORITHM_DIR / name).read_text(encoding="utf8"))
        with TemporaryDirectory() as directory:
            custom = Path(directory) / "moe.json"
            self.assertEqual(input_path(custom), custom)
            custom.write_text("{}")
            self.assertEqual(input_path(custom), custom)

    def test_experiment_files_resolve_without_legacy_fallback(self):
        for path in (ROOT / "experiments").glob("*.yaml"):
            with self.subTest(config=path.name):
                config = yaml.safe_load(path.read_text(encoding="utf8"))
                self.assertTrue((path.parent / config["scenario"]["spec"]).is_file())
                task = config["task"]
                algorithm = config["algorithm"]
                for value in (
                    algorithm["initial"],
                    algorithm["baseline"],
                    *algorithm.get("candidates", {}).values(),
                ):
                    registry.ALGORITHMS[task].parse(registry.source(value, task, path.parent))

    def test_cli_rescoring_does_not_load_simulation_or_search(self):
        script = (
            "import sys, run; import network_rsi.evaluation; "
            "assert not {'network_rsi.executors', 'network_rsi.evolution', "
            "'network_rsi.core.registry', 'openevolve'} & set(sys.modules)"
        )
        subprocess.run([sys.executable, "-c", script], check=True, cwd=ROOT)
