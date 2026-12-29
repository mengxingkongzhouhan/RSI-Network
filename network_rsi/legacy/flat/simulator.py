"""Compatibility alias for network_rsi.executors.simulator."""

import sys

from network_rsi.executors import simulator as _target

sys.modules[__name__] = _target
