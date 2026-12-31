"""Lifecycle, Builder and staged-promotion contracts for pluggable environments."""

from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from network_rsi import builders
from network_rsi.core import (
    Algorithm,
    Artifact,
    Builder,
    Experiment,
    Objective,
    Program,
    Scenario,
    read,
    save,
)
from network_rsi.core.catalog import Catalog
from network_rsi.core.deployment import deployment
from network_rsi.core.runner import ExperimentRunner
from network_rsi.core.search import SearchEngine
from network_rsi.core.specs import (
    EnvironmentSpec,
    EvaluationSpec,
    ExperimentSpec,
    PromotionStage,
    ScenarioSpec,
    SearchSpec,
    load_preset,
    parse_experiment,
)
from network_rsi.executors.real_network import RealNetworkEnvironment
from network_rsi.executors import guest, simulator


class FakeDriver:
    def __init__(self):
        self.log = []

    def check(self):
        self.log.append(("check",))

    def deploy(self, artifact, cases, target, options, stage):
        self.log.append(("deploy", stage, artifact))
        return dict(artifact=artifact, stage=stage)

    def collect(self, handle, cases, target):
        self.log.append(("collect", handle["stage"]))
        better = handle["artifact"] == "winner"
        rows = [
            dict(name=case, seed=1, packets=1, payload_bytes=1, flows=1,
                 mean_ns=1.0 if better else 2.0)
            for case in cases
        ]
        return rows, {"simulation_seconds": 0.0}

    def rollback(self, handle):
        self.log.append(("rollback", handle["stage"]))

    def teardown(self, handle):
        self.log.append(("teardown", handle["stage"]))


