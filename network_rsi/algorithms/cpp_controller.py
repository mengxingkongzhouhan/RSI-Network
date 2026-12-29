"""Portable validation and seed for the complete C++ policy interface."""

import re

from network_rsi.core.paths import ROOT

NS3 = ROOT / "ns3"
LIMIT = 32000


class Rejected(ValueError):
    pass


def seed():
    # Materialize all of the original algorithm, not a call to a hidden allocator.
    body = (NS3 / "iacc.h").read_text(encoding="utf8")
    body = "\n".join(line for line in body.splitlines() if not line.startswith("#"))
    return body + "\n\n" + (NS3 / "seed-adapter.inc").read_text(encoding="utf8")


def check_source(source):
    if len(source) > LIMIT or not re.search(r"\b(struct|class)\s+Policy\b", source):
        raise Rejected(f"Expected one complete C++ Policy, up to {LIMIT} characters")
    # Keep the host compiler's source inputs fixed. In particular, reject
    # preprocessor directives, alternate '#' tokens, line splicing and assembler.
    if re.search(r"#|%:|\?\?|\\|\x00|__|\b(?:asm|_Pragma|import|module)\b", source):
        raise Rejected("No preprocessor, includes, escapes, compiler extensions or assembly")
    if not source.isascii():
        raise Rejected("Use ASCII only, including comments")
