"""NS-3.44 / ns-3-UB backend.

The fork's compatible simulation libraries are built and packaged in a separate
guest image.  The adapter reuses the existing ns-3 task adapters while selecting
that image for the duration of each run.
"""

from functools import partial

from network_rsi.core.experiment import Environment
from network_rsi.executors import ns3, simulator
from network_rsi.executors.guest import DEFAULT_IMAGE, DEFAULT_MEMORY, use_guest
from network_rsi.executors.simulator import VM

GUEST_IMAGE = DEFAULT_IMAGE
GUEST_MEMORY = DEFAULT_MEMORY


def _check(adapter):
    if simulator.engine() != VM:
        raise RuntimeError(
            "ns3_ub requires the isolated Windows guest backend; unset NS3_BINARY"
        )
    if not GUEST_IMAGE.is_file():
        raise RuntimeError(
            "ns3_ub guest image is missing; run tools/build_ns3_ub.py first"
        )
    adapter.check()


def _wrap(adapter):
    def run(*args, **kwargs):
        with use_guest(GUEST_IMAGE, memory=GUEST_MEMORY):
            return adapter.run(*args, **kwargs)

    return Environment(
        adapter.interfaces,
        adapter.scenario_format,
        adapter.observation_format,
        partial(_check, adapter),
        run,
    )


ADAPTERS = tuple(
    _wrap(adapter)
    for adapter in (ns3.ROUTING, ns3.MOE, ns3.FABRIC_BALANCE, ns3.RUNTIME_LB)
)

__all__ = ["ADAPTERS", "GUEST_IMAGE", "GUEST_MEMORY"]
