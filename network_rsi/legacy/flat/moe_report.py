"""Compatibility alias for network_rsi.reports.moe_report."""

import sys

from network_rsi.reports import moe_report as _target

sys.modules[__name__] = _target
