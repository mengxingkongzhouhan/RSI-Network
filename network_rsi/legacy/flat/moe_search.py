"""Compatibility alias for network_rsi.legacy.moe_search."""

import sys

from network_rsi.legacy import moe_search as _target

sys.modules[__name__] = _target
