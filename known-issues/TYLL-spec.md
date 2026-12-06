# Known issues: TYLL specification

Gaps and ambiguities found in `deps/TYLL-spec` while designing the reader.

1. **`\xhh` "byte" inside a text string.** Rules.md 10.4 doesn't say how bytes become characters.
   pyTYLL decodes consecutive `\x` escapes as UTF-8 and rejects invalid sequences.
2. **Surrogate code points.** `\uD800` to `\uDFFF` are neither allowed nor forbidden explicitly.
3. **Negative zero.** `-0` and `-0.0` are not specified as distinct values.
   pyTYLL stores a signed integer mantissa, so the sign of zero is lost.
4. **Overlapping comment marks.** In `#|#` and `|#|`, whether the middle `#` belongs to the opener or to the closer is not stated.
   pyTYLL scans left to right: `#` + opener nests first, then closer + `#` closes.
5. **Unicode version.** tyll.mgff lists categories from Unicode 17.0.
   Python's `unicodedata` follows the version bundled with the interpreter, so rare characters may classify differently.
