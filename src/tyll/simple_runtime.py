"""A small Lisp-2 runtime built on ``Context``.

Every built-in is a ``Function`` whose ``"run"`` evaluator (key ``RUN``)
computes the call and returns its result. The module-level lists group them:

    ctx.functions.add(*BUILTINS)
    ctx.expansions[VARS].add(*CONSTANTS)
    ctx.run(items, evaluators=(), processor=evaluate_all)  # -> list of values

Values are S-expressions plus ``Function`` objects (from ``lambda`` and
``function``).

Evaluation rules (``evaluate``):

- an atom is looked up in the ``"vars"`` list (variables), then in
  ``"global"`` (macros); a variable gives its value, a number or an unbound
  name gives itself;
- a tuple ``(head args...)`` is expanded with ``"global"``, then calls the
  visible function named ``head`` through its ``RUN`` evaluator;
- anything that can't be evaluated further (nil, an unbound name, a tuple
  without a function, a non-S-expression) is returned as it is, for the
  processor to print or reject.

Lisp-2: variables are looked up only for atoms and functions only for call
heads, so a variable ``list`` never interferes with ``(list ...)``.

Arguments bind by position (``(add 1 2)``) or by name, as dictionary pairs:
``{add; a: 1, b: 2}`` reads as ``(add (a 1) (b 2))``. An argument is named
when it is a 2-tuple whose head is a parameter name; anything else is
positional, and the k-th positional argument binds the k-th parameter.

    (defun square (x) (* x x))
    {defun square; args: x, do: * x x}
    (funcall (lambda (x) (* x x)) 3)

Scope is lexical: a call runs in a child of the context where its function
was defined. Truth: nil is false, everything else is true; predicates return
``t`` or nil.

Built-ins raise ``TyllEvalError`` for confusing input (wrong arity, wrong
value types, meaningless units) instead of guessing. Number suffixes are
units: ``+``, ``-`` and comparisons need equal ones, ``*`` scales one
quantity, ``/`` keeps or cancels them; compound units are not supported.
"""

from __future__ import annotations

import reprlib
from collections.abc import Callable, Iterable, Iterator, Sequence, Sized
from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType
from typing import TypeAlias

from .context import Context, Evaluator, Expansion, FrozenNameSet, Function, name_key
from .errors import TyllEvalError
from .sexpr import NIL, Integer, Number, Real, SExpr, is_nil

RUN = "run"        # evaluator key of every function defined here
VARS = "vars"      # expansion list holding the variables
GLOBAL = "global"  # expansion list holding the macros (Context's default list)
TRUE = "t"         # the canonical true value, bound by CONSTANTS

# Lists for atom lookups, in priority order: a variable hides a macro.
_ATOMS = (VARS, GLOBAL)
_MACROS = (GLOBAL,)

Value: TypeAlias = "SExpr | Function"

# ============================================================================
# Utilities
# ============================================================================

def _variable_expand(ctx: Context, args: Iterator[SExpr]) -> Iterable[Value]:
    """The shared expander of every variable; always raises.

    Why: ``evaluate`` reads ``_Variable.value`` directly and never expands
    variables. A variable reaches ``Context.expand`` only when ``"vars"`` is
    passed to ``ctx.run``/``ctx.expand`` by hand, which is a usage error.
    One shared function means a variable allocates no closure (and no
    self-referencing bound method, which would make every binding a GC cycle).
    """
    # raise TyllEvalError("variables are read by simple_runtime.evaluate, not expanded")
    raise TyllEvalError("variables are read by simple_runtime.evaluate, not expanded")


@dataclass(frozen=True, slots=True)
class _Variable(Expansion):
    """A variable: an expansion in ``"vars"`` carrying its value.

    ``value`` is the only mutable field: ``setq`` assigns it with
    ``object.__setattr__`` (bypassing ``frozen``), so the registry entry
    never changes. Never hash or compare variables (the generated
    ``__hash__``/``__eq__`` include ``value``).
    """

    value: Value = NIL


def _variable(name: str, value: Value) -> _Variable:
    """Why: one place that fills the fixed fields (shared expander, no hook)."""
    # _Variable(name, _variable_expand, None, value)
    return _Variable(name, _variable_expand, None, value)


# Numbers never name variables, macros or functions in this runtime. A block
# predicate stops their lookup at the leaf scope.
# Unusual pattern: Number.__instancecheck__ is type.__instancecheck__ bound to
# Number, a C-level callable; isinstance-as-predicate without a Python frame.
_BLOCK = FrozenNameSet((Number.__instancecheck__,))

