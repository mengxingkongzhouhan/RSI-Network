import json
import os
import unittest
from network_rsi.algorithms import policy
from network_rsi.evaluation import metrics
from network_rsi.evolution.offline import example
from network_rsi.executors import simulator, two_path
from network_rsi.core.paths import ALGORITHM_DIR

CODE = (ALGORITHM_DIR / "initial_program.py").read_text()
SPEC = json.loads(two_path.SCENARIOS.read_text())
CASE = SPEC["development"]["cases"][0]


class PolicyTests(unittest.TestCase):
    def test_examples(self):
        self.assertEqual(policy.weight(CODE, CASE), .5)
        self.assertAlmostEqual(policy.weight(example(1), CASE), 30/110)
        self.assertAlmostEqual(policy.weight(example(2), CASE), 45/190)

    def test_reject(self):
        for expr in ("1.1","-1","1/0","True","2**5","__import__('os')","bg_a.real","1e999"):
            with self.subTest(expr=expr), self.assertRaises((ValueError,ArithmeticError)):
                policy.weight(CODE.replace("0.5",expr), CASE)
        with self.assertRaises(ValueError):
            policy.weight("import sys\n"+CODE, CASE)

    def test_no_leakage(self):
        self.assertTrue(set(SPEC["development"]["seeds"]).isdisjoint(SPEC["validation"]["seeds"]))
        a,b=[{c["name"] for c in SPEC[k]["cases"]} for k in ("development","validation")]
        self.assertTrue(a.isdisjoint(b))

    def test_score(self):
        raw=dict(sent=10,rx=10,flow_rx=[5,5],background_sent=0,background_rx=0,
                 p99_ns=1000000,queue_drops=0,window_ns=1000000,packet_bytes=1200)
        m=metrics.metrics(raw)
        self.assertEqual(m["goodput_mbps"],96)
        self.assertAlmostEqual(m["combined_score"],.875)
        with self.assertRaises(ValueError):
            metrics.metrics({**raw,"rx":9})

    @unittest.skipUnless(os.getenv("TEST_NS3")=="1","set TEST_NS3=1 for integration")
    def test_real_ns3(self):
        jobs=[(CASE,17,w) for w in [0,1,.5,.5,30/110]]
        b,a,base,replay,adapt=simulator.simulate_batch(jobs)
        self.assertEqual(b["flows_a"],0)
        self.assertEqual(a["flows_a"],CASE["flows"])
        self.assertEqual(base,replay)
        self.assertEqual(1,len({r["sent"] for r in (a,b,base,adapt)}))
        self.assertLess(metrics.metrics(adapt)["loss"],metrics.metrics(base)["loss"])


if __name__ == "__main__":
    unittest.main()
