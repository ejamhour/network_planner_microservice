"""Numeric expressions over JSON fields. Never execute client code."""
import ast
from functools import lru_cache
import math
import operator

from cisei_lib.rf import rssi_model as rf

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FUNCTIONS = {"math.log10": math.log10, "abs": abs, "min": min, "max": max,
             **{key: getattr(rf, key) for key in ("eq", "ne", "lt", "le", "gt", "ge")}}


def number(x):
    if not rf.is_number(x):
        raise TypeError("Expected a finite number")
    return float(x)


def compile_node(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float, str):
        return lambda row: node.value
    if isinstance(node, (ast.Name, ast.Attribute)):
        keys = []
        while isinstance(node, ast.Attribute):
            keys.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name) or node.id not in {"measures", "features", "tx", "rx"}:
            raise ValueError("Unknown calibration field")
        path = ".".join([node.id, *reversed(keys)])
        return lambda row: rf.get_nested(row, path)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = compile_node(node.operand)
        sign = -1 if isinstance(node.op, ast.USub) else 1
        return lambda row: sign * number(operand(row))
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        left, right = compile_node(node.left), compile_node(node.right)
        op = OPS[type(node.op)]
        return lambda row: op(number(left(row)), number(right(row)))
    if isinstance(node, ast.Call) and not node.keywords:
        fn = FUNCTIONS.get(ast.unparse(node.func))
        if fn:
            args = [compile_node(a) for a in node.args]
            return lambda row: fn(*(a(row) for a in args))
    raise ValueError("Unsupported calibration expression")


@lru_cache(maxsize=512)
def compile_expression(expr):
    if not isinstance(expr, str) or len(expr) > 1024:
        raise ValueError("Invalid calibration expression")
    return compile_node(ast.parse(expr, mode="eval").body)


def evaluate(record, expr, default=None):
    fn = compile_expression(expr)
    try:
        return number(fn(record))
    except (ArithmeticError, ValueError, TypeError, KeyError):
        return default
