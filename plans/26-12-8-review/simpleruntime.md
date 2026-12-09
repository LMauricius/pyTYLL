# [Topic] SimpleRuntime
    area: simple_runtime.py
    id: simpleruntime-review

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
Functions and macros stay in the `Context`, which the runtime then never chains.
`evaluate` takes the context and the environment, and `lambda` closes over the environment.
Only a `str` is looked up as a variable, so a number returns before any lookup (the number block existed to get the same effect).

This removes `_Variable`, `_variable`, `_variable_expand`, `_BLOCK`, `_SCOPE_BLOCKS`, `_scope` and the `"vars"` list.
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

Defining functions in child scopes must still be allowed, and checks for existing definitions be done only for the current scope.

However, running the function must still be able to access the scope in which it was originally defined. Do this by storing the current context in the function data, and evaluating in it. Garbage collection will ensure the ctx exists long enough.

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

## [Issue] Built-in parameter names act as reserved words
    kind: design
    severity: medium
    done: true

Shape detection also applies to the built-ins, whose parameter names nobody chose as keywords.
The special forms use `test`, `then`, `else`, `vars`, `do`, `name`, `value` and `args`; the strict built-ins use `x`, `y`, `head` and `tail`.
A user function with one of these names is silently not called when it appears as a one-argument call in that position.

```tyll
(defun value (v) (* v 10))
(setq x (value 1))     # assigns 1; the function value is never called
(defun do (n) (* n 2))
(defun f (n) (do n))   # the body becomes n, so (f 4) gives 4
(defun test (a) nil)
(if (test 1) yes no)   # test binds 1 by name, so the result is yes
```

The definition-time name checks don't cover these names.
The cases are recorded as `Built-in parameters capture user functions` in `plans/known-issues/simple-runtime.md`.

### Proposal

The decision to keep named arguments stands, and the explicit marker remains the complete fix.
Until it lands, two narrow steps remove most of the exposure.

1. Strict built-ins bind by position only (`_strict(name, fn, arity)`). The forms `{car; x: l}` and `{cons; head: a, tail: b}` add nothing over `(car l)`, and the generic names `x` and `y` are the likeliest to collide.
2. `defun` rejects a function name that is a parameter name of a special form, so the remaining collisions are reported where they are created.

**Decision:** neither step; the complete fix landed instead.
An implicit `(name expr)` argument whose name is also a visible function, variable or macro raises as ambiguous, at call time.
`(arg name expr)` and `{f; arg name: expr}` name it explicitly, and `((name expr))` evaluates it positionally.
Positional arguments fill the slots not bound by name, wherever the named ones appear.

## [Issue] Name checks reject idiomatic Lisp-2 code
    kind: design
    severity: low
    done: true

`lambda`, `defun` and `let` reject a variable that is named like a
visible function, and `defun` rejects a function named like a
visible variable. `(lambda (list) list)` therefore raises
`variable name 'list' is a visible function`, although
letting `list` be a variable is the reason to have two namespaces
at all. The checks cost `_check_not_function` and three call sites,
and they are incomplete (****known issue `Name checks run at definition time only`).
They exist only to make shape-detected
named arguments less likely to capture a call.

The proposal is to remove the checks together with shape detection, once named arguments carry an explicit marker.

**Decision:** the checks are removed; the ambiguity check in `Params.bind` replaced their purpose.
`lambda`, `defun` and `let` now reject only reserved variable names: the constants, `arg` and the special forms' names.

Blocked by:
- [Issue] Named arguments capture positional calls

## [Issue] Fixed arity blocks Common Lisp forms
    kind: limitation
    severity: medium
    done: false

`Params` knows only required names.
Therefore `if` needs its `else`, `lambda`, `defun` and `let` take one body expression, `setq` assigns one pair, and a `cond` clause must hold exactly two items.
Each differs from Common Lisp and needs an explicit `progn` or `cond`.

### Proposal

Extend `Params` with optional parameters (default nil) and one trailing rest parameter, next to named arguments.
This resolves the known issue `No optional or rest parameters`, except for variadic user functions, which need a parameter list syntax for `defun` and `lambda` (an open question).

1. Positional arguments fill the required parameters, then the optional ones; the rest parameter collects any surplus as a tuple.
2. A named argument binds any parameter by name. Naming the rest parameter supplies exactly one element, so `{defun square; args: x, do: * x x}` still binds the body `(* x x)`.
3. A rest parameter bound both by surplus positional arguments and by name raises "bound twice", like any other parameter.

With this, `if` declares `else` optional, and `lambda`, `defun` and `let` declare `do` as the rest parameter and evaluate it with `evaluate_seq` (implicit `progn`).
`setq` takes alternating names and values as one rest parameter; its named form `{setq; name: x, value: 1}` keeps assigning one pair.
A `cond` clause becomes a test followed by any number of body expressions; a clause with no body gives the value of its test.

Variadic built-ins (`+`, `list`, the comparisons) keep taking their evaluated arguments as one list without `Params`.
A named rest parameter would make every 2-tuple argument headed by that name a named argument, which is the capture problem again.

## [Issue] Binding evaluates through a callback
    kind: design
    severity: medium
    done: false

