# [Topic] Context review
    area: context.py

`Context` carries the most machinery for the least use.
The runtime uses one evaluator key, one predicate block, and none of `find_context`, `find_parent`, `data` or `hook`.
Its only call to `run` turns the evaluator phase off.

## [Issue] Expansions and functions use parallel machinery
    kind: design
    severity: high
    done: false

Expansions sit in named lists that each call selects.
Functions sit in one registry, and each call selects an evaluator through `Function.evaluators`.
So a "mode" is a list name for expansions but a mapping key for functions.
Each side has its own block attribute (`block_expansions`, `block_functions`) and its own copy of the lookup loop (`_lookup_expansion` and `function`).

`Function` is also a frozen dataclass holding a `dict`.
`hash(Function(...))` therefore raises `TypeError`, and its generated `__eq__` compares evaluator mappings instead of identity.

### Proposal

Use one mechanism for both.
A context holds named lists of definitions (`ctx.lists`, a `defaultdict(dict)`), and one `lookup(name, lists)` walks the chain.
Functions become plain callables stored in lists such as `"run"` (or `"check"` for another pass), which replaces evaluator keys.
`Function` disappears, and function values compare and hash by identity like any Python function.

This also resolves the runtime's known issue `Special forms can be called through funcall`: special forms get their own list, which `function` never searches.

## [Issue] Blocks need three extra classes
    kind: design
    severity: medium
    done: false

Blocking needs `NameSet`, `FrozenNameSet`, a `predicates` tuple on each, the `Predicate` type, two constructor parameters, and a block check before every registry probe.
Three known issues come from it: `A block hides the context's own definitions`, `Predicates receive non-name keys` and `FrozenNameSet predicates are reassignable`.
The only predicate in use is the runtime's number block, which exists to keep scope lookups short.

### Proposal

Block by shadowing.
Storing `None` under a name in a child's list hides every outer definition (`ctx.lists["global"]["x"] = None`).
The lookup stops at the first context whose list contains the key and returns its value, so `None` reads as "not visible".
Deleting the entry unblocks the name.
This is plain dictionary shadowing, and it needs no type of its own.

### Trade-offs

Predicate blocks (all numbers, or every name matching a test) and shared frozen block sets go away.
Once variables leave `Context`, nothing in the library needs them.

Blocked by:
- [Issue] Expansions and functions use parallel machinery
- [Issue] Variables are stored as expansions

## [Issue] Lists reimplements defaultdict
    kind: design
    severity: low
    done: false

`Lists` is a `dict` with a stored factory and a `__missing__` method, which is exactly `collections.defaultdict`.
`defaultdict.get` doesn't create entries either, so the lookup path still allocates nothing.
The proposal is to use `defaultdict(dict)` and drop the class and its export.

## [Issue] Registry adds an operator to dict
    kind: design
    severity: low
    done: false

`reg += item` inserts `item` under its `name`, and `Registry.add` normalizes that name through `_strict_key`.
A `+=` on a mapping is unusual in Python (`dict` defines `|=` for merging and no `+=`).
Definitions carry their own name mostly to support this insertion.

Once names are hashable as they are and functions are plain callables, a list is a plain `dict` and registration reads `ctx.lists["run"]["print"] = fn`.
`Registry`, `Expansion.name` and `Function.name` go away.
A one-line `define(list, name, value)` method remains an option.

Blocked by:
- [Issue] Tuples accept any iterable
- [Issue] Expansions and functions use parallel machinery

## [Issue] Callbacks receive split arguments
    kind: design
    severity: medium
    done: false

Expanders and evaluators receive `(ctx, args)`, an iterator over the call without its head.
An atom gets the shared empty iterator `_NO_ARGS`, so an expander can't tell `x` from `(x)` (known issue `Bare atoms now expand`).
Splitting needs `_split`, `_match`, `_NO_ARGS` and the one-shot iterator guard.
An iterator can't be indexed or measured either, so the runtime copies arguments again (`list(args)` in `quote`, `tuple(clause)` in `cond`).

### Proposal

Pass the whole form as `(ctx, form)`.
Common macro systems do the same (the `&whole` parameter in Common Lisp, syntax transformers in Racket).
The callee reads `form[1]`, `form[1:]` or `len(form)` directly; with tuple-only data nothing is copied unless the callee slices.

Blocked by:
- [Issue] Tuples accept any iterable

## [Issue] Hook duplicates the expander
    kind: design
    severity: low
    done: false

`Expansion.hook` runs as `hook(ctx, expand(ctx, args))`.
Any hook can be folded into its expander, so the only thing a hook adds is "splice the output verbatim instead of expanding it again".
The proposal is to replace it with a flag, `Expansion(expand, verbatim=False)`.
The explicit expansion stack and its depth limit stay unchanged.

## [Issue] run mixes three jobs and returns a bool
    kind: design
    severity: medium
    done: false

`run` expands, calls evaluators, then processes.
Without a processor it returns whether any evaluator ran, so its return type is `R | bool`.
The evaluator phase silently skips functions that lack every requested key, and it discards evaluator results.
The only caller in the library turns the phase off (`evaluators=()`), and the runtime documents two caveats for calling `run` correctly.

### Proposal

Remove `run`.
`expand` and `lookup` are the primitives, and a caller that needs an evaluation pass writes a short loop with its own result policy, as `simple_runtime.evaluate` already does.
If a generic pass is still wanted, a `run(items, lists, processor)` should only expand, call and return the processor's result.

## [Issue] Context helpers that a loop replaces
    kind: design
    severity: low
    done: false

`find_context` and `find_parent` are two methods for one three-line loop, and the library never calls them.
The proposal is one generator, `chain()`, that yields `self`, its parent, and so on.
A search then reads `next((c for c in ctx.chain() if pred(c)), None)`, and the same generator serves iteration, depth counting and debugging.
`parent` can stay a read-only property.

## [Issue] Context.data duplicates subclassing
    kind: design
    severity: low
    done: false

Every context allocates a `data` dict, including runtime scopes that never use it (known issue `Each scope allocates its registries`).
The library never reads it.
The proposal is to remove it.
Applications that need per-context state subclass `Context` and add slots, and `child()` builds `type(self)(...)` so the subclass survives.

## [Issue] List names reject a bare string
    kind: design
    severity: low
    done: false

`ctx.expand(items, "global")` raises `TypeError` in `_keys`, because a string would iterate as single letters.
The standard library resolves the same ambiguity by accepting either form: `str.startswith` and `isinstance` take one value or a tuple.
The proposal is to accept `str | tuple[str, ...]` and wrap a lone `str`.
Arbitrary iterables are then no longer accepted, which also removes the `_keys` call and its `isinstance` test from every `expansion()` lookup.
