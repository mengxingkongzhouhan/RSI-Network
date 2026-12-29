"""Compatibility alias for network_rsi.algorithms.cpp_controller."""

import sys

from network_rsi.algorithms import cpp_controller as _target

sys.modules[__name__] = _target
