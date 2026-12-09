"""Tokenizer: Rules.md sections 2 to 6 and 10.

Produces tokens lazily, so memory stays independent of file size apart from the
parsed result. Comments, spaces and line continuations produce no tokens;
they only mark a **gap**, which the sign rule (3.6) needs.

A token is a plain tuple ``(kind, value, pos)`` (cheapest Python record).
Kinds reuse the character classes, plus ``ATOM``:

- ``ATOM``: value is a finished ``str``, ``Number``, or ``()`` for the word nil;
- ``OPEN`` / ``CLOSE``: value is the bracket character;
- ``SEPARATOR``: value is ``,`` ``;`` or ``:`` (the parser decides its role);
- ``NEWLINE``: value is ``None``.

Classification is the hottest path, so ASCII uses a precomputed table and
non-ASCII characters are classified once by Unicode category and memoized.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from functools import cache
from typing import Final

from .errors import TyllSyntaxError
from .sexpr import Number

# Character classes of Rules.md section 2. Small ints, so the lexer
# dispatches with cheap int comparisons.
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
ATOM: Final = 12      # token kind only, never a character class

Token = tuple[int, "str | Number | tuple[()] | None", int]

_DIGITS: Final = "0123456789"
_HEX_DIGITS: Final = frozenset("0123456789abcdefABCDEF")
# Base prefix letter -> (base, digits of that base).
_BASES: Final = {"x": (16, _HEX_DIGITS), "b": (2, frozenset("01")), "o": (8, frozenset("01234567"))}
_DECIMAL: Final = frozenset(_DIGITS)

_SIMPLE_ESCAPES: Final = {
    "n": "\n", "_": " ", "t": "\t", "v": "\v", "r": "\r",
    "b": "\b", "a": "\a", "f": "\f", "e": "\x1b", "0": "\0",
}
_HEX_ESCAPES: Final = {"x": 2, "u": 4, "U": 8}  # letter -> number of hex digits
_PUNCT_ESCAPES: Final = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^`{|}~")  # ASCII punctuation except _

# Stops of a normal string scan: the closing quote, an escape, a newline.
_NORMAL_STOP: Final = re.compile(r'["\\\n]')

# ============================================================================
# Utilities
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
    """Block comment opener (5.1): | ( [ { or Unicode Ps/Pi."""
    return c in "|([{" if c < "\x80" else unicodedata.category(c) in ("Ps", "Pi")


def is_closer(c: str) -> bool:
    """Block comment closer (5.1): | ) ] } or Unicode Pe/Pf."""
    return c in "|)]}" if c < "\x80" else unicodedata.category(c) in ("Pe", "Pf")


def _newline_at(src: str, pos: int) -> int:
    """Length of the newline at ``pos``: 1 for LF, 2 for CR LF, 0 otherwise.

    Why: line continuations, raw string openers and the newline token all
    accept both forms.
    """
    c = src[pos:pos + 1]
    if c == "\n":
        return 1
    return 2 if c == "\r" and src[pos + 1:pos + 2] == "\n" else 0


def _flush(pending: bytearray, out: list[str], src: str, pos: int) -> None:
    """Decode the pending ``\\x`` bytes into ``out`` and clear them.

    Why: consecutive ``\\x`` escapes form one UTF-8 sequence, so they are
    decoded together, strictly, when any other character follows (11.6).
    """
    if pending:
        try:
            out.append(pending.decode("utf-8"))
        except UnicodeDecodeError:
            raise TyllSyntaxError("invalid UTF-8 in \\x escapes", src, pos, "11.6") from None
        pending.clear()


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
    c = src[pos + 1:pos + 2]
    if c in _HEX_ESCAPES:  # c may be "" at EOF; "" is no key
        end = pos + 2 + _HEX_ESCAPES[c]
        digits = src[pos + 2:end]
        # Explicit digit test: int(_, 16) would accept "_", "+" and spaces.
        if len(digits) != end - pos - 2 or not _HEX_DIGITS.issuperset(digits):
            raise TyllSyntaxError(f"\\{c} needs {end - pos - 2} hex digits", src, pos, "11.6")
        code = int(digits, 16)
        if c == "x":
            pending.append(code)
            return end
        if code > 0x10FFFF:
            raise TyllSyntaxError("code point above 0x10FFFF", src, pos, "11.6")
        ch = chr(code)
    elif c in _SIMPLE_ESCAPES:
        ch, end = _SIMPLE_ESCAPES[c], pos + 2
    elif c in _PUNCT_ESCAPES:
        ch, end = c, pos + 2
    else:
        raise TyllSyntaxError(f"invalid escape sequence \\{c}", src, pos, "11.6")
    _flush(pending, out, src, pos)
    out.append(ch)
    return end


def _digits(src: str, pos: int, valid: frozenset[str]) -> int:
    """End of a run of digits of ``valid`` with single ``_`` separators.

    Why: integer and fraction parts share the separator rule (6 numbers
    rule 3): a ``_`` counts only between two digits; anything else ends the
    part (and starts the suffix or the exponent).
    """
    n = len(src)
    while pos < n:
        c = src[pos]
        if c in valid:
            pos += 1
        elif c == "_" and pos + 1 < n and src[pos + 1] in valid:
            pos += 2
        else:
            break
    return pos


def _scan_text(src: str, pos: int) -> tuple[str, int]:
    """Scan a run of word characters and escapes; return the decoded text and its end.

    Why separate: simple strings and number suffixes are the same run
    (3.5, 6 numbers rule 4); only the nil test differs. A backslash before
    a newline is a line continuation and ends the run.
    """
    n = len(src)
    out: list[str] = []
    pending = bytearray()
    seg = pos  # start of the literal segment not yet copied to out
    while pos < n:
        c = src[pos]
        if c == "\\":
            if _newline_at(src, pos + 1):
                break
            if seg < pos:
                _flush(pending, out, src, seg)
                out.append(src[seg:pos])
            pos = seg = _decode_escape(src, pos, out, pending)
        elif classify(c) == WORD:
            pos += 1
        else:
            break
    if seg < pos:
        _flush(pending, out, src, seg)
        out.append(src[seg:pos])
    _flush(pending, out, src, pos)
    return "".join(out), pos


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
    6. mantissa = int(digits, base) * sign.
    """
    n = len(src)

    # 1. Base prefix
    base, valid = 10, _DECIMAL
    if src[pos] == "0" and (b := _BASES.get(src[pos + 1:pos + 2])):
        base, valid = b
        if src[pos + 2:pos + 3] not in valid:  # "" (EOF) is never in a set of digits
            return None
        pos += 2

    # 2.-3. Integer and fraction digits
    int_end = _digits(src, pos, valid)
    text = src[pos:int_end].replace("_", "")
    fraction = 0
    pos = int_end
    if src[pos:pos + 1] == "." and src[pos + 1:pos + 2] in valid:
        frac_end = _digits(src, pos + 1, valid)
        frac = src[pos + 1:frac_end].replace("_", "")
        text += frac
        fraction = len(frac)
        pos = frac_end

    # 4. Exponent: "_", sign, decimal digits (no separators).
    exponent = 0
    if src[pos:pos + 1] == "_" and src[pos + 1:pos + 2] in ("+", "-") and src[pos + 2:pos + 3] in _DECIMAL:
        exp_end = pos + 3
        while exp_end < n and src[exp_end] in _DECIMAL:
            exp_end += 1
        exponent = int(src[pos + 1:exp_end])
        pos = exp_end

    # 5. Suffix
    suffix, end = _scan_text(src, pos)

    return Number(int(text, base) * sign, base, exponent - fraction, suffix), end


