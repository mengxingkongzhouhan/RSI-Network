import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from network_rsi.scenarios import topology


class TopologyTests(unittest.TestCase):
    def test_reject_incorrect_wiring_or_incomplete_probe(self):
        # Reference adjacency by node pair, independent of link installation order.
        peers = [[j for j in range(136) if i != j and
                  ((i < 128 and j < 128 and i // 8 == j // 8) or (i < 128) != (j < 128))]
                 for i in range(136)]
        raw = dict(port_bps=400_000_000_000, peers=peers, sent=1920, rx=1920, transmissions=2944)
        self.assertEqual(topology.validate(raw)["physical_links"], 1472)
        for bad in (dict(rx=1919), dict(transmissions=2943), dict(port_bps=400_000_000)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                topology.validate({**raw, **bad})
        for node, port, wrong in ((0, 0, 0), (7, 2, 8), (127, 14, 134), (128, 0, 129)):
            with self.subTest(node=node), self.assertRaises(ValueError):
                row = peers[node].copy()
                row[port] = wrong
                topology.validate({**raw, "peers": peers[:node] + [row] + peers[node+1:]})

    @unittest.skipUnless(os.getenv("TEST_NS3") == "1", "set TEST_NS3=1 for integration")
    def test_ns3_port_coverage(self):
        with TemporaryDirectory() as td:
            folder = Path(td)
            topology.export(folder)
            result = json.loads((folder / "topology.json").read_text())
            self.assertEqual(result["summary"]["mesh_links"], 448)
            self.assertEqual(result["summary"]["interlayer_links"], 1024)
            self.assertEqual(result["peers"][0], [*range(1, 8), *range(128, 136)])
            self.assertEqual(result["peers"][135], list(range(128)))
            self.assertNotIn("/*PORT_MAP*/", (folder / "topology.html").read_text(encoding="utf8"))
            with (folder / "links.csv").open(encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                next(reader)
                rows = list(reader)
            self.assertEqual(len(rows), 1472)
            self.assertIn(["L0-127", "14", "L1-7", "127", "400"], rows)
            endpoints = set()
            for a, pa, b, pb, rate in rows:
                self.assertEqual(rate, "400")
                endpoints.update([(a, pa), (b, pb)])
            self.assertEqual(len(endpoints), 2944)