`Params.bind(args, value)` matches arguments to parameters and calls `value` on each one.
Functions pass `lambda a: evaluate(ctx, a)`, a closure allocated on every call, and special forms pass `_identity`.
The callback adds a Python frame under every evaluated argument, on top of `evaluate`, `_call`, the evaluator and the body runner.
One level of `(defun f (n) (if (= n 0) 0 (+ 1 (f (- n 1)))))` costs about ten Python frames, so with the default recursion limit of 1000 the deepest call that works is `(f 98)`.
The known issue `Recursion is bounded by the Python stack` describes the general limit.

### Proposal

`bind(args)` only matches and returns the argument expressions in parameter order.
Special forms use the result directly, and the function wrapper evaluates it in place with `[evaluate(ctx, env, e) for e in exprs]`.
`_call` folds into `evaluate`, which has the function in hand already.
This removes `_identity`, the callback parameter and the per-call closure, and brings the same example to about six frames per level.

### Trade-offs

Arguments are evaluated in parameter order.
That equals the written order except for named arguments written out of order, such as `{f; b: (g), a: (h)}`, where `(h)` then runs first.

## [Issue] Expanded output has its own evaluation path
    kind: design
    severity: low
    done: false

When a call head names a macro, `evaluate` hands over to `_expanded`.
That function expands the form and then repeats the dispatch of `evaluate` by hand (an atom reads its variable, a tuple goes to `_call`), only to skip a second macro check on items that are already expanded.

The proposal is `return evaluate_seq(ctx, env, ctx.expand((expr,)))`.
The second macro check is one failed dictionary probe per output item, and it finds nothing because the output is fully expanded.
`_expanded` and its copy of the dispatch go away.

Blocked by:
- [Issue] Hook duplicates the expander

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
The proposal is a `new_context()` that returns a context with the built-ins installed, and one entry point (see `The entry point takes a sequence of forms`).
The group lists (`SPECIAL_FORMS`, `ARITHMETIC`, `PREDICATES`, `LISTS`) collapse into `BUILTINS`, and the key constants `RUN`, `VARS` and `GLOBAL` become private or disappear.

## [Issue] The entry point takes a sequence of forms
    kind: design
    severity: medium
    done: false

`parse` returns one expression, because a TYLL document holds exactly one (rule 11.1).
`evaluate_all` and `Context.run` take a sequence of forms instead.
Passing a parsed document therefore iterates over its elements.
The document `(+ 1 2)` gives `['+', 1, 2]`, and only `[(+ 1 2)]` gives `[3]`.
Nothing reports the difference, because atoms evaluate to themselves.
The case is recorded as `A single-call document is evaluated element by element` in `plans/known-issues/simple-runtime.md`.

### Proposal

The public entry point evaluates one expression, the same unit that `parse` returns.

```python
value = evaluate(new_context(), parse(source))
```

- `evaluate(ctx, expr, env=None)` converts `RecursionError` into `TyllEvalError`; the recursion inside the module uses a private function.
- A program of several forms is one `progn` form, which a TYLL list writes as `[progn; ...]`.
- `evaluate_all` is removed. A host that holds several forms calls `evaluate` in a loop or a comprehension.

## [Issue] Computed floats are stored in base 2
    kind: design
    severity: low
    done: false

`_number` stores a float result exactly, as `Real(n, 2, -k)`.
Results therefore differ from the literals a user writes.
`(/ 1 2)` gives `Real(1, 2, -1)`, so `(equal (/ 1 2) 0.5)` is nil (known issue `Computed numbers differ structurally from written ones`).
`(+ 0.1 0.2)` gives `Real(1351079888211149, 2, -52)`, which no printer can show as a familiar number without extra work.

The proposal is to store the shortest decimal that converts back to the same float, which is the convention of Python's `repr` and of JavaScript.
`Decimal(repr(v)).as_tuple()` provides the sign, the digits and the exponent, so `(/ 1 2)` becomes `Number(5, 10, -1)` and equals the literal `0.5`.
Equality still depends on spelling, so `0.50` stays different from `0.5`.

Two details follow from `repr`.
A float result with an integral value keeps one fraction digit (`2.0` becomes `Number(20, 10, -1)`), so it stays a non-integer.
From `1e16` upward `repr` switches to exponent notation (`1e+22` becomes `Number(1, 10, 22)`), and such a result counts as an integer once `Integer` and `Real` are merged.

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
Python's tuple comparison recurses in C and raises `RecursionError` beyond the recursion limit; the entry point already converts that error.

Blocked by:
- [Issue] Tuples accept any iterable
- [Issue] Expansions and functions use parallel machinery

## [Note] Evaluation after the review

The shape of `evaluate` once the recommended changes have landed.
Macros live in `"global"` as expanders `(ctx, form)`.
Special forms and functions live in `"special"` and `"run"` as plain callables `(ctx, env, form)`; a special form reads `form` unevaluated, and a function wrapper binds and evaluates the arguments itself.
`function` and `funcall` search `"run"` only.

```python
def _evaluate(ctx, env, expr):
    if isinstance(expr, str):                      # variable, or the name itself
        return _lookup(env, expr)
    if not isinstance(expr, tuple) or not expr:    # number, nil, function value, foreign item
        return expr
    head = expr[0]
    if ctx.lookup(head, "global") is not None:     # macro call
        return evaluate_seq(ctx, env, ctx.expand((expr,)))
    fn = ctx.lookup(head, ("special", "run"))
    return expr if fn is None else fn(ctx, env, expr)
```

About:
- [Issue] Variables are stored as expansions
- [Issue] Expanded output has its own evaluation path
- [Issue] Binding evaluates through a callback
- [Issue] Atoms look up macros too
