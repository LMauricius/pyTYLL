"""Character classes of Rules.md section 2, and comment openers/closers (5.1).

Classification is the hottest path of the lexer, so ASCII uses a precomputed
table and non-ASCII characters are classified once by Unicode category and
memoized.
"""

from __future__ import annotations

import unicodedata
from functools import cache
from typing import Final

# ============================================================================
# Classes
# ============================================================================
# Small ints, so the lexer dispatches with cheap int comparisons.

WORD: Final = 0       # letters, digits, . _ ' and other non-ASCII (escapes handled by the lexer)
OPERATOR: Final = 1   # ! $ % & * + - / < = > ? @ ^ | ~ ` and non-ASCII Sm
PUNCT: Final = 2      # non-ASCII P* (Pc Pd Ps Pe Pi Pf Po), one atom per character
SPACE: Final = 3      # space, tab
NEWLINE: Final = 4    # LF and CR (the lexer accepts CR only before LF)
OPEN: Final = 5       # ( [ {
CLOSE: Final = 6      # ) ] }
SEPARATOR: Final = 7  # , ; :
QUOTE: Final = 8      # "
BACKSLASH: Final = 9  # \
HASH: Final = 10      # #
FORBIDDEN: Final = 11 # Cc (except tab, LF, CR), Cf, Z* except space


# ============================================================================
# ASCII table
# ============================================================================

def _ascii_table() -> tuple[int, ...]:
    """Build the ASCII table once at import.

    Why a function: keeps the temporary list and loop names out of the module.
    Everything not listed (other control characters, DEL) is FORBIDDEN.
    """
    table = [FORBIDDEN] * 128
    for chars, cls in (
        ("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._'", WORD),
        ("!$%&*+-/<=>?@^|~`", OPERATOR),
        (" \t", SPACE),
        ("\n\r", NEWLINE),
        ("([{", OPEN),
        (")]}", CLOSE),
        (",;:", SEPARATOR),
        ('"', QUOTE),
        ("\\", BACKSLASH),
        ("#", HASH),
    ):
        for c in chars:
            table[ord(c)] = cls
    return tuple(table)


# 128 entries indexed by ord(c).
_ASCII: Final[tuple[int, ...]] = _ascii_table()


# ============================================================================
# Lookup
# ============================================================================

@cache
def _classify_unicode(c: str) -> int:
    """Classify one non-ASCII character by its Unicode category.

    Why separate and memoized: ``unicodedata.category`` is comparatively slow,
    while real files reuse a handful of non-ASCII characters.
    Mapping: Sm -> OPERATOR; P* -> PUNCT; Cc, Cf, Z* -> FORBIDDEN; else WORD.
    Note: non-ASCII Sc/Sk are WORD (only ASCII $ ^ ` are operators).
    """
    cat = unicodedata.category(c)
    if cat == "Sm":
        return OPERATOR
    if cat[0] == "P":
        return PUNCT
    if cat in ("Cc", "Cf") or cat[0] == "Z":
        return FORBIDDEN
    return WORD


def classify(c: str) -> int:
    """Class of one character outside strings and comments."""
    # ASCII table hit, else _classify_unicode.
    o = ord(c)
    return _ASCII[o] if o < 128 else _classify_unicode(c)


def is_opener(c: str) -> bool:
    """Block comment opener: | ( [ { or Unicode Ps/Pi."""
    return c in "|([{" if c < "\x80" else unicodedata.category(c) in ("Ps", "Pi")


def is_closer(c: str) -> bool:
    """Block comment closer: | ) ] } or Unicode Pe/Pf."""
    return c in "|)]}" if c < "\x80" else unicodedata.category(c) in ("Pe", "Pf")
