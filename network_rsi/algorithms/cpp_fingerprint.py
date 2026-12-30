"""Syntax-based C++ search keys. Compilation is still the validity check."""

from decimal import Decimal, DecimalException, localcontext
from hashlib import sha256

from tree_sitter import Language, Parser
import tree_sitter_cpp


CPP = Language(tree_sitter_cpp.language())
SCOPES = {
    "function_definition",
    "compound_statement",
    "for_statement",
    "for_range_loop",
    "if_statement",
    "while_statement",
    "switch_statement",
    "lambda_expression",
}


def _local_names(node):
    """Yield simple parameter/local declarators, including references and arrays."""
    for decl in node.children_by_field_name("declarator"):
        while decl.type in {
            "init_declarator",
            "pointer_declarator",
            "reference_declarator",
            "array_declarator",
        }:
            inner = decl.child_by_field_name("declarator")
            if inner is None and decl.type == "reference_declarator" and decl.named_children:
                inner = decl.named_children[-1]
            if inner is None:
                break
            decl = inner
        if decl.type == "identifier":
            yield decl.start_byte


def _numeric_key(text):
    """Canonicalize decimal floats without merging overloads or rounding to float64."""
    text = text.replace(b"'", b"")
    value = text.lower()
    if value.startswith((b"0x", b"0b")) or (b"." not in value and b"e" not in value):
        return text
    suffix = value[-1:] if value.endswith((b"f", b"l")) else b""
    try:
        with localcontext() as context:
            context.prec = len(value)
            number = Decimal(value.removesuffix(suffix).decode("ascii"))
            return b"@decimal" + str(number.normalize()).encode() + suffix
    except DecimalException:
        return text


def fingerprints(source):
    """Return a structural key and a second key retaining numeric values."""
    data = source.encode()
    root = Parser(CPP).parse(data).root_node
    if root.has_error:
        # Never merge ambiguous or malformed programs via a partial syntax tree.
        raw = sha256(data).hexdigest()
        return raw, raw

    shape, params = sha256(), sha256()
    types = {}
    scopes = [{}]
    declarations = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if node is None:
            scopes.pop()
            continue
        kind = node.type
        if kind == "comment":
            continue
        if kind in SCOPES:
            scopes.append({})
            stack.append(None)
        if kind in {"class_specifier", "struct_specifier"}:
            name = node.child_by_field_name("name")
            if name and name.type == "type_identifier" and name.text != b"Policy":
                types.setdefault(name.text, f"@type{len(types)}".encode())
        if len(scopes) > 1 and kind in {"declaration", "parameter_declaration", "for_range_loop"}:
            declarations.update(_local_names(node))
        if node.child_count and kind not in {
            "string_literal",
            "raw_string_literal",
            "char_literal",
        }:
            stack.extend(reversed(node.children))
            continue
        text = node.text
        if kind == "identifier" and node.parent.type != "qualified_identifier":
            if node.start_byte in declarations:
                scopes[-1][text] = f"@local{len(scopes)}_{len(scopes[-1])}".encode()
            for scope in reversed(scopes):
                if text in scope:
                    text = scope[text]
                    break
            else:
                if node.parent.type in {"function_declarator", "destructor_name"}:
                    text = types.get(text, text)
        elif kind in {"type_identifier", "namespace_identifier"}:
            text = types.get(text, text)
        # Separate tokens even when punctuation is adjacent. Preserve unary signs.
        if kind == "number_literal":
            if text.startswith((b"+", b"-")):
                shape.update(text[:1] + b"\0")
                params.update(text[:1] + b"\0")
                text = text[1:]
            shape.update(b"@number\0")
            params.update(_numeric_key(text) + b"\0")
        else:
            token = text + b"\0"
            shape.update(token)
            params.update(token)
    return shape.hexdigest(), params.hexdigest()