def make_driver(options):
    return FakeDriver()


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def environment(self, driver):
        return RealNetworkEnvironment(
            frozenset({"cc.global.v1"}),
            "moe_ep128",
            "batch_times",
            driver.check,
            lambda *args: None,
            driver,
            {},
        )

    def test_catalog_separates_labs_supporting_the_same_task(self):
        labs = {
            name: EnvironmentSpec(name, "real_network", {
                "driver": f"{__name__}:make_driver",
                "interfaces": ["cc.global.v1", "lb.global.v1"],
                "scenario_format": "moe_ep128",
                "observation_format": "batch_times",
                "site": name,
            })
            for name in ("shadow", "canary")
        }
        catalog = Catalog(environment_specs=labs)
        for name in labs:
            for task in ("cc.global.v1", "lb.global.v1"):
                self.assertEqual(catalog.environment(name, task).options["site"], name)
        with self.assertRaises(ValueError):
            catalog.environment("shadow", "lb.weight.v1")

    def test_lifecycle_tears_down_and_rolls_back_failure(self):
        driver = FakeDriver()
        env = self.environment(driver)
        with deployment(env, "winner", ["case"], self.root / "ok", stage="shadow") as active:
            rows, _ = env.collect(active)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            driver.log,
            [("deploy", "shadow", "winner"), ("collect", "shadow"), ("teardown", "shadow")],
        )
        driver.log.clear()
        with self.assertRaises(RuntimeError):
            with deployment(env, "winner", ["case"], self.root / "bad", stage="canary"):
                raise RuntimeError("gate failed")
        self.assertEqual(
            driver.log,
            [("deploy", "canary", "winner"), ("rollback", "canary"), ("teardown", "canary")],
        )

    @patch("network_rsi.native.ENABLED", False)
    def test_standalone_topology_uses_ub_guest(self):
        from network_rsi.scenarios import topology

        # Stop at the virtual machine boundary and inspect the boot image.
        def boot(image, count, timeout, *, memory):
            self.assertTrue(image.startswith(b"ns3ub.cpio"))
            self.assertEqual(memory, 1024)
            raise RuntimeError("boot intercepted")

        with patch.object(simulator, "VM", self.root), \
             patch.object(simulator, "engine", return_value=self.root), \
             patch.object(Path, "read_bytes", lambda path: path.name.encode()), \
             patch.object(guest, "boot", boot), \
             self.assertRaisesRegex(RuntimeError, "boot intercepted"):
            topology.export(self.root)

    @patch("network_rsi.native.ENABLED", False)
    def test_native_simulator_override_is_ignored(self):
        from network_rsi.executors import simulator

        native = self.root / "network-rsi"
        with patch.dict(os.environ, {"NS3_BINARY": str(native)}):
            self.assertEqual(simulator.engine(), simulator.VM)

    @patch("network_rsi.native.ENABLED", False)
    def test_simulator_batch_always_runs_through_guest(self):
        from network_rsi.executors import guest, simulator

        row = {"sent": 1}
        with (
            patch.dict(os.environ, {"NS3_BINARY": str(self.root / "network-rsi")}),
            patch.object(guest, "run_guest", return_value=[row]) as run,
        ):
            self.assertEqual(simulator.run_batch([["-1"]]), [row])
        run.assert_called_once_with([["-1"]])

    def test_guest_image_selection_is_scoped(self):
        previous = guest._ACTIVE_IMAGE, guest._ACTIVE_MEMORY
        with guest.use_guest(self.root / "custom.cpio", memory=512):
            self.assertEqual(guest._ACTIVE_IMAGE, self.root / "custom.cpio")
            self.assertEqual(guest._ACTIVE_MEMORY, 512)
        self.assertEqual((guest._ACTIVE_IMAGE, guest._ACTIVE_MEMORY), previous)

    @patch("network_rsi.native.ENABLED", False)
    def test_controller_check_requires_ub_image(self):
        from network_rsi.algorithms import whole_policy

        (self.root / "base.cpio").touch()
        zig = self.root / "zig.exe"
        zig.touch()
        with patch.object(simulator, "VM", self.root), \
             patch.object(simulator, "engine", return_value=self.root), \
             patch.object(whole_policy, "ZIG", zig):
            with self.assertRaises(RuntimeError):
                whole_policy.check_environment()
            (self.root / "ns3ub.cpio").touch()
            whole_policy.check_environment()

    def test_missing_default_guest_explains_how_to_build_it(self):
        with guest.use_guest(self.root / "ns3ub.cpio"), self.assertRaisesRegex(
            RuntimeError, "build_ns3_ub.py"
        ):
            guest.run_guest([["-1"]])

    def test_identity_and_controller_builder(self):
        program = Program("struct Policy { void decide(); };", "fp", {"ast_nodes": 3})
        artifact = builders.identity(program)
        self.assertEqual(artifact.payload, program.payload)
        self.assertEqual(artifact.digest, "fp")
        with self.subTest("build"):
            from network_rsi.algorithms import whole_policy as cc

            with patch.object(cc, "compile_policy", return_value=b"ELF"):
                built = builders.moe_controller(program)
            self.assertEqual(built.payload, b"ELF")
            self.assertEqual(len(built.digest), 64)
            self.assertIn("build_seconds", built.metadata)
            with patch.object(cc, "compile_policy", return_value=b"ELF") as compile_policy:
                router = builders.runtime_router(program)
            self.assertEqual(router.payload.binary, b"ELF")
            self.assertEqual(len(router.digest), 64)
            compile_policy.assert_called_once_with(program.payload, routing=True)
            with patch.object(cc, "compile_policy", return_value=b"ELF") as compile_policy:
                rdma = builders.rdma_controller(program)
            self.assertEqual(rdma.payload, b"ELF")
            compile_policy.assert_called_once_with(program.payload, rdma=True)

    def test_search_engine_protocol(self):
        from network_rsi.evolution.search import build_search

        config, base = load_preset("default", iterations=1)
        spec = parse_experiment(config, base)
        engine = build_search(spec, False, None)
        self.assertIsInstance(engine, SearchEngine)
        self.assertEqual(engine.name, "adrs")

    def test_promotion_requires_finite_threshold(self):
        config, base = load_preset("default")
        for score in (float("nan"), float("inf")):
            config["promotion"] = [dict(name="shadow", environment="lab", min_score=score)]
            with self.subTest(score=score), self.assertRaises(ValueError):
                parse_experiment(config, base)

    def promotion_setup(self, driver):
        env = self.environment(driver)

        class FakeCatalog:
            def environment(self, name, task):
                return env

        algorithm = Algorithm("cc.global.v1", ".cpp", lambda source: Program(source, source))
        builder = Builder(lambda program: Artifact(program.payload, program.payload))
        scenario = Scenario("moe_ep128", lambda *args: None, lambda folder, split: ["c1"])
        objective = Objective(
            "batch_times",
            lambda rows, baseline: {
                "metrics": {"combined_score": baseline[0]["mean_ns"] / rows[0]["mean_ns"]},
                "observations": rows,
            },
        )
        exp = Experiment(self.root, algorithm, scenario, env, objective, builder)
        (self.root / "frozen.cpp").write_text("winner")
        spec = ExperimentSpec(
            task="cc.global.v1",
            mode="evolve",
            scenario=ScenarioSpec("moe_ep128", self.root / "moe.json"),
            environment="lab",
            evaluation=EvaluationSpec("batch_latency"),
            search=SearchSpec(),
            initial="seed",
            promotion=(PromotionStage("shadow", "lab", min_score=1.5),),
        )
        runner = ExperimentRunner(FakeCatalog(), self.root)
        save(self.root / "manifest.json", {"splits": {"validation": [["c1", 1]]}})
        return runner, spec, exp

    def test_execute_rolls_back_before_teardown_on_bad_observations(self):
        driver = FakeDriver()
        _, _, exp = self.promotion_setup(driver)
        save(self.root / "manifest.json", {"splits": {"validation": [["c1", 2]]}})
        with self.assertRaisesRegex(ValueError, "mismatched"):
            exp.execute(Program("winner", "winner"), "validation", "winner")
        self.assertEqual(driver.log[-2:], [("rollback", None), ("teardown", None)])

    def test_promotion_rejects_incomplete_baseline_or_candidate(self):
        class PartialDriver(FakeDriver):
            def collect(self, handle, cases, target):
                if handle["stage"] == failed_stage:
                    cases = cases[:1]
                return super().collect(handle, cases, target)

        for failed_stage in ("shadow-baseline", "shadow"):
            with self.subTest(stage=failed_stage):
                driver = PartialDriver()
                runner, spec, exp = self.promotion_setup(driver)
                exp = replace(exp, scenario=replace(exp.scenario, cases=lambda *_: ["c1", "c2"]))
                save(self.root / "manifest.json", {"splits": {"validation": [["c1", 1], ["c2", 1]]}})
                with self.assertRaisesRegex(ValueError, "mismatched"):
                    runner._promote(spec, exp, self.root, {"initial": "seed"})
                self.assertEqual(driver.log[-2:], [("rollback", failed_stage), ("teardown", failed_stage)])
                self.assertIn("error", read(self.root / "promotion.json")[0])

    def test_promotion_rejects_nonfinite_measurement_before_teardown(self):
        driver = FakeDriver()
        runner, spec, exp = self.promotion_setup(driver)
        objective = Objective("batch_times", lambda *_: {"metrics": {"combined_score": float("nan")}})
        with self.assertRaisesRegex(ValueError, "finite"):
            runner._promote(spec, replace(exp, objective=objective), self.root, {"initial": "seed"})
        self.assertEqual(driver.log[-2:], [("rollback", "shadow"), ("teardown", "shadow")])

    def test_promotion_stages_gate_and_rollback(self):
        driver = FakeDriver()
        runner, spec, exp = self.promotion_setup(driver)
        runner._promote(spec, exp, self.root, {"initial": "seed"})
        self.assertEqual(
            driver.log,
            [
                ("check",),
                ("deploy", "shadow-baseline", "seed"),
                ("collect", "shadow-baseline"),
                ("teardown", "shadow-baseline"),
                ("deploy", "shadow", "winner"),
                ("collect", "shadow"),
                ("teardown", "shadow"),
            ],
        )
        self.assertEqual(
            (self.root / "promotion.json").exists(),
            True,
        )
        driver.log.clear()
        spec = replace(spec, promotion=(PromotionStage("canary", "lab", min_score=3.0),))
        with self.assertRaisesRegex(RuntimeError, "below|score"):
            runner._promote(spec, exp, self.root, {"initial": "seed"})
        self.assertIn(("rollback", "canary"), driver.log)


if __name__ == "__main__":
    unittest.main()
