"""Compatibility alias for network_rsi.evolution.prompts."""

import sys

from network_rsi.evolution import prompts as _target

sys.modules[__name__] = _target
