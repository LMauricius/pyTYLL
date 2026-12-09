# [Topic] SimpleRuntime known issues
    area: simple_runtime.py

Open limitations, design gaps and costs of `tyll.simple_runtime`.
Each issue states its effect and, where one exists, the intended direction.

## [Issue] Arithmetic depends on unimplemented number values
    kind: blocker
    severity: high
    done: true

`_num` reads `Number.value`, and `_truthy` calls `is_nil`.
Both were stubs in `sexpr.py`; the data model is now implemented, so arithmetic, comparisons and truth tests can work.

## [Issue] Compound units are not supported
    kind: limitation
    severity: low
    done: false

Number suffixes act as opaque units.
`+`, `-` and comparisons need equal suffixes, `*` accepts at most one suffixed operand, and `/` keeps the dividend's unit or cancels equal ones.
Results that would need a compound unit raise instead: `(* 2m 3m)`, `(/ 1 2s)` and `(/ 6m 2s)`.
Units are never converted either, so `(+ 1km 1m)` raises like any other mismatch.

## [Issue] No optional or rest parameters
    kind: limitation
    severity: medium
    done: false

`Params` knows only required names.
As a result:

- `if` requires its `else` branch (CL allows `(if test then)`); use `cond` for a one-sided test.
- User functions can't be variadic (CL `&optional`, `&rest`).
- `defun`, `lambda` and `let` take exactly one body expression. Several forms need an explicit `progn`, while CL wraps them implicitly.
- `setq` assigns one pair, not `(setq a 1 b 2)`.

## [Issue] Named arguments capture positional calls
    kind: design
    severity: medium
    done: true

An argument is named when it is a 2-tuple whose head is a parameter name.
Because the runtime is a Lisp-2, a parameter may share its name with a function.
The definition-time name check rejects `(defun f (list) ...)`, but not a function defined after the parameter, or one registered from Python.
Then a positional call expression is read as a named argument:

```tyll
(defun f (x) x)
# a function x is defined later
(f (x 1))   # binds x = 1, not x = (x 1) evaluated
```

The same happens with any one-argument call whose function is named like a parameter.
The risk is accepted for now.

A possible fix is an explicit marker for named arguments: `{f; arg list: (list 1)}` reads as `(f ((arg list) (list 1)))`.
A pair whose key is `(arg <name>)` would always be named, so it never collides with a call.
Plain pairs could stay as a shorthand, or become positional once the marker exists.

**Resolution:** plain pairs stay as a shorthand, and the ambiguous ones raise.
`Params.bind` rejects a `(name expr)` argument when `name` is a parameter and also a visible function, variable or macro, checked at call time.
The caller writes `(arg name expr)` or `{f; arg name: expr}` to name the argument, or `((name expr))` to evaluate it positionally (`((e))` evaluates `e`).
`defun` rejects the name `arg`.

## [Issue] Name checks run at definition time only
    kind: limitation
    severity: low
    done: true

`lambda`, `defun` and `let` reject variable names that are visible functions, and `defun` rejects names of visible variables.
The checks run once per definition, never per call, to keep calls fast. Consequently:

- A function defined after a `lambda` is not checked against that lambda's parameters.
- Functions and expansions registered from Python skip the checks entirely.

**Resolution:** the checks are removed. Clashes between the namespaces are legal, and the ambiguous named arguments they guarded against raise at call time.

Since variables are looked up only for atoms and functions only for call heads, a clash never changes what runs; the checks only prevent confusing code.

## [Issue] Unevaluable expressions pass silently
    kind: design
    severity: medium
    done: false

An unbound name, a tuple without a function, nil and foreign items evaluate to themselves.
This keeps `evaluate` total, but a typo in a variable name is not reported; the processor has to detect such leftovers.
A tuple like `(x 1)`, where `x` is a variable and no function `x` exists, also comes back unevaluated, arguments included.

## [Issue] Variables raise when expanded by hand
    kind: limitation
    severity: low
    done: false

Variables are expansions in the `"vars"` list, but `evaluate` reads their value directly.
Their shared expander raises when `"vars"` is passed to `ctx.run` or `ctx.expand` yourself.
Top-level code must run with the default `expand=("global",)`.

## [Issue] Special forms can be called through funcall
    kind: design
    severity: low
    done: false

`(function quote)` returns the `quote` built-in, and `funcall` calls it with unevaluated arguments.
CL rejects special operators as function values. pyTYLL can't tell special and strict built-ins apart yet, because both are plain `Function` objects.

## [Issue] Recursion is bounded by the Python stack
    kind: limitation
    severity: medium
    done: false

