# [Topic] Design notes for Context and SimpleRuntime
    area: context.py, simple_runtime.py

Decisions settled while designing the reworked `Context` and the new `SimpleRuntime`.
They hold for the implementation commits in `plans/implementation.md`; don't reopen them without asking.

## [Note] Ground rules for the implementation commits

- The APIs of `context.py` and `simple_runtime.py` are approved and frozen. Signatures, names and docstrings stay; only `...` bodies get filled.
- The flow comments inside each stub are the specification. Where a comment and a docstring disagree, ask before choosing.
- The `sexpr.py` stubs (`Integer.value`, `Real.value`, `_pow_is_reasonable`, `is_atom`, `is_tuple`, `is_nil`) stay unfilled for now.
- One commit per task, one chat per commit. The user creates branches and commits; the agent never runs git write operations.
- Spec or code problems found on the way go into `plans/known-issues/<topic>.md` as `[Issue]` tasks.

About:
- [Task] Implement Context and SimpleRuntime

## [Note] Context design decisions

- **Named expansion lists.** `ctx.expansions` is `Lists` (a dict of `Registry` that creates a missing list on `[]`). Lookups use `.get`, so walking a chain never allocates.
- **Defaults.** `expand=("global",)`, `evaluators=("run",)`. `None` is no longer a key anywhere. A bare `str` for either argument is a `TypeError` (`_keys`).
- **One parent.** `Context(parent=...)`; the former `expansions_parent`/`functions_parent` pair is gone.
- **Lookup order per context:** block set first, then the context's own registry, then the parent. A block hides the context's own definitions as well as the parents'. A matching leaf block therefore stops the lookup before any climbing.
- **List priority.** Requested lists are tried in order, each over the whole chain (lists outer, chain inner). The first list with a visible match wins.
- **Block entries** are names (normalized with `name_key`) or predicates (any callable, kept in a `predicates` tuple). Names are never callable, so `callable()` splits them exactly.
- **`FrozenNameSet`** is the shareable, immutable variant. Block arguments of `Context(...)` and `child(...)` are stored as they are, without copying, so a read-only mapping of frozen sets costs nothing per context.
- **Atoms match expansions** with an empty argument iterator (`_match`, using the shared exhausted `_NO_ARGS`). Functions still match call heads only (`_split`).
- **`Expansion.hook`.** `None` re-expands the output on `expand`'s explicit stack (iterative, counted against `max_expansion_depth`). A hook's result is spliced verbatim and never re-expanded.
- **`find_context(pred)`** starts at `self`; `find_parent(pred)` starts at the parent. They are general helpers, not the lookup path.

About:
- [Task] Commit 1: implement Context

## [Note] Hot path rules

- `_lookup_expansion` and `function` are the hottest code of the runtime: every atom and call head goes through them.
- Write them as one direct `while` loop over `ctx._parent`. No `getattr` dispatch by member name, no `find_context` (a Python call per level), no generator expressions for predicates (a plain `for` loop).
- Test `blk is not None`, then `key in blk`, then the predicates; an empty `predicates` tuple costs one falsy test.
- No lookup cache. A later `defun` in a parent would have to invalidate it, which costs more than the short walk saves.
- `_NOT_A_NAME` is a valid miss key: it is never registered, so it simply misses (predicates must tolerate it).

About:
- [Task] Commit 1: implement Context
- [Task] Commit 2: implement SimpleRuntime

## [Note] SimpleRuntime semantics

