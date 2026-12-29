"""Compatibility alias for network_rsi.executors.runtime_lb."""

import sys

from network_rsi.executors import runtime_lb as _target

sys.modules[__name__] = _target
