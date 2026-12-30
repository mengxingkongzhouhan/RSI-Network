"""Algorithm formats and validation. Candidate Python is parsed, never imported."""

import hashlib
import re

from network_rsi.algorithms import cpp_controller as cc
from network_rsi.algorithms import policy
from network_rsi.core import InvalidCandidate, Program

def structure(source):
    # A conservative textual filter for whitespace, comment and literal-only edits.
    text = re.sub(r"//[^\n]*|/\*.*?\*/", " ", source, flags=re.S)
    tokens = re.findall(r"[a-zA-Z_]\w*|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[fFlLuU]*|\S", text)
    normalized = " ".join(
        "NUM" if t[0].isdigit() or t.startswith(".") and len(t) > 1 else t for t in tokens
    )
    return hashlib.sha256(normalized.encode()).hexdigest()


def controller(source):
    try:
        cc.check_source(source)
    except cc.Rejected as exc:
        raise InvalidCandidate(str(exc)) from exc
    return Program(source, structure(source))


def balance(source):
    try:
        tree, size = policy.parse_policy(source)
        key = policy.fingerprint(tree)
    except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        raise InvalidCandidate(str(exc)) from exc
    return Program(tree, key, {"ast_nodes": size})


def ub_cc(source):
    from network_rsi.algorithms.ub_cc import check_source

    check_source(source)
    return Program(source, structure(source))


def weights(tree, spec):
    jobs = []
    for case in spec["cases"]:
        try:
            weight = policy.evaluate_weight(tree, case)
        except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
            raise InvalidCandidate(f"{case['name']}: {exc}") from exc
        jobs.extend((case, seed, weight) for seed in spec["seeds"])
    return jobs


PARSERS = {"controller": controller, "balance": balance, "ub_cc": ub_cc}
