# [Topic] SimpleRuntime review
    area: simple_runtime.py

Most of the runtime's complexity comes from storing variables in `Context`.
Named arguments and unit arithmetic stay by decision.
Optional and rest parameters bring the Common Lisp behaviors (implicit `progn`, optional `else`) next to them.

## [Issue] Variables are stored as expansions
    kind: design
    severity: high
    done: false

A variable is a `_Variable`, a frozen `Expansion` subclass whose `value` is changed with `object.__setattr__`.
It carries an expander that only raises, it lives in the `"vars"` list, and every `let` and every call creates a full child `Context`.
To keep those scopes cheap, the module shares read-only block containers (`_SCOPE_BLOCKS`, a `MappingProxyType`) holding a predicate that stops number lookups.
Four known issues come from this design: `Variables raise when expanded by hand`, `Each scope allocates its registries`, `Block predicate runs on every scope level` and `Lookup cost per evaluated node`.

### Proposal

Use an environment chain, the structure most small interpreters use (the environment model of SICP, `Env` in Norvig's `lis.py`).

```python
class Env(dict):
    __slots__ = ("parent",)
```

A lookup walks `env`, `env.parent` and so on, with one `in` test per level.
`setq` writes into the dict that holds the name, and a call allocates one small dict.
Functions and macros stay in the `Context`, whose chain is then usually one level deep.
`evaluate(ctx, env, expr)` takes both, and `lambda` closes over `env`.

This removes `_Variable`, `_variable`, `_variable_expand`, `_BLOCK`, `_SCOPE_BLOCKS` and the `"vars"` list.
It reopens the rejected alternative `ChainMap variables in ctx.data`, for the reasons above.

## [Issue] Defun defines in the current scope
    kind: design
    severity: medium
    done: false

`defun` registers the function in the context it runs in.
Inside a function body that context is the call scope, which is dropped on return, so the definition silently disappears.
After `(defun g () (defun h () 1))` and `(g)`, the call `(h)` evaluates to the unevaluated tuple `(h)`.
At the top level the opposite surprise occurs: redefining a function raises `function 'f' already defined in this scope`, which rules out the usual edit-and-reload workflow.
Common Lisp's `defun` always defines a global function and replaces an earlier definition.

The proposal is that `defun` defines in the root context (the one the program runs in) and replaces any earlier definition, which also removes the own-scope check.
The silent loss is recorded as `Nested defun vanishes with its scope` in `plans/known-issues/simple-runtime.md`.

## [Issue] Named arguments are detected by shape
    kind: design
    severity: high
    done: true

An argument is named when it is a 2-tuple whose head is a parameter name.
Detection costs a `Sequence` or `Sized` test per argument, slots preset to `_UNSET`, and a name index per parameter list.
It makes positional calls ambiguous (known issue `Named arguments capture positional calls`).
It is also why `Params` offers no optional or rest parameters (known issue `No optional or rest parameters`).
Languages with keyword arguments mark them explicitly (`name=` in Python, `:name` in Common Lisp).

### Options

1. **Positional arguments only** (recommended for a runtime meant to be simple). `Params` shrinks to an arity check plus an optional rest parameter.
2. **An explicit marker**, as the known issue suggests. `{f; arg x: 1}` reads as `(f ((arg x) 1))`, and only such pairs are named.

Option 1 gives up the dictionary call style for built-ins, such as `{if; test: t, then: 1, else: 2}` and `{defun square; args: x, do: * x x}`.
Option 2 keeps that style at the cost of a longer key.

**Decision:** named arguments stay, and positional-only arguments are rejected.
The dictionary call style is worth the detection cost.
The ambiguity remains open as the known issue `Named arguments capture positional calls`, with the explicit marker (option 2) as its intended fix.

## [Issue] Fixed arity blocks Common Lisp forms
    kind: limitation
    severity: medium
    done: false

`Params` knows only required names.
Therefore `if` needs its `else`, `lambda`, `defun` and `let` take one body expression, and `setq` assigns one pair.
Each differs from Common Lisp and needs an explicit `progn` or `cond`.

### Proposal

Extend `Params` with optional parameters (default nil) and one trailing rest parameter, next to named arguments.
This resolves the known issue `No optional or rest parameters`, except for variadic user functions, which need a parameter list syntax for `defun` and `lambda` (an open question).

1. Positional arguments fill the required parameters, then the optional ones; the rest parameter collects any surplus as a tuple.
2. A named argument binds any parameter by name. Naming the rest parameter supplies exactly one element, so `{defun square; args: x, do: * x x}` still binds the body `(* x x)`.
3. A rest parameter bound both by surplus positional arguments and by name raises "bound twice", like any other parameter.

With this, `if` declares `else` optional, and `lambda`, `defun` and `let` declare `do` as the rest parameter and evaluate it with `evaluate_seq` (implicit `progn`).
`setq` takes alternating names and values as one rest parameter; its named form `{setq; name: x, value: 1}` keeps assigning one pair.

## [Issue] The constant t is redundant
    kind: design
    severity: low
    done: false

Unbound names evaluate to themselves, so `t` already evaluates to `"t"` without the `CONSTANTS` binding.
For example, `(if t 1 2)` gives 1 in a context without `CONSTANTS`.
The binding costs a module list, an installation step, and a `setq` loop that compares against every constant.

The proposal is to remove `CONSTANTS`; `(setq t 1)` then fails like any assignment to an unbound name.
Rejecting `t` as a `let` or parameter name (one comparison per definition) also resolves the known issue `The constant t can be shadowed`.

## [Issue] Atoms look up macros too
    kind: performance
    severity: low
    done: false

`evaluate` looks up every atom in `"vars"` and then in `"global"`, so that atom macros work.
Strings are atoms in TYLL, so most atoms in typical code are unbound text that walks the chain twice before evaluating to itself.
The runtime has no `defmacro`, and atom macros correspond to Common Lisp's rarely used `symbol-macrolet`.
The proposal is that atoms read variables only, while macros apply to call heads.

## [Issue] Setup takes three calls and two caveats
    kind: design
    severity: medium
    done: false

The documented setup is `ctx.functions.add(*BUILTINS)`, then `ctx.expansions[VARS].add(*CONSTANTS)`, then `ctx.run(items, evaluators=(), processor=evaluate_all)`.
It comes with two warnings.
Without `evaluators=()` every top-level call runs twice (once in the evaluator phase, once in `evaluate_all`), and `"vars"` must never be passed to `expand`.
`RecursionError` becomes `TyllEvalError` only through `evaluate_all`.

Small interpreters usually expose one constructor for the standard environment (`standard_env()` in `lis.py`) and one entry point.
The proposal is a `new_context()` that returns a context with the built-ins installed, and `evaluate_all(ctx, items)` as the single entry point.
The group lists (`SPECIAL_FORMS`, `ARITHMETIC`, `PREDICATES`, `LISTS`) can collapse into `BUILTINS`.

## [Issue] Computed floats are stored in base 2
    kind: design
    severity: low
    done: false

`_number` stores a float result exactly, as `Real(n, 2, -k)`.
Results therefore differ from the literals a user writes.
`(/ 1 2)` gives `Real(1, 2, -1)`, so `(equal (/ 1 2) 0.5)` is nil (known issue `Computed numbers differ structurally from written ones`).
`(+ 0.1 0.2)` gives `Real(1351079888211149, 2, -52)`, which no printer can show as a familiar number without extra work.

The proposal is to store the shortest decimal that converts back to the same float, which is the convention of Python's `repr` and of JavaScript.
`Decimal(repr(v)).as_tuple()` provides the digits and the exponent, so `(/ 1 2)` becomes `Number(5, 10, -1)` and equals the literal `0.5`.
Equality still depends on spelling, so `0.50` stays different from `0.5`.

## [Issue] Unit arithmetic in a minimal runtime
    kind: design
    severity: low
    done: true

Opaque unit suffixes need `_same_suffix`, `_mul_suffix` and `_div_suffix` (about 50 lines with docstrings).
They still can't express compound units (known issue `Compound units are not supported`).

One possibility is that arithmetic accepts only numbers without a suffix and raises otherwise.
Unit handling would then move to an extension built from Python functions.
The cost is that numbers with units stop working in the built-ins.

**Decision:** unit arithmetic stays in the runtime.
Compound units remain open as the known issue `Compound units are not supported`.

## [Issue] equal reimplements tuple comparison
    kind: design
    severity: low
    done: false

`_equal` walks both trees with its own stack and a three-way kind function.
It must treat lists and tuples alike, compare function values by identity, and survive deep trees.
With tuple-only data and identity equality for function values, `x == y` gives the same answer in one expression.
Python's tuple comparison recurses in C and raises `RecursionError` beyond the recursion limit; `evaluate_all` already converts that error.

Blocked by:
- [Issue] Tuples accept any iterable
- [Issue] Expansions and functions use parallel machinery