# Block lists shared by every scope this module creates. Read-only (a
# MappingProxyType has no __missing__, so `scope.block_expansions["x"]`
# raises KeyError instead of mutating the shared dict); _BLOCK is frozen.
_SCOPE_BLOCKS = MappingProxyType({VARS: _BLOCK, GLOBAL: _BLOCK})


def _scope(parent: Context, names: Iterable[str], values: Iterable[Value]) -> Context:
    """A child scope of ``parent`` binding ``names`` to ``values``.

    Why: ``let`` and every function call create scopes the same way.
    Names were checked when the binding form was defined (``Params.parse``
    callers), so this is the hot path and checks nothing.
    """
    # scope = parent.child(block_expansions=_SCOPE_BLOCKS, block_functions=_BLOCK)
    #   (shared, so a scope allocates no block containers)
    # reg = scope.expansions[VARS]
    # for n, v in zip(names, values): reg[n] = _variable(n, v)
    #   (direct dict store: a str is its own key, no _strict_key)
    # return scope
    scope = parent.child(block_expansions=_SCOPE_BLOCKS, block_functions=_BLOCK)
    reg = scope.expansions[VARS]
    for n, v in zip(names, values):
        reg[n] = _variable(n, v)
    return scope


def _check_not_function(ctx: Context, names: Iterable[str]) -> None:
    """Raise when a variable name is a visible function.

    Why: names in both namespaces are legal in a Lisp-2 but confusing to
    read; the check runs once per definition (lambda, defun, let), never per
    call.
    """
    # for n in names: ctx.function(n) is not None -> TyllEvalError
    for n in names:
        if ctx.function(n) is not None:
            raise TyllEvalError(f"variable name {n!r} is a visible function")


def _num(x: Value) -> int | float:
    """The numeric value of an evaluated argument.

    Why: arithmetic works on Python numbers. Non-numbers raise.
    """
    # type check Number -> x.value (Number.value: stub in sexpr.py);
    # else TyllEvalError.
    if not isinstance(x, Number):
        raise TyllEvalError(f"not a number: {reprlib.repr(x)}")
    return x.value


# Suffix (unit) rules. A suffix is opaque text: units are never converted or
# composed, so anything that would need a compound unit (m*m, 1/s) raises.
# Callers run _num on every value first, so all are Numbers here.

def _same_suffix(values: Sequence[Number]) -> str:
    """The suffix shared by all operands: ``+``, ``-`` and comparisons.

    Why: ``5kg + 3m`` and ``5kg + 3`` have no meaning; quantities add and
    compare only in the same unit, and the result keeps it.
    """
    # s = values[0].suffix; any other differs -> TyllEvalError; return s.
    s = values[0].suffix
    for v in values:
        if v.suffix != s:
            raise TyllEvalError(f"mismatched units: {s!r} and {v.suffix!r}")
    return s


def _mul_suffix(values: Sequence[Number]) -> str:
    """The suffix of a product: at most one operand may carry one.

    Why: scaling a quantity is meaningful (``2 * 3m = 6m``); a product of
    two quantities needs a compound unit (``2m * 3m``), which raises.
    """
    # found = ""; for v: v.suffix and found -> TyllEvalError; found = v.suffix or found
    found = ""
    for v in values:
        if v.suffix:
            if found:
                raise TyllEvalError(f"compound unit: {found!r} * {v.suffix!r}")
            found = v.suffix
    return found


def _div_suffix(x: Number, y: Number, cancel: bool) -> str:
    """The suffix of ``x / y`` (``cancel`` True) and ``(mod x y)`` (False).

    Why: dividing by a plain number keeps the unit (``6m / 2 = 3m``), and
    equal units cancel in a ratio (``6m / 2m = 3``) but not in a remainder
    (``7m mod 3m = 1m``). A unit in the divisor alone (``1 / 2s``) or two
    different units need a compound unit, which raises.
    """
    # y.suffix == "" -> x.suffix;
    # x.suffix == y.suffix -> "" if cancel else x.suffix;
    # else TyllEvalError.
    if not y.suffix:
        return x.suffix
    if x.suffix == y.suffix:
        return "" if cancel else x.suffix
    raise TyllEvalError(f"compound unit: {x.suffix!r} / {y.suffix!r}")


