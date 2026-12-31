import json
import os
import subprocess
from dataclasses import replace
from functools import partial
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from network_rsi import algorithms, executors, scenarios
from network_rsi.algorithms import structure
from network_rsi.algorithms import whole_policy as cc
from network_rsi.core import Experiment, Objective, registry
from network_rsi.evaluation import scores
from network_rsi.evolution import feedback
from network_rsi.evolution.adrs_callback import development
from network_rsi.evolution.search import configure
from network_rsi.core.specs import get_task
from network_rsi.executors.simulator import engine, VM
from network_rsi.scenarios import moe


class WholePolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, RSI_RUN=str(self.root), RSI_TASK="whole"))
        self.source = self.root/"policy.cpp"
        self.task = "cc.global.v1"
        self.profile = get_task(self.task).evolution
        self.algorithm = registry.ALGORITHMS[self.task]
        self.builder = registry.CATALOG.builders[self.task]

    def evaluate(self, source, measure_fn=None):
        if measure_fn is None:
            measure_fn = executors.measure

        def score(rows, reference):
            return dict(metrics=scores(rows, reference), observations=rows)

        run = partial(executors.execute_moe, compile_fn=cc.compile_policy, measure_fn=measure_fn)
        self.experiment = Experiment(
            self.root,
            self.algorithm,
            scenarios.MOE,
            replace(executors.MOE, run=run),
            Objective("batch_times", score),
            self.builder,
        )
        return development(
            self.experiment,
            source.read_text(encoding="utf8"),
            self.profile.duplicate_reason,
        )

    def test_complete_parent_and_alternative_programs(self):
        generate = self.profile.offline_generator()
        programs = [cc.seed(), *(generate(i) for i in range(3))]
        for source in programs:
            cc.check_source(source)
            self.assertIn("struct Policy", source)
            self.assertNotIn("iacc", source.lower())
        self.assertEqual(len(set(map(structure,programs))), 4)
        prompt = self.profile.prompt_text()
        self.assertIn("struct Policy",prompt)
        self.assertNotIn("iacc", prompt.lower())

    def test_no_host_includes_or_python(self):
        for invalid in ("#include <cstdio>", "%:include <x>", "asm(0)", "__asm__",
                        "_Pragma(0)", "\\", "??=", "import foo;"):
            with self.subTest(invalid=invalid), self.assertRaises(cc.Rejected):
                cc.check_source(invalid+"\nstruct Policy {};")
        with self.assertRaises(cc.Rejected):
            cc.check_source("def weight_a(): return 0.5")

    def test_three_island_profile(self):
        import yaml
        def config(enabled):
            configure(self.root, 50, "deepseek-flash", self.profile,
                      3 if enabled else 1, 5 if enabled else 50)
            return yaml.safe_load((self.root/"config.yaml").read_text(encoding="utf8"))
        single, multi = config(False), config(True)
        self.assertEqual(single.pop("database")["num_islands"], 1)
        db = multi.pop("database")
        self.assertEqual((db["num_islands"], db["migration_interval"], db["migration_rate"]),
                         (3, 5, 0.2))
        self.assertEqual((db["population_size"], db["archive_size"]), (100, 40))
        self.assertEqual((db["exploration_ratio"], db["exploitation_ratio"]), (0.3, 0.6))
        self.assertEqual(single, multi)
        self.assertEqual(multi["max_iterations"], 50)
        self.assertFalse(multi["diff_based_evolution"])
        self.assertEqual(multi["prompt"]["system_message"], self.profile.prompt_text())

    def test_rejection_feedback_and_recovery(self):
        (self.root/"moe.json").write_bytes(moe.DEFAULT.read_bytes())
        row = dict(name="demo",seed=101,packets=2,payload_bytes=16384,flows=2,mean_ns=500)
        with patch.object(cc,"compile_policy",return_value=b"exe") as build, \
             patch.object(executors, "measure", return_value=[row]) as run:
            self.source.write_text(cc.seed(),encoding="utf8")
            self.assertTrue(self.evaluate(self.source)["valid"])
            self.source.write_text("// test\n"+cc.seed().replace("2e-5","2.1e-5"),encoding="utf8")
            self.assertFalse(self.evaluate(self.source)["valid"])
            self.assertIn("constants-only",feedback.latest_feedback())
            build.assert_called_once()
            self.source.write_text(self.profile.offline_generator()(0),encoding="utf8")
            build.side_effect=cc.Rejected("C++ build failed: bad line")
            self.assertFalse(self.evaluate(self.source)["valid"])
            self.assertIn("bad line",feedback.latest_feedback())
            build.side_effect=None
            self.assertTrue(self.evaluate(self.source)["valid"])
            self.assertEqual(run.call_count,2)
            self.assertFalse(set(run.call_args.args[0]).intersection(scenarios.cases(self.root,"validation")))

    def test_compiler_crash_is_distinct_from_source_error(self):
        self.enterContext(patch.object(cc, "check_environment"))
        self.enterContext(patch.object(cc, "BUILD", self.root))
        for returncode, error in ((-9, RuntimeError), (0xC0000005, RuntimeError),
                                   (1, cc.Rejected)):
            result = subprocess.CompletedProcess(
                [], returncode, stdout=b"", stderr=b"candidate.inc:1: error"
            )
            with self.subTest(returncode=returncode), patch.object(
                cc.subprocess, "run", return_value=result
            ):
                with self.assertRaises(error):
                    cc.compile_policy(cc.seed())

    @unittest.skipUnless(os.getenv("TEST_NS3")=="1" and engine()==VM,"requires isolated ns-3")
    def test_seed_replay_and_invalid_controller(self):
        spec=json.loads(moe.DEFAULT.read_text())
        case=spec.pop("cases")[0]
        path=self.root/case["name"]
        moe.generate(path,{**spec,**case,"tokens_per_rank":2,"releases_ns":[0,200]})
        compiled=cc.compile_policy(cc.seed())
        reference=executors.simulate(path,compiled,self.root/"ref")
        self.assertEqual(reference,executors.simulate(path,compiled,self.root/"seed"))
        # All flows using their own line rate oversubscribe at least one shared port.
        bad="struct Policy { void decide(const Snapshot& s, Decision& d) { " \
            "for(auto& g:d.grants) g.rate=s.capacity; } };"
        with self.assertRaisesRegex(RuntimeError,"directed link capacity"):
            executors.simulate(path,cc.compile_policy(bad),self.root/"bad")
        with self.assertRaises(cc.Rejected):
            cc.compile_policy("struct Policy {};")
