"""Tokenizer: Rules.md sections 2 to 6 and 10.

Produces tokens lazily, so memory stays independent of file size apart from the
parsed result. Comments, spaces and line continuations produce no tokens;
they only mark a **gap**, which the sign rule (3.6) needs.

A token is a plain tuple ``(kind, value, pos)`` (cheapest Python record):

- ``ATOM``: value is a finished ``str`` or ``Number``, or ``None`` for the word nil
  (the parser turns it into ``tuple_factory([])``);
- ``OPEN`` / ``CLOSE``: value is the bracket character;
- ``SEP``: value is ``,`` ``;`` or ``:`` (the parser decides its role);
- ``NEWLINE``: value is ``None``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

from .sexpr import Number

ATOM: Final = 0
OPEN: Final = 1
CLOSE: Final = 2
SEP: Final = 3
NEWLINE: Final = 4

Token = tuple[int, "str | Number | None", int]

# ============================================================================
# Utilities
# ============================================================================

def _decode_escape(src: str, pos: int, out: list[str], pending: bytearray) -> int:
    """Decode one escape sequence at ``src[pos] == "\\"``; return the next position.

    Why shared: words, number suffixes and normal strings decode escapes
    identically (10.1).
    - ``\\xhh`` appends to ``pending`` (a run of raw bytes);
    - anything else first flushes ``pending`` into ``out`` (strict UTF-8 decode,
      TyllSyntaxError 11.6 on invalid bytes), then appends its character;
    - ``\\U`` above 0x10FFFF, unknown letters, ``\\`` + space or EOF -> 11.6.
    The caller flushes ``pending`` at the end of the token.
    """
    ...


def _scan_number(src: str, pos: int, sign: int) -> tuple[Number, int] | None:
    """Scan a number starting at a digit or ``.digit``; return it and the end of its word.

    Why separate: the sign rule must know whether the word after ``+``/``-``
    is a number before deciding the sign is not an operator (3.6, 6 rule 5).
    Flow (6, numbers):
    1. base prefix 0x/0b/0o; no digit of that base after it -> None (simple string);
    2. integer digits with single ``_`` separators, collected without underscores;
    3. fraction: ``.`` + digit of the base, counted for the exponent;
    4. exponent: ``_`` + ``+``/``-`` + decimal digits (absorbs the sign);
    5. suffix: the rest of the word, escapes decoded (_decode_escape);
    6. Integer when no fraction and exponent >= 0, else Real;
       mantissa = int(digits, base) * sign.
    """
    ...


def _scan_word(src: str, pos: int) -> tuple[str | None, int]:
    """Scan a word that is not a number; return the string (None for nil) and its end.

    ``nil`` only when the raw source slice is exactly ``nil`` (no escapes).
    """
    ...


def _scan_normal_string(src: str, pos: int) -> tuple[str, int]:
    """Scan ``"..."`` on one line, decoding escapes (6 strings rule 2).

    LF or line continuation before the closing quote -> 11.4; EOF -> 11.3.
    """
    ...


def _scan_raw_string(src: str, pos: int) -> tuple[str, int]:
    """Scan a raw string whose opening quote is at ``pos`` (6 strings rule 3).

    1. prefix = indentation of the opening line + one space per character
       between that indentation and the quote;
    2. per line (CR LF or LF terminated):
       - prefix + ``"`` -> end, return position after the quote;
       - prefix + space/tab + text -> content line ``text`` (taken literally);
       - only whitespace, shorter than prefix + 1 -> empty line;
       - otherwise -> 11.5;
    3. join content lines with "\\n"; EOF before the closing line -> 11.3.
    """
    ...


def _skip_block_comment(src: str, pos: int) -> int:
    """Skip a block comment starting at ``#`` + opener; return the position after it.

    Left to right: ``#`` + opener nests, closer + ``#`` closes the innermost
    level; everything else (including quotes, backslashes, newlines and
    forbidden characters) is skipped. EOF -> 11.3.
    """
    ...


# ============================================================================
# Tokenizer
# ============================================================================

def tokenize(src: str) -> Iterator[Token]:
    """Yield the tokens of ``src``.

    Main loop, dispatching on _chars.classify(src[pos]); ``gap`` is True at the
    start and after spaces, newlines, comments, continuations, opening brackets
    and separators (3.6):
    - SPACE: skip the run, gap.
    - NEWLINE / CR LF: yield NEWLINE, gap. Lone CR -> 11.9.
    - HASH: opener next -> _skip_block_comment, else skip to before the newline; gap.
    - BACKSLASH: newline next -> continuation (gap); else a word starting with
      an escape (_scan_word, never a number or nil).
    - QUOTE: newline next -> _scan_raw_string, else _scan_normal_string.
    - OPEN / CLOSE / SEPARATOR: yield as is.
    - PUNCT: yield a one-character atom.
    - OPERATOR: take the maximal run; a lone ``+``/``-`` after a gap followed by
      a number (_scan_number) becomes a signed number, else yield the run.
    - WORD: digit or ``.digit`` start -> _scan_number (None -> _scan_word),
      else _scan_word.
    - FORBIDDEN -> 11.9.
    """
    ...
