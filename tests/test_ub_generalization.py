"""Check the actual workload snapshots and the model-facing DCQCN contract."""

import csv
import unittest
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from network_rsi.core import read
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import load_experiment
from network_rsi.evolution.model import ModelConfig
from network_rsi.evolution.search import configure
from network_rsi.scenarios.network import cases_ub, prepare_network


def rows(folder, name):
    with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class GeneralizationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.spec = spec = load_experiment(ROOT / "experiments/ub_dcqcn_evolve.yaml")
        prepare_network(spec.base, self.folder, network=spec.network)

    def test_validation_holds_out_topologies_and_traffic_across_seeds(self):
        seeds = defaultdict(set)
        dev = cases_ub(self.folder, "development")
        val = cases_ub(self.folder, "validation")
        self.assertTrue({c["seed"] for c in dev}.isdisjoint(c["seed"] for c in val))
        for case in dev + val:
            path = case["path"]
            traffic = rows(path, "traffic.csv")
            links = rows(path, "topology.csv")
            count = len({r["sourceNode"] for r in traffic})
            speeds = {r["bandwidth"] for r in links}
            self.assertEqual(len(speeds), 1)
            (rate,) = speeds
            attrs = (path / "network_attribute.txt").read_text()
            for key in ("UbDataRate", "LineRate", "InitialRate"):
                self.assertIn(f'::{key} "{rate}"', attrs)
            self.assertEqual(len(rows(path, "transport_channel.csv")), count)
            seeds[count, rate].add(case["seed"])
            if case in val:
                for original in dev:
                    for name in ("topology.csv", "traffic.csv"):
                        self.assertNotEqual(
                            rows(path, name), rows(original["path"], name)
                        )
        self.assertEqual(
            set(seeds),
            {
                (2, "40Gbps"),
                (4, "40Gbps"),
                (4, "100Gbps"),
                (8, "200Gbps"),
                (16, "400Gbps"),
            },
        )
        self.assertTrue(
            any(
                min(int(r["dataSize(Byte)"]) for r in rows(c["path"], "traffic.csv"))
                >= 10_000_000
                for c in val
            )
        )
        self.assertTrue(all(len(group) >= 2 for group in seeds.values()))
        self.assertTrue(
            any(
                len({r["dataSize(Byte)"] for r in rows(c["path"], "traffic.csv")}) > 1
                for c in val
            )
        )
        self.assertTrue(any(len(rows(c["path"], "node.csv")) > 2 for c in val))

    def test_model_sees_only_development_names_and_correct_factory_abi(self):
        snapshot = read(self.folder / "ub.json")
        for diff in (False, True):
            search = replace(self.spec.search, diff_based_evolution=diff)
            configure(
                self.folder,
                replace(self.spec, search=search),
                ModelConfig("test", "https://example.invalid"),
            )
            prompt = (self.folder / "prompt.txt").read_text(encoding="utf8")
            self.assertNotIn("int return ABI", prompt)
            self.assertIn(
                'extern "C" ns3::UbCongestionControl* rsi_create_cc(int nodeType)',
                prompt,
            )
            for case in snapshot["cases"]:
                self.assertEqual(case["name"] in prompt, case["split"] == "development")
