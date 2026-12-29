"""Compatibility alias for network_rsi.algorithms.policy."""

import sys

from network_rsi.algorithms import policy as _target

sys.modules[__name__] = _target
