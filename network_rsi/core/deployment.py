"""Lifecycle helpers shared by simulation and real-network environments."""

from contextlib import contextmanager

from network_rsi.core.experiment import Deployment


@contextmanager
def deployment(environment, artifact, cases, target, *, stage=None):
    """Deploy a candidate and roll it back if collection or a gate fails.

    ``rollback`` runs only on failure; ``teardown`` always releases resources.
    """

    active: Deployment = environment.deploy(artifact, cases, target, stage=stage)
    try:
        yield active
    except BaseException:
        environment.rollback(active)
        raise
    finally:
        environment.teardown(active)


__all__ = ["deployment"]
