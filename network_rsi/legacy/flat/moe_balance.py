"""Compatibility alias for network_rsi.executors.moe_balance."""

import sys

from network_rsi.executors import moe_balance as _target

sys.modules[__name__] = _target
