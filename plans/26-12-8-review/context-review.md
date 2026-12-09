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
`hash(Function(...))` therefore raises `TypeError: unhashable type: 'dict'`, and its generated `__eq__` compares evaluator mappings instead of identity.

### Proposal

Use one mechanism for both.
A context holds named lists of definitions (`ctx.lists`, a `defaultdict(dict)`), and one `lookup(name, lists)` walks the chain.
A list name is the only thing that tells a macro from a function: `expand` reads the lists it is given, and an evaluation pass reads its own (`"run"`, or `"check"` for another pass), which replaces evaluator keys.
Functions become plain callables, so `Function` disappears, and function values compare and hash by identity like any Python function.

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
`None` can therefore never be a definition, which is no loss because definitions are callables.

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

Either class creates a list when a misspelled name is read with `[]` (`ctx.expansions["typo"]` leaves an empty `"typo"` list behind).
That behavior stays; it is the price of registering with `ctx.lists["run"]["print"] = fn`.

## [Issue] Registry adds an operator to dict
    kind: design
    severity: low
    done: false

`reg += item` inserts `item` under its `name`, and `Registry.add` normalizes that name through `_strict_key`.
A `+=` on a mapping is unusual in Python (`dict` defines `|=` for merging and no `+=`).
Definitions carry their own name mostly to support this insertion.

Once names are hashable as they are and functions are plain callables, a list is a plain `dict` and registration reads `ctx.lists["run"]["print"] = fn`.
Several definitions are installed with `dict.update`.
`Registry`, `Expansion.name` and `Function.name` go away.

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
An expander that should not act on a bare atom tests `isinstance(form, str)` itself.

Blocked by:
- [Issue] Tuples accept any iterable

## [Issue] Hook duplicates the expander
    kind: design
    severity: low
    done: false

`Expansion.hook` runs as `hook(ctx, expand(ctx, args))`.
Any hook can be folded into its expander, so the only thing a hook adds is "splice the output verbatim instead of expanding it again".
Verbatim output also escapes the depth limit (known issue `Hook output is not depth-limited`).

### Options

1. **Remove the hook** (recommended). Output is always expanded again, as in Common Lisp and Scheme, where a macro's result is expanded until no macro matches. An expansion is then a plain callable `(ctx, form) -> items`, the `Expansion` class disappears together with `Function`, and both known issues about hooks close. An expander that wants its output left alone emits a head that names no expansion.
2. **Replace the hook with a flag**, `Expansion(expand, verbatim=False)`. This keeps verbatim splicing and the wrapper class.

The explicit expansion stack and its depth limit stay unchanged in both options.

### Trade-offs

With option 1, an expansion can no longer produce an item that names itself (the atom `x` expanding to `(x 1)` would recurse until the depth limit).
The library and its tests have no such expansion outside the hook tests.

## [Issue] Expansion depth limit is copied into every context
    kind: design
    severity: low
    done: false

`max_expansion_depth` is a constructor parameter, a slot on every context, and a value that `child()` copies.
Because it is copied, changing the limit on a parent afterwards doesn't reach the children that already exist.
Only `expand` reads it.

The proposal is a keyword parameter with a default, `expand(items, lists="global", max_depth=100)`.
The limit then belongs to the call that enforces it, the slot and the constructor parameter go away, and `child()` takes no arguments.
The standard library does the same for limits of one operation (`pprint.pprint(..., depth=...)`, `traceback.print_exc(limit=...)`).

## [Issue] run mixes three jobs and returns a bool
    kind: design
    severity: medium
    done: false

`run` expands, calls evaluators, then processes.
Without a processor it returns whether any evaluator ran, so its return type is `R | bool`.
The evaluator phase silently skips functions that lack every requested key, and it discards evaluator results.
The only caller in the library turns the phase off (`evaluators=()`), and the runtime documents two caveats for calling `run` correctly.
With the default `evaluators=("run",)`, the runtime evaluates every top-level call twice (once with the result discarded, once in `evaluate_all`), so side effects happen twice.

The `processor` argument adds nothing: `ctx.run(x, processor=f)` equals `f(ctx, items)`, which the caller can write.
It is also the reason for the mixed return type, because `run` needs something else to return when no processor is given.

### Proposal

`run` loses `processor` and returns a lazy result object.

```python
class Run:
    """The result of ``Context.run``: iterate it once for the items.

    ``matched`` is True as soon as one item used an expansion or a function.
    It is final when the iteration ends.
    """

    __slots__ = ("matched", "_items")

    def __iter__(self):
        return self._items      # the generator itself, so a loop pays no extra call per item

class Context:
    def run(self, items, lists="global", calls="run") -> Run: ...
```

- One private generator holds the expansion loop and the call step. It receives the `Run` object and sets `matched` when it expands an item or calls a function.
- `expand(items, lists)` is `run` without call lists, so the loop exists once.
- Items are produced on demand, and a function is called when its item is pulled.

The standard library reports iteration state the same way, as an attribute of the object being iterated (`csv.reader.line_num`).
The alternatives fit worse.
A generator's `return` value is readable only through `yield from` or a caught `StopIteration`, a `(items, flag)` pair can't be lazy because the flag isn't known yet, and yielding `(item, matched)` pairs changes the item stream for every consumer.

### Trade-offs

- `matched` read before the iteration ends means "so far".
- Laziness gives up the eager guarantee: a failing function now raises in the middle of the stream, after earlier items were delivered. A caller that needs all calls to finish first writes `items = list(result)`.
- The result and its generator refer to each other. The cycle breaks when the generator finishes; a result abandoned halfway is freed by the cyclic collector instead of by reference counting.

## [Issue] Context helpers that a loop replaces
    kind: design
    severity: low
    done: false

`find_context` and `find_parent` are two methods for one three-line loop, and the library never calls them.
`parent` is a read-only property over a private slot, although nothing depends on it being read-only (a cycle needs deliberate effort either way).

The proposal is to remove both methods and keep `parent`.
A search reads as the loop it is (`while ctx is not None and not pred(ctx): ctx = ctx.parent`).
A generator `chain()` that yields `self`, its parent, and so on remains an option if searches turn out to be common.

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
