import copy
import json
import os
import unittest

from network_rsi import iacc
from network_rsi.guest import run_guest

SPEC = json.loads(iacc.DEFAULT.read_text(encoding="utf8"))
CASE = SPEC["cases"][0]


class IaccTests(unittest.TestCase):
    def test_wait_uses_last_required_input_and_compute_readiness(self):
        raw = dict(sent=100, rx=100, acks=100, first_targets_mbps=[72, 24],
                   finish_us={"0": 8000, "1": 10000})
        result = iacc.metrics(CASE, raw)
        self.assertEqual(result["mean_wait_us"], 4000)
        self.assertEqual(result["last_start_us"], 12000)
        for broken in (dict(rx=99), dict(acks=99), dict(finish_us={"0": 8000}),
                       dict(first_targets_mbps=[72, 30]), dict(first_targets_mbps=[72])):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                iacc.metrics(CASE, {**raw, **broken})

    def test_bad_specs_never_run(self):
        for key, val in [("rho", 0), ("alpha", .5), ("beta", True), ("eta", float("nan"))]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                iacc.job(CASE, {**SPEC["parameters"], key: val}, True)
        case = copy.deepcopy(CASE)
        case["consumers"][0]["inputs"][0]["link"] = 2
        with self.assertRaises(ValueError):
            iacc.job(case, SPEC["parameters"], True)
        args = iacc.job(CASE, SPEC["parameters"], True)
        for bad in (args[:-1], ["other", *args[1:]], [*args[:-1], "1;echo"]):
            with self.assertRaises(ValueError):
                run_guest([bad])

    @unittest.skipUnless(os.getenv("TEST_NS3") == "1", "set TEST_NS3=1 for integration")
    def test_paired_ns3(self):
        rows = iacc.experiment(SPEC)["observations"]
        self.assertEqual(len(rows), 8)
        for equal, aware in zip(rows[::2], rows[1::2]):
            self.assertEqual(equal["case"], aware["case"])
            self.assertEqual(equal["raw"]["sent"], aware["raw"]["sent"])
            self.assertGreater(aware["raw"]["samples"], 0)
            self.assertGreater(aware["raw"]["refreshes"], 1)
        equal, aware = rows[:2]
        self.assertEqual(equal["raw"]["first_targets_mbps"], [48, 48])
        self.assertEqual(aware["raw"]["first_targets_mbps"], [72, 24])
        self.assertLess(aware["raw"]["min_budget_mbps"][0], 96)
        self.assertEqual(aware["raw"]["min_budget_mbps"][1], 96)
        self.assertLess(aware["consumers"][0]["wait_us"], equal["consumers"][0]["wait_us"])
        for r in [equal, aware]:
            self.assertEqual(r["consumers"][1]["start_us"], 12000)
        # Donor retains rho * 24. One winner gets priority on BOTH links.
        self.assertEqual(rows[3]["raw"]["first_targets_mbps"], [91.2, 4.8])
        self.assertEqual(rows[5]["raw"]["first_targets_mbps"], [72, 108, 24, 36])
        self.assertLess(rows[5]["raw"]["refreshes"], rows[5]["raw"]["acks"])
        # Freeze the capped QP, distribute the remaining 64 at a 2:1 ratio.
        x, y, z = rows[7]["raw"]["first_targets_mbps"]
        self.assertEqual(x, 32)
        self.assertAlmostEqual(y + z, 64)
        self.assertAlmostEqual(y / z, 2)