def _number(v: int | float, suffix: str) -> Number:
    """Turn a Python result back into an S-expression ``Number``.

    Why: values must stay S-expressions. A float converts exactly: its
    ``as_integer_ratio()`` denominator is a power of two, so it is
    ``Real(n, 2, -k)`` with no rounding.
    """
    # int -> Integer(v, 10, 0, suffix);
    # finite float -> n, d = v.as_integer_ratio(); Real(n, 2, -(d.bit_length() - 1), suffix);
    # inf/nan -> TyllEvalError (no TYLL spelling).
    if isinstance(v, int):
        return Integer(v, 10, 0, suffix)
    if not isfinite(v):
        raise TyllEvalError(f"result has no TYLL spelling: {v}")
    n, d = v.as_integer_ratio()
    return Real(n, 2, -(d.bit_length() - 1), suffix)


def _truthy(x: Value) -> bool:
    """Why: nil is the only false value; atoms and functions are true."""
    # str/Number/Function -> True; else not is_nil(x) (is_nil: stub in sexpr.py).
    return isinstance(x, (str, Number, Function)) or not is_nil(x)


def _bool(b: bool) -> SExpr:
    """Why: predicates must return S-expressions: ``t`` or nil."""
    # TRUE if b else NIL
    return TRUE if b else NIL


def _special(name: str, ev: Evaluator) -> Function:
    """A built-in that receives its arguments unevaluated (a special form).

    Why: ``quote``, ``if``, ``defun``... decide themselves what to evaluate.
    """
    # Function(name, {RUN: ev})
    return Function(name, {RUN: ev})


def _function(
    name: SExpr, params: Params, body: Callable[[Context, list[Value]], Value]
) -> Function:
    """A function with fixed parameters: bind and evaluate the arguments, then ``body(ctx, values)``.

    Why: the one place where call arguments become values, shared by fixed
    built-ins (``_strict``) and user functions (``lambda``/``defun``), so
    both follow the same positional/named rules. ``values`` are in parameter
    order; ``ctx`` is the caller's context.
    """
    # ev = lambda ctx, args: body(ctx, params.bind(args, lambda a: evaluate(ctx, a)))
    # return Function(name, {RUN: ev})
    def ev(ctx: Context, args: Iterator[SExpr]) -> Value:
        return body(ctx, params.bind(args, lambda a: evaluate(ctx, a)))
    return Function(name, {RUN: ev})


def _strict(name: str, fn: Callable[..., Value], params: str | None = None) -> Function:
    """A built-in whose arguments are all evaluated before ``fn`` runs.

    Why: most built-ins are plain functions of values; this keeps their
    bodies free of evaluation and binding code.

    - ``params`` None: variadic, ``fn(values)`` gets the list of values.
    - ``params`` "a b": ``_function`` with ``Params.parse(params.split())``
      (so named arguments work for built-ins too), then ``fn(*values)``.
    """
    # params None -> Function(name, {RUN: lambda ctx, args: fn([evaluate(ctx, a) for a in args])})
    # else -> _function(name, Params.parse(params.split()), lambda ctx, vs: fn(*vs))
    def apply(values: list[Value]) -> Value:
        # Huge exact numbers (int -> float conversion, Integer.value) overflow
        # inside the plain functions; report them like any other bad input.
        try:
            return fn(values) if params is None else fn(*values)
        except OverflowError as e:
            raise TyllEvalError(f"{name}: {e}") from None

    if params is None:
        return Function(name, {RUN: lambda ctx, args: apply([evaluate(ctx, a) for a in args])})
    return _function(name, Params.parse(params.split()), lambda ctx, vs: apply(vs))


# ============================================================================
# Evaluation
# ============================================================================

def evaluate(ctx: Context, expr: Value) -> Value:
    """The value of ``expr`` in ``ctx`` (see the module rules).

    Flow:
    - str/Number (atoms first: str is iterable):
      exp = ctx.expansion(expr, _ATOMS)  (a Number stops at a scope's leaf
      block; at a user root it simply misses);
      None -> expr; type(exp) is _Variable -> exp.value;
      else (a macro) -> _expanded(ctx, expr);
    - _split-like head read: it = iter(expr); head = next(it, sentinel)
      (one-shot iterators are consumed: values from the parser are tuples);
      not an Iterable (a Function value, a foreign item) or empty -> expr;
    - ctx.expansion(head, _MACROS) visible -> _expanded(ctx, expr);
      (fast path: no generator unless a macro matches)
    - return _call(ctx, expr, head, it).

    Recursive: deep TYLL recursion ends in RecursionError, which
    evaluate_all turns into TyllEvalError.
    """
    if isinstance(expr, (str, Number)):
        exp = ctx.expansion(expr, _ATOMS)
        if exp is None:
            return expr
        return exp.value if type(exp) is _Variable else _expanded(ctx, expr)
    if not isinstance(expr, Iterable):
        return expr
    it = iter(expr)
    head = next(it, _UNSET)
    if head is _UNSET:
        return expr
    if ctx.expansion(head, _MACROS) is not None:
        return _expanded(ctx, expr)
    return _call(ctx, expr, head, it)


