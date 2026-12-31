"""Model selection, live request options and isolation from offline experiments."""

import asyncio
import os
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

from network_rsi.core.specs import load_preset, parse_experiment
from network_rsi.evolution import model, search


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
        self.write(self.default, name="default", extra_body={"opt": True}, api_key_env="OLD_KEY")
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

    def test_offline_does_not_read_model_or_ask_for_key(self):
        with (
            patch.object(search, "load_model", side_effect=AssertionError),
            patch("getpass.getpass", side_effect=AssertionError),
        ):
            cfg, base = load_preset("two-path", iterations=1)
            engine = search.build_search(parse_experiment(cfg, base), False, None)
            self.assertIsNone(engine.endpoint)

    def test_live_worker_receives_config_and_archive_omits_token(self):
        from openevolve.config import LLMModelConfig
        from openevolve.llm.openai import OpenAILLM

        cfg, base = load_preset("two-path", iterations=1)
        spec = parse_experiment(cfg, base)
        exp = SimpleNamespace(folder=self.root, algorithm=SimpleNamespace(suffix=".py"))
        options = {"custom_option": {"enabled": True}}
        path = self.write(self.local, api_key_env="TEST_MODEL_TOKEN", extra_body=options)
        with patch.dict(os.environ, TEST_MODEL_TOKEN="synthetic-token"):
            engine = search.build_search(spec, True, None, model_config=path)

        with (
            patch("openevolve.OpenEvolve", side_effect=StopIteration) as driver,
            patch.object(search, "install_feedback"),
            self.assertRaises(StopIteration),
        ):
            engine.run(exp, spec, "seed")
        llm = driver.call_args.kwargs["config"].llm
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
