"""Compatibility alias for network_rsi.legacy.whole_evaluator."""

import sys

from network_rsi.legacy import whole_evaluator as _target

evaluate = _target.evaluate
if __name__ == "network_rsi.whole_evaluator":
    sys.modules[__name__] = _target
