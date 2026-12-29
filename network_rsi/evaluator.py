"""Compatibility alias for network_rsi.legacy.evaluator."""

import sys

from network_rsi.legacy import evaluator as _target

evaluate = _target.evaluate
if __name__ == "network_rsi.evaluator":
    sys.modules[__name__] = _target
