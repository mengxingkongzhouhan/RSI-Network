"""Snapshot checks run before compiling or launching a simulation."""

import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from network_rsi.core import save
from network_rsi.core.specs import experiment_to_dict, load_experiment, source
from network_rsi.scenarios.network import prepare_network
from replay.runner import DEFAULT_EXPERIMENT, restore


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.run_dir = self.root / "moved"
        spec = load_experiment(DEFAULT_EXPERIMENT)
        manifest = prepare_network(spec.base, self.run_dir, network=spec.network)
        save(self.run_dir / "manifest.json", manifest)
        config = experiment_to_dict(spec)
        config["base"] = "unavailable"
        save(self.run_dir / "experiment.json", config)
        self.code = source(spec.initial, spec.task, spec.base)
        fixed = source(spec.fixed, spec.fixed_task, spec.base)
        (self.run_dir / "frozen.cc").write_bytes(self.code.encode())
        (self.run_dir / "fixed.cc").write_bytes(fixed.encode())
        save(
            self.run_dir / "programs.json",
            dict(
                fixed=sha256(fixed.encode()).hexdigest(),
                frozen=sha256(self.code.encode()).hexdigest(),
            ),
        )
        self.enterContext(patch("replay.runner.check_ub"))

    def test_moved_run_uses_only_snapshot(self):
        sim, code = restore(self.run_dir, self.root / "out")
        self.assertEqual(code, self.code)
        self.assertEqual(
            (sim.folder / "fixed.cc").read_bytes(),
            (self.run_dir / "fixed.cc").read_bytes(),
        )

    def test_changed_traffic_or_plugin_is_rejected(self):
        for name in ("frozen.cc", "fixed.cc", "inputs/incast/traffic.csv"):
            with self.subTest(name=name):
                path = self.run_dir / name
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                with self.assertRaises(ValueError):
                    restore(self.run_dir, self.root / "out")
                path.write_bytes(original)
