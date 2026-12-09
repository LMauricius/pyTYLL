"""TYLL data model: S-expressions built from atoms and tuples.

An S-expression (``SExpr``) is either:

- an **atom**: a ``str``, a ``Number``, or nil;
- a **tuple**: a Python ``tuple`` of S-expressions.

**nil** is the empty tuple ``NIL = ()`` and also an atom.

This module holds no parsing logic, so evaluators, interpreters and expanders
can depend on it alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import inf, log2
from typing import Final, TypeAlias

# ============================================================================
# Utilities
# ============================================================================

def _log2_magnitude(mantissa: int, base: int, exponent: int) -> float:
    """An upper bound of ``log2(abs(mantissa * base ** exponent))``, without computing the power.

    Why: ``Number`` keeps the exponent unevaluated, so ``1_+999999999`` costs
    nothing at parse time. ``Number.value`` must not silently allocate
    gigabytes either; it checks this estimate first and short-circuits to
    ``inf``/``0.0`` for a float and raises ``OverflowError`` for an int.
    The bound exceeds the true value by less than one bit (``bit_length``
    rounds the mantissa up to a power of two).
    """
    return mantissa.bit_length() + exponent * log2(base)


# Number.value refuses int results above this many bits (128 KiB of digits).
_INT_BITS: Final = 1 << 20

# Number.value gives float inf above and 0.0 below these magnitudes (floats span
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

    Equality is structural over the four fields: ``0x10 != 16`` and
    ``1.5 != 1.50``, but ``1.5_+1 == 15``. Evaluators compare values through
    ``value`` or their own numeric tower.
    """

    mantissa: int
    base: int
    exponent: int
    suffix: str = ""

    @property
    def is_integer(self) -> bool:
        """True when the exponent is non-negative, so ``value`` is an ``int``."""
        return self.exponent >= 0

    @property
    def value(self) -> int | float:
        # is_integer: mantissa * base ** exponent, OverflowError when unreasonably large.
        # Else the correctly rounded float: out of float range by the estimate ->
        # signed inf / 0.0, nothing computed; otherwise mantissa / base ** -exponent
        # (int true division is correctly rounded). The divisor is at most
        # _FLOAT_MIN_BITS larger than the mantissa, so its cost is bounded by the written digits.
        m, b, e = self.mantissa, self.base, self.exponent
        if not m:
            return 0 if e >= 0 else 0.0
        bits = _log2_magnitude(m, b, e)
        if e >= 0:
            if bits > _INT_BITS:
                raise OverflowError(f"integer value too large: {self!r}")
            return m * b ** e
        sign = -1.0 if m < 0 else 1.0  # copysign(x, m) overflows for a huge int m
        if bits > _FLOAT_MAX_BITS:
            return sign * inf
        if bits < _FLOAT_MIN_BITS:
            return sign * 0.0
        try:
            return m / b ** -e
        except OverflowError:
            return sign * inf


# ============================================================================
# S-expressions
# ============================================================================

# Canonical nil: the CPython empty tuple singleton.
NIL: Final[tuple[()]] = ()

Atom: TypeAlias = "str | Number"
SExpr: TypeAlias = "str | Number | tuple[SExpr, ...]"


def is_atom(x: SExpr) -> bool:
    """True for strings, numbers and nil."""
    return isinstance(x, (str, Number)) or x == ()


def is_tuple(x: SExpr) -> bool:
    """True for every tuple, including nil."""
    return isinstance(x, tuple)


def is_nil(x: SExpr) -> bool:
    """True for the empty tuple."""
    return x == ()
