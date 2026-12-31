"""Read one OpenAI-compatible endpoint for live evolution only."""

import getpass
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from network_rsi.core.paths import ROOT

DEFAULT_CONFIG = ROOT / "model.yaml"
LOCAL_CONFIG = ROOT / ".local/model.yaml"


@dataclass(frozen=True)
class ModelConfig:
    model: str
    api_base: str
    api_key_env: str | None = "RSI_API_KEY"
    extra_body: dict | None = None

    def credentials(self):
        if self.api_key_env is None:
            # The SDK requires a nonempty token even for a local server without auth.
            return "unused"
        key = os.getenv(self.api_key_env, "").strip()
        if not key:
            key = getpass.getpass(f"API key for {self.model} at {self.api_base} (hidden): ").strip()
        if not key:
            raise ValueError(f"Missing API key. Set {self.api_key_env}.")
        return key


def load_model(path=None):
    if path is None:
        path = LOCAL_CONFIG if LOCAL_CONFIG.is_file() else DEFAULT_CONFIG
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a model configuration mapping")
    unknown = set(raw) - {"model", "api_base", "api_key_env", "extra_body"}
    if unknown:
        raise ValueError(f"{path}: unsupported fields {unknown}. Use api_key_env for credentials.")
    for name in ("model", "api_base"):
        if not isinstance(raw.get(name), str) or not raw[name].strip():
            raise ValueError(f"{path}: {name} must be a nonempty string")
        raw[name] = raw[name].strip()
    url = urlsplit(raw["api_base"])
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
    ):
        raise ValueError(
            f"{path}: api_base must be an HTTP(S) URL without credentials, query or fragment"
        )
    config = ModelConfig(**raw)
    env = config.api_key_env
    if env is not None and (not isinstance(env, str) or not re.fullmatch(r"[A-Za-z_]\w*", env)):
        raise ValueError(f"{path}: api_key_env must be an environment variable name or null")
    if config.extra_body is not None:
        if not isinstance(config.extra_body, dict):
            raise ValueError(f"{path}: extra_body must be a mapping")
        if {"model", "messages", "api_key"} & config.extra_body.keys():
            raise ValueError(f"{path}: extra_body cannot override model, messages or api_key")
    return config