def _call(ctx: Context, expr: Value, head: SExpr, args: Iterator[SExpr]) -> Value:
    """Call the visible function ``head``, or return ``expr`` when there is none.

    Why: shared by ``evaluate`` and ``_expanded``; "no function" is not an
    error but a value that can't be evaluated further.
    """
    # fn = ctx.function(head); ev = fn and fn.evaluators.get(RUN)
    # ev None -> expr; else ev(ctx, args)
    fn = ctx.function(head)
    ev = fn.evaluators.get(RUN) if fn is not None else None
    return expr if ev is None else ev(ctx, args)


def _expanded(ctx: Context, expr: Value) -> Value:
    """Expand ``expr`` with the macros and evaluate the output; the last value, nil if none.

    Output items are already expanded, so they skip the macro check:
    atom -> variable lookup in ``(VARS,)`` only (value or the atom itself);
    tuple -> _call. A macro producing several items acts like ``progn``.
    """
    # result = NIL; for x in ctx.expand((expr,), _MACROS): result = <rules above>
    result: Value = NIL
    for x in ctx.expand((expr,), _MACROS):
        if isinstance(x, (str, Number)):
            var = ctx.expansion(x, (VARS,))
            result = var.value if type(var) is _Variable else x
        elif isinstance(x, Iterable):
            it = iter(x)
            head = next(it, _UNSET)
            result = x if head is _UNSET else _call(ctx, x, head, it)
        else:
            result = x
    return result


def evaluate_seq(ctx: Context, exprs: Iterable[Value]) -> Value:
    """Evaluate ``exprs`` in order; the last value, nil when empty (``progn``)."""
    # result = NIL; for x in exprs: result = evaluate(ctx, x); return result
    result: Value = NIL
    for x in exprs:
        result = evaluate(ctx, x)
    return result


def evaluate_all(ctx: Context, items: Iterable[Value]) -> list[Value]:
    """Processor for ``Context.run``: the values of ``items``, in order.

    Pair it with ``evaluators=()`` so nothing is evaluated twice, and keep
    ``expand`` without ``"vars"`` (variables are read, never expanded).
    ``RecursionError`` becomes ``TyllEvalError``.
    """
    try:
        return [evaluate(ctx, x) for x in items]
    except RecursionError:
        raise TyllEvalError("recursion too deep") from None


# ============================================================================
# Parameters
# ============================================================================

_UNSET = object()


