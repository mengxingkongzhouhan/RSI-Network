"""Compatibility alias for network_rsi.evolution.offline."""

import sys

from network_rsi.evolution import offline as _target

sys.modules[__name__] = _target
