"""Compatibility alias for network_rsi.core.registry."""

import sys

from network_rsi.core import registry as _target

sys.modules[__name__] = _target
