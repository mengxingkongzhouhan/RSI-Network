"""Adapter for an external / real-network deployment driver.

The driver is intentionally a small Protocol rather than a simulation-specific
class.  A real lab can implement it with SSH, an orchestrator API, a traffic
generator or a hardware control plane; this module only owns the lifecycle and
never assumes the network is deterministic or reproducible from a seed.
"""

import importlib
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from network_rsi.core.experiment import Deployment, Environment


@runtime_checkable
class RealNetworkDriver(Protocol):
    """Control-plane contract for a real or hardware-in-the-loop network."""

    def check(self) -> None: ...

    def deploy(self, artifact: Any, cases: Any, target: Any, options: dict, stage: str | None) -> Any:
        """Install an artifact and return a handle used by the other hooks."""

    def collect(self, handle: Any, cases: Any, target: Any) -> tuple[list, dict]:
        """Return (rows, timing) for the candidate deployment."""

    def rollback(self, handle: Any) -> None:
        """Restore the previous state after a failed deployment or gate."""

    def teardown(self, handle: Any) -> None:
        """Release resources for a completed deployment (never delete the archive)."""


@dataclass(frozen=True)
class RealNetworkEnvironment(Environment):
    driver: Any = None
    options: dict = field(default_factory=dict)

    def deploy(self, artifact, cases, target, *, stage=None) -> Deployment:
        target.mkdir(parents=True, exist_ok=True)
        handle = self.driver.deploy(artifact, cases, target, self.options, stage)
        return Deployment(artifact, cases, target, stage=stage, handle=handle)

    def collect(self, deployment: Deployment):
        return self.driver.collect(deployment.handle, deployment.cases, deployment.target)

    def rollback(self, deployment: Deployment) -> None:
        self.driver.rollback(deployment.handle)

    def teardown(self, deployment: Deployment) -> None:
        self.driver.teardown(deployment.handle)


def _import(reference: str):
    if ":" not in reference:
        raise ValueError("driver must be an import reference like module:factory")
    module, attribute = reference.split(":", 1)
    return getattr(importlib.import_module(module), attribute)


def build_environments(spec) -> dict[str, RealNetworkEnvironment]:
    """Build one RealNetworkEnvironment per supported task interface."""

    options = dict(spec.options)
    try:
        driver_factory = _import(options.pop("driver"))
        interfaces = tuple(options.pop("interfaces"))
        scenario_format = options.pop("scenario_format")
        observation_format = options.pop("observation_format")
    except (KeyError, ValueError) as exc:
        raise ValueError(
            "real_network environments need driver, interfaces, scenario_format and observation_format"
        ) from exc
    driver = driver_factory(options)
    if not isinstance(driver, RealNetworkDriver):
        raise ValueError("real_network driver does not implement the RealNetworkDriver protocol")

    def unsupported_run(artifact, cases, target):
        raise RuntimeError("real_network environments use deploy/collect lifecycle hooks")

    return {
        interface: RealNetworkEnvironment(
            frozenset({interface}),
            scenario_format,
            observation_format,
            driver.check,
            unsupported_run,
            driver,
            options,
        )
        for interface in interfaces
    }


__all__ = ["RealNetworkDriver", "RealNetworkEnvironment", "build_environments"]
