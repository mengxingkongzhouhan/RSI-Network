"""Compatibility alias for network_rsi.reports.report."""

import sys

from network_rsi.reports import report as _target

sys.modules[__name__] = _target
