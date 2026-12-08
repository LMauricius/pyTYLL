# [Topic] Simplification review
    area: src/tyll

A review of the whole library (reader, `Context` and `simple_runtime`), dated 2026-12-08.
It looks for less code, a smaller public API and fewer surprises.
Any change was allowed, including API changes and changes to the evaluation rules.
Where several designs were possible, the review prefers the one that common Python APIs and small language implementations use.

The findings live in four files: `data-model.md`, `reader.md`, `context.md` and `runtime.md`.
Each `[Issue]` states the problem, a proposal and its trade-offs.
`Blocked by` links give the order in which the changes can land.

Three root changes carry most of the gain:

1. **Tuples accept any iterable** (data model). Restricting tuples to Python `tuple` removes name normalization and most type tests.
2. **Expansions and functions use parallel machinery** (`Context`). One kind of named list replaces two registries, two block attributes and two lookup loops.
3. **Variables are stored as expansions** (runtime). An environment chain replaces a `Context` per call.

Findings closed by a decision keep their entry with `done: true` and a **Decision** paragraph, so they are not proposed again.

The graph shows which findings enable which (an arrow points from the prerequisite to the change it unblocks).

```mermaid
graph LR
    T[Tuples accept any iterable] --> R[Registry adds an operator to dict]
    T --> C[Callbacks receive split arguments]
    T --> E[equal reimplements tuple comparison]
    P[Expansions and functions use parallel machinery] --> R
    P --> B[Blocks need three extra classes]
    P --> E
    V[Variables are stored as expansions] --> B
```

## [Note] Review decisions

Decisions taken on the review findings, 2026-12-08.

- **Named arguments stay.** Positional-only arguments are rejected. The ambiguity stays tracked by the known issue `Named arguments capture positional calls`, whose explicit marker remains the intended fix. Optional and rest parameters are added to `Params` alongside named arguments (`Fixed arity blocks Common Lisp forms`).
- **Unit arithmetic stays** in the runtime.
- **`is_atom`, `is_tuple` and `is_nil` stay** public, with the simpler bodies of tuple-only data.
- **`_chars` merges into `_lexer`**, with the character classes doubling as token kinds, so the merged module defines each constant once.

About:
- [Issue] Named arguments are detected by shape
- [Issue] Unit arithmetic in a minimal runtime
- [Issue] Lexer has redundant indirections

## [Note] Reopened decisions

The ground rules in `plans/notes.md` freeze the APIs of `context.py` and `simple_runtime.py` and list rejected alternatives.
This review proposes API changes, so every finding needs approval before implementation.

- **`ChainMap variables in ctx.data`** was rejected. `Variables are stored as expansions` reopens a close relative (an environment chain outside `Context`). The new reasons are four known issues caused by the current design, and the fact that scopes would no longer need `Context` at all.
- **Pass-through of unevaluable expressions** stays. TYLL strings are atoms, so unbound names evaluating to themselves is what lets plain text appear in code. `The constant t is redundant` builds on it.
- **`hook=None` as the default** stays in spirit. `Hook duplicates the expander` replaces the hook with a flag and keeps the explicit expansion stack.
- **Function values as S-expressions** stays rejected; nothing here depends on it.

## [Note] Proposed public API

The API after every recommended change.

```python
# tyll
parse(source: str) -> SExpr
Number(mantissa, base, exponent, suffix="")      # one class; is_integer, value
NIL, SExpr, Atom
is_atom(x), is_tuple(x), is_nil(x)
TyllError, TyllSyntaxError, TyllEvalError
Expansion(expand, verbatim=False)

class Context:
    parent: Context | None
    lists: defaultdict[str, dict]                # name -> definition; None hides outer ones
    max_expansion_depth: int
    def child(self) -> Context
    def chain(self) -> Iterator[Context]
    def lookup(self, name, lists="global") -> object | None
    def expand(self, items, lists="global") -> Iterator

# tyll.simple_runtime
new_context() -> Context
evaluate(ctx, env, expr)
evaluate_all(ctx, items) -> list
Env, BUILTINS
```

Removed exports are `Evaluator`, `Expander`, `FrozenNameSet`, `Function`, `Hook`, `Integer`, `Lists`, `NameSet`, `Predicate`, `Processor`, `Real`, `Registry`, `TupleFactory` and `name_key`.

## [Note] Parts that stay as they are

These were reviewed and are already as simple as their job allows.

- Lazy number values with the magnitude guard (`_log2_magnitude`), which keep `1_+999999999` free at parse time.
- The iterative parser with explicit frames, and list unwrapping based on how an entry is written.
- The ASCII classification table with a memoized Unicode fallback.
- Line and column computed only when an error is raised.
- The explicit expansion stack bounded by `max_expansion_depth`.
- The known issue `List priority beats nearness`. Unified lists keep the same order (lists outer, chain inner).
