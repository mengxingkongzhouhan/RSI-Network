"""Compatibility alias for network_rsi.algorithms.initial_program."""

import sys

from network_rsi.algorithms import initial_program as _target

sys.modules[__name__] = _target
