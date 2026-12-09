# [Topic] Context known issues
    area: context.py

Open limitations and pending work in `tyll.Context` after the move to named expansion lists and a single parent.

## [Issue] Tests describe the previous API
    kind: blocker
    severity: high
    done: true

`tests/test_context.py` used two parents, `None` evaluator keys, a single expansion registry and blocks that spare the context's own definitions.
It was rewritten together with the implementation of the new API.

## [Issue] Bare atoms now expand
    kind: design
    severity: medium
    done: false

Expansions match atoms as well as call heads.
Any bare top-level atom named like an expansion in a requested list is replaced, including the head-less use of a macro name.
An expander can't tell `x` from `(x)`, since both arrive with no arguments.

## [Issue] A block hides the context's own definitions
    kind: design
    severity: low
    done: false

Blocks are checked before the context's own registry.
Registering a name that the same context blocks therefore succeeds, but the definition stays invisible.
`Registry` doesn't know about blocks, so it can't warn.

## [Issue] Predicates receive non-name keys
    kind: design
    severity: low
    done: false

A head that is not an S-expression is looked up with the private sentinel key `_NOT_A_NAME`.
Block predicates must therefore accept any object, not only `str`, `Number` and tuples.

## [Issue] Hook output is not depth-limited
    kind: limitation
    severity: low
    done: false

Output of an expansion with a `hook` is spliced verbatim and doesn't count toward `max_expansion_depth`.
A hook that calls `ctx.expand` itself nests generators: every item then passes through each level, and deep nesting reaches the Python recursion limit.

## [Issue] List priority beats nearness
    kind: design
    severity: low
    done: false

Requested lists are tried in priority order, each over the whole chain.
A binding in the first list anywhere up the chain hides a nearer definition in a later list.

## [Issue] FrozenNameSet predicates are reassignable
    kind: limitation
    severity: low
    done: false

`FrozenNameSet` freezes its names, but `predicates` is an ordinary slot.
Reassigning it would change the blocks of every context sharing the set.

## [Issue] Depth limit changes do not reach existing children
    kind: design
    severity: low
    done: false

`child()` copies `max_expansion_depth` into the new context.
Assigning a new limit to a parent afterwards leaves every existing child with the old value, although definitions and blocks are always read through the chain.

## [Issue] Function objects are unhashable
    kind: limitation
    severity: low
    done: false

`Function` is a frozen dataclass with a `dict` field, so `hash(fn)` raises `TypeError: unhashable type: 'dict'`.
Function values therefore can't be set members or dictionary keys, and their generated `__eq__` compares the evaluator mappings instead of identity.
