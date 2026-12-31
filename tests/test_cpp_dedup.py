"""C++ development searches separate new structures from numeric tuning."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import yaml

from network_rsi.algorithms.cpp_fingerprint import fingerprints
from network_rsi.core import read, save
from network_rsi.core.paths import ROOT
from network_rsi.core.specs import (
    experiment_to_dict,
    get_task,
    parse_experiment,
    source,
)
from network_rsi.evolution.adrs_callback import evaluate
from network_rsi.evolution.search import configure


def structure(code):
    return fingerprints(code)[0]


class CppDedupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.base = ROOT / "experiments"
        self.config = yaml.safe_load((self.base / "ub_dcqcn_evolve.yaml").read_text())
        self.seed = source("dcqcn", "ub.dcqcn.v1", ROOT)

    def test_renaming_classes_locals_and_parameters_preserves_structure(self):
        renamed = (
            self.seed.replace("DcqcnHost", "TunedSender")
            .replace("DcqcnSwitch", "MySwitch")
            .replace("nodeType", "kind")
            .replace("object", "instance")
        )
        self.assertEqual(structure(self.seed), structure(renamed))
        code = (
            "struct Policy { int f(int a) { int k=a; { int i=k; k=i+1; } return k; } };"
        )
        self.assertEqual(
            structure(code),
            structure(
                code.replace(" k", " z")
                .replace("=k", "=z")
                .replace("int i", "int j")
                .replace("=i", "=j")
            ),
        )

    def test_semantic_operators_external_names_and_strings_survive(self):
        for a, b in (
            ("x++ + y", "x + ++y"),
            ("x++ + y", "x + + + y"),
            ("s.now", "s.ready"),
            ("std::min(x,y)", "std::max(x,y)"),
            ('"x//a"', '"x//b"'),
            ("a-b", "b-a"),
        ):
            with self.subTest(a=a, b=b):
                prefix = "struct Policy { auto f(int a,int b) { return "
                self.assertNotEqual(
                    structure(prefix + a + "; } };"),
                    structure(prefix + b + "; } };"),
                )

    def test_tuning_ignores_equivalent_decimal_spellings_and_spacing(self):
        def key(value):
            code = "struct Policy { double f() { return " + value + "; } };"
            return fingerprints(code)[1]

        self.assertEqual(key("-0.000020"), key("- 2e-5"))
        self.assertNotEqual(key("2e-5"), key("2.01e-5"))
        self.assertNotEqual(key("1"), key("1.0"))
        self.assertNotEqual(key("2e-5f"), key("2e-5"))
        self.assertNotEqual(key("012"), key("12"))

    def test_renaming_constructors_and_destructors_is_cosmetic(self):
        a = "struct Helper { Helper(){} ~Helper(){} }; struct Policy { Helper h; };"
        self.assertEqual(structure(a), structure(a.replace("Helper", "Aux")))

    def test_bad_mode_is_rejected(self):
        self.config["evolution"]["cpp_dedup"] = "typo"
        with self.assertRaisesRegex(ValueError, "cpp_dedup"):
            parse_experiment(self.config, self.base)

    def test_parameter_search_scores_tuning_once_and_records_change_type(self):
        self.config["evolution"]["cpp_dedup"] = "parameters"
        spec = parse_experiment(self.config, self.base)
        save(self.root / "experiment.json", experiment_to_dict(spec))
        self.enterContext(patch.dict(os.environ, RSI_RUN=str(self.root)))
        trial = self.root / "proposal.cc"
        profile = get_task(spec.task).evolution
        configure(
            self.root, 1, "offline", profile, 1, 5, cpp_dedup=spec.search.cpp_dedup
        )
        self.assertIn(
            "Numeric tuning is allowed", (self.root / "prompt.txt").read_text()
        )
        row = dict(
            name="dev",
            seed=1,
            mean_ns=2,
            total_tasks=1,
            completed=1,
            tasks=[dict(task_id=0, start_ps=0, finish_ps=2000)],
        )
        save(self.root / "reference.json", [row])
        calls = []

        def run(binary, cases, target):
            calls.append(target)
            return [row], {}

        self.enterContext(patch("network_rsi.core.experiment.run_ub_plugin", run))
        self.enterContext(
            patch("network_rsi.core.experiment.compile_plugin", return_value=b"ELF")
        )
        (self.root / "fixed.cc").write_text(
            source(spec.fixed, spec.fixed_task, spec.base)
        )
        save(self.root / "manifest.json", {"splits": {"development": [["dev", 1]]}})
        save(
            self.root / "ub.json",
            {"cases": [dict(name="dev", seed=1, split="development", dir="case")]},
        )
        (self.root / "baseline.cc").write_text(self.seed)
        child = self.seed.replace(
            "using ns3::UbHost", "double gain = 0.2;\n    using ns3::UbHost"
        )
        tuned = child.replace("0.2", "0.4")
        for code, valid in (
            (self.seed, 1),
            (child, 1),
            (tuned, 1),
            (tuned.replace("DcqcnHost", "Sender"), 0),
        ):
            trial.write_text(code, encoding="utf8")
            self.assertEqual(evaluate(trial)["valid"], valid)
        records = [read(p) for p in sorted((self.root / "trials").glob("*.json"))]
        self.assertEqual(
            [r["change_kind"] for r in records[:3]], ["seed", "structure", "parameters"]
        )
        self.assertEqual(records[3]["duplicate_of"], records[2]["candidate"])
        self.assertEqual(len(set(calls)), 2)
        self.assertEqual(len(calls), 2)
