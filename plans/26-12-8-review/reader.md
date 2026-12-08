# [Topic] Reader review
    area: _chars.py, _lexer.py, parser.py, errors.py

The reader is in good shape: tokens are lazy, the parser is iterative, and errors compute their line and column only when raised.
The findings are local clean-ups; `tuple_factory` is covered by `Tuples accept any iterable` in `data-model.md`.

## [Issue] Escape decoding runs in two scanners
    kind: design
    severity: low
    done: false

`_scan_text` (words and number suffixes) and `_scan_normal_string` both interleave scanning with decoding.
Each keeps the start of the pending literal segment, an output list and a byte buffer for `\x` runs, and together they call `_flush` from five places.
`_decode_escape` takes the output list and the byte buffer as parameters and mutates both.

### Proposal

Split each scan into two phases.

1. **Find the raw extent.** A normal string is one regular expression match (`[^"\\\n]*(?:\\.[^"\\\n]*)*` after the quote); the character that stopped it selects the error (newline 11.4, backslash before a newline 11.4, end of file 11.3). A word keeps its classification loop and skips a backslash together with the character after it.
2. **Decode the slice.** One function `_unescape(src, start, end)` returns the slice unchanged when it holds no backslash (the common case). Otherwise it substitutes with one compiled pattern whose first alternative matches a whole run of `\xhh` escapes, so the strict UTF-8 rule needs no pending buffer. Error offsets are the match position plus `start`.

This removes `_flush`, the segment and buffer bookkeeping, and the output parameters of `_decode_escape`.

## [Issue] Lexer has redundant indirections
    kind: design
    severity: low
    done: false

Several small pieces add names without adding behavior.

- `_chars` and `_lexer` both define `OPEN`, `CLOSE` and `NEWLINE` with different values, so `_lexer` imports the character classes under aliases (`_OPEN_CHAR`, `_CLOSE_CHAR`, `_NEWLINE_CHAR`).
- `_error` only forwards its four arguments to `TyllSyntaxError`.
- The test for the start of a number (a digit, or `.` followed by a decimal digit) is written out twice in `tokenize`.
- `_lexer` is the only importer of `_chars`.

The proposal is to use the character class constants as token kinds (adding only `ATOM`), call `TyllSyntaxError` directly, and keep the number-start test in one helper.

**Decision:** `_chars` merges into `_lexer`.
Because token kinds reuse the character classes, the merged module defines each constant once and needs no aliases.
The classification table, its memoized Unicode fallback and the comment opener/closer tests move unchanged into the utilities section of `_lexer`.

## [Issue] Syntax error attributes use custom names
    kind: design
    severity: low
    done: false

`TyllSyntaxError` exposes `pos`, `line`, `column` and `rule`, plus the formatted message only.
The closest standard library precedent is `json.JSONDecodeError`, which is also a `ValueError`.
It exposes `msg`, `doc`, `pos`, `lineno` and `colno`; `SyntaxError` uses `lineno` and `offset`.

The proposal is to rename `line` and `column` to `lineno` and `colno`, and to keep the unformatted message as `msg`.
Tools that format diagnostics themselves then don't have to parse the message.
