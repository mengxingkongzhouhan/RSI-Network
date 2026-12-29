"""Alibaba executor contracts. Set TEST_QP=1 to boot the real guest."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_rsi.core import registry
from network_rsi.executors import qp_backend


class QpTests(unittest.TestCase):
    def test_policy_executor_boundary(self):
        self.assertIs(registry.ENVIRONMENTS["alibaba_qp", "cc.rdma.policy.v1"], qp_backend.POLICY)
        self.assertNotIn(("ns3", "cc.rdma.policy.v1"), registry.ENVIRONMENTS)
        self.assertNotIn(("alibaba_qp", "lb.global.v1"), registry.ENVIRONMENTS)
        self.assertNotIn("cc.rdma.v1", registry.ALGORITHMS)

    def test_guest_boundary(self):
        for mode, data in [(12, b"1 200\n"), (1, b"1 200\nbad")]:
            with self.assertRaises(ValueError):
                qp_backend.run_case(b"", mode, 42, data)

    @unittest.skipUnless(os.getenv("TEST_QP") == "1", "requires dev/qp guest")
    def test_cross_and_direct(self):
        data = (
            "1 200\n0 3\n" + "1000 " * 128 + "\n0 1 0 1\n0 9 7 10\n8 9 0 2\n"
        ).encode()
        base = qp_backend.image()
        for mode in (1, 3, 7):
            row = qp_backend.run_case(base, mode, 42, data)
            self.assertEqual((row["sent"], row["rx"], row["hops"]), (26, 26, 46))
            stats = row["rdma"]
            self.assertEqual(stats["mode"], mode)
            self.assertEqual(
                (stats["data_packets"], stats["acks"], stats["handle_ack"]),
                (104, 104, 98),
            )
            self.assertEqual(stats["forwarded"], 80)
            self.assertEqual(
                stats["data_bytes_with_headers"],
                104 * {1: 2100, 3: 2142, 7: 2108}[mode],
            )
            if mode == 3:
                self.assertGreater(stats["packets_below_line_rate"], 0)
            for ready, done in row["batches"][0]["expert_times_ns"]:
                self.assertEqual(done - ready, 1000)
