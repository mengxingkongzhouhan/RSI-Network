"""Algorithm formats and validation. Candidate Python is parsed, never imported."""

import ast
import hashlib
import json
import re

from network_rsi.algorithms import cpp_controller as cc
from network_rsi.algorithms import policy
from network_rsi.algorithms.policy import MAX_CHARS
from network_rsi.core import Algorithm, InvalidCandidate, Program, digest

NAMES = ("alpha", "beta", "rho", "eta", "guard_us", "refresh_us")
BOUNDS = ((1, 32), (1, 32), (0.01, 1), (0.1, 1), (0, 100), (0.2, 100))


def parse(code):
    if len(code) > MAX_CHARS:
        raise ValueError("policy too long")
    tree = ast.parse(code)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError("expected one iacc_params function")
    f = tree.body[0]
    if (
        f.name != "iacc_params"
        or f.decorator_list
        or f.returns
        or getattr(f, "type_params", [])
        or list(ast.iter_child_nodes(f.args))
        or len(f.body) != 1
        or not isinstance(f.body[0], ast.Return)
        or not isinstance(f.body[0].value, ast.Tuple)
        or len(f.body[0].value.elts) != len(NAMES)
    ):
        raise ValueError("use def iacc_params(): return (six numeric constants)")
    params = []
    for node, name, (lo, hi) in zip(f.body[0].value.elts, NAMES, BOUNDS):
        if (
            not isinstance(node, ast.Constant)
            or type(node.value) not in (float, int)
            or not lo <= node.value <= hi
        ):
            raise ValueError(f"{name} must be a numeric literal in [{lo}, {hi}]")
        params.append(round(node.value * 1000))
    return tuple(params)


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


def parameters(source):
    try:
        values = parse(source)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise InvalidCandidate(str(exc)) from exc
    return Program(
        values, digest(repr(values)), {"parameters": {k: v / 1000 for k, v in zip(NAMES, values)}}
    )


def balance(source):
    try:
        tree, size = policy.parse_policy(source)
        key = policy.fingerprint(tree)
    except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        raise InvalidCandidate(str(exc)) from exc
    return Program(tree, key, {"ast_nodes": size})


def weights(tree, spec):
    jobs = []
    for case in spec["cases"]:
        try:
            weight = policy.evaluate_weight(tree, case)
        except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
            raise InvalidCandidate(f"{case['name']}: {exc}") from exc
        jobs.extend((case, seed, weight) for seed in spec["seeds"])
    return jobs


RDMA_MODES = {"dcqcn": 1, "hpcc": 3, "timely": 7}


def rdma(source):
    try:
        name = json.loads(source)
    except ValueError as exc:
        raise InvalidCandidate("expected a JSON protocol name") from exc
    if not isinstance(name, str) or name not in RDMA_MODES:
        raise InvalidCandidate("expected dcqcn, hpcc or timely")
    return Program(RDMA_MODES[name], digest(name), {"protocol": name})


RDMA = Algorithm("cc.rdma.v1", ".json", rdma)
RDMA_POLICY = Algorithm("cc.rdma.policy.v1", ".cpp", controller)
CONTROLLER = Algorithm("cc.global.v1", ".cpp", controller)
RUNTIME_LB = Algorithm("lb.global.v1", ".cpp", controller)
PARAMETERS = Algorithm("cc.iacc.params.v1", ".py", parameters)
BALANCE = Algorithm("lb.weight.v1", ".py", balance)
FABRIC_BALANCE = Algorithm("lb.ep128.v1", ".py", balance)
