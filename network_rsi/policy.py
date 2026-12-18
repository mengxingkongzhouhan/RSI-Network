"""Evaluate a small arithmetic language in Python notation. Never import candidate code."""
import ast
import math
import operator

INPUTS = ("cap_a", "cap_b", "bg_a", "bg_b", "delay_a", "delay_b", "offered")
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv}
FUNCS = {"min": min, "max": max, "abs": abs}


def checked(x):
    if type(x) not in (float, int) or not (-1e10 <= x <= 1e10) or not math.isfinite(x):
        raise ValueError("invalid numeric value")
    return float(x)


def weight(source, case):
    if len(source) > 4096:
        raise ValueError("policy too long")
    tree = ast.parse(source)
    if len(tree.body) != 1 or sum(1 for _ in ast.walk(tree)) > 150:
        raise ValueError("expected one short function")
    f = tree.body[0]
    if (not isinstance(f, ast.FunctionDef) or f.name != "weight_a" or f.decorator_list
            or f.returns or getattr(f, "type_params", []) or f.args.defaults
            or f.args.kwonlyargs or f.args.posonlyargs or f.args.vararg or f.args.kwarg
            or any(x.annotation for x in f.args.args)
            or tuple(x.arg for x in f.args.args) != INPUTS or not isinstance(f.body[-1], ast.Return)):
        raise ValueError("keep the exact weight_a signature and end with return")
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
        raise ValueError("only numeric expressions with + - * / min max abs are allowed")

    for stmt in f.body[:-1]:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)):
            raise ValueError("only simple local assignments are allowed")
        name = stmt.targets[0].id
        if name in INPUTS or name in FUNCS or not name.isascii() or name.startswith("_"):
            raise ValueError("invalid local variable name")
        env[name] = calc(stmt.value)
    value = calc(f.body[-1].value)
    if not 0 <= value <= 1:
        raise ValueError("A weight must be in [0,1]")
    return value
