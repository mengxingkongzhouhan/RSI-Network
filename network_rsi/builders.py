"""Program -> Artifact builders.

Builders own compile-time concerns.  Environments only deploy and run an
already-built artifact, so a real-network adapter can be added without knowing
how controllers or formulas are compiled.
"""

import time
from dataclasses import dataclass
from functools import cache
from hashlib import sha256

from network_rsi.algorithms import whole_policy as cc
from network_rsi.algorithms import ub_cc as ub
from network_rsi.core.experiment import Artifact, Builder, InvalidCandidate, Program


def _build_time(started):
    return time.monotonic() - started


def _binary(payload, program: Program, started, raw: bytes | None = None) -> Artifact:
    data = payload if raw is None else raw
    return Artifact(
        payload,
        sha256(data).hexdigest(),
        {**program.metadata, "build_seconds": _build_time(started)},
    )


def identity(program: Program) -> Artifact:
    """Interpreted or pre-parsed candidates need no compilation step."""

    return Artifact(program.payload, program.fingerprint, dict(program.metadata))


def moe_controller(program: Program) -> Artifact:
    started = time.monotonic()
    try:
        binary = cc.compile_policy(program.payload)
    except cc.Rejected as exc:
        raise InvalidCandidate(str(exc)) from exc
    return _binary(binary, program, started)


def runtime_router(program: Program) -> Artifact:
    from network_rsi.executors.runtime_lb import Router

    started = time.monotonic()
    try:
        binary = cc.compile_policy(program.payload, routing=True)
    except cc.Rejected as exc:
        raise InvalidCandidate(str(exc)) from exc
    return _binary(Router(binary), program, started, binary)


def rdma_controller(program: Program) -> Artifact:
    started = time.monotonic()
    try:
        binary = cc.compile_policy(program.payload, rdma=True)
    except cc.Rejected as exc:
        raise InvalidCandidate(str(exc)) from exc
    return _binary(binary, program, started)


def ub_dcqcn_plugin(program: Program) -> Artifact:
    started = time.monotonic()
    binary = ub.compile_plugin(program.payload)
    return _binary(binary, program, started)


def ub_lb_plugin(program: Program) -> Artifact:
    started = time.monotonic()
    binary = ub.compile_plugin(program.payload, routing=True)
    return _binary(binary, program, started)


@dataclass(frozen=True)
class UbPlugins:
    cc: bytes
    lb: bytes


def paired_builder(primary, companion, fixed, *, optimize_lb):
    """Compile the fixed policy once per experiment, outside candidate search."""
    @cache
    def fixed_artifact():
        return companion.build(fixed)

    def build(program):
        other = fixed_artifact()
        candidate = primary.build(program)
        cc, lb = (other, candidate) if optimize_lb else (candidate, other)
        return Artifact(
            UbPlugins(cc.payload, lb.payload),
            sha256((cc.digest + lb.digest).encode()).hexdigest(),
            {**candidate.metadata, "cc_sha256": cc.digest, "lb_sha256": lb.digest},
        )

    return Builder(build)


BUILDERS = {
    "identity": Builder(identity),
    "moe_controller": Builder(moe_controller),
    "runtime_router": Builder(runtime_router),
    "rdma_controller": Builder(rdma_controller),
    "ub_dcqcn_plugin": Builder(ub_dcqcn_plugin),
    "ub_lb_plugin": Builder(ub_lb_plugin),
}


__all__ = ["BUILDERS"]
