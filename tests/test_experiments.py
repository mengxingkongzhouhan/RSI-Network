"""Cross-module tests. No guests, model server or external credentials required."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_rsi import algorithms, evaluation, executors, registry, scenarios
from network_rsi.adrs_callback import development
from network_rsi.core import Executor, InvalidCandidate, read, run_experiment, save
from network_rsi.core.paths import SCENARIO_DIR


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.base = registry.source("equal_split", "lb.weight.v1", self.folder)
        self.candidate = self.base.replace("return 0.5", "return 0.25")
        self.calls = []

        def fake_backend(tree, spec, output):
            jobs = algorithms.weights(tree, spec)
            self.calls.append((output.name, jobs[0][2]))
            raw = [
                dict(
                    sent=c["flows"],
                    rx=c["flows"],
                    flow_rx=[1] * c["flows"],
                    background_sent=0,
                    background_rx=0,
                    p99_ns=10,
                    queue_drops=0,
                    window_ns=300000000,
                    packet_bytes=1200,
                )
                for c, _, _ in jobs
            ]
            return executors.routing_rows(jobs, raw), {}

        self.plan = dict(
            scenario=str(SCENARIO_DIR / "scenarios.json"),
            task="lb.weight.v1",
            executor="testbed",
            workload="two_path",
            evaluation="routing_quality",
            mode="compare",
        )
        backend = Executor(
            frozenset({"lb.weight.v1"}), "two_path", "flow_counts", lambda: None, fake_backend
        )
        self.enterContext(patch.dict(registry.EXECUTORS, {("testbed", "lb.weight.v1"): backend}))
        self.exp = registry.assemble(self.folder, self.plan)

    def test_replace_executor_and_rescore_without_execution(self):
        config = registry.defaults("lb.weight.v1", 1)
        config.update(executor="testbed", mode="compare")
        policy = self.folder / "candidate.py"
        policy.write_text(self.candidate)
        config["algorithm"].update(baseline="equal_split", initial=str(policy))
        root, scores = registry.launch(self.folder, config, registry.HERE)
        archive = read(root / "observations.json")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(evaluation.rescore(archive), scores)
        self.assertEqual(len(self.calls), 4)
        self.assertFalse((root / "trials").exists())
        archive["observations"]["initial"]["validation"].pop()
        with self.assertRaisesRegex(ValueError, "mismatched"):
            evaluation.rescore(archive)

    def test_run_only_initial(self):
        plan = dict(self.plan, mode="run")
        archive = run_experiment(self.exp, plan, dict(initial=self.candidate))
        self.assertEqual(self.calls, [("development", 0.25), ("validation", 0.25)])
        self.assertEqual(set(evaluation.rescore(archive)["validation"]), {"initial"})

    def test_search_does_not_touch_validation_before_freeze(self):
        self.enterContext(patch.dict(os.environ, RSI_RUN=str(self.folder)))

        def search(exp, plan, initial):
            self.assertEqual(initial, self.candidate)
            development(exp, initial, lambda _: "duplicate")
            self.assertEqual(self.calls, [("development", 0.5), ("development", 0.25)])
            self.assertFalse((exp.folder / "frozen.py").exists())
            return read(next((exp.folder / "trials").glob("*.json")))

        results = run_experiment(
            self.exp,
            dict(self.plan, mode="evolve"),
            dict(initial=self.candidate, baseline=self.base),
            search,
        )
        self.assertEqual((self.folder / "frozen.py").read_text(), self.candidate)
        self.assertEqual(self.calls[-2:], [("validation", 0.5), ("validation", 0.25)])
        self.assertEqual(set(results["observations"]), {"winner", "baseline"})
        self.assertEqual(read(self.folder / "reference.json")[0]["weight_a"], 0.5)

    def test_incompatible_plugins_never_execute(self):
        for change in (
            dict(workload="moe_ep128"),
            dict(evaluation="batch_latency"),
            dict(executor="missing"),
            dict(task="cc.global.v1"),
        ):
            with self.assertRaises(ValueError):
                registry.assemble(self.folder, dict(self.plan, **change))
        self.assertFalse(self.calls)

    def test_score_recomputed_from_raw_batch_durations(self):
        row = dict(
            name="test",
            seed=1,
            packets=2,
            payload_bytes=5,
            flows=1,
            batches=2,
            mean_ns=999,
            elapsed_ns=[1, 9],
        )
        ref = dict(row, elapsed_ns=[5, 5])
        self.assertEqual(evaluation.batches([row], [ref])["metrics"]["combined_score"], 1)
        self.assertAlmostEqual(evaluation.worst_batch([row], [ref])["metrics"]["combined_score"], 5 / 9)
        with self.assertRaises(ValueError):
            evaluation.batches([dict(row, batches=3)], [ref])

    def test_split_leakage_rejected(self):
        spec = read(SCENARIO_DIR / "scenarios.json")
        spec["validation"]["seeds"] = spec["development"]["seeds"]
        save(self.folder / "bad.json", spec)
        with self.assertRaisesRegex(ValueError, "disjoint"):
            scenarios.prepare_routes(self.folder / "bad.json", self.folder)

    def test_policy_failure_is_not_a_backend_outage(self):
        def fail(*args):
            raise RuntimeError("Linux VM failed (1): missing kernel")

        with self.assertRaisesRegex(RuntimeError, "missing kernel"):
            executors.execute_moe(b"test", [], self.folder, measure_fn=fail)

        def oversubscribed(*args):
            raise RuntimeError("Linux VM failed (1): policy exceeded directed link capacity")

        with self.assertRaisesRegex(InvalidCandidate, "capacity"):
            executors.execute_moe(b"test", [], self.folder, measure_fn=oversubscribed)

    def test_evaluation_imports_no_backend_or_model(self):
        script = (
            "import sys; import network_rsi.evaluation; "
            "assert not {'network_rsi.simulator','network_rsi.evolution','openevolve',"
            "'network_rsi.executors'} & set(sys.modules)"
        )
        subprocess.run([sys.executable, "-c", script], check=True, cwd=registry.HERE.parent)

    def test_builtin_guest_retry_uses_identical_bytes_once(self):
        path = self.folder / "case"
        failure = RuntimeError("Linux VM failed (0): Segmentation fault")

        def send(folder, target, backend):
            backend(b"fixed trace")

        with (
            patch.object(executors.moe, "replay", side_effect=send),
            patch.object(executors.simulator, "replay_moe", side_effect=failure) as backend,
        ):
            with self.assertRaisesRegex(RuntimeError, "Segmentation fault"):
                executors.simulate(path, (1, 2, 3), self.folder)
            self.assertEqual(backend.call_count, 2)
            self.assertEqual(backend.call_args_list[0], backend.call_args_list[1])
            self.assertTrue((path / "guest_failure.txt").exists())
            backend.reset_mock()
            backend.side_effect = RuntimeError("broken clock")
            with self.assertRaisesRegex(RuntimeError, "broken clock"):
                executors.simulate(path, None, self.folder)
            self.assertEqual(backend.call_count, 1)
