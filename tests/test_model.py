"""Check the evolution CLI and model request settings without sending requests."""

import asyncio
import os
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import yaml

import run
from network_rsi.evolution import model, runner


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.local = self.root / "local.yaml"
        self.default = self.root / "default.yaml"
        self.enterContext(
            patch.multiple(model, LOCAL_CONFIG=self.local, DEFAULT_CONFIG=self.default)
        )

    def write(self, path, name="org/example", **options):
        settings = dict(model=name, api_base="http://127.0.0.1:8080/v1")
        settings.update(options)
        path.write_text(yaml.safe_dump(settings), encoding="utf8")
        return path

    def test_config_precedence_and_no_cross_provider_inheritance(self):
        self.write(
            self.default,
            name="default",
            extra_body={"opt": True},
            api_key_env="OLD_KEY",
        )
        self.assertEqual(model.load_model().model, "default")
        self.write(self.local, name="local", api_key_env=None)
        local = model.load_model()
        self.assertEqual(local.model, "local")
        self.assertIsNone(local.extra_body)
        with patch("getpass.getpass", side_effect=AssertionError):
            self.assertEqual(local.credentials(), "unused")
        explicit = self.write(self.root / "other.yaml")
        self.assertEqual(model.load_model(explicit).model, "org/example")
        with self.assertRaises(FileNotFoundError):
            model.load_model(self.root / "missing.yaml")

    def test_invalid_config(self):
        for fields in (
            {"api_base": ""},
            {"api_base": "https://user:password@example.com"},
            {"api_key": "not-a-key"},
            {"api_key_env": "invalid key"},
            {"extra_body": {"model": "wrong"}},
            {"extra_body": []},
            {"name": " "},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                model.load_model(self.write(self.local, **fields))

    def test_cli_requires_model_before_simulation(self):
        self.write(self.local, api_key_env="TEST_MISSING_TOKEN")
        with (
            patch(
                "sys.argv",
                [
                    "run.py",
                    "--experiment",
                    "experiments/ub_lb_evolve.yaml",
                    "--iterations",
                    "1",
                ],
            ),
            patch.dict(os.environ, TEST_MISSING_TOKEN=""),
            patch("getpass.getpass", return_value=""),
            patch.object(runner, "new_folder", side_effect=AssertionError),
            self.assertRaisesRegex(ValueError, "TEST_MISSING_TOKEN"),
        ):
            run.main()

    def cli_config(self, *args):
        with (
            patch("sys.argv", ["run.py", *args]),
            patch.object(runner, "new_folder", return_value=self.root),
            patch.object(runner, "prepare") as prepare,
            patch("openevolve.OpenEvolve", side_effect=StopIteration) as driver,
            self.assertRaises(StopIteration),
        ):
            prepare.return_value.folder = self.root
            prepare.return_value.execute.return_value = []
            run.main()
        return driver.call_args.kwargs["config"]

    def test_cli_passes_positive_iteration_counts_without_capping(self):
        self.write(self.local, api_key_env=None)
        for rounds in (1, 101, 1000, 10001):
            with self.subTest(rounds=rounds):
                config = self.cli_config(
                    "--experiment",
                    "experiments/ub_lb_evolve.yaml",
                    "--iterations",
                    str(rounds),
                )
                self.assertEqual(config.max_iterations, rounds)

    def test_cli_uses_local_model_for_requested_rounds(self):
        self.write(self.local, name="local-model", api_key_env=None)
        config = self.cli_config(
            "--experiment", "experiments/ub_dcqcn_evolve.yaml", "--iterations", "7"
        )
        self.assertEqual(config.max_iterations, 7)
        self.assertIn("rsi_create_cc", config.prompt.system_message)
        self.assertEqual(config.llm.models[0].name, "local-model")
        self.assertEqual(
            config.llm.models[0].system_message, config.prompt.system_message
        )

    def test_cli_passes_model_to_worker_and_archive_omits_token(self):
        from openevolve.config import LLMModelConfig
        from openevolve.llm.openai import OpenAILLM

        options = {"custom_option": {"enabled": True}}
        path = self.write(
            self.root / "custom.yaml",
            api_key_env="TEST_MODEL_TOKEN",
            extra_body=options,
        )
        with patch.dict(os.environ, TEST_MODEL_TOKEN="synthetic-token"):
            config = self.cli_config(
                "--experiment",
                "experiments/ub_lb_evolve.yaml",
                "--model-config",
                str(path),
                "--iterations",
                "20",
            )
        self.assertEqual(config.max_iterations, 20)
        llm = config.llm
        saved = (self.root / "config.yaml").read_text(encoding="utf8")
        self.assertNotIn("synthetic-token", saved)
        self.assertEqual(yaml.safe_load(saved)["llm"]["api_base"], llm.api_base)
        # The process pool serializes each model as a dataclass dictionary.
        worker = LLMModelConfig(**asdict(llm.models[0]))
        with patch("openai.OpenAI") as client:
            api = OpenAILLM(worker)
            client.assert_called_once_with(
                api_key="synthetic-token", base_url="http://127.0.0.1:8080/v1"
            )
            create = client.return_value.chat.completions.create
            asyncio.run(api.generate("test"))
            self.assertEqual(create.call_args.kwargs["model"], "org/example")
            self.assertEqual(create.call_args.kwargs["extra_body"], options)
            worker.extra_body = None
            asyncio.run(OpenAILLM(worker).generate("test"))
            self.assertNotIn("extra_body", create.call_args.kwargs)
