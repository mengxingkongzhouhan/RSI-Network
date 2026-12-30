"""UB DCQCN plugin contracts and task-latency scoring."""

import unittest
from pathlib import Path

from network_rsi import algorithms, evaluation
from network_rsi.algorithms import ub_cc
from network_rsi.core.paths import ROOT


class UbDcqcnTests(unittest.TestCase):
    def test_seed_is_a_valid_plugin_source(self):
        source = (ROOT / "network_rsi/algorithms/ub_dcqcn_seed.cc").read_text(encoding="utf8")
        program = algorithms.PARSERS["ub_cc"](source)
        self.assertEqual(program.payload, source)
        with self.assertRaises(ValueError):
            algorithms.PARSERS["ub_cc"](source.replace('#include "ns3/ub-dcqcn.h"', '#include <fstream>'))
        with self.assertRaises(ValueError):
            algorithms.PARSERS["ub_cc"](source.replace("rsi_create_cc", "other_create"))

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
