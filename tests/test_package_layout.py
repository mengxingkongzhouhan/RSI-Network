"""The main CLI evolves policies. Only the replay package reruns saved policies."""

import subprocess
import sys
import unittest

from network_rsi.algorithms.ub_cc import check_source
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import CC, LB, load_experiment, source


class EntrypointTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, *args], cwd=ROOT, text=True, capture_output=True
        )

    def test_evolution_requires_experiment_and_iterations(self):
        experiment = ["--experiment", "experiments/ub_lb_evolve.yaml"]
        iterations = ["--iterations", "20"]
        for args, missing in (
            ([], ["--experiment", "--iterations"]),
            (experiment, ["--iterations"]),
            (iterations, ["--experiment"]),
        ):
            with self.subTest(args=args):
                result = self.cli("run.py", *args)
                self.assertEqual(result.returncode, 2, result.stderr)
                for flag in missing:
                    self.assertIn(flag, result.stderr.splitlines()[-1])
        for value in ("0", "-1", "1.5", "abc"):
            with self.subTest(value=value):
                result = self.cli("run.py", *experiment, "--iterations", value)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_removed_modes_are_not_dispatched(self):
        for args in (
            ["--live"],
            ["--moe"],
            ["--topology"],
            ["--generate-only"],
            ["--two-path"],
            ["--mode", "run"],
            ["--rescore", "runs"],
            ["--evaluate", "unused"],
            ["--mode", "compare"],
        ):
            with self.subTest(args=args):
                result = self.cli(
                    "run.py",
                    "--experiment",
                    "experiments/ub_lb_evolve.yaml",
                    "--iterations",
                    "1",
                    *args,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("unrecognized arguments", result.stderr)

    def test_replay_does_not_import_search_or_models(self):
        result = self.cli(
            "-c",
            "import sys, replay.runner; assert not any(k.startswith(('openevolve', 'network_rsi.evolution','openai')) for k in sys.modules)",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cli("-m", "replay", "--live").returncode, 2)
        self.assertEqual(
            self.cli("-m", "replay", "--run", "x", "--algorithm", "y").returncode, 2
        )

    def test_only_ub_tasks_are_installed(self):
        self.assertEqual(
            {path.stem for path in (ROOT / "tasks").glob("*.yaml")}, {CC, LB}
        )
        self.assertEqual(
            load_experiment(ROOT / "experiments/ub_lb_evolve.yaml").task, LB
        )
        for path in (ROOT / "experiments").glob("*.yaml"):
            spec = load_experiment(path)
            for algorithm, task in (
                (spec.initial, spec.task),
                (spec.baseline, spec.task),
                (spec.fixed, spec.fixed_task),
            ):
                check_source(source(algorithm, task, spec.base), routing=task == LB)
