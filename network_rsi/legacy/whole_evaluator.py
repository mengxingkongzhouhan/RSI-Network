"""Compatibility entry point for ADRS runs created before the shared callback."""

from network_rsi import algorithms, executors
from network_rsi.algorithms import structure
from network_rsi.evolution.prompts import CONTROLLER as PROMPT
from network_rsi.legacy.moe_evaluator import legacy_evaluate


def evaluate(program_path):
    return legacy_evaluate(program_path, algorithms.CONTROLLER, executors.MOE)


__all__ = ["structure", "PROMPT", "evaluate"]