def _scan_word(src: str, pos: int) -> tuple[str | tuple[()], int]:
    """Scan a word that is not a number; return the string (``()`` for nil) and its end.

    ``nil`` only when the raw source slice is exactly ``nil`` (no escapes).
    """
    text, end = _scan_text(src, pos)
    return (() if end - pos == 3 and src.startswith("nil", pos) else text), end


def _scan_normal_string(src: str, pos: int) -> tuple[str, int]:
    """Scan ``"..."`` on one line, decoding escapes (6 strings rule 2).

    LF or line continuation before the closing quote -> 11.4; EOF -> 11.3.
    """
    start = pos
    out: list[str] = []
    pending = bytearray()
    seg = pos = pos + 1
    while m := _NORMAL_STOP.search(src, pos):
        pos = m.start()
        c = src[pos]
        if c == "\n":
            raise TyllSyntaxError("newline inside a normal string", src, pos, "11.4")
        if seg < pos:
            _flush(pending, out, src, seg)
            out.append(src[seg:pos])
        if c == '"':
            _flush(pending, out, src, pos)
            return "".join(out), pos + 1
        if _newline_at(src, pos + 1):
            raise TyllSyntaxError("line continuation inside a normal string", src, pos, "11.4")
        pos = seg = _decode_escape(src, pos, out, pending)
    raise TyllSyntaxError("unterminated string", src, start, "11.3")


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
    n = len(src)
    line_start = src.rfind("\n", 0, pos) + 1
    indent_end = line_start
    while src[indent_end] in " \t":
        indent_end += 1
    prefix = src[line_start:indent_end] + " " * (pos - indent_end)
    closing = prefix + '"'
    width = len(prefix)

    lines: list[str] = []
    line = pos + 1 + _newline_at(src, pos + 1)
    while line < n:
        eol = src.find("\n", line)
        if eol < 0:
            eol = n
        # The CR of a CR LF pair is not content.
        text_end = eol - 1 if eol > line and src[eol - 1] == "\r" and eol < n else eol
        if src.startswith(closing, line):
            return "\n".join(lines), line + width + 1
        if src.startswith(prefix, line) and src[line + width:line + width + 1] in (" ", "\t") and line + width < text_end:
            lines.append(src[line + width + 1:text_end])
        elif text_end - line <= width and not src[line:text_end].strip(" \t"):
            lines.append("")
        else:
            raise TyllSyntaxError("raw string line with wrong indentation", src, line, "11.5")
        line = eol + 1
    raise TyllSyntaxError("unterminated raw string", src, pos, "11.3")


