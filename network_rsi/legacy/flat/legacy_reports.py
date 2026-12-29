"""Compatibility alias for network_rsi.reports.legacy_reports."""

import sys

from network_rsi.reports import legacy_reports as _target

sys.modules[__name__] = _target
