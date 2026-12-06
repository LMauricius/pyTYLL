"""TYLL data model: S-expressions built from atoms and tuples.

An S-expression (``SExpr``) is either:

- an **atom**: a ``str``, a ``Number`` (``Integer`` or ``Real``), or nil;
- a **tuple**: any non-``str`` iterable of S-expressions. The parser builds
  Python ``tuple`` objects by default (see ``parse(tuple_factory=...)``).

**nil** is the empty tuple and also an atom. The canonical nil is ``NIL = ()``;
any empty sized iterable counts as nil.

``str`` is iterable in Python, so it must always be tested first: a ``str`` is
an atom, never a tuple of characters.

This module holds no parsing logic, so evaluators, interpreters and expanders
can depend on it alone.
"""

from __future__ import annotations

from collections.abc import Iterable, Sized
from dataclasses import dataclass
from typing import Final, TypeAlias

# ============================================================================
# Utilities
# ============================================================================

def _pow_is_reasonable(base: int, exponent: int) -> bool:
    """Tell whether ``base ** abs(exponent)`` is cheap enough to compute eagerly.

    Why: ``Number`` keeps the exponent unevaluated, so ``1_+999999999`` costs
    nothing at parse time. ``Number.value`` must not silently allocate
    gigabytes either; it uses this guard to short-circuit to ``inf``/``0.0``
    for ``Real`` and to raise ``OverflowError`` for ``Integer``.
    """
    # Compare the bit length of the result against a fixed budget
    # (abs(exponent) * log2(base) <= limit), without computing the power.
    ...


# ============================================================================
# Numbers
# ============================================================================

@dataclass(frozen=True, slots=True)
class Number:
    """A TYLL number, stored exactly as written (no rounding, no eager power).

    The value is ``mantissa * base ** exponent``:

    - ``mantissa``: every significand digit (integer and fraction part) as one
      signed ``int``;
    - ``base``: 2, 8, 10 or 16, from the prefix;
    - ``exponent``: the written exponent minus the number of fraction digits;
    - ``suffix``: the rest of the word (usually a unit), escapes decoded.

    Equality is structural and includes the class: ``0x10 != 16`` and
    ``1.5 != 1.50``. Evaluators compare values through ``value`` or their own
    numeric tower.
    """

    mantissa: int
    base: int
    exponent: int
    suffix: str = ""

    @property
    def value(self) -> int | float:
        """The numeric value; overridden by ``Integer`` and ``Real``."""
        raise NotImplementedError


class Integer(Number):
    """A number written without a fraction part and with a non-negative exponent."""

    __slots__ = ()

    @property
    def value(self) -> int:
        # mantissa * base ** exponent, guarded by _pow_is_reasonable
        # (OverflowError when the result would be unreasonably large).
        ...


class Real(Number):
    """A number written with a fraction part or a negative exponent."""

    __slots__ = ()

    @property
    def value(self) -> float:
        # Correctly rounded float of mantissa * base ** exponent:
        # - exponent >= 0: float(mantissa * base ** exponent), inf when too large;
        # - exponent < 0: mantissa / base ** -exponent (int true division is
        #   correctly rounded), 0.0 when the divisor is unreasonably large.
        ...


# ============================================================================
# S-expressions
# ============================================================================

# Canonical nil: the CPython empty tuple singleton.
NIL: Final[tuple[()]] = ()

Atom: TypeAlias = "str | Number"
SExpr: TypeAlias = "str | Number | Iterable[SExpr]"


def is_atom(x: SExpr) -> bool:
    """True for strings, numbers and nil."""
    # str/Number first (str is iterable), then nil.
    ...


def is_tuple(x: SExpr) -> bool:
    """True for every non-``str`` iterable, including nil."""
    ...


def is_nil(x: SExpr) -> bool:
    """True for an empty sized non-``str`` iterable.

    An unsized iterable (a generator) is never reported as nil, since testing
    it would consume it.
    """
    ...
