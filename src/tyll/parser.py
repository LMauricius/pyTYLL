"""Parser: Rules.md sections 1 and 7 to 9, on top of the tokenizer.

Iterative with an explicit frame stack, so nesting depth is limited by memory,
not by Python's recursion limit.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ._lexer import ATOM, CLOSE, NEWLINE, OPEN, SEP, tokenize
from .errors import TyllSyntaxError
from .sexpr import SExpr

TupleFactory = Callable[[list[SExpr]], Iterable[SExpr]]

_OPENER = {")": "(", "]": "[", "}": "{"}  # closing bracket -> its opening bracket

# ============================================================================
# Utilities
# ============================================================================

def _side(exprs: list[SExpr], make: TupleFactory) -> SExpr:
    """One side of a dictionary pair: nil, the single expression, or a tuple (9.5).

    Why: keys and values follow the same rule, unlike list entries, which
    always wrap (8.3.3).
    """
    if not exprs:
        return make([])
    return exprs[0] if len(exprs) == 1 else make(exprs)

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

    __slots__ = ("kind", "pos", "items", "entry", "bracketed", "colon")

    def __init__(self, kind: str, pos: int) -> None:
        self.kind = kind
        self.pos = pos
        self.items: list[SExpr] = []
        self.entry: list[SExpr] = []
        self.bracketed = False
        self.colon = -1

    def append(self, x: SExpr, bracketed: bool, src: str, pos: int) -> None:
        """Add a finished expression: to ``items`` in a tuple, to ``entry`` in a list/dict.

        ``pos`` is where ``x`` starts, for the 11.1 error at the top level.
        """
        kind = self.kind
        if kind == "(":
            self.items.append(x)
        elif kind:
            self.entry.append(x)
            self.bracketed = bracketed
        elif self.items:
            raise TyllSyntaxError("more than one top-level expression", src, pos, "11.1")
        else:
            self.items.append(x)


# ============================================================================
# Entry finishing
# ============================================================================

def _end_list_entry(frame: _Frame, ender: str, make: TupleFactory) -> None:
    """Close the current list entry (8.3, 8.4); ``ender`` is ``,`` ``;`` ``\\n`` or ``]``.

    - ``;``: extend items with the entry, or add nil when empty;
    - non-empty: exactly one bracketed expression -> add it, else add make(entry);
    - empty: ``,`` -> add nil; newline or ``]`` -> nothing.
    """
    entry = frame.entry
    if ender == ";":
        if entry:
            frame.items.extend(entry)
        else:
            frame.items.append(make([]))
    elif entry:
        frame.items.append(entry[0] if len(entry) == 1 and frame.bracketed else make(entry))
    elif ender == ",":
        frame.items.append(make([]))
        return
    else:
        return
    # make() may keep the list (lambda xs: xs), so never reuse it.
    frame.entry = []


def _end_dict_entry(frame: _Frame, ender: str, make: TupleFactory, src: str, pos: int) -> None:
    """Close the current dict entry (9.3 to 9.6).

    - ``;``: a colon -> 11.7; extend items, or add nil when empty;
    - entry or colon present: no colon -> 11.7; add make([side(key), side(value)])
      where side() is nil / the single expression / make(expressions);
    - empty: ``,`` -> 11.8; newline or ``}`` -> nothing.
    A second colon is rejected when it arrives (parse loop), so its own position is reported.
    """
    entry, colon = frame.entry, frame.colon
    if ender == ";":
        if colon >= 0:
            raise TyllSyntaxError("':' in a raw dictionary entry", src, pos, "11.7")
        if entry:
            frame.items.extend(entry)
        else:
            frame.items.append(make([]))
            return
    elif entry or colon >= 0:
        if colon < 0:
            raise TyllSyntaxError("dictionary entry without ':'", src, pos, "11.7")
        frame.items.append(make([_side(entry[:colon], make), _side(entry[colon:], make)]))
        frame.colon = -1
    elif ender == ",":
        raise TyllSyntaxError("empty dictionary entry before ','", src, pos, "11.8")
    else:
        return
    frame.entry = []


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
    make = tuple_factory
    top = frame = _Frame("", 0)
    stack = [top]
    for kind, value, pos in tokenize(source):
        if kind == ATOM:
            frame.append(make([]) if value is None else value, False, source, pos)
        elif kind == OPEN:
            frame = _Frame(value, pos)
            stack.append(frame)
        elif kind == CLOSE:
            if frame.kind != _OPENER[value]:  # the top level ("") never matches
                raise TyllSyntaxError(f"unmatched {value!r}", source, pos, "11.2")
            if frame.kind == "[":
                _end_list_entry(frame, value, make)
            elif frame.kind == "{":
                _end_dict_entry(frame, value, make, source, pos)
            stack.pop()
            done = frame
            frame = stack[-1]
            frame.append(make(done.items), True, source, done.pos)
        elif kind == SEP:
            if frame.kind == "[" and value != ":":
                _end_list_entry(frame, value, make)
            elif frame.kind == "{":
                if value != ":":
                    _end_dict_entry(frame, value, make, source, pos)
                elif frame.colon >= 0:
                    raise TyllSyntaxError("second ':' in a dictionary entry", source, pos, "11.7")
                else:
                    frame.colon = len(frame.entry)
            else:
                frame.append(value, False, source, pos)
        elif kind == NEWLINE:
            if frame.kind == "[":
                _end_list_entry(frame, "\n", make)
            elif frame.kind == "{":
                _end_dict_entry(frame, "\n", make, source, pos)
    if frame is not top:
        raise TyllSyntaxError(f"unclosed {frame.kind!r}", source, frame.pos, "11.2")
    return top.items[0] if top.items else make([])
