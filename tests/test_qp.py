"""Alibaba executor contracts. Set TEST_QP=1 to boot the real guest."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_rsi import algorithms, moe, qp_backend, registry
from network_rsi.core import InvalidCandidate


class QpTests(unittest.TestCase):
    def test_builtin_selection_and_executor_boundary(self):
        for name, mode in (("dcqcn", 1), ("hpcc", 3), ("timely", 7)):
            code = registry.source(name, "cc.rdma.v1", Path("."))
            self.assertEqual(algorithms.RDMA.parse(code).payload, mode)
        for code in ('"unknown"', "3", '{"mode":3}', "eval(1)"):
            with self.assertRaises(InvalidCandidate):
                algorithms.RDMA.parse(code)
        self.assertIs(registry.EXECUTORS["alibaba_qp", "cc.rdma.v1"], qp_backend.RDMA)
        self.assertNotIn(("ns3", "cc.rdma.v1"), registry.EXECUTORS)
        self.assertNotIn(("alibaba_qp", "lb.global.v1"), registry.EXECUTORS)

    def test_guest_boundary(self):
        for mode, data in [(12, b"1 200\n"), (1, b"1 200\nbad")]:
            with self.assertRaises(ValueError):
                qp_backend.run_case(b"", mode, 42, data)

    def test_missing_ack_rejected_even_if_activations_match(self):
        with TemporaryDirectory() as td:
            path = Path(td) / "case"
            case = dict(
                name="case",
                split="development",
                seed=10,
                releases_ns=[0],
                tokens_per_rank=1,
                routing="uniform",
                bias=0,
                propagation_ns=200,
                expert_base_ns=800,
                expert_per_assignment_ns=45,
            )
            moe.generate(path, case)
            _, _, compute, counts, _ = moe.load_trace(path)
            total = counts["payload_bytes"] // (2 * moe.ACTIVATION)
            stats = dict(
                mode=1,
                mtu=2048,
                qps=counts["flows"],
                data_packets=8 * total,
                forwarded=8 * counts["cross_assignments"],
                acks=8 * total - 1,
                handle_ack=8 * total - counts["flows"],
            )
            fake = dict(
                sent=2 * total,
                rx=2 * total,
                hops=2 * total + 2 * counts["cross_assignments"],
                rdma=stats,
                batches=[
                    dict(
                        dispatch_rx=total,
                        combine_rx=total,
                        expert_times_ns=[[10, 10 + compute[0, i]] for i in range(128)],
                        finish_ns=10000,
                    )
                ],
            )
            with patch.object(qp_backend, "run_case", return_value=fake):
                with self.assertRaisesRegex(ValueError, "RDMA counters"):
                    qp_backend.simulate(path, 1, b"", Path(td) / "out")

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
