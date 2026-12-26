import csv
import os
from pathlib import Path
import tempfile
import unittest

import yaml

from network_rsi import algorithms, controller, evolution, executors, moe, registry, runtime_lb
from network_rsi.core import InvalidCandidate, read
from network_rsi.simulator import engine, VM


class RuntimeRoutingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.task = "lb.global.v1"
        self.profile = evolution.PROFILES[self.task]

    def test_whole_program_and_native_diff(self):
        config = registry.defaults(self.task, 2)
        self.assertEqual(config["algorithm"], dict(initial="two_choice", baseline="random_l1"))
        for diff in (False, True):
            evolution.configure(self.root, 2, "offline", self.profile, 3, 5, diff)
            cfg = yaml.safe_load((self.root / "config.yaml").read_text())
            self.assertEqual(cfg["language"], "cpp")
            self.assertEqual(cfg["diff_based_evolution"], diff)
            self.assertEqual(cfg["database"]["num_islands"], 3)
            prompt = cfg["prompt"]["system_message"]
            self.assertEqual("SEARCH/REPLACE" in prompt, diff)
            self.assertIn("void route", prompt)
            self.assertNotIn("weight_a", prompt)
        for source in [evolution.offline_router(i) for i in range(3)]:
            self.assertEqual(algorithms.RUNTIME_LB.parse(source).payload, source)
        with self.assertRaises(InvalidCandidate):
            algorithms.RUNTIME_LB.parse("def weight_a(): return 0.5")

    def test_decode_directions_and_direct_bypass(self):
        rows = [
            (0, "dispatch", 3, 80, 7, 3, 24576),
            (0, "dispatch", 3, 2, -1, 1, 8192),
            (0, "combine", 80, 3, 7, 3, 24576),
        ]
        actual, audit = runtime_lb.decode(rows, {"routes": "45", "route_calls": 2})
        self.assertEqual([r[4] for r in actual], [4, -1, 5])
        self.assertEqual(audit["asymmetric"], 1)
        for invalid in ("88", "5", "01X", ""):
            with self.assertRaises(ValueError):
                runtime_lb.decode(rows, {"routes": invalid, "route_calls": 2})

    @unittest.skipUnless(os.getenv("TEST_NS3") == "1" and engine() == VM, "requires isolated ns-3")
    def test_runtime_state_and_illegal_route(self):
        spec = read(moe.DEFAULT)
        first = spec.pop("cases")[0]
        case = dict(spec, **first)
        case.update(releases_ns=[0, 1], tokens_per_rank=2)
        path = self.root / case["name"]
        moe.generate(path, case)
        source = """
struct Policy {
    int dispatch=0;
    void route(const State& s, const std::vector<Demand>& flows, std::vector<int>& out) {
        int sum=0;
        for(const auto& row:s.up) for(int n:row) sum+=n;
        if (s.phase==0 && (s.batch!=dispatch++ || (s.batch==1 && !sum))) return;
        for (size_t i=0;i<flows.size();++i)
            out[i]=s.phase ? (flows[i].forward+1)%8 : s.batch;
    }
};"""
        rows, _ = executors.route_runtime(source, [path], self.root / "ok")
        audit = rows[0]["routing"]
        self.assertGreater(audit["calls"], 2)
        self.assertEqual(audit["pairs"], audit["asymmetric"])
        with (self.root / "ok" / path.name / "timed_flows.csv").open() as f:
            for row in csv.DictReader(f):
                if row["via_l1"] != "-1":
                    self.assertEqual(
                        int(row["via_l1"]), int(row["batch"]) + (row["phase"] == "combine")
                    )
        with self.assertRaisesRegex(InvalidCandidate, "invalid L1 route"):
            executors.route_runtime(
                source.replace(" : s.batch;", " : 8;"), [path], self.root / "bad"
            )

    @unittest.skipUnless(os.getenv("TEST_NS3") == "1" and engine() == VM, "requires isolated ns-3")
    def test_legacy_replay_compatibility(self):
        spec = read(moe.DEFAULT)
        c = spec.pop("cases")[0]
        path = self.root / c["name"]
        moe.generate(path, {**spec, **c, "releases_ns": [0, 500], "tokens_per_rank": 3})
        old = controller.NS3.parent / "experiments" / "reference"
        for py, cpp in (
            ("balance.py", "lb-legacy.cpp"),
            ("balance_ep128.py", "lb-weight-winner.cpp"),
        ):
            tree = algorithms.balance((old / py).read_text()).payload
            before, _ = executors.route_moe(tree, [path], self.root / "python")
            after, _ = executors.route_runtime(
                (controller.NS3 / "examples" / cpp).read_text(), [path], self.root / "runtime"
            )
            self.assertEqual(before[0]["elapsed_ns"], after[0]["elapsed_ns"])
            trace = Path(path.name) / "timed_flows.csv"
            self.assertEqual(
                (self.root / "python" / trace).read_bytes(),
                (self.root / "runtime" / trace).read_bytes(),
            )
