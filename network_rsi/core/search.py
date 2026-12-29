"""Search-engine contract. Search engines propose candidates; they do not own runs."""

from typing import Any, Protocol, runtime_checkable

from network_rsi.core.specs import ExperimentSpec


@runtime_checkable
class SearchEngine(Protocol):
    name: str

    def validate(self, spec: ExperimentSpec) -> None:
        """Reject a search configuration before any simulation or model call."""

    def run(self, exp: Any, spec: ExperimentSpec, initial: str) -> dict:
        """Run the optimizer against the development-stage evaluator."""


__all__ = ["SearchEngine"]
