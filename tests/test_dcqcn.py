"""Contracts for full RDMA sender evolution and its congestion scenarios."""

from pathlib import Path
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from network_rsi import (
    algorithms,
    evaluation,
    evolution,
    scenarios,
)
from network_rsi.executors import qp_backend
from network_rsi.core import read
from network_rsi.core import registry
from network_rsi.core.paths import ALGORITHM_DIR, SCENARIO_DIR
from network_rsi.algorithms.whole_policy import compile_policy


class DcqcnTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.manifest = scenarios.prepare_incast(
            SCENARIO_DIR / "incast.json", self.root
        )
        self.seed = (ALGORITHM_DIR / "dcqcn.cpp").read_text(encoding="ascii")

    def test_workload_is_disjoint_and_frozen(self):
        paths = scenarios.incast_cases(self.root, "development")
        val = scenarios.incast_cases(self.root, "validation")
        self.assertEqual([p.name for p in paths], ["incast96", "incast64"])
        self.assertEqual([p.name for p in val], ["incast80", "incast112", "incast32"])
        self.assertEqual(len(self.manifest["sha256"]), 11)
        from tools.qp_incast import incast

        self.assertEqual((paths[0] / "moe.dat").read_bytes(), incast())
        case = read(paths[1] / "case.json")
        for key, value in [("senders", 121), ("via", 8), ("activations", 0)]:
            with self.assertRaises(ValueError):
                scenarios.incast_trace({**case, key: value})

    def test_scoring(self):
        def row(t, q):
            return [
                dict(
                    name="a",
                    seed=1,
                    packets=32,
                    payload_bytes=65536,
                    flows=2,
                    batches=1,
                    elapsed_ns=[t],
                    rdma=dict(peak_queue_bytes=q),
                )
            ]

        ref = row(100, 1600000)
        self.assertAlmostEqual(
            evaluation.incast(ref, ref)["metrics"]["combined_score"], 1.0
        )
        for q in (0, 800000):
            self.assertAlmostEqual(
                evaluation.incast(row(50, q), ref)["metrics"]["combined_score"], 2.0
            )
        self.assertLess(
            evaluation.incast(row(100, 3200000), ref)["metrics"]["combined_score"], 1.0
        )

    def test_reject_literal_only_changes(self):
        parse = registry.ALGORITHMS["cc.rdma.policy.v1"].parse
        self.assertEqual(
            parse(self.seed).fingerprint,
            parse(self.seed.replace("4000", "6000")).fingerprint,
        )
        self.assertNotEqual(
            parse(self.seed).fingerprint,
            parse(self.seed.replace("alpha * 0.5", "alpha * alpha")).fingerprint,
        )

    def test_migration_uses_shared_budget(self):
        database = SimpleNamespace(
            migrate_programs=Mock(),
            islands=[set(), set(), set()],
            migration_interval=5,
            island_generations=[0, 0, 0],
        )
        underlying_migration = database.migrate_programs
        evolution.global_migrations(database, self.root)
        for i in range(10):
            database.island_generations[i % 3] += 1
            if database.should_migrate():
                database.migrate_programs()
        self.assertEqual(underlying_migration.call_count, 2)
        self.assertEqual(
            [m["iteration"] for m in read(self.root / "migrations.json")], [5, 10]
        )

    @unittest.skipUnless(os.getenv("TEST_QP") == "1", "requires Alibaba guest")
    def test_native_dcqcn_and_editable_seed_agree(self):
        case = scenarios.incast_cases(self.root, "development")[0]
        native = qp_backend.incast_case(case, qp_backend.image(), self.root / "native")
        controller = compile_policy(self.seed, rdma=True)
        editable = qp_backend.incast_case(
            case, qp_backend.image(controller), self.root / "editable"
        )
        self.assertEqual(native, editable)
        self.assertGreater(native["rdma"]["ecn"], 0)
        self.assertGreater(native["rdma"]["packets_below_line_rate"], 0)
        self.assertEqual(
            read(self.root / "native/incast96/replay.json"),
            read(self.root / "editable/incast96/replay.json"),
        )
