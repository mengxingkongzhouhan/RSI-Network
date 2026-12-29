"""Compatibility alias for network_rsi.executors.qp_backend."""

import sys

from network_rsi.executors import qp_backend as _target

sys.modules[__name__] = _target
