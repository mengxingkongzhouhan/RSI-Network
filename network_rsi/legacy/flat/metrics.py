"""Compatibility alias for network_rsi.evaluation.metrics."""

import sys

from network_rsi.evaluation import metrics as _target

sys.modules[__name__] = _target