@dataclass(frozen=True, slots=True)
class Params:
    """An ordered list of parameter names, binding call arguments to them."""

    names: tuple[str, ...]
    index: dict[str, int]  # name -> position, for named arguments

    @classmethod
    def parse(cls, spec: SExpr) -> Params:
        """Parameters from a spec: one name (``x``), a tuple of names (``(x y)``), or nil.

        ``args: x y`` reads as ``(args (x y))``, ``args: x`` as ``(args x)``.
        Every name must be a ``str``; duplicates are a TyllEvalError.
        """
        # str -> (spec,); Number/Function -> error; iterable -> tuple(spec),
        # check each is str and unique; index = {n: i for i, n in enumerate(names)}.
        if isinstance(spec, str):
            names: tuple[str, ...] = (spec,)
        elif isinstance(spec, (Number, Function)) or not isinstance(spec, Iterable):
            raise TyllEvalError(f"bad parameter list: {reprlib.repr(spec)}")
        else:
            names = tuple(spec)
        for n in names:
            if not isinstance(n, str):
                raise TyllEvalError(f"parameter name is not a string: {reprlib.repr(n)}")
        index = {n: i for i, n in enumerate(names)}
        if len(index) != len(names):
            raise TyllEvalError(f"duplicate parameter names: {names!r}")
        return cls(names, index)

    def bind(self, args: Iterable[SExpr], value: Callable[[SExpr], Value]) -> list[Value]:
        """Map ``args`` onto the parameters; return ``value(arg)`` per parameter, in parameter order.

        ``value`` runs in written order (side effects happen left to right);
        it is ``evaluate`` for functions and identity for special forms.

        Flow:
        - out = [_UNSET] * len(names); pos = 0;
        - for each arg:
          - named: a non-str Sequence of len 2 whose [0] is a str in index
            (Sequence test first: no allocation per argument; another
            iterable is materialized with tuple() only if Sized and len 2)
            -> slot = index[arg[0]], expr = arg[1];
          - else positional: slot = pos; pos += 1; slot >= len -> TyllEvalError
            (too many arguments); expr = arg;
          - out[slot] is not _UNSET -> TyllEvalError (bound twice);
          - out[slot] = value(expr);
        - any slot _UNSET -> TyllEvalError naming the missing parameters.
        """
        names, index = self.names, self.index
        n = len(names)
        out: list[Value] = [_UNSET] * n
        pos = bound = 0
        for arg in args:
            # Named argument test: Sequence first (no allocation); another
            # sized iterable of length 2 is materialized.
            pair = None
            if isinstance(arg, Sequence):
                if not isinstance(arg, str) and len(arg) == 2:
                    pair = arg
            elif isinstance(arg, Sized) and isinstance(arg, Iterable) and len(arg) == 2:
                pair = tuple(arg)
            if pair is not None and isinstance(key := pair[0], str) and key in index:
                slot, expr = index[key], pair[1]
            else:
                if pos >= n:
                    raise TyllEvalError(f"too many arguments, expected {n}: {reprlib.repr(arg)}")
                slot, expr = pos, arg
                pos += 1
            if out[slot] is not _UNSET:
                raise TyllEvalError(f"parameter {names[slot]!r} bound twice")
            out[slot] = value(expr)
            bound += 1
        if bound != n:
            missing = [names[i] for i, v in enumerate(out) if v is _UNSET]
            raise TyllEvalError(f"missing arguments: {' '.join(missing)}")
        return out


def _identity(x: SExpr) -> SExpr:
    """Why: ``Params.bind``'s value callback for special forms (arguments stay unevaluated)."""
    return x


# ============================================================================
# Special forms
# ============================================================================

