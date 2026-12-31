"""Native host contracts, including Windows-safe tests of Linux dispatch."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from network_rsi import native
from network_rsi.algorithms import ub_cc, whole_policy
from network_rsi.core import InvalidCandidate
from network_rsi.executors import guest, ns3, simulator, ub
from network_rsi.executors.runtime_lb import Router
from tools import build_native


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(native, ENABLED=True, WORK=self.root, INCLUDE=self.root))

    def test_no_guest_fallback_when_missing(self):
        self.assertEqual(simulator.engine(), self.root)
        with patch.object(guest, "run_guest", side_effect=AssertionError):
            for check in (
                ns3.check_ns3,
                whole_policy.check_environment,
                ub.check_ub,
                lambda: simulator.run_batch([["-1"]]),
            ):
                with self.assertRaisesRegex(RuntimeError, "setup_linux.sh"):
                    check()

    def test_dispatch_trace_controller_and_router(self):
        def execute(name, args, folder):
            self.assertEqual(name, "network-rsi")
            if args == ["-2"]:
                self.assertEqual((folder / "controller").read_bytes(), binary)
                traces.append((folder / "moe.dat").read_bytes())
            return '{"sent":42}\n'

        binary = b"\x7fELFworker"
        traces = []
        with patch.object(native, "require"), patch.object(native, "execute", execute):
            self.assertEqual(simulator.run_batch([["-1"]]), [dict(sent=42)])
            result = simulator.replay_moe(b"0 0 1 42\n", controller=binary)
            self.assertEqual(result, dict(sent=42))
            self.assertEqual(Router(binary).replay(b"1 10\n0 0\n0\n", 1), result)
            self.assertEqual(traces, [b"0 0 1 42\n", b"0 0 0 1 10\n0 0\n0\n"])
            with self.assertRaises(ValueError):
                simulator.replay_moe(b"not numeric")
        self.assertFalse(list(self.root.iterdir()))

    def test_native_build_commands(self):
        for header in ub_cc.UB_HEADERS:
            path = self.root / header
            path.parent.mkdir(exist_ok=True)
            path.touch()
        for module in ("unified-bus", "network", "core"):
            (self.root / f"lib-{module}.so").touch()

        def compile_unit(cmd, *, cwd, env, **kwargs):
            self.assertEqual(cmd[0], "g++")
            self.assertNotIn("RSI_API_KEY", env)
            self.assertNotIn("-target", cmd)
            if "-shared" in cmd:
                self.assertIn("-fPIC", cmd)
                self.assertTrue((Path(cwd) / "candidate.cc").is_file())
            else:
                self.assertTrue((Path(cwd) / "candidate.inc").is_file())
            Path(cmd[-1]).write_bytes(b"\x7fELFcompiled")
            return subprocess.CompletedProcess(cmd, 0)

        with (
            patch.object(native, "require"),
            patch.dict(os.environ, RSI_API_KEY="test"),
            patch.object(subprocess, "run", side_effect=compile_unit),
        ):
            self.assertEqual(whole_policy.compile_policy(whole_policy.seed()), b"\x7fELFcompiled")
            source = (
                whole_policy.NS3.parent / "network_rsi/algorithms/ub_dcqcn_seed.cc"
            ).read_text()
            self.assertEqual(ub_cc.compile_plugin(source), b"\x7fELFcompiled")

    def test_native_case_preserves_inputs_and_checks_task_ids(self):
        src = self.root / "case"
        src.mkdir()
        traffic = src / "traffic.csv"
        traffic.write_text("taskId\n0\n1\n")
        case = dict(name="dcqcn", path=src, seed=41, stop_ms=20)

        def execute(name, args, folder, plugin, rejected):
            self.assertEqual(name, "ub-quick-example")
            self.assertEqual(plugin.read_bytes(), b"test")
            self.assertEqual(args, [f"--case-path={folder}", "--stop-ms=20", "--rng-run=41"])
            self.assertNotEqual(folder, src)
            (folder / "runlog").mkdir()
            (folder / "runlog/TaskTrace_node_0.csv").write_text(
                "time_ps,event,task_id\n1000,WQE Starts,0\n2000,WQE Starts,1\n"
                "3000,WQE Completes,0\n5000,WQE Completes,1\n4000,WQE Completes,1\n"
            )

        with patch.object(native, "execute", execute):
            row, _ = ub._run_case(case, b"test")
            self.assertEqual(row["mean_ns"], 2.5)
            self.assertFalse((src / "runlog").exists())
            traffic.write_text("taskId\n0\n2\n")
            with self.assertRaises(InvalidCandidate):
                ub._run_case(case, b"test")

    def test_signal_failure_is_not_a_rejection_or_retried(self):
        with (
            patch.object(native, "require", return_value=self.root / "runner"),
            patch.object(native, "environment", return_value={}),
            patch.object(subprocess, "Popen") as popen,
        ):
            proc = popen.return_value.__enter__.return_value
            proc.communicate.return_value = (b"partial output", None)
            proc.returncode = -11
            with self.assertRaisesRegex(RuntimeError, "signal 11"):
                native.execute("ub-quick-example", [], self.root, rejected=InvalidCandidate)
            popen.assert_called_once()
            proc.returncode = 1
            with self.assertRaises(InvalidCandidate):
                native.execute("ub-quick-example", [], self.root, rejected=InvalidCandidate)

    def test_repeat_build_patches_host_and_switch_only_once(self):
        ub_dir = self.root / "src/unified-bus"
        protocol = ub_dir / "model/protocol"
        protocol.mkdir(parents=True)
        scratch = self.root / "scratch"
        scratch.mkdir()
        for folder in (ub_dir, scratch):
            (folder / "CMakeLists.txt").touch()
        cc = protocol / "ub-congestion-control.cc"
        cc.write_text(
            '#include "ns3/ub-transport.h"\n'
            "Ptr<UbCongestionControl> UbCongestionControl::Create(UbNodeType_t nodeType)\n{\n}\n"
        )
        header = protocol / "ub-dcqcn.h"
        routing = protocol / "ub-routing-process.cc"
        routing.write_text(
            "namespace ns3 {\nUbRoutingProcess::SelectCandidateFromView()\n{\n"
            "    if (m_multipathSelector == MultipathSelector::ADAPTIVE) {}\n}\n}\n"
        )
        header.write_text("class Host {\n  private:\n};\nclass Switch {\nprivate:\n};\n")
        build_native.prepare(self.root)
        build_native.prepare(self.root)
        self.assertEqual(header.read_text().count("protected:"), 2)
        self.assertEqual(cc.read_text().count("dlopen("), 1)
        self.assertEqual(routing.read_text().count("static RsiRouter router"), 1)
        self.assertEqual(routing.read_text().count('#include "rsi-ub-lb-hook.h"'), 1)
        self.assertTrue((protocol / "rsi-ub-lb-api.h").is_file())
        self.assertEqual((scratch / "CMakeLists.txt").read_text().count("include("), 1)
        self.assertEqual((ub_dir / "CMakeLists.txt").read_text().count("CMAKE_DL_LIBS"), 1)

    def test_reject_foreign_build(self):
        binary = self.root / "binary"
        binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\0")
        manifest = self.root / "manifest"
        manifest.write_text(f"network-rsi={binary}\n")
        with self.assertRaisesRegex(SystemExit, "aarch64"):
            build_native.link_targets(manifest, self.root, "aarch64")
