"""Evaluate a small arithmetic language in Python notation. Never import candidate code."""
import ast
import hashlib
import math
import operator

INPUTS = ("cap_a", "cap_b", "bg_a", "bg_b", "delay_a", "delay_b", "offered")
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv}
FUNCS = {"min": min, "max": max, "abs": abs}
MAX_NODES = 300
MAX_CHARS = 4096


def checked(x):
    if type(x) not in (float, int) or not (-1e10 <= x <= 1e10) or not math.isfinite(x):
        raise ValueError("invalid numeric value")
    return float(x)


def parse_policy(source):
    if len(source) > MAX_CHARS:
        raise ValueError(f"policy has {len(source)} characters, limit {MAX_CHARS}. Shorten it.")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise ValueError(f"syntax error on line {exc.lineno}: {exc.msg}") from exc
    if len(tree.body) != 1:
        raise ValueError("return exactly one weight_a function without imports or other statements")
    size = sum(1 for _ in ast.walk(tree))
    if size > MAX_NODES:
        raise ValueError(f"{size} AST nodes, limit {MAX_NODES}. Simplify expressions or reuse locals.")
    f = tree.body[0]
    if (not isinstance(f, ast.FunctionDef) or f.name != "weight_a" or f.decorator_list
            or f.returns or getattr(f, "type_params", []) or f.args.defaults
            or f.args.kwonlyargs or f.args.posonlyargs or f.args.vararg or f.args.kwarg
            or any(x.annotation for x in f.args.args)
            or tuple(x.arg for x in f.args.args) != INPUTS or not isinstance(f.body[-1], ast.Return)):
        raise ValueError("keep the exact weight_a signature and end with return")
    return f, size


def fingerprint(f):
    """Canonicalize validated arithmetic without equating distinct scenario-dependent rules."""
    names = {}

    def key(n):
        if isinstance(n, ast.Name):
            return names.get(n.id, n.id)
        if isinstance(n, ast.Constant):
            return checked(n.value)
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id in FUNCS and not n.keywords):
            return (n.func.id, *(key(arg) for arg in n.args))
        if isinstance(n, ast.UnaryOp):
            return (type(n.op).__name__, key(n.operand))
        if isinstance(n, ast.BinOp):
            return (type(n.op).__name__, key(n.left), key(n.right))
        raise ValueError("unexpected policy expression")

    body = []
    for stmt in f.body[:-1]:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)):
            raise ValueError("only simple local assignments are allowed before return")
        body.append(key(stmt.value))
        names[stmt.targets[0].id] = ("local", len(body))
    body.append(key(f.body[-1].value))
    return hashlib.sha256(repr(body).encode()).hexdigest()


def weight(source, case):
    return evaluate_weight(parse_policy(source)[0], case)


def evaluate_weight(f, case):
    env = {k: checked(case[k]) for k in INPUTS}

    def calc(n):
        if isinstance(n, ast.Name) and n.id in env:
            return env[n.id]
        if isinstance(n, ast.Constant):
            return checked(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return checked(OPS[type(n.op)](calc(n.left), calc(n.right)))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return checked(calc(n.operand) * (-1 if isinstance(n.op, ast.USub) else 1))
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id in FUNCS and not n.keywords):
            return checked(FUNCS[n.func.id](*(calc(v) for v in n.args)))
        raise ValueError(f"line {n.lineno}: unsupported {type(n).__name__}. "
                         "Use defined variables, finite numbers, + - * / min max abs only.")

    for stmt in f.body[:-1]:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)):
            raise ValueError(f"line {stmt.lineno}: only simple local assignments are allowed before return")
        name = stmt.targets[0].id
        if name in INPUTS or name in FUNCS or not name.isascii() or name.startswith("_"):
            raise ValueError(f"line {stmt.lineno}: use a local ASCII name without leading _ or input/function shadowing")
        env[name] = calc(stmt.value)
    value = calc(f.body[-1].value)
    if not 0 <= value <= 1:
        raise ValueError(f"A weight {value:.6g} outside [0,1]. Clamp the result with min and max.")
    return value
