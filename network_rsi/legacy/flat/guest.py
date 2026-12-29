"""Compatibility alias for network_rsi.executors.guest."""

import sys

from network_rsi.executors import guest as _target

sys.modules[__name__] = _target
