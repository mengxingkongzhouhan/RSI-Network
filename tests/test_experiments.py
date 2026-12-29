"""Cross-module tests. No guests, model server or external credentials required."""

import os
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_rsi import algorithms, evaluation, executors, scenarios
from network_rsi.core import registry
from network_rsi.core import Environment, InvalidCandidate, read, run_experiment, save
from network_rsi.core.specs import (
    EnvironmentSpec,
    EvaluationSpec,
    ExperimentSpec,
    ScenarioSpec,
    SearchSpec,
    load_preset,
)
from network_rsi.evolution.adrs_callback import development
from network_rsi.core.paths import ROOT, SCENARIO_DIR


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

        self.spec = ExperimentSpec(
            scenario=ScenarioSpec("two_path", SCENARIO_DIR / "scenarios.json"),
            task="lb.weight.v1",
            environment="testbed",
            evaluation=EvaluationSpec("routing_quality"),
            search=SearchSpec(),
            mode="compare",
            initial="equal_split",
            baseline="equal_split",
        )
        backend = Environment(
            frozenset({"lb.weight.v1"}), "two_path", "flow_counts", lambda: None, fake_backend
        )
        self.enterContext(patch.dict(registry.ENVIRONMENTS, {("testbed", "lb.weight.v1"): backend}))
        self.enterContext(
            patch.dict(
                registry.ENVIRONMENT_SPECS,
                {"testbed": EnvironmentSpec("testbed", "testbed")},
            )
        )
        self.exp = registry.assemble(self.folder, self.spec)

    def test_replace_executor_and_rescore_without_execution(self):
        config, base = load_preset("two-path", iterations=1)
        config.update(environment="testbed", mode="compare")
        policy = self.folder / "candidate.py"
        policy.write_text(self.candidate)
        config["algorithm"].update(baseline="equal_split", initial=str(policy))
        root, scores = registry.launch(self.folder, config, base)
        archive = read(root / "observations.json")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(evaluation.rescore(archive), scores)
        self.assertEqual(len(self.calls), 4)
        self.assertFalse((root / "trials").exists())
        archive["observations"]["initial"]["validation"].pop()
        with self.assertRaisesRegex(ValueError, "mismatched"):
            evaluation.rescore(archive)

    def test_run_only_initial(self):
        archive = run_experiment(
            self.exp, replace(self.spec, mode="run"), dict(initial=self.candidate)
        )
        self.assertEqual(self.calls, [("development", 0.25), ("validation", 0.25)])
        self.assertEqual(set(evaluation.rescore(archive)["validation"]), {"initial"})

    def test_case_selection_is_configurable(self):
        config, base = load_preset("two-path", iterations=1)
        config.update(environment="testbed", mode="run")
        config["scenario"]["cases"] = {
            "development": ["busy-A"],
            "validation": ["balanced"],
        }
        config["evaluation_weights"] = {"busy-A": 2.0}
        root, results = registry.launch(self.folder, config, base)
        archive = read(root / "observations.json")
        self.assertEqual(
            {name for name, _ in archive["manifest"]["splits"]["development"]}, {"busy-A"}
        )
        self.assertEqual(
            {name for name, _ in archive["manifest"]["splits"]["validation"]}, {"balanced"}
        )
        self.assertEqual(archive["evaluation_weights"], {"busy-A": 2.0})
        self.assertEqual(evaluation.rescore(archive), results)
        self.assertEqual(self.calls, [("development", 0.5), ("validation", 0.5)])

    def test_case_weights_change_geometric_score(self):
        def row(name, elapsed):
            return dict(
                name=name,
                seed=1,
                packets=1,
                payload_bytes=1,
                flows=1,
                batches=1,
                elapsed_ns=[elapsed],
                mean_ns=elapsed,
            )

        ref = [row("a", 2), row("b", 2)]
        rows = [row("a", 2), row("b", 1)]
        self.assertAlmostEqual(
            evaluation.batches(rows, ref)["metrics"]["combined_score"], 2**0.5
        )
        self.assertAlmostEqual(
            evaluation.batches(rows, ref, weights={"a": 3, "b": 1})["metrics"][
                "combined_score"
            ],
            2**0.25,
        )

    def test_case_selection_rejects_unknown_cases(self):
        spec = read(SCENARIO_DIR / "moe.json")
        selected = registry.filter_spec(
            spec, {"development": ["prefill-uniform", "decode-small"]}
        )
        self.assertEqual(
            [c["name"] for c in selected["cases"] if c["split"] == "development"],
            ["prefill-uniform", "decode-small"],
        )
        with self.assertRaisesRegex(ValueError, "unknown development case"):
            registry.filter_spec(
                read(SCENARIO_DIR / "moe.json"),
                {"development": ["not-a-case"]},
            )

    def test_search_does_not_touch_validation_before_freeze(self):
        self.enterContext(patch.dict(os.environ, RSI_RUN=str(self.folder)))
        owner = self

        class Search:
            def validate(self, spec):
                pass

            def run(self, exp, spec, initial):
                owner.assertEqual(initial, owner.candidate)
                development(exp, initial, lambda _: "duplicate")
                owner.assertEqual(owner.calls, [("development", 0.5), ("development", 0.25)])
                owner.assertFalse((exp.folder / "frozen.py").exists())
                return read(next((exp.folder / "trials").glob("*.json")))

        results = run_experiment(
            self.exp,
            replace(self.spec, mode="evolve"),
            dict(initial=self.candidate, baseline=self.base),
            Search(),
        )
        self.assertEqual((self.folder / "frozen.py").read_text(), self.candidate)
        self.assertEqual(self.calls[-2:], [("validation", 0.5), ("validation", 0.25)])
        self.assertEqual(set(results["observations"]), {"winner", "baseline"})
        self.assertEqual(read(self.folder / "reference.json")[0]["weight_a"], 0.5)

    def test_incompatible_plugins_never_execute(self):
        for spec in (
            replace(self.spec, scenario=ScenarioSpec("moe_ep128", SCENARIO_DIR / "moe.json")),
            replace(self.spec, evaluation=EvaluationSpec("batch_latency")),
            replace(self.spec, environment="missing"),
            replace(self.spec, task="cc.global.v1"),
        ):
            with self.assertRaises(ValueError):
                registry.assemble(self.folder, spec)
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
            "assert not {'network_rsi.evolution','openevolve',"
            "'network_rsi.executors'} & set(sys.modules)"
        )
        subprocess.run([sys.executable, "-c", script], check=True, cwd=ROOT)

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
                executors.simulate(path, None, self.folder)
            self.assertEqual(backend.call_count, 2)
            self.assertEqual(backend.call_args_list[0], backend.call_args_list[1])
            self.assertTrue((path / "guest_failure.txt").exists())
            backend.reset_mock()
            backend.side_effect = RuntimeError("broken clock")
            with self.assertRaisesRegex(RuntimeError, "broken clock"):
                executors.simulate(path, None, self.folder)
            self.assertEqual(backend.call_count, 1)
