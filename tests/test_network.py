"""Shared topology, workloads, plugin deployment and policy-independent scores."""

import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from network_rsi import native
from network_rsi.core import read
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import (
    experiment_from_dict,
    experiment_to_dict,
    get_task,
    parse_experiment,
    source,
)
from network_rsi.evaluation.objectives import ub_composite
from network_rsi.evolution.runner import evolve
from network_rsi.executors import ub
from network_rsi.executors.ub import UbPlugins
from network_rsi.scenarios.network import prepare_network
from replay.runner import replay

EXAMPLE = ROOT / "experiments/network.yaml"


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = yaml.safe_load(EXAMPLE.read_text(encoding="utf8"))
        self.network = self.config["network"]

    def prepare(self, name="snapshot"):
        spec = parse_experiment(self.config, EXAMPLE.parent)
        self.assertEqual(experiment_from_dict(experiment_to_dict(spec)), spec)
        folder = self.root / name
        manifest = prepare_network(spec.base, folder, network=spec.network)
        return spec, manifest, folder / "inputs/parallel"

    def test_example_references_independent_files_for_both_splits(self):
        _, _, folder = self.prepare()
        for options in [self.network, *self.network["cases"]]:
            for key in ("topology", "traffic"):
                if key in options:
                    self.assertIsInstance(options[key], str)
                    self.assertTrue((EXAMPLE.parent / options[key]).is_file())
        other = folder.parent / "incast"
        self.assertEqual(
            (folder / "topology.csv").read_bytes(),
            (other / "topology.csv").read_bytes(),
        )
        for case, destinations in ((folder, ["2", "3"]), (other, ["2", "2"])):
            with (case / "traffic.csv").open() as stream:
                self.assertEqual(
                    [row["destNode"] for row in csv.DictReader(stream)], destinations
                )

    def test_switch_task_preserves_every_input_and_changes_only_active_policy(self):
        lb, a, folder = self.prepare("lb")
        self.config["task"] = "congestion_control"
        cc, b, _ = self.prepare("cc")
        self.assertEqual(a, b)
        self.assertEqual(
            (lb.initial, lb.fixed, lb.baseline), ("least_queue", "dcqcn_early", "ecmp")
        )
        self.assertEqual(
            (cc.initial, cc.fixed, cc.baseline), ("dcqcn_early", "least_queue", "dcqcn")
        )
        with (folder / "routing_table.csv").open() as stream:
            routes = {(r["nodeId"], r["dstNodeId"]): r for r in csv.DictReader(stream)}
        self.assertEqual(routes["4", "2"]["outPorts"], "2 3")
        self.assertEqual(routes["4", "2"]["metrics"], "3 3")
        self.assertNotIn(b"\r", (folder / "network_attribute.txt").read_bytes())
        for spec in (cc, lb):
            profile = get_task(spec.task)
            initial = source(spec.initial, spec.task, self.root)
            self.assertNotEqual(profile.offline_generator(initial)(0), initial)

    def test_swap_independent_files_and_rebuild_channels(self):
        self.network["topology"] = str(
            ROOT / "network_rsi/scenarios/ub_cases/dcqcn_incast4"
        )
        flow = self.root / "flows.csv"
        self.network["traffic"] = str(flow)
        flow.write_bytes(
            b"taskId,sourceNode,destNode,dataSize(Byte),opType,priority,delay,phaseId,dependOnPhases\r\n"
            b"5,2,3,12000,URMA_WRITE,7,0ns,0,\r\n"
        )
        _, _, folder = self.prepare()
        self.assertEqual(
            (folder / "transport_channel.csv").read_text().splitlines()[1],
            "2,0,0,3,0,0,7,2",
        )
        flow.write_bytes(b"changed")
        self.assertIn("12000", (folder / "traffic.csv").read_text())
        self.assertNotIn(b"\r", (folder / "traffic.csv").read_bytes())

    def test_external_yaml_and_parallel_links(self):
        (self.root / "links.yaml").write_text(
            "hosts: 4\nlinks: [[0,4],[1,4],[2,5],[3,5],[4,5],[4,5]]\nbandwidth: 100Gbps\n"
        )
        self.network["topology"] = str(self.root / "links.yaml")
        _, _, folder = self.prepare()
        self.assertIn("4,2,0,2 3,2 2", (folder / "routing_table.csv").read_text())
        self.assertIn(
            '::LineRate "100Gbps"', (folder / "network_attribute.txt").read_text()
        )

    def test_invalid_compositions_fail_before_simulation(self):
        self.network["traffic"] = [{"src": 0, "dst": 2, "bytes": 100}]
        with self.assertRaisesRegex(ValueError, "existing traffic CSV"):
            self.prepare("inline")
        traffic = self.root / "bad.csv"
        traffic.write_text(
            "taskId,sourceNode,destNode,dataSize(Byte),priority,delay\n0,0,5,500,7,0ns\n"
        )
        self.network["traffic"] = str(traffic)
        with self.assertRaisesRegex(ValueError, "unreachable"):
            self.prepare("invalid")
        links = self.root / "links.yaml"
        links.write_text("hosts: 4\nlinks: [[0,4],[1,4],[2,5],[3,5]]\n")
        self.network["topology"] = str(links)
        with self.assertRaisesRegex(ValueError, "disconnected"):
            self.prepare("disconnected")
        self.network["cases"][1]["seed"] = 1
        with self.assertRaisesRegex(ValueError, "disjoint"):
            self.prepare("seeds")
        for metrics in ([], ["typo"], {"fairness": 0}, {"mean_fct": float("nan")}):
            self.config["evaluation"]["metrics"] = metrics
            with self.assertRaises(ValueError):
                parse_experiment(self.config, self.root)

    def test_weighted_directions_and_raw_measurements(self):
        def row(t, queue):
            tasks = [
                dict(task_id=i, payload_bytes=100, start_ps=0, finish_ps=d * 1000)
                for i, d in enumerate([t, t * 2])
            ]
            return dict(
                name="test",
                seed=1,
                completed=2,
                total_tasks=2,
                tasks=tasks,
                mean_ns=t * 1.5,
                max_ns=t * 2,
                sampled_queue_bytes=queue,
            )

        metrics = dict(
            mean_fct=1, max_fct=1, p99_fct=1, throughput=1, fairness=2, queue_bytes=2
        )
        score = ub_composite([row(10, 0)], [row(20, 3)], metrics=metrics)
        self.assertAlmostEqual(score["metrics"]["combined_score"], 2)
        raw = score["observations"][0]["measurements"]
        self.assertEqual(raw["throughput"], 80)
        self.assertEqual(raw["p99_fct"], 20)
        self.assertAlmostEqual(raw["fairness"], 0.9)
        bad = row(10, 0)
        bad["tasks"][0]["payload_bytes"] += 1
        with self.assertRaisesRegex(ValueError, "unpaired"):
            ub_composite([bad], [row(20, 3)], metrics=metrics)

    def test_native_and_guest_load_both_plugins_and_require_hook(self):
        _, _, folder = self.prepare()
        case = dict(path=folder, seed=1, name="parallel")
        plugins = UbPlugins(b"cc-bin", b"lb-bin")
        marker = "RSI_LB 120 20 4500\n"

        def execute(name, args, cwd, *, plugin, lb_plugin, rejected):
            self.assertEqual(plugin.read_bytes(), plugins.cc)
            self.assertEqual(lb_plugin.read_bytes(), plugins.lb)
            (cwd / "runlog").mkdir()
            (cwd / "runlog/TaskTrace_node_0.csv").write_text(
                "time_ps,event,task_id\n0,WQE Starts,0\n1000,WQE Completes,0\n"
                "0,WQE Starts,1\n2000,WQE Completes,1\n"
            )
            return marker

        with (
            patch.object(native, "ENABLED", True),
            patch.object(native, "WORK", self.root),
            patch.object(native, "execute", execute),
        ):
            row, _ = ub._run_case(case, plugins)
        self.assertEqual(row["multipath_calls"], 20)
        self.assertEqual(row["sampled_queue_bytes"], 4500)
        image = self.root / "image"
        image.touch()
        out = "RSI_UB_EXIT=0\nRSI_TASK 0 0 1000\nRSI_TASK 1 0 2000\nRSI_UB_DONE\n"
        with (
            patch.object(native, "ENABLED", False),
            patch.object(ub, "GUEST_IMAGE", image),
            patch.object(ub, "boot_text", return_value=(0, marker + out, b"")) as boot,
        ):
            self.assertEqual(ub._run_case(case, plugins)[0], row)
            data = boot.call_args.args[0]
            for value in (
                b"RSI_UB_LB_PLUGIN=/lb.so",
                b"RSI_UB_CC_PLUGIN=/policy.so",
                b"lb-bin",
                b"cc-bin",
            ):
                self.assertIn(value, data)
            boot.return_value = (0, out, b"")
            with self.assertRaisesRegex(RuntimeError, "Rebuild"):
                ub._run_case(case, plugins)

    @unittest.skipUnless(
        os.getenv("TEST_NS3") == "1" and os.getenv("TEST_ADRS") == "1",
        "requires ns-3-UB and ADRS",
    )
    def test_evolution_and_replay_for_each_role(self):
        manifests = []
        for task in ("congestion_control", "load_balancing"):
            self.config["task"] = task
            spec = parse_experiment(self.config, EXAMPLE.parent)
            root, scores = evolve(spec, output=self.root / "runs")
            self.assertEqual(read(root / "search.json")["responses"], 1)
            self.assertIn("winner", scores["validation"])
            self.assertEqual(
                (root / "fixed.cc").read_text(),
                source(spec.fixed, spec.fixed_task, spec.base),
            )
            manifests.append(read(root / "manifest.json"))
            restored, summary = replay(run=root, output=self.root / "replays")
            self.assertEqual(read(restored / "manifest.json"), manifests[-1])
            for split, data in summary.items():
                self.assertEqual(data, scores["measurements"][split]["winner"])
            self.assertGreater(
                read(restored / "observations.json")["development"][0][
                    "multipath_calls"
                ],
                0,
            )
        self.assertEqual(*manifests)
