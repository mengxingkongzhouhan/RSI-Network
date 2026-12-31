"""Algorithm formats and validation. Candidate Python is parsed, never imported."""

from network_rsi.algorithms import cpp_controller as cc
from network_rsi.algorithms import policy
from network_rsi.core import InvalidCandidate, Program


def _cpp_program(source):
    from network_rsi.algorithms.cpp_fingerprint import fingerprints

    shape, parameters = fingerprints(source)
    return Program(source, shape, dict(structure_fingerprint=shape, parameter_fingerprint=parameters))


def structure(source):
    return _cpp_program(source).fingerprint


def controller(source):
    try:
        cc.check_source(source)
    except cc.Rejected as exc:
        raise InvalidCandidate(str(exc)) from exc
    return _cpp_program(source)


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
    return _cpp_program(source)


def ub_lb(source):
    from network_rsi.algorithms.ub_cc import check_source

    check_source(source, routing=True)
    return _cpp_program(source)


def weights(tree, spec):
    jobs = []
    for case in spec["cases"]:
        try:
            weight = policy.evaluate_weight(tree, case)
        except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
            raise InvalidCandidate(f"{case['name']}: {exc}") from exc
        jobs.extend((case, seed, weight) for seed in spec["seeds"])
    return jobs


PARSERS = {"controller": controller, "balance": balance, "ub_cc": ub_cc, "ub_lb": ub_lb}
