"""Compatibility alias for network_rsi.scenarios.topology."""

import sys

from network_rsi.scenarios import topology as _target

sys.modules[__name__] = _target
