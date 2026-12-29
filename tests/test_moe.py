import csv
import json
import os
from pathlib import Path
import tempfile
import unittest

from network_rsi.scenarios import moe
from network_rsi.executors.guest import run_guest


class MoeTests(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(work) / "test"
        config = json.loads(moe.DEFAULT.read_text(encoding="utf8"))
        first = config.pop("cases")[0]
        self.case = {**config, **first, "tokens_per_rank": 2, "releases_ns": [0, 200]}

    def test_seed_and_assignments(self):
        moe.generate(self.folder, self.case)
        copy = self.folder.parent / "copy"
        moe.generate(copy, self.case)
        for f in self.folder.iterdir():
            self.assertEqual(f.read_bytes(), (copy / f.name).read_bytes())
        _, flows, _, row, _ = moe.load_trace(self.folder)
        self.assertEqual(row["tokens"], 512)
        self.assertEqual(row["local_assignments"] + row["direct_assignments"] +
                         row["cross_assignments"], 1024)
        self.assertEqual(sum(f[-1] for f in flows), row["payload_bytes"])
        self.assertEqual({f[4] for f in flows}, set(range(-1, 8)))
        for d, c in zip(flows[::2], flows[1::2]):
            b, _, s, e, via, n, payload = d
            self.assertEqual(c, (b, "combine", e, s, via, n, payload))
            self.assertNotEqual(s, e)
            self.assertEqual(via == -1, s // 8 == e // 8)
            self.assertEqual(payload, n * 8192)

    def test_routing_and_splits(self):
        self.assertTrue(all(a != z and s//8 == a//8 == z//8 for _, s, _, a, z in
                            moe.route(dict(self.case, routing="local", bias=1))))
        self.assertTrue(all(a % 16 == z % 16 == b*8 for b, _, _, a, z in
                            moe.route(dict(self.case, routing="rotating", bias=1))))
        cases = json.loads(moe.DEFAULT.read_text())["cases"]
        dev, val = [{c["seed"] for c in cases if c["split"] == part}
                    for part in ("development", "validation")]
        self.assertTrue(dev and val and dev.isdisjoint(val))

    def test_corrupt_trace_rejected_before_guest(self):
        moe.generate(self.folder, self.case)
        for file in ("routes.csv", "flows.csv", "experts.csv"):
            f = self.folder / file
            original = f.read_bytes()
            f.write_bytes(original + original.splitlines(keepends=True)[1])
            with self.subTest(file=file), self.assertRaises(ValueError):
                moe.load_trace(self.folder)
            f.write_bytes(original)
        with self.assertRaises(ValueError):
            run_guest([["-2"]], moe_data=b"bad\n")

    @unittest.skipUnless(os.getenv("TEST_NS3") == "1", "set TEST_NS3=1 for integration")
    def test_dependency_replay(self):
        moe.generate(self.folder, dict(self.case, routing="hot", bias=1))
        out = self.folder.parent / "replayed"
        metrics = moe.replay(self.folder, out)
        self.assertEqual(metrics["packets"] * 8192, metrics["payload_bytes"])
        with (out / "expert_times.csv").open() as f:
            experts = {(int(e["batch"]), int(e["expert"])): e for e in csv.DictReader(f)}
        self.assertTrue(any(int(e["start_ns"]) > int(e["inputs_ready_ns"]) for e in experts.values()))
        with (out / "timed_flows.csv").open() as f:
            for flow in csv.DictReader(f):
                b, s = int(flow["batch"]), int(flow["src"])
                t = self.case["releases_ns"][b] if flow["phase"] == "dispatch" else int(experts[b, s]["done_ns"])
                self.assertEqual(int(flow["release_ns"]), t)
