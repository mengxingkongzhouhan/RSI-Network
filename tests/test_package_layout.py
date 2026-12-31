"""Package layout and current ADRS callback contracts."""

import importlib
import importlib.util
import subprocess
import sys
import unittest

import yaml

from network_rsi.core import registry
from network_rsi.core.paths import ALGORITHM_DIR, PACKAGE, ROOT


class PackageLayoutTests(unittest.TestCase):
    def test_public_submodules_import(self):
        for name in (
            "network_rsi.core.archive",
            "network_rsi.core.catalog",
            "network_rsi.core.registry",
            "network_rsi.core.runner",
            "network_rsi.core.specs",
            "network_rsi.algorithms.policy",
            "network_rsi.algorithms.whole_policy",
            "network_rsi.algorithms.initial_program",
            "network_rsi.scenarios.moe",
            "network_rsi.scenarios.topology",
            "network_rsi.executors.guest",
            "network_rsi.executors.simulator",
            "network_rsi.executors.runtime_lb",
            "network_rsi.executors.moe_balance",
            "network_rsi.executors.two_path",
            "network_rsi.executors.moe_eval",
            "network_rsi.executors.ns3_ub",
            "network_rsi.evaluation.metrics",
            "network_rsi.evolution.adrs_callback",
            "network_rsi.evolution.feedback",
            "network_rsi.evolution.offline",
            "network_rsi.evolution.trials",
        ):
            with self.subTest(name=name):
                self.assertIsNotNone(importlib.import_module(name))

    def test_adrs_loads_callback_by_filename(self):
        path = PACKAGE / "evolution" / "adrs_callback.py"
        spec = importlib.util.spec_from_file_location("evaluation_module", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(module.evaluate))

    def test_builtin_seed_sources_are_in_algorithms(self):
        for name, filename in {
            "ep128": "ep128.cpp",
            "two_choice": "lb-legacy.cpp",
            "random_l1": "lb-random.cpp",
            "trace_random": "trace_random.py",
            "equal_split": "initial_program.py",
        }.items():
            with self.subTest(seed=name):
                task, make = registry.SEEDS[name]
                source = (ALGORITHM_DIR / filename).read_text(encoding="utf8")
                self.assertEqual(make(), source)
                registry.ALGORITHMS[task].parse(source)

    def test_task_definitions_are_yaml_files(self):
        from network_rsi.algorithms import PARSERS
        from network_rsi.core.specs import TASK_DIR, load_tasks

        tasks = load_tasks()
        self.assertEqual(set(tasks), {path.stem for path in TASK_DIR.glob("*.yaml")})
        for task_id, task in tasks.items():
            with self.subTest(task=task_id):
                self.assertIn(task.parser, PARSERS)
                self.assertEqual(registry.ALGORITHMS[task_id].suffix, task.suffix)
                if task.evolution is not None:
                    self.assertGreater(task.evolution.max_code_length, 0)
                    self.assertGreater(task.evolution.max_tokens, 0)
                    if task.evolution.prompt is not None:
                        self.assertTrue(task.evolution.prompt.is_file())
                    if task.evolution.api_header is not None:
                        self.assertTrue(task.evolution.api_header.is_file())

    def test_removed_compatibility_interfaces_absent(self):
        self.assertNotIn("cc.iacc.params.v1", registry.ALGORITHMS)
        self.assertNotIn("cc.rdma.v1", registry.ALGORITHMS)
        self.assertNotIn("iacc", registry.SCENARIOS)
        self.assertNotIn("iacc", registry.SEEDS)
        self.assertNotIn("iacc_parameters", registry.SEEDS)
        algorithms = importlib.import_module("network_rsi.algorithms")
        executors = importlib.import_module("network_rsi.executors")
        self.assertFalse(hasattr(algorithms, "PARAMETERS"))
        self.assertNotIn("rdma", algorithms.PARSERS)
        self.assertFalse(hasattr(executors, "IACC"))
        from network_rsi.core import paths
        self.assertFalse(hasattr(paths, "input_path"))
        for name in (
            "network_rsi.moe_evaluator",
            "network_rsi.whole_evaluator",
            "network_rsi.evaluator",
            "network_rsi.adrs_callback",
            "network_rsi.policy",
            "network_rsi.legacy",
            "network_rsi.legacy.evaluator",
            "network_rsi.legacy.moe_search",
            "network_rsi.legacy.whole_evaluator",
            "network_rsi.reports",
        ):
            with self.subTest(module=name), self.assertRaises(ModuleNotFoundError):
                importlib.import_module(name)
        self.assertFalse((ROOT / "tools/build_linux.sh").exists())
        self.assertFalse((ROOT / "tools/make_guest.py").exists())

    def test_experiment_files_resolve(self):
        for path in (ROOT / "experiments").glob("*.yaml"):
            with self.subTest(config=path.name):
                config = yaml.safe_load(path.read_text(encoding="utf8"))
                spec = registry.parse_experiment(config, path.parent)
                if spec.scenario.network is not None:
                    self.assertEqual(spec.scenario.path, path.parent.resolve())
                    self.assertEqual(spec.scenario.network, config["network"])
                else:
                    self.assertTrue(spec.scenario.path.is_file())
                self.assertIn(spec.environment, registry.ENVIRONMENT_SPECS)
                task = spec.task
                if spec.fixed:
                    other = "ub.dcqcn.v1" if task == "ub.lb.v1" else "ub.lb.v1"
                    registry.ALGORITHMS[other].parse(registry.source(spec.fixed, other, path.parent))
                if spec.initial not in registry.SEEDS:
                    initial = (path.parent / spec.initial).resolve()
                    self.assertEqual(initial.parent, ALGORITHM_DIR)
                    self.assertTrue(initial.is_file())
                for value in (
                    spec.initial,
                    spec.baseline,
                    *spec.candidates.values(),
                ):
                    registry.ALGORITHMS[task].parse(registry.source(value, task, path.parent))

    def test_presets_and_environments_resolve(self):
        from network_rsi.core.specs import load_environments, load_preset

        environments = load_environments()
        self.assertIn("ns3_ub", environments)
        self.assertNotIn("ns3", environments)
        self.assertNotIn("alibaba_qp", environments)
        self.assertNotIn(("ns3", "cc.global.v1"), registry.ENVIRONMENTS)
        self.assertNotIn(("alibaba_qp", "cc.rdma.policy.v1"), registry.ENVIRONMENTS)
        self.assertIsNotNone(registry.ENVIRONMENTS.get(("ns3_ub", "cc.global.v1")))
        self.assertIsNotNone(registry.ENVIRONMENTS.get(("ns3_ub", "lb.weight.v1")))
        for alias in ("default", "two-path", "moe-evolve"):
            with self.subTest(preset=alias):
                config, base = load_preset(alias, iterations=1)
                spec = registry.parse_experiment(config, base)
                self.assertIn(spec.task, registry.ALGORITHMS)
                self.assertIn(spec.environment, environments)
                self.assertTrue(spec.scenario.path.is_file())

    def test_cli_rescoring_does_not_load_simulation_or_search(self):
        script = (
            "import sys, run; import network_rsi.evaluation; "
            "assert not {'network_rsi.executors', 'network_rsi.evolution', "
            "'network_rsi.core.registry', 'openevolve'} & set(sys.modules)"
        )
        subprocess.run([sys.executable, "-c", script], check=True, cwd=ROOT)
