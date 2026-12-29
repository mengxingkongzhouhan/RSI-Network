"""Compatibility alias for network_rsi.legacy.moe_evaluator."""

import sys

from network_rsi.legacy import moe_evaluator as _target

evaluate = _target.evaluate
if __name__ == "network_rsi.moe_evaluator":
    sys.modules[__name__] = _target
