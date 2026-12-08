"""TYLL (Tiny List-based Language) reader.

Parses TYLL text into S-expressions: ``str`` and ``Number`` atoms, and tuples
(nil is the empty tuple). ``Context`` expands and evaluates them.
"""

from .context import (
    Context, Evaluator, Expander, Expansion, FrozenNameSet, Function, Hook, Lists, NameSet, Predicate,
    Processor, Registry, name_key,
)
from .errors import TyllError, TyllEvalError, TyllSyntaxError
from .parser import TupleFactory, parse
from .sexpr import NIL, Atom, Integer, Number, Real, SExpr, is_atom, is_nil, is_tuple

__all__ = [
    "NIL",
    "Atom",
    "Context",
    "Evaluator",
    "Expander",
    "Expansion",
    "FrozenNameSet",
    "Function",
    "Hook",
    "Integer",
    "Lists",
    "NameSet",
    "Number",
    "Predicate",
    "Processor",
    "Real",
    "Registry",
    "SExpr",
    "TupleFactory",
    "TyllError",
    "TyllEvalError",
    "TyllSyntaxError",
    "is_atom",
    "is_nil",
    "is_tuple",
    "name_key",
    "parse",
]
