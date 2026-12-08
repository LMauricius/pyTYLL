# [Topic] TYLL specification known issues
    area: deps/TYLL-spec

Gaps and ambiguities found in `deps/TYLL-spec` while designing the reader, with the choice pyTYLL makes for each.

## [Issue] Byte escapes inside text strings
    kind: design
    severity: medium
    done: false

Rules.md 10.4 allows `\xhh` in text strings but doesn't say how bytes become characters.
pyTYLL collects consecutive `\x` escapes, decodes them strictly as UTF-8, and rejects invalid sequences (rule 11.6).

## [Issue] Surrogate code points
    kind: design
    severity: low
    done: false

`\uD800` to `\uDFFF` are neither allowed nor forbidden explicitly.

## [Issue] Negative zero
    kind: design
    severity: low
    done: false

`-0` and `-0.0` are not specified as distinct values.
pyTYLL stores a signed integer mantissa, so the sign of zero is lost.

## [Issue] Overlapping comment marks
    kind: design
    severity: low
    done: false

In `#|#` and `|#|`, the spec doesn't state whether the middle `#` belongs to the opener or to the closer.
pyTYLL scans left to right: `#` followed by an opener nests first, then a closer followed by `#` closes.

## [Issue] Unicode version
    kind: limitation
    severity: low
    done: false

tyll.mgff lists character categories from Unicode 17.0.
Python's `unicodedata` follows the version bundled with the interpreter, so rare characters may classify differently.
