"""Parser: Rules.md sections 1 and 7 to 9, on top of the tokenizer.

Iterative with an explicit frame stack, so nesting depth is limited by memory,
not by Python's recursion limit.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from .sexpr import SExpr

TupleFactory = Callable[[list[SExpr]], Iterable[SExpr]]

# ============================================================================
# Frames
# ============================================================================

class _Frame:
    """One open bracket (or the top level) being filled.

    Fields (__slots__):
    - kind: "(", "[", "{" or "" for the top level;
    - pos: offset of the opening bracket, for 11.2 errors;
    - items: finished items of this tuple;
    - entry: expressions of the current list/dict entry;
    - bracketed: the last expression added to ``entry`` was written as a
      bracket (list unwrapping looks at how an entry is written, 8.3.2);
    - colon: index of the ``:`` in ``entry`` for dict pairs, or -1.
    """

    ...


# ============================================================================
# Entry finishing
# ============================================================================

def _end_list_entry(frame: _Frame, ender: str, make: TupleFactory) -> None:
    """Close the current list entry (8.3, 8.4); ``ender`` is ``,`` ``;`` ``\\n`` or ``]``.

    - ``;``: extend items with the entry, or add nil when empty;
    - non-empty: exactly one bracketed expression -> add it, else add make(entry);
    - empty: ``,`` -> add nil; newline or ``]`` -> nothing.
    """
    ...


def _end_dict_entry(frame: _Frame, ender: str, make: TupleFactory, src: str, pos: int) -> None:
    """Close the current dict entry (9.3 to 9.6).

    - ``;``: a colon -> 11.7; extend items, or add nil when empty;
    - entry or colon present: no colon -> 11.7; add make([side(key), side(value)])
      where side() is nil / the single expression / make(expressions);
    - empty: ``,`` -> 11.8; newline or ``}`` -> nothing.
    A second colon is rejected when it arrives (parse loop), so its own position is reported.
    """
    ...


# ============================================================================
# Public API
# ============================================================================

def parse(source: str, *, tuple_factory: TupleFactory = tuple) -> SExpr:
    """Parse a whole TYLL document into one S-expression.

    ``tuple_factory`` builds every tuple (including nil) from a fresh list the
    parser no longer uses, so ``lambda xs: xs`` yields lists without copying.

    Raises ``TyllSyntaxError`` on any rule of Rules.md section 11.

    Flow over tokenize(source), with stack = [_Frame("")]:
    - ATOM: append to the current frame (word nil -> tuple_factory([]));
    - OPEN: push a frame;
    - CLOSE: mismatch or empty stack -> 11.2; finish the open entry
      (list/dict), pop, append tuple_factory(items) to the parent as bracketed;
    - SEP: in a tuple/top -> one-character atom; in a list ``,``/``;`` end the
      entry and ``:`` is an atom; in a dict ``,``/``;`` end the entry and ``:``
      marks the split (second one -> 11.7);
    - NEWLINE: ends the entry in a list/dict, ignored elsewhere;
    - top-level append when the top already holds one expression -> 11.1;
    - EOF: open frame left -> 11.2 at its bracket; result is the single
      top-level expression, or nil when there is none.
    """
    ...
