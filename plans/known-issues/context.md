# [Topic] Context known issues
    area: context.py

Open limitations and pending work in `tyll.Context` after the move to named expansion lists and a single parent.

## [Issue] Tests describe the previous API
    kind: blocker
    severity: high
    done: false

`tests/test_context.py` still uses two parents, `None` evaluator keys, a single expansion registry and blocks that spare the context's own definitions.
It needs rewriting together with the implementation of the new API, and the changed methods are still stubs.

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
