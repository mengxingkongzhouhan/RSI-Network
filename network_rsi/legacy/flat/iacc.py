"""Compatibility alias for network_rsi.scenarios.iacc."""

import sys

from network_rsi.scenarios import iacc as _target

sys.modules[__name__] = _target
