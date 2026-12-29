import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from network_rsi import moe, moe_evaluator as ev
from network_rsi.core.paths import ALGORITHM_DIR, SCENARIO_DIR
from network_rsi.feedback import latest_feedback


class MoeEvolutionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.seed = (ALGORITHM_DIR / "iacc_seed.py").read_text(encoding="utf8")

    def test_seed_and_bounds(self):
        defaults = json.loads((SCENARIO_DIR / "iacc.json").read_text())["parameters"]
        self.assertEqual(ev.parse(self.seed), tuple(round(defaults[k]*1000) for k in ev.NAMES))
        for expr in ("(1,1,.01,.1,0,.2)", "(32,32,1,1,100,100)"):
            self.assertEqual(len(ev.parse("def iacc_params(): return "+expr)), 6)
        for expr in ("(True,1,1,1,1,1)", "(1,2,3)", "(1,1,0,1,0,1)", "(1,1,1,1,1,.1)",
                     "(1,1,1,1,1,1+1)", "(1,1,1,1,1,eval('1'))", "(1,1,1,1,1,1e309)"):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                ev.parse("def iacc_params(): return "+expr)
        with self.assertRaises(ValueError):
            ev.parse("import os\n"+self.seed)

    def test_paired_geometric_score(self):
        a = dict(name="a", seed=101, packets=10, payload_bytes=81920, flows=8, mean_ns=4)
        b = dict(a, name="b", seed=102, mean_ns=1000)
        rows = [dict(a, mean_ns=2), dict(b, mean_ns=2000)]
        self.assertAlmostEqual(ev.scores(rows, [a,b])["combined_score"], 1)
        with self.assertRaises(ValueError):
            ev.scores(rows, [a,dict(b, seed=103)])

    def test_duplicate_and_development_only(self):
        (self.root / "moe.json").write_bytes(moe.DEFAULT.read_bytes())
        policy = self.root / "candidate.py"
        policy.write_text(self.seed, encoding="utf8")
        with patch.dict(os.environ, RSI_RUN=str(self.root), RSI_TASK="moe"):
            rows = [dict(name=p.name, seed=i, packets=2, payload_bytes=16384, flows=2, mean_ns=1000)
                    for i,p in enumerate(ev.cases(self.root,"development"))]
            with patch.object(ev, "measure", return_value=rows) as measure:
                ev.evaluate(policy)
                policy.write_text(self.seed.replace("3.0,", "3.00001,"), encoding="utf8")
                ev.evaluate(policy)
                measure.assert_called_once()
                paths = measure.call_args.args[0]
                self.assertEqual(len(paths), 4)
                self.assertFalse(set(paths).intersection(ev.cases(self.root,"validation")))
                self.assertIn("Duplicate IACC", latest_feedback())

    @unittest.skipUnless(os.getenv("TEST_NS3") == "1", "set TEST_NS3=1 for integration")
    def test_two_hop_feedback(self):
        config = json.loads(moe.DEFAULT.read_text(encoding="utf8"))
        first = config.pop("cases")[0]
        path = self.root / first["name"]
        moe.generate(path, dict(config, **first) | {"tokens_per_rank": 2, "releases_ns": [0,200]})
        _, flows, _, _, _ = moe.load_trace(path)
        row = ev.simulate(path, ev.parse(self.seed), self.root/"first")
        self.assertEqual(row, ev.simulate(path, ev.parse(self.seed), self.root/"repeat"))
        self.assertEqual(row["acks"], row["packets"])
        self.assertEqual(row["two_hop_qps"], sum(f[4] != -1 for f in flows))
        self.assertGreater(row["two_hop_qps"], 0)
        self.assertLess(row["two_hop_qps"], row["qps"])
        self.assertGreater(row["samples"], 0)
        self.assertGreater(row["refreshes"], 1)
