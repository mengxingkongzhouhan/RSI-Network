import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_rsi.algorithms import policy
from network_rsi.evolution import feedback
from network_rsi.evolution.offline import example
from network_rsi.executors import two_path as evaluator
from network_rsi.core.paths import ALGORITHM_DIR, PACKAGE


BASE = (ALGORITHM_DIR / "initial_program.py").read_text(encoding="utf8")


def simulated(jobs):
    return [dict(sent=c["flows"], rx=c["flows"], flow_rx=[1]*c["flows"],
                 background_sent=0, background_rx=0, p99_ns=10, queue_drops=0,
                 window_ns=300000000, packet_bytes=1200) for c, _, _ in jobs]


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, RSI_RUN=temp.name))
        self.backend = self.enterContext(patch.object(evaluator, "simulate_batch", side_effect=simulated))

    def submit(self, source):
        path = self.root / "policy.py"
        path.write_text(source, encoding="utf8")
        return evaluator.evaluate(path)

    def test_unsupported_call_rejects_only_that_candidate(self):
        for expression in ("math.sqrt(cap_a)", "min(cap_a, cap_b)(1)", "max(0, x=1)"):
            with self.subTest(expression=expression):
                result = self.submit(BASE.replace("0.5", expression))
                self.assertEqual(result["valid"], 0)
                self.assertIn("rejected", feedback.latest_feedback())
        self.assertEqual(self.submit(example(1))["valid"], 1)

    def test_limit_and_recovery(self):
        limit = BASE.replace("    return", "    x = 0.5\n"*72 + "    return")
        self.assertEqual(policy.parse_policy(limit)[1], 300)
        self.assertEqual(self.submit(limit.replace("return 0.5", "return x"))["valid"], 0)
        self.assertIn("301 AST nodes, limit 300", feedback.latest_feedback())
        self.backend.assert_not_called()
        self.assertEqual(self.submit(limit)["valid"], 1)
        self.assertEqual(feedback.latest_feedback(), "")
        self.assertIn("300 AST nodes", (PACKAGE / "evolution/config.yaml").read_text())

    def test_deduplicate_baseline_and_renamed_locals(self):
        self.submit(BASE)
        self.assertEqual(self.submit(BASE.replace("0.5", "(.50) # same"))["valid"], 0)
        self.assertIn("Duplicate of", feedback.latest_feedback())
        self.submit(example(1))
        renamed = example(1).replace("    a =", "    spare =").replace("return a /", "return spare /")
        renamed = renamed.replace("a + b)", "spare + b)").replace("max(0,", "max(0.0,")
        self.assertEqual(self.submit(renamed)["combined_score"], 0)
        self.assertIn("Duplicate of", feedback.latest_feedback())
        records = [json.loads(p.read_text(encoding="utf8")) for p in sorted((self.root/"trials").glob("*.json"))]
        self.assertEqual(records[-1]["duplicate_of"], records[-2]["candidate"])
        self.assertNotIn("observations", records[-1])
        self.assertEqual(self.backend.call_count, 2)
        # Same development outputs do not imply the same policy.
        self.assertEqual(self.submit(BASE.replace("0.5", "max(0.5, bg_b / 1000)"))["valid"], 1)
        with patch.dict(os.environ, RSI_RUN=str(self.root/"other")):
            self.assertEqual(self.submit(BASE)["valid"], 1)
        self.assertEqual(self.backend.call_count, 4)

    def test_rejection_does_not_mask_simulator_error(self):
        self.submit(BASE.replace("0.5", "1/0"))
        self.assertIn("busy-A: float division by zero", feedback.latest_feedback())
        self.backend.side_effect = RuntimeError("guest failed")
        with self.assertRaisesRegex(RuntimeError, "guest failed"):
            self.submit(example(1))
        self.backend.side_effect = simulated
        self.assertEqual(self.submit(example(1))["valid"], 1)
        self.assertEqual(feedback.latest_feedback(), "")

    @unittest.skipUnless(os.getenv("TEST_ADRS") == "1", "requires engine dependencies")
    def test_next_request_receives_reason_without_extra_calls(self):
        import run
        from openevolve.llm import ensemble
        from openevolve.llm.openai import OpenAILLM

        self.assertEqual(Path(ensemble.__file__).resolve(), PACKAGE.parent / "openevolve/llm/ensemble.py")
        self.enterContext(patch.object(ensemble, "OpenAILLM"))
        generate = self.enterContext(patch.object(OpenAILLM, "generate_with_context",
                                                  side_effect=[BASE, BASE, "", BASE, "x"*4097, BASE]))
        run.install_feedback()
        model = ensemble.OpenAILLM.__new__(ensemble.OpenAILLM)
        messages = [{"role": "user", "content": "propose a policy"}]

        def request():
            asyncio.run(model.generate_with_context("system", messages))
            return generate.call_args.args[-1][-1]["content"]

        self.submit(BASE)
        self.submit(BASE)
        self.assertIn("Duplicate of", request())
        self.submit(BASE.replace("0.5", "1.5"))
        self.assertIn("outside [0,1]", request())
        self.submit(example(1))
        self.assertEqual(request(), "propose a policy")
        self.assertIn("Empty reply", request())
        self.submit(example(2))
        self.assertEqual(request(), "propose a policy")
        self.assertIn("4097 characters", request())
        self.assertEqual(generate.call_count, 6)
