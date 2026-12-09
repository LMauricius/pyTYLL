# [Topic] Data model
    area: sexpr.py, parser.py
    id: data-model-review
    done: true

Findings about the S-expression data model.
Both changes ripple through every other module, so they should land first.

## [Issue] Tuples accept any iterable
    kind: design
    severity: high
    done: true

A tuple is "any non-`str` iterable", and `parse(tuple_factory=...)` lets callers build lists or other containers instead of tuples.
That generality costs code in every module.

- `name_key`, `_strict_key` and the `_NOT_A_NAME` sentinel (about 60 lines) exist to turn lists into hashable keys.
- `is_nil` needs a `Sized` test so it never consumes a generator. `_split` rejects one-shot iterators. `Params.bind` tests `Sequence`, then `Sized`, then copies.
- The runtime tests `Iterable` in twelve places, seven of them as `isinstance(x, (str, Number)) or not isinstance(x, Iterable)`. `car`, `cdr` and `cond` copy with `tuple(x)` before indexing.
- `_equal` walks both trees by hand, partly because `["a"] != ("a",)` in Python.
- The parser must never reuse an entry list, because a factory such as `lambda xs: xs` may keep it.
- The known issues `One-shot iterables are consumed` and `Predicates receive non-name keys` follow from it.

Python readers in common use (`json`, `tomllib`, `ast.literal_eval`) return one fixed container type.
A caller who wants another type converts the result afterwards.

### Proposal

- Tuples are Python `tuple` only. Remove `tuple_factory` and `TupleFactory`.
- `is_atom`, `is_tuple` and `is_nil` stay public with one-line bodies: `is_tuple(x)` is `isinstance(x, tuple)` and `is_nil(x)` is `x == ()`.
- The alias becomes precise and recursive without quotes: `type SExpr = str | Number | tuple[SExpr, ...]`.
- Names (`str`, `Number`, or tuples of names) are hashable as they are, so registries use the name itself as the key and `name_key` disappears. A head that can't be hashed (a foreign item, or a tuple holding one) counts as a miss: the lookup catches `TypeError` once, which costs nothing on the happy path since Python 3.11.
- `car`, `cdr`, `cons` and `cond` index and slice their argument directly, and the truth test is `x != ()`.

### Trade-offs

- Callers that want lists convert the parsed tree themselves.
- Tuple comparison and hashing recurse in C, so `==` or a lookup with a name nested deeper than the recursion limit raises `RecursionError`. The parser itself still handles any depth.
- A tuple doesn't cache its hash (a `str` does), so a tuple name is hashed again on every lookup. This matches the cost of `name_key` today and only affects names that are tuples.

## [Issue] Integer and Real share every field
    kind: design
    severity: medium
    done: true

`Integer` and `Real` have identical fields.
Only the class records whether a fraction part or a negative exponent was written.
Because equality includes the class, numbers with equal fields can differ.
`1.5_+1` reads as `Real(15, 10, 0)` and `15` as `Integer(15, 10, 0)`, and the two are unequal.
Rules.md doesn't distinguish integers from reals at all, so the split is a pyTYLL invention.
The base class also carries a `value` property that only raises `NotImplementedError`, so a `Number` built directly is a valid atom that can't be evaluated.

### Proposal

Use a single `Number` dataclass.
A property `is_integer` returns `exponent >= 0`.
`value` returns an `int` when it is true and a `float` otherwise, with the existing magnitude guards.
Equality becomes purely structural over the four fields, so `1.5_+1 == 15`.

### Trade-offs

The reader no longer records whether a fraction part was written.
`1.0` stays non-integer (`Number(10, 10, -1)`), while `1.0_+1` becomes the integer 10.
The exact spelling is already lost today (digit separators, fraction placement), so no round trip breaks.
The invariant in `CLAUDE.md` ("Integer means no fraction and exponent ≥ 0") must be updated.