def _quote(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(quote x) -> x, unevaluated. Exactly one argument."""
    items = list(args)
    if len(items) != 1:
        raise TyllEvalError(f"quote takes one argument, got {len(items)}")
    return items[0]


_IF = Params.parse(("test", "then", "else"))


def _if(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(if test then else): evaluates test, then one branch. ``else`` is required.

    Named form: {if (< x 0); then: neg, else: pos}.
    """
    # test, then, else_ = _IF.bind(args, _identity)
    # return evaluate(ctx, then if _truthy(evaluate(ctx, test)) else else_)
    test, then, else_ = _IF.bind(args, _identity)
    return evaluate(ctx, then if _truthy(evaluate(ctx, test)) else else_)


def _cond(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(cond (test expr) ...) -> expr of the first truthy test; nil if none.

    Dictionary form: {cond; (< x 0): neg, t: pos}. A clause that is not a
    2-tuple raises.
    """
    for clause in args:
        if isinstance(clause, (str, Number)) or not isinstance(clause, Iterable):
            raise TyllEvalError(f"cond clause is not a (test expr) pair: {reprlib.repr(clause)}")
        c = tuple(clause)
        if len(c) != 2:
            raise TyllEvalError(f"cond clause is not a (test expr) pair: {reprlib.repr(clause)}")
        if _truthy(evaluate(ctx, c[0])):
            return evaluate(ctx, c[1])
    return NIL


def _and(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(and x...) -> first falsy value or the last value; t when empty. Short-circuits."""
    result: Value = TRUE
    for a in args:
        result = evaluate(ctx, a)
        if not _truthy(result):
            return result
    return result


def _or(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(or x...) -> first truthy value; nil when none. Short-circuits."""
    for a in args:
        if _truthy(v := evaluate(ctx, a)):
            return v
    return NIL


_LET = Params.parse(("vars", "do"))


def _let(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(let ((x 1) (y 2)) body), or {let {x: 1, y: 2}; do: body}.

    Flow:
    - spec, body = _LET.bind(args, _identity);
    - each binding: a 2-tuple (name value), or a bare name bound to nil (CL);
      names are str, unique (else TyllEvalError);
    - _check_not_function(ctx, names);
    - values evaluated in ctx, in order, before any is bound (parallel let);
    - return evaluate(_scope(ctx, names, values), body).
    """
    spec, body = _LET.bind(args, _identity)
    if isinstance(spec, (str, Number)) or not isinstance(spec, Iterable):
        raise TyllEvalError(f"let bindings must be a tuple: {reprlib.repr(spec)}")

    # Bindings: (name expr) or a bare name (nil, not evaluated).
    names: list[str] = []
    exprs: list[SExpr | None] = []
    for b in spec:
        if isinstance(b, str):
            names.append(b)
            exprs.append(None)
            continue
        pair = tuple(b) if not isinstance(b, Number) and isinstance(b, Iterable) else ()
        if len(pair) != 2 or not isinstance(pair[0], str):
            raise TyllEvalError(f"bad let binding: {reprlib.repr(b)}")
        names.append(pair[0])
        exprs.append(pair[1])
    if len(set(names)) != len(names):
        raise TyllEvalError(f"duplicate let names: {names!r}")
    _check_not_function(ctx, names)

    # Parallel let: every value is computed in ctx before any is bound.
    values = [NIL if e is None else evaluate(ctx, e) for e in exprs]
    return evaluate(_scope(ctx, names, values), body)


_SETQ = Params.parse(("name", "value"))


def _setq(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(setq name value): assign an existing variable; returns the value.

    Flow:
    - name, expr = _SETQ.bind(args, _identity); value = evaluate(ctx, expr);
    - var = ctx.expansion(name, (VARS,)); not a _Variable -> TyllEvalError
      (setq never creates variables: use let);
    - var is a CONSTANTS entry -> TyllEvalError (shared by every context);
    - object.__setattr__(var, "value", value)  (in place, in its own scope);
    - return value.
    """
    name, expr = _SETQ.bind(args, _identity)
    value = evaluate(ctx, expr)
    var = ctx.expansion(name, (VARS,))
    if type(var) is not _Variable:
        raise TyllEvalError(f"setq of an unbound variable {reprlib.repr(name)} (use let)")
    for c in CONSTANTS:
        if var is c:
            raise TyllEvalError(f"setq of the constant {reprlib.repr(name)}")
    # Unusual pattern: _Variable is frozen; value is its one mutable field.
    object.__setattr__(var, "value", value)
    return value


def _progn(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(progn x...) -> evaluate_seq(ctx, args)."""
    return evaluate_seq(ctx, args)


_LAMBDA = Params.parse(("args", "do"))


def _make_lambda(ctx: Context, name: SExpr, spec: SExpr, body: SExpr) -> Function:
    """A user function closing over ``ctx``.

    Why: shared by ``lambda`` and ``defun`` (defun = lambda + register).

    Flow:
    - params = Params.parse(spec); _check_not_function(ctx, params.names);
    - run(call_ctx, values) -> evaluate(_scope(ctx, params.names, values), body)
      (call_ctx unused: the body runs in a child of the defining ctx, not of
      the caller, which is what makes scope lexical; recursion works because
      that child's function chain reaches ctx);
    - return _function(name, params, run).
    """
    params = Params.parse(spec)
    names = params.names
    _check_not_function(ctx, names)

    def run(call_ctx: Context, values: list[Value]) -> Value:
        return evaluate(_scope(ctx, names, values), body)

    return _function(name, params, run)


def _lambda(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(lambda args do) -> an unregistered Function value. Named: {lambda; args: x, do: * x x}."""
    # spec, body = _LAMBDA.bind(args, _identity); return _make_lambda(ctx, "lambda", spec, body)
    spec, body = _LAMBDA.bind(args, _identity)
    return _make_lambda(ctx, "lambda", spec, body)


_DEFUN = Params.parse(("name", "args", "do"))


def _defun(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(defun name args do): define a function in ``ctx``; returns its name.

    Flow:
    - name, spec, body = _DEFUN.bind(args, _identity);
    - name already in ctx.functions (own scope) -> TyllEvalError
      (redefinition only in sub-scopes);
    - ctx.expansion(name, (VARS,)) is a visible _Variable -> TyllEvalError;
    - ctx.functions += _make_lambda(ctx, name, spec, body) (a bad name
      raises TypeError from the registry); return name.

    The body is one expression; use progn for several.
    """
    name, spec, body = _DEFUN.bind(args, _identity)
    if name_key(name) in ctx.functions:
        raise TyllEvalError(f"function {reprlib.repr(name)} already defined in this scope")
    if type(ctx.expansion(name, (VARS,))) is _Variable:
        raise TyllEvalError(f"function name {reprlib.repr(name)} is a visible variable")
    ctx.functions += _make_lambda(ctx, name, spec, body)
    return name


_FUNCTION = Params.parse(("name",))


def _function_form(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(function name) -> the visible Function named ``name``; none -> TyllEvalError."""
    (name,) = _FUNCTION.bind(args, _identity)
    fn = ctx.function(name)
    if fn is None:
        raise TyllEvalError(f"no function named {reprlib.repr(name)}")
    return fn


def _funcall(ctx: Context, args: Iterator[SExpr]) -> Value:
    """(funcall f args...): call the Function value of ``f`` with the remaining arguments.

    Flow:
    - f = evaluate(ctx, first argument) (none -> TyllEvalError);
    - not a Function or no RUN evaluator -> TyllEvalError;
    - return f.evaluators[RUN](ctx, args): the rest is passed unevaluated,
      since the evaluator evaluates (or not) and binds them itself; named
      arguments therefore work too.
    """
    head = next(args, _UNSET)
    if head is _UNSET:
        raise TyllEvalError("funcall needs a function")
    f = evaluate(ctx, head)
    ev = f.evaluators.get(RUN) if isinstance(f, Function) else None
    if ev is None:
        raise TyllEvalError(f"funcall of a non-function: {reprlib.repr(f)}")
    return ev(ctx, args)


# ============================================================================
# Plain functions (bodies of _strict built-ins)
# ============================================================================

def _add(values: list[Value]) -> Value:
    """(+ x...) -> sum; 0 when empty. Suffix: _same_suffix."""
    if not values:
        return Integer(0, 10, 0)
    total = sum(_num(v) for v in values)
    return _number(total, _same_suffix(values))


def _sub(values: list[Value]) -> Value:
    """(- x) -> -x; (- x y...) -> x - y - ...; at least one argument. Suffix: _same_suffix."""
    if not values:
        raise TyllEvalError("- needs at least one argument")
    nums = [_num(v) for v in values]
    suffix = _same_suffix(values)
    if len(nums) == 1:
        return _number(-nums[0], suffix)
    result = nums[0]
    for x in nums[1:]:
        result -= x
    return _number(result, suffix)


def _mul(values: list[Value]) -> Value:
    """(* x...) -> product; 1 when empty. Suffix: _mul_suffix."""
    result: int | float = 1
    for v in values:
        result *= _num(v)
    return _number(result, _mul_suffix(values))


def _div(values: list[Value]) -> Value:
    """(/ x y...) -> x / y / ...; at least two arguments.

    Integer stays Integer while every step divides exactly, else Real.
    Division by zero -> TyllEvalError. Suffix: _div_suffix(cancel=True) per
    step, left to right (6m / 2 / 3 = 1m; 6m / 2m / 3 = 1).
    """
    if len(values) < 2:
        raise TyllEvalError("/ needs at least two arguments")
    x = values[0]
    a = _num(x)
    for y in values[1:]:
        b = _num(y)
        if not b:
            raise TyllEvalError("division by zero")
        suffix = _div_suffix(x, y, cancel=True)
        # int / int is correctly rounded; // keeps exact quotients Integer.
        a = a // b if isinstance(a, int) and isinstance(b, int) and not a % b else a / b
        x = _number(a, suffix)
    return x


def _mod(x: Value, y: Value) -> Value:
    """(mod x y) -> Python ``%`` (sign of y, as in CL); zero y -> TyllEvalError.

    Suffix: _div_suffix(cancel=False).
    """
    a, b = _num(x), _num(y)
    if not b:
        raise TyllEvalError("mod by zero")
    return _number(a % b, _div_suffix(x, y, cancel=False))


def _compare(op: Callable[[object, object], bool]) -> Callable[[list[Value]], Value]:
    """Chained numeric comparison: (< a b c) is a < b < c; at least one argument.

    Suffix: _same_suffix, so (< 1kg 2m) and (= 1kg 1) raise.
    """
    def compare(values: list[Value]) -> Value:
        if not values:
            raise TyllEvalError("comparison needs at least one argument")
        nums = [_num(v) for v in values]
        _same_suffix(values)
        for i in range(1, len(nums)):
            if not op(nums[i - 1], nums[i]):
                return NIL
        return TRUE
    return compare


def _equal(x: Value, y: Value) -> Value:
    """(equal x y): ``is`` first, then structural.

    - S-expressions: equal atoms (Number equality includes the class, so
      (equal 2 2.0) is nil; use = for values) and element-wise equal tuples
      (lists and tuples compare equal);
    - Function values: identity only;
    - any other non-S-expression -> TyllEvalError.

    Iterative pairwise walk (not name_key: it can't hold Function values,
    and input may be deep).
    """
    # Kinds: 0 atom, 1 tuple, 2 Function; anything else raises.
    def kind(v: Value) -> int:
        if isinstance(v, (str, Number)):
            return 0
        if isinstance(v, Function):
            return 2
        if isinstance(v, Iterable):
            return 1
        raise TyllEvalError(f"equal of a non-S-expression: {reprlib.repr(v)}")

    stack = [(x, y)]
    while stack:
        a, b = stack.pop()
        if a is b:
            continue
        k = kind(a)
        if k != kind(b) or k == 2:
            return NIL
        if k == 0:
            if a != b:
                return NIL
            continue
        ta, tb = tuple(a), tuple(b)
        if len(ta) != len(tb):
            return NIL
        stack.extend(zip(ta, tb))
    return TRUE


def _cons(head: Value, tail: Value) -> Value:
    """(cons x (a b)) -> (x a b); a tail that is not a tuple raises (no dotted pairs)."""
    if isinstance(tail, (str, Number)) or not isinstance(tail, Iterable):
        raise TyllEvalError(f"cons tail is not a tuple: {reprlib.repr(tail)}")
    return (head, *tail)


def _car(x: Value) -> Value:
    """(car (a b)) -> a; (car nil) -> nil; an atom or Function raises."""
    if isinstance(x, (str, Number)) or not isinstance(x, Iterable):
        raise TyllEvalError(f"car of a non-tuple: {reprlib.repr(x)}")
    for v in x:
        return v
    return NIL


def _cdr(x: Value) -> Value:
    """(cdr (a b)) -> (b); (cdr nil) -> nil; an atom or Function raises."""
    if isinstance(x, (str, Number)) or not isinstance(x, Iterable):
        raise TyllEvalError(f"cdr of a non-tuple: {reprlib.repr(x)}")
    return tuple(x)[1:]


def _atom(x: Value) -> Value:
    """(atom x) -> t unless x is a non-empty tuple (CL: nil and functions are atoms)."""
    return _bool(isinstance(x, (str, Number)) or not isinstance(x, Iterable) or is_nil(x))


# ============================================================================
# Built-in lists
# ============================================================================

SPECIAL_FORMS: list[Function] = [
    _special("quote", _quote),
    _special("if", _if),
    _special("cond", _cond),
    _special("and", _and),
    _special("or", _or),
    _special("let", _let),
    _special("setq", _setq),
    _special("progn", _progn),
    _special("lambda", _lambda),
    _special("defun", _defun),
    _special("function", _function_form),
    # A regular function in CL; special here because the called function
    # evaluates its own arguments.
    _special("funcall", _funcall),
]

ARITHMETIC: list[Function] = [
    _strict("+", _add),
    _strict("-", _sub),
    _strict("*", _mul),
    _strict("/", _div),
    _strict("mod", _mod, "x y"),
]

PREDICATES: list[Function] = [
    # = < > <= >= compare values (_num), so (= 2 2.0) is t.
    _strict("=", _compare(lambda a, b: a == b)),
    _strict("<", _compare(lambda a, b: a < b)),
    _strict(">", _compare(lambda a, b: a > b)),
    _strict("<=", _compare(lambda a, b: a <= b)),
    _strict(">=", _compare(lambda a, b: a >= b)),
    _strict("equal", _equal, "x y"),
    _strict("not", lambda x: _bool(not _truthy(x)), "x"),
    _strict("null", lambda x: _bool(not _truthy(x)), "x"),
    _strict("atom", _atom, "x"),
]

LISTS: list[Function] = [
    _strict("list", tuple),
    _strict("cons", _cons, "head tail"),
    _strict("car", _car, "x"),
    _strict("cdr", _cdr, "x"),
]

BUILTINS: list[Function] = SPECIAL_FORMS + ARITHMETIC + PREDICATES + LISTS

# Variables shared by every context that installs them; setq refuses them.
CONSTANTS: list[Expansion] = [_variable(TRUE, TRUE)]
