"""Compatibility alias for network_rsi.scenarios.moe."""

import sys

from network_rsi.scenarios import moe as _target

sys.modules[__name__] = _target
