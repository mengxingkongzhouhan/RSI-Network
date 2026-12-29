"""Compatibility alias for network_rsi.algorithms.whole_policy."""

import sys

from network_rsi.algorithms import whole_policy as _target

sys.modules[__name__] = _target
