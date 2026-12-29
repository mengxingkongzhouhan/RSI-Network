"""Compatibility alias for network_rsi.evolution.trials."""

import sys

from network_rsi.evolution import trials as _target

sys.modules[__name__] = _target
