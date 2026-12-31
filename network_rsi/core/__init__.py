"""Shared I/O and candidate errors for UB simulations."""

import json

SPLITS = ("development", "validation")


class InvalidCandidate(ValueError):
    """Only candidate errors may become negative search feedback."""


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf8",
    )
    tmp.replace(path)
