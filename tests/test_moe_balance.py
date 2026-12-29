from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from network_rsi import algorithms
from network_rsi.core import registry
from network_rsi.executors import moe_balance
from network_rsi.scenarios import moe
from network_rsi.core import InvalidCandidate, read
from network_rsi.core.paths import ALGORITHM_DIR


class FabricBalanceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "input"
        config = read(moe.DEFAULT)
        first = config.pop("cases")[0]
        self.case = {**config, **first, "tokens_per_rank": 2, "releases_ns": [0, 500]}
        moe.generate(self.path, self.case)
        self.src = registry.source("trace_random", "lb.ep128.v1", self.root)

    def route(self, formula):
        return registry.ALGORITHMS["lb.ep128.v1"].parse(
            self.src.replace("return 1.0", "return " + formula)
        ).payload

    def test_baseline_is_byte_identical_and_inputs_are_immutable(self):
        original = (self.path / "flows.csv").read_bytes()
        target, stats = moe_balance.prepare(self.route("1.0"), self.path, self.root / "baseline")
        self.assertEqual(stats["rerouted"], 0)
        self.assertEqual(original, (target / "flows.csv").read_bytes())
        self.assertEqual(moe.load_trace(self.path), moe.load_trace(target))
        self.assertEqual(original, (self.path / "flows.csv").read_bytes())

    def test_alternate_is_distinct_and_symmetric_with_direct_paths_unchanged(self):
        target, stats = moe_balance.prepare(self.route("0.0"), self.path, self.root / "b")
        _, before, _, base, _ = moe.load_trace(self.path)
        _, after, _, routed, _ = moe.load_trace(target)
        self.assertEqual(base, routed)
        self.assertEqual(stats["rerouted"], stats["dispatch_cross_flows"])
        self.assertEqual(sum(stats["l1_dispatch_packets"]), base["cross_assignments"])
        self.assertTrue(all(stats["l1_dispatch_packets"]))
        for a, b in zip(before, after, strict=True):
            self.assertEqual(a[:4] + a[5:], b[:4] + b[5:])
            if a[4] == -1:
                self.assertEqual(a, b)
            else:
                self.assertNotEqual(a[4], b[4])
        for d, c in zip(after[::2], after[1::2], strict=True):
            self.assertEqual(d[4], c[4])

    def test_load_is_on_both_directed_links_and_resets_each_batch(self):
        # Select A exactly when its two directed links have not yet been reserved.
        tree = self.route("max(0, 1 - bg_a)")
        rows = [
            (b, "dispatch", s, d, 0, 1, 8192)
            for b, s, d in [(0, 0, 32), (0, 1, 32), (0, 0, 33), (1, 0, 32)]
        ]
        chosen = [r[4] for r in moe_balance.place(tree, self.case, rows)[0]]
        self.assertEqual([p == 0 for p in chosen], [True, False, False, True])

    def test_old_weight_can_run_and_invalid_probability_is_rejected(self):
        rows = list(moe.read_csv(self.path / "flows.csv", moe.FLOWS))
        src = (ALGORITHM_DIR / "balance.py").read_text()
        tree = registry.ALGORITHMS["lb.ep128.v1"].parse(src).payload
        first = list(moe_balance.place(tree, self.case, rows)[0])
        self.assertEqual(first, list(moe_balance.place(tree, self.case, rows)[0]))
        self.assertNotEqual(first, rows)
        with self.assertRaises(InvalidCandidate):
            moe_balance.place(self.route("1.1"), self.case, rows)