def _skip_block_comment(src: str, pos: int) -> int:
    """Skip a block comment starting at ``#`` + opener; return the position after it.

    Left to right: ``#`` + opener nests, closer + ``#`` closes the innermost
    level; everything else (including quotes, backslashes, newlines and
    forbidden characters) is skipped. EOF -> 11.3.
    """
    # Every event involves a "#", so jump between them with str.find instead
    # of testing each character. `done` is the first unconsumed position: a
    # closer before "#" counts only if no earlier event consumed it.
    n = len(src)
    depth = 1
    done = pos + 2
    while (j := src.find("#", done)) >= 0:
        if j > done and is_closer(src[j - 1]):
            depth -= 1
            done = j + 1
            if not depth:
                return done
        elif j + 1 < n and is_opener(src[j + 1]):
            depth += 1
            done = j + 2
        else:
            done = j + 1
    raise TyllSyntaxError("unterminated block comment", src, pos, "11.3")


# ============================================================================
# Tokenizer
# ============================================================================

def tokenize(src: str) -> Iterator[Token]:
    """Yield the tokens of ``src``.

    Main loop, dispatching on classify(src[pos]); ``gap`` is True at the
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
    n = len(src)
    pos = 0
    gap = True
    while pos < n:
        c = src[pos]
        k = classify(c)

        # Atoms (most frequent first)
        if k == WORD:
            r = None
            if c in _DIGITS or (c == "." and src[pos + 1:pos + 2] in _DECIMAL):
                r = _scan_number(src, pos, 1)
            value, end = r or _scan_word(src, pos)
            yield ATOM, value, pos
            pos, gap = end, False
        elif k == SPACE:
            pos += 1
            while pos < n and src[pos] in " \t":
                pos += 1
            gap = True
        elif k == OPEN:
            yield OPEN, c, pos
            pos += 1
            gap = True
        elif k == CLOSE:
            yield CLOSE, c, pos
            pos += 1
            gap = False
        elif k == NEWLINE:
            width = _newline_at(src, pos)
            if not width:
                raise TyllSyntaxError("CR not followed by LF", src, pos, "11.9")
            yield NEWLINE, None, pos
            pos += width
            gap = True
        elif k == SEPARATOR:
            yield SEPARATOR, c, pos
            pos += 1
            gap = True
        elif k == OPERATOR:
            end = pos + 1
            while end < n and classify(src[end]) == OPERATOR:
                end += 1
            # Signed number (3.6): a lone sign after a gap, followed by a number word.
            if gap and end == pos + 1 and c in "+-" and end < n and (
                src[end] in _DIGITS or (src[end] == "." and src[end + 1:end + 2] in _DECIMAL)
            ) and (r := _scan_number(src, end, -1 if c == "-" else 1)):
                yield ATOM, r[0], pos
                pos = r[1]
            else:
                yield ATOM, src[pos:end], pos
                pos = end
            gap = False
        elif k == QUOTE:
            width = _newline_at(src, pos + 1)
            value, end = _scan_raw_string(src, pos) if width else _scan_normal_string(src, pos)
            yield ATOM, value, pos
            pos, gap = end, False
        elif k == PUNCT:
            yield ATOM, c, pos
            pos += 1
            gap = False

        # Comments and continuations: no token, only a gap
        elif k == HASH:
            if pos + 1 < n and is_opener(src[pos + 1]):
                pos = _skip_block_comment(src, pos)
            else:
                end = src.find("\n", pos)
                if end < 0:
                    end = n
                elif src[end - 1] == "\r":
                    end -= 1  # stop before the CR LF newline, not inside it
                pos = end
            gap = True
        elif k == BACKSLASH:
            width = _newline_at(src, pos + 1)
            if width:
                pos += 1 + width
                gap = True
            else:
                value, end = _scan_word(src, pos)
                yield ATOM, value, pos
                pos, gap = end, False
        else:  # FORBIDDEN
            raise TyllSyntaxError(f"forbidden character U+{ord(c):04X}", src, pos, "11.9")