- **Lisp-2 with Common Lisp names:** `quote if cond and or let setq progn lambda defun function funcall`, `+ - * / mod`, `= < > <= >= equal not null atom`, `list cons car cdr`. `CONSTANTS` holds `t`.
- **Namespaces.** Atoms look up `("vars", "global")`; call heads look up `"global"` macros, then functions. A variable named `list` never touches `(list ...)`.
- **Variables** are `_Variable` expansions in `"vars"`. `evaluate` reads `.value` directly and never expands them; their shared `_variable_expand` raises if someone expands `"vars"` by hand. `setq` assigns `.value` in place with `object.__setattr__`.
- **Pass-through.** Whatever can't be evaluated further comes back unchanged: unbound names, numbers, nil, tuples without a function (`(x 1)` with `x` a variable included), and foreign items. This reverses an earlier choice where unbound names raised.
- **Built-ins raise `TyllEvalError` on confusing input:** wrong arity, wrong value types, meaningless units, `funcall` on a non-function, `setq` on an unbound name or a constant.
- **Scopes.** `let` and every call create `parent.child(block_expansions=_SCOPE_BLOCKS, block_functions=_BLOCK)`. The shared blocks hold the predicate `Number.__instancecheck__` (a C-level callable), so numbers never name anything in runtime scopes. There is no number fast path in `evaluate`.
- **Lexical scope.** A call runs in a child of the context where its function was defined; `call_ctx` is deliberately unused in the body runner.
- **Variables are created only by `let`** (and parameters). There is no `def`; `setq` never creates.
- **Name checks** run once per definition, never per call. `lambda`, `defun` and `let` reject variable names that are visible functions. `defun` rejects names already in the current scope's own functions (redefinition only in sub-scopes) and names of visible variables. Shadowing between variables is allowed.
- **Function values.** `lambda` and `function` return plain `Function` objects; `defun` is `_make_lambda` plus registration. `_function` is the single place where arguments are bound and evaluated, shared by fixed built-ins and user functions.
- **Arguments.** A 2-tuple whose head is a parameter name is named; anything else is positional by order. Unknown, duplicate, missing and surplus arguments raise. Values are evaluated in written order.
- **`equal`** tests `is` first, then structural equality for S-expressions (lists equal tuples, Number class included). Function values compare by identity only; any other non-S-expression raises. CL `eq` is deliberately missing.
- **Units.** `+`, `-` and comparisons need equal suffixes. `*` allows at most one suffixed operand. `/` keeps the unit of a plain divisor and cancels equal units; `mod` keeps equal units. Compound units raise.
- **Top-level use:** `ctx.run(items, evaluators=(), processor=evaluate_all)` with the default `expand`. `evaluate_all` converts `RecursionError` into `TyllEvalError`.

About:
- [Task] Commit 2: implement SimpleRuntime

## [Note] Rejected alternatives

Settled; don't propose them again without a new reason.

- **Function values as S-expressions** (a `tuple` subclass with the captured context). The captured scope isn't data, so printing, `equal` and re-evaluation would lie, and a `tuple` subclass can't use `__slots__`.
- **A `_Value` wrapper** for variable values. Direct `.value` reads made it unnecessary.
- **A per-list "atoms only" flag.** Lisp-2 lookups in the runtime solve call hijacking without changing `Context`.
- **Per-call name checks.** They would slow every call; definition-time checks are enough.
- **A real function as the default hook.** Calling `ctx.expand` from a hook nests generators (O(depth) per item, Python recursion); `None` keeps the explicit stack.
- **`ChainMap` variables in `ctx.data`.** Replaced by expansion lists and child contexts.
- **A `def` built-in and `None` evaluator keys.** Removed on purpose.

About:
- [Task] Commit 2: implement SimpleRuntime

## [Note] Testing notes

- The parser is a skeleton, so tests build S-expressions as Python tuples and construct numbers directly (`Integer(1, 10, 0)`).
- Anything that needs `Number.value` or `is_nil` fails until the `sexpr.py` stubs exist. Mark those tests `xfail(reason="sexpr stubs")` instead of filling the stubs.
- `tests/test_context.py` still describes the previous API; commit 1 rewrites it.
- Accepted risk to test and document, not fix: a parameter named like a function captures a positional call (`(f (list 1))` with parameter `list`). The intended future fix is the explicit `arg` marker (`{f; arg list: ...}`).

About:
- [Task] Commit 3: test SimpleRuntime
- [Issue] Named arguments capture positional calls
