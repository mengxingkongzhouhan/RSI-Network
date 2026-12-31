"""Compatibility facade for the old module name.

The composition root is :mod:`network_rsi.core.catalog`; experiment execution is
in :mod:`network_rsi.core.runner`.  This module only exposes the same process-wide
catalog for callers that prefer a single import location.
"""

from network_rsi.core.catalog import CATALOG, filter_spec
from network_rsi.core.runner import ExperimentRunner
from network_rsi.core.specs import (
    ExperimentSpec,
    experiment_from_dict,
    experiment_to_dict,
    load_preset,
    parse_experiment,
)

ALGORITHMS = CATALOG.algorithms
SCENARIOS = CATALOG.scenarios
SEEDS = CATALOG.seeds
ENVIRONMENT_SPECS = CATALOG.environment_specs
ENVIRONMENTS = CATALOG.adapters


def source(value, task, base):
    return CATALOG.source(value, task, base)


def assemble(folder, spec: ExperimentSpec):
    return CATALOG.experiment(folder, spec)


def launch(root, config, base, *, live=False, key=None, model_config=None):
    spec = parse_experiment(config, base)
    return ExperimentRunner(CATALOG, root).run(
        spec, live=live, key=key, model_config=model_config
    )


__all__ = [
    "ALGORITHMS",
    "CATALOG",
    "ENVIRONMENT_SPECS",
    "ENVIRONMENTS",
    "ExperimentRunner",
    "ExperimentSpec",
    "SCENARIOS",
    "SEEDS",
    "assemble",
    "experiment_from_dict",
    "experiment_to_dict",
    "filter_spec",
    "launch",
    "load_preset",
    "parse_experiment",
    "source",
]
