import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from network_rsi import moe, moe_evaluator as ev, moe_search, whole_evaluator as whole
from network_rsi import whole_policy as cc, feedback
from network_rsi.core.paths import ALGORITHM_DIR
from network_rsi.simulator import engine, VM


class WholePolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, RSI_RUN=str(self.root), RSI_TASK="whole"))
        self.source = self.root/"policy.cpp"

    def test_complete_parent_and_alternative_programs(self):
        programs = [cc.seed(), *(moe_search.offline_controller(i) for i in range(3))]
        for source in programs:
            cc.check_source(source)
        self.assertEqual(len(set(map(whole.structure,programs))), 4)
        self.assertIn("class Allocator", programs[0])
        self.assertNotIn("Allocator",programs[1])
        self.assertIn("struct Policy",whole.PROMPT)
        self.assertNotIn("iacc_params",whole.PROMPT)

    def test_no_host_includes_or_python(self):
        for invalid in ("#include <cstdio>", "%:include <x>", "asm(0)", "__asm__",
                        "_Pragma(0)", "\\", "??=", "import foo;"):
            with self.subTest(invalid=invalid), self.assertRaises(cc.Rejected):
                cc.check_source(invalid+"\nstruct Policy {};")
        with self.assertRaises(cc.Rejected):
            cc.check_source("def iacc_params(): return (1,1,1,1,1,1)")

    def test_three_island_profile(self):
        import yaml
        def config(enabled):
            moe_search.save_config(self.root, 50, "deepseek-flash", True, three_islands=enabled)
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
        self.assertEqual(multi["prompt"]["system_message"], whole.PROMPT)

    def test_rejection_feedback_and_recovery(self):
        (self.root/"moe.json").write_bytes(moe.DEFAULT.read_bytes())
        row = dict(name="demo",seed=101,packets=2,payload_bytes=16384,flows=2,mean_ns=500)
        with patch.object(cc,"compile_policy",return_value=b"exe") as build, \
             patch.object(ev,"measure",return_value=[row]) as run:
            self.source.write_text(cc.seed(),encoding="utf8")
            self.assertTrue(whole.evaluate(self.source)["valid"])
            self.source.write_text("// test\n"+cc.seed().replace("40e-6","4.1e-6"),encoding="utf8")
            self.assertFalse(whole.evaluate(self.source)["valid"])
            self.assertIn("constants-only",feedback.latest_feedback())
            build.assert_called_once()
            self.source.write_text(moe_search.offline_controller(0),encoding="utf8")
            build.side_effect=cc.Rejected("C++ build failed: bad line")
            self.assertFalse(whole.evaluate(self.source)["valid"])
            self.assertIn("bad line",feedback.latest_feedback())
            build.side_effect=None
            self.assertTrue(whole.evaluate(self.source)["valid"])
            self.assertEqual(run.call_count,2)
            self.assertFalse(set(run.call_args.args[0]).intersection(ev.cases(self.root,"validation")))

    @unittest.skipUnless(os.getenv("TEST_NS3")=="1" and engine()==VM,"requires isolated ns-3")
    def test_seed_equivalence_and_invalid_controller(self):
        spec=json.loads(moe.DEFAULT.read_text())
        case=spec.pop("cases")[0]
        path=self.root/case["name"]
        moe.generate(path,{**spec,**case,"tokens_per_rank":2,"releases_ns":[0,200]})
        builtin=ev.parse((ALGORITHM_DIR / "iacc_seed.py").read_text())
        reference=ev.simulate(path,builtin,self.root/"ref")
        self.assertEqual(reference,ev.simulate(path,cc.compile_policy(cc.seed()),self.root/"seed"))
        # All flows using their own line rate oversubscribe at least one shared port.
        bad="struct Policy { void decide(const Snapshot& s, Decision& d) { " \
            "for(auto& g:d.grants) g.rate=s.capacity; } };"
        with self.assertRaisesRegex(RuntimeError,"directed link capacity"):
            ev.simulate(path,cc.compile_policy(bad),self.root/"bad")
        with self.assertRaises(cc.Rejected):
            cc.compile_policy("struct Policy {};")
