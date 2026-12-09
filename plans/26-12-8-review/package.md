# [Topic] Package
    area: src/tyll
    id: package-review
    done: true

Findings that span every module instead of one feature.

## [Issue] Flow comments repeat the code
    kind: design
    severity: medium
    done: true

The modules were written as commented skeletons first, and the skeleton text stayed after the bodies were filled.
Many functions now state their logic three times: a "Flow" section in the docstring, a pseudo-code comment, and the code.
In `simple_runtime.py`, 369 lines are code and 359 are docstrings or comments; in `context.py` the split is 212 to 229.

Examples of comments that restate the line below them:

- `_variable`: the comment `# _Variable(name, _variable_expand, None, value)` precedes the identical `return`.
- `_bool`, `_special`, `_lambda`, `Lists.__init__`, `Lists.__missing__`, `find_parent` and `_keys` follow the same pattern.
- `_scope` and `_lookup_expansion` carry a full pseudo-code copy of their bodies.

Copies also go stale.
`_num` and `_truthy` still call `Number.value` and `is_nil` stubs, although both were implemented.

### Proposal

Keep one description per function.

- The docstring holds the contract and, for a long body, the flow.
- Comments inside the body remain only where they explain a reason (the hot path rules, the unusual patterns, the memory notes).
- Pseudo-code that mirrors the following lines is deleted, together with the stale stub notes.

This changes no behavior and removes on the order of 100 lines across `context.py` and `simple_runtime.py` (the two modules hold 138 comment lines today).

## [Issue] Type helpers use the older spelling
    kind: design
    severity: low
    done: true

The package requires Python 3.12, but its annotations use the forms that preceded it.
`context.py` declares four module-level `TypeVar` objects (`I`, `R`, `T`, `V`) and five aliases as quoted strings with `TypeAlias`; `sexpr.py` and `simple_runtime.py` do the same for `Atom`, `SExpr` and `Value`.

The proposal is to use the syntax of PEP 695.
An alias becomes `type SExpr = str | Number | tuple[SExpr, ...]` (recursive without quotes), and a generic function declares its parameter in place (`def expand[I](self, items: Iterable[I], ...)`).
Most of the current aliases (`Evaluator`, `Hook`, `Predicate`, `Processor`) disappear with the `Context` changes, so this is best applied after them.
