"""Sequential ADRS trial storage, shared by the launcher and spawned workers."""

import hashlib
import json
import os
from pathlib import Path


def trials_dir():
    if directory := os.getenv("RSI_RUN"):
        folder = Path(directory) / "trials"
        folder.mkdir(exist_ok=True, parents=True)
        return folder


def record(code, **data):
    token = hashlib.sha256(code.encode()).hexdigest()[:12]
    data.update(source=code, candidate=token, split="development")
    if "rejection" in data:
        data["metrics"] = {"combined_score": 0.0, "valid": 0.0}
    folder = trials_dir()
    if folder:
        # Only completed simulations are indexed. The initial policy and worker
        # run in different processes but share this single-run directory.
        suffix = "-" + data["fingerprint"] if "observations" in data else ""
        # Single worker. Windows clocks can give consecutive rejections the
        # same timestamp, so order by evaluation number instead.
        index = sum(1 for _ in folder.glob("*.json"))
        path = folder / f"{index:06d}-{token}{suffix}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")
        tmp.replace(path)
    return data["metrics"]
