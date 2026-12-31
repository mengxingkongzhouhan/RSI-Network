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

    def test_removed_modes_are_not_dispatched(self):
        for args in (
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
                self.assertEqual(self.cli("run.py", *args).returncode, 2)
        self.assertEqual(
            self.cli("run.py", "--model-config", "model.yaml").returncode, 2
        )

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
        self.assertEqual(load_experiment().task, LB)
        for path in (ROOT / "experiments").glob("*.yaml"):
            spec = load_experiment(path)
            for algorithm, task in (
                (spec.initial, spec.task),
                (spec.baseline, spec.task),
                (spec.fixed, spec.fixed_task),
            ):
                check_source(source(algorithm, task, spec.base), routing=task == LB)
