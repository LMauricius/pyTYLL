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
from math import copysign, inf, log2
from typing import Final, TypeAlias

# ============================================================================
# Utilities
# ============================================================================

def _log2_magnitude(mantissa: int, base: int, exponent: int) -> float:
    """An upper bound of ``log2(abs(mantissa * base ** exponent))``, without computing the power.

    Why: ``Number`` keeps the exponent unevaluated, so ``1_+999999999`` costs
    nothing at parse time. ``Number.value`` must not silently allocate
    gigabytes either; it checks this estimate first and short-circuits to
    ``inf``/``0.0`` for ``Real`` and raises ``OverflowError`` for ``Integer``.
    The bound exceeds the true value by less than one bit (``bit_length``
    rounds the mantissa up to a power of two).
    """
    return mantissa.bit_length() + exponent * log2(base)


# Integer.value refuses results above this many bits (128 KiB of digits).
_INT_BITS: Final = 1 << 20

# Real.value gives inf above and 0.0 below these magnitudes (floats span
# 2**-1074 to 2**1024; the margin covers the estimate's error).
_FLOAT_MAX_BITS: Final = 1100
_FLOAT_MIN_BITS: Final = -1100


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
        # mantissa * base ** exponent, guarded by _log2_magnitude
        # (OverflowError when the result would be unreasonably large).
        m = self.mantissa
        if not m:
            return 0
        if _log2_magnitude(m, self.base, self.exponent) > _INT_BITS:
            raise OverflowError(f"integer value too large: {self!r}")
        return m * self.base ** self.exponent


class Real(Number):
    """A number written with a fraction part or a negative exponent."""

    __slots__ = ()

    @property
    def value(self) -> float:
        # Correctly rounded float of mantissa * base ** exponent:
        # - out of float range by the estimate -> signed inf / 0.0, nothing computed;
        # - exponent >= 0: float(mantissa * base ** exponent), inf on overflow;
        # - exponent < 0: mantissa / base ** -exponent (int true division is
        #   correctly rounded). The divisor is at most _FLOAT_MIN_BITS larger
        #   than the mantissa, so its cost is bounded by the written digits.
        m, b, e = self.mantissa, self.base, self.exponent
        if not m:
            return 0.0
        bits = _log2_magnitude(m, b, e)
        if bits > _FLOAT_MAX_BITS:
            return copysign(inf, m)
        if bits < _FLOAT_MIN_BITS:
            return copysign(0.0, m)
        try:
            return float(m * b ** e) if e >= 0 else m / b ** -e
        except OverflowError:
            return copysign(inf, m)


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
    return isinstance(x, (str, Number)) or is_nil(x)


def is_tuple(x: SExpr) -> bool:
    """True for every non-``str`` iterable, including nil."""
    return not isinstance(x, str) and isinstance(x, Iterable)


def is_nil(x: SExpr) -> bool:
    """True for an empty sized non-``str`` iterable.

    An unsized iterable (a generator) is never reported as nil, since testing
    it would consume it.
    """
    return not isinstance(x, str) and isinstance(x, Iterable) and isinstance(x, Sized) and not len(x)