Evaluation recurses through Python: one TYLL call costs several Python frames (`evaluate`, the evaluator, `Params.bind`, the argument evaluation).
Deep TYLL recursion raises `RecursionError` well before Python's default limit of 1000 TYLL calls.
`evaluate_all` turns it into `TyllEvalError`; calling `evaluate` directly does not.
There is no tail-call elimination.

## [Issue] Each scope allocates its registries
    kind: performance
    severity: low
    done: false

Every `let` and every call creates a child `Context`.
Block containers are shared, but each scope still allocates its expansion lists, a function registry and a `data` dict, although most scopes only ever hold their `"vars"` registry.
Lazily created containers would remove the rest, at the cost of an extra test in every lookup.

## [Issue] Block predicate runs on every scope level
    kind: performance
    severity: low
    done: false

Every runtime scope blocks numbers with a predicate.
A number stops at the leaf, but a name lookup that climbs the chain calls the predicate once per level and list.
The predicate is a C-level callable (`Number.__instancecheck__`), so each call is cheap; the cost grows with lexical nesting, not with call depth.

## [Issue] Lookup cost per evaluated node
    kind: performance
    severity: low
    done: false

A call node walks the chain twice (the macro check in `"global"`, then the function).
An unbound atom also walks it twice (`"vars"`, then `"global"`).
Chains follow lexical nesting, so they are short; no cache exists, because a later `defun` in a parent would have to invalidate it.

## [Issue] Computed numbers differ structurally from written ones
    kind: design
    severity: low
    done: false

Results are built exactly: integers in base 10, floats as `Real(n, 2, -k)`.
`equal` compares numbers structurally, including the class, so `(equal (/ 1 2) 0.5)` is nil while `(= (/ 1 2) 0.5)` is `t`.
CL `eq` (identity) is deliberately missing, because the identity of atoms depends on whether the parser reuses objects.

## [Issue] The constant t can be shadowed
    kind: limitation
    severity: low
    done: true

`setq` refuses the shared `CONSTANTS`, but `let` and parameters may still bind a variable named `t`.
CL forbids binding constants.

**Resolution:** `let`, `lambda` and `defun` reject the names in `CONSTANTS` as variable names.

## [Issue] Function values reach the processor
    kind: design
    severity: low
    done: false

`lambda` and `function` return `Function` objects, which are not S-expressions.
Processors and printers receiving `evaluate_all` results must accept them.

## [Issue] One-shot iterables are consumed
    kind: limitation
    severity: low
    done: false

`evaluate` reads a tuple's head through an iterator.
A generator passed as an expression is consumed, and it can't be returned unchanged when it is not a call.
Parsed input always consists of re-iterable tuples.

## [Issue] Nested defun vanishes with its scope
    kind: bug
    severity: medium
    done: false

`defun` registers the function in the context it runs in.
Inside a function body that is the call scope, which is dropped on return.
After `(defun g () (defun h () 1))` and `(g)`, the call `(h)` silently evaluates to the unevaluated tuple `(h)`.
Common Lisp's `defun` always defines a global function; `plans/26-12-8-review/runtime.md` proposes the same.

## [Issue] Built-in parameters capture user functions
    kind: bug
    severity: medium
    done: true

Named arguments are detected by shape for the built-ins too.
Their parameter names are `test`, `then`, `else`, `vars`, `do`, `name`, `value` and `args` (special forms), and `x`, `y`, `head` and `tail` (strict built-ins).
A one-argument call of a user function with such a name, written in that parameter's form, is read as a named argument and the function is never called.

```tyll
(defun value (v) (* v 10))
(setq x (value 1))     # assigns 1 instead of 10
(defun do (n) (* n 2))
(defun f (n) (do n))   # (f 4) gives 4 instead of 8
(defun test (a) nil)
(if (test 1) yes no)   # test binds 1 by name, so the result is yes
(defun x (a) (list a a))
(car (x 1))            # raises "car of a non-tuple"
```

The first two cases give a wrong result without any error.
This is a case of `Named arguments capture positional calls` that the definition-time name checks don't cover.
`plans/26-12-8-review/runtime.md` proposes two interim steps (`Built-in parameter names act as reserved words`).

**Resolution:** every case above now raises "ambiguous argument", as described in `Named arguments capture positional calls`.

## [Issue] A single-call document is evaluated element by element
    kind: design
    severity: medium
    done: false

`parse` returns the one expression of a document, while `evaluate_all` and `Context.run` iterate over a sequence of forms.
Passing the parsed document `(+ 1 2)` evaluates the atoms `+`, `1` and `2` separately and returns them, with no error.
Only a document whose top level is a tuple of forms, such as `[(+ 1 2)]`, runs as a program.
`plans/26-12-8-review/runtime.md` proposes an entry point that takes one expression (`The entry point takes a sequence of forms`).
