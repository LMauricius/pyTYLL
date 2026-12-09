# [Topic] Reader
    area: _chars.py, _lexer.py, parser.py, errors.py
    id: reader-review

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

## [Issue] Number scanning is written by hand
    kind: design
    severity: low
    done: false

`_scan_number` and `_digits` (about 65 lines with their flow comments) scan the base prefix, the digit runs with separators, the fraction and the exponent one character at a time.
`tokenize` then repeats the test for the start of a number (a digit, or `.` followed by a decimal digit) in two branches before it calls the scanner.
The whole shape is regular, and the lexer already uses `re` for normal strings.

### Proposal

Compile one pattern and match it at the start of a word.

```python
def _run(d: str) -> str:
    """Digits of class ``d`` with single ``_`` separators."""
    return f"[{d}]+(?:_[{d}]+)*"

_NUMBER = re.compile(
    rf"(?:0x(?P<x>{_run('0-9a-fA-F')})(?:\.(?P<xf>{_run('0-9a-fA-F')}))?"
    rf"|0o(?P<o>{_run('0-7')})(?:\.(?P<of>{_run('0-7')}))?"
    rf"|0b(?P<b>{_run('01')})(?:\.(?P<bf>{_run('01')}))?"
    rf"|(?!0[xob])(?P<d>{_run('0-9')})?(?:\.(?P<df>{_run('0-9')}))?(?<=[0-9]))"
    rf"(?:_(?P<e>[+-][0-9]+))?"
)
```

- A match is the number test itself, so `tokenize` calls `_NUMBER.match(src, pos)` in both places and the duplicated start test disappears. No match means the word is a simple string.
- The lookahead `(?!0[xob])` keeps the current choices: `0x.8` and `0xZ` stay simple strings, and `0X10` stays the number 0 with the suffix `X10`.
- The lookbehind rejects the empty match and a lone `.`.
- The classes are spelled `[0-9]`, never `\d`, which would accept non-ASCII digits.
- The remaining body removes the separators, calls `int(digits, base)` and scans the suffix with the existing word scanner.

This pattern was compared against `_scan_number` on 300 000 random words and gave the same mantissa, base, exponent, suffix and end offset each time.
`_digits`, `_DIGITS`, `_DECIMAL`, `_HEX_DIGITS` (kept only for escapes) and `_BASES` shrink or disappear.

## [Issue] List and dictionary entries are finished twice
    kind: design
    severity: low
    done: false

`_end_list_entry` and `_end_dict_entry` follow the same three-way flow (a raw `;` entry, a non-empty entry, an empty entry).
Their `;` branches are identical apart from the colon check, and both reset `frame.entry` at the end.
`parse` selects between them with the same `if frame.kind == "["` / `elif frame.kind == "{"` test in three places (close, separator, newline).

### Proposal

One function `_end_entry(frame, ender, src, pos)` handles both kinds.
A list is then a dictionary whose colon is never set.

1. `;` with a colon is error 11.7. Otherwise the entry's expressions are added as they are, or nil when there are none.
2. A non-empty entry (or a colon) adds one item. In a dictionary it is the pair of the two sides, and a missing colon is error 11.7. In a list it is the single bracketed expression or the tuple of the entry.
3. An empty entry before `,` adds nil in a list and is error 11.8 in a dictionary. Before a newline or the closing bracket it adds nothing.

`parse` then tests `frame.kind in "[{"` once per token kind.
With tuple-only data the entry list can also be cleared in place instead of being replaced.

## [Issue] The word nil travels as None
    kind: design
    severity: low
    done: false

The lexer can't build nil, because only the parser knows the `tuple_factory`.
It therefore emits the word `nil` as an `ATOM` token with the value `None`, and `parse` replaces `None` on every atom (`make([]) if value is None else value`).
The token contract documents this special case in three places.

With tuple-only data the lexer yields `ATOM` with the value `()` directly.
The parser appends atom values unchanged, and unwrapping still works because the token is not a bracket (`[nil]` reads as `((()))`).

Blocked by:
- [Issue] Tuples accept any iterable

## [Issue] Lexer has redundant indirections
    kind: design
    severity: low
    done: false

Several small pieces add names without adding behavior.

- `_chars` and `_lexer` both define `OPEN`, `CLOSE` and `NEWLINE` with different values, so `_lexer` imports the character classes under aliases (`_OPEN_CHAR`, `_CLOSE_CHAR`, `_NEWLINE_CHAR`).
- `_error` only forwards its four arguments to `TyllSyntaxError`.
- The test for the start of a number is written out twice in `tokenize` (resolved by `Number scanning is written by hand`).
- `_lexer` is the only importer of `_chars`.

The proposal is to use the character class constants as token kinds (adding only `ATOM`) and to call `TyllSyntaxError` directly.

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
