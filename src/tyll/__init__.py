"""TYLL (Tiny List-based Language) reader.

Parses TYLL text into S-expressions: ``str`` and ``Number`` atoms, and tuples
(nil is the empty tuple).
"""

from .errors import TyllError, TyllSyntaxError
from .parser import TupleFactory, parse
from .sexpr import NIL, Atom, Integer, Number, Real, SExpr, is_atom, is_nil, is_tuple

__all__ = [
    "NIL",
    "Atom",
    "Integer",
    "Number",
    "Real",
    "SExpr",
    "TupleFactory",
    "TyllError",
    "TyllSyntaxError",
    "is_atom",
    "is_nil",
    "is_tuple",
    "parse",
]
