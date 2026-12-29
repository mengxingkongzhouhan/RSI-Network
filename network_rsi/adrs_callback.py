"""Compatibility alias for network_rsi.evolution.adrs_callback."""

import sys

from network_rsi.evolution import adrs_callback as _target

evaluate = _target.evaluate
if __name__ == "network_rsi.adrs_callback":
    sys.modules[__name__] = _target
