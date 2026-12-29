"""Composable network algorithm experiments and optimization."""

from pathlib import Path

# Search old flat import names only after normal package resolution.
__path__.append(str(Path(__file__).parent / "legacy" / "flat"))
