"""Compatibility alias for network_rsi.evolution.feedback."""

import sys

from network_rsi.evolution import feedback as _target

sys.modules[__name__] = _target
