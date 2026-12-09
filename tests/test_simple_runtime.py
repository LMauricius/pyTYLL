import pytest

from tyll import Context, Number, TyllEvalError, parse
from tyll.simple_runtime import BUILTINS, CONSTANTS, RUN, VARS, evaluate, evaluate_all

# ============================================================================
# Helpers
# ============================================================================

def I(m, suffix=""):
    return Number(m, 10, 0, suffix)


def runtime():
    ctx = Context()
    ctx.lists[RUN].update(BUILTINS)
    ctx.lists[VARS].update(CONSTANTS)
    return ctx


def run(src, ctx=None):
    """Values of every expression in ``src`` (written as the items of one tuple)."""
    ctx = ctx or runtime()
    return evaluate_all(ctx, ctx.expand(parse(f"(\n{src}\n)")))


def last(src, ctx=None):
    return run(src, ctx)[-1]


def fails(src, ctx=None):
    with pytest.raises(TyllEvalError):
        run(src, ctx)


# ============================================================================
# Evaluation basics
# ============================================================================

def test_unevaluable_expressions_pass_through():
    obj = object()
    ctx = runtime()
    assert evaluate(ctx, obj) is obj
    assert run("unbound 5 nil (no_such_fn 1 (+ 1 2))") == ["unbound", I(5), (), ("no_such_fn", I(1), ("+", I(1), I(2)))]


def test_variable_call_is_not_a_call():
    assert last("(let [x 1] (x 2))") == ("x", I(2))


def test_constant_t():
    assert run("t") == ["t"]
    fails("(setq t 1)")


def test_lisp2_namespaces():
    assert last("(let [list 1] (list list))") == (I(1),)
    assert last("(defun car_twice (car) (car (car car))) (car_twice (quote ((1))))") == I(1)
    assert last("(let [x 1] (progn (defun x () 2) (+ x (x))))") == I(3)
    ctx = runtime()
    ctx.lists[RUN]["t"] = lambda ctx, form: "called"
    assert run("t (t)", ctx) == ["t", "called"]


def test_quote():
    assert last("(quote (+ 1 2))") == ("+", I(1), I(2))
    fails("(quote)")
    fails("(quote a b)")


# ============================================================================
# Control flow
# ============================================================================

def test_if_and_named_branches():
    assert last("(if t 1 2)") == I(1)
    assert last("(if nil 1 2)") == I(2)
    assert last("{if (< 1 0); then: neg, else: pos}") == "pos"
    fails("(if t 1)")


def test_cond():
    assert last("(cond ((< 2 1) no) (t yes))") == "yes"
    assert last("{cond; (< 1 0): neg, t: pos}") == "pos"
    assert last("(cond ((< 2 1) no))") == ()
    fails("(cond (t))")
    fails("(cond x)")


def test_and_or_short_circuit():
    assert last("(and)") == "t"
    assert last("(and 1 2)") == I(2)
    assert last("(and nil (car 1))") == ()
    assert last("(or)") == ()
    assert last("(or nil 3 (car 1))") == I(3)


def test_progn():
    assert last("(progn)") == ()
    assert last("(progn 1 2 3)") == I(3)


# ============================================================================
# Variables
# ============================================================================

def test_let_forms():
    assert last("(let ((a 1) (b 2)) (+ a b))") == I(3)
    assert last("(let [a 1, b 2] (+ a b))") == I(3)
    assert last("{let {a: 1, b: 2}; do: + a b}") == I(3)
    assert last("(let (x) x)") == ()


def test_let_is_parallel():
    assert last("(let [a 1] (let [a 2, b a] b))") == I(1)


def test_let_errors():
    fails("(let [a 1, a 2] a)")
    fails("(let [1 2] 3)")
    fails("(let x x)")
    fails("(let [t 1] t)")  # reserved: constants, arg, special forms
    fails("(let [arg 1] arg)")
    fails("(let [if 1] if)")


def test_setq_rules():
    assert last("(let [x 1] (progn (setq x 5) x))") == I(5)
    # Assigns in the defining scope, seen through closures.
    assert last("(let [x 1] (progn (let [y 0] (setq x 7)) x))") == I(7)
    fails("(setq nope 1)")
    fails("(setq t nil)")


def test_variables_raise_when_expanded_by_hand():
    ctx = runtime()
    with pytest.raises(TyllEvalError):
        evaluate_all(ctx, ctx.expand(["t"], ("vars", "global")))
    with pytest.raises(TyllEvalError):
        list(ctx.expand(["t"], ("vars",)))


# ============================================================================
# Functions
# ============================================================================

def test_defun_and_call():
    assert run("(defun square (x) (* x x)) (square 7)") == ["square", I(49)]
    assert last("{defun square; args: x, do: * x x} (square 3)") == I(9)


def test_positional_named_and_mixed_arguments():
    ctx = runtime()
    run("(defun sub (a b) (- a b))", ctx)
    assert last("(sub 5 2)", ctx) == I(3)
    assert last("{sub; b: 2, a: 5}", ctx) == I(3)
    assert last("{sub; b: 2, 5;}", ctx) == I(3)
    assert last("(mod (y 3) (x 7))", ctx) == I(1)  # built-ins bind by name too
    # Positional arguments skip the slots bound by name, wherever those appear.
    run("(defun abc (a b c) (list a b c))", ctx)
    assert last("(abc (b 2) 1 3)", ctx) == (I(1), I(2), I(3))
    assert last("(abc 1 (c 3) 2)", ctx) == (I(1), I(2), I(3))
    assert last("(abc 2 3 (a 1))", ctx) == (I(1), I(2), I(3))


def test_binding_errors():
    ctx = runtime()
    run("(defun sub (a b) (- a b))", ctx)
    fails("(sub 1)", ctx)
    fails("(sub 1 2 3)", ctx)
    fails("{sub; a: 1, a: 2}", ctx)
    fails("{sub; a: 1, 2; 3;}", ctx)
    fails("(sub 1 2 (a 3))", ctx)  # 2 has no free slot left
    fails("(defun f (a a) a)")
    fails("(defun f (1) 1)")


def test_arguments_evaluate_in_written_order():
    ctx = runtime()
    run("(defun sub (a b) (- a b))", ctx)
    assert last("(let [x 10] {sub; b: (setq x 1), a: (setq x 4)})", ctx) == I(3)


def test_lexical_scope_and_closures():
    src = """
    (defun make_adder (n) (lambda (x) (+ x n)))
    (let [add2 (make_adder 2), n 100] (funcall add2 5))
    """
    assert last(src) == I(7)
    # A call runs in the defining scope, not the caller's.
    src = """
    (defun call_with_n (f) (let [n 2] (funcall f)))
    (let [n 1] (call_with_n (lambda () n)))
    """
    assert last(src) == I(1)


def test_recursion():
    assert last("(defun fact (n) (if (<= n 1) 1 (* n (fact (- n 1))))) (fact 20)") == I(2432902008176640000)


def test_deep_recursion_becomes_eval_error():
    fails("(defun down (n) (if (= n 0) 0 (down (- n 1)))) (down 100000)")


def test_defun_name_checks():
    fails("(defun f () 1) (defun f () 2)")
    assert last("(defun f () 1) (let [x 0] (progn (defun f () 2) (f)))") == I(2)
    fails("(defun arg (a) a)")
    fails("(defun f (t) t)")
    fails("(lambda (quote) quote)")


def test_ambiguous_named_arguments():
    # A (name expr) argument whose name is a parameter and a visible definition raises,
    # even for a function defined after the parameter.
    ctx = runtime()
    run("(defun f (x) x) (defun test (a) nil) (defun value (v) (* v 10)) (defun do (n) n)", ctx)
    ctx.lists[RUN]["x"] = lambda ctx, form: "called"
    fails("(f (x 1))", ctx)
    fails("(if (test 1) yes no)", ctx)
    fails("(let [y 0] (setq y (value 1)))", ctx)
    fails("(defun g (n) (do n))", ctx)
    fails("(let [x 1] (car (x 1)))")  # variables count too
    # Explicit names and grouping resolve it.
    assert last("(f (arg x 1))", ctx) == I(1)
    assert last("{f; arg x: 1}", ctx) == I(1)
    assert last("(f ((x 1)))", ctx) == "called"
    assert last("{if ((test 1)); then: yes, else: no}", ctx) == "no"
    assert last("{if (arg test (test 1)); then: yes, else: no}", ctx) == "no"
    assert last("(let [y 0] (setq y ((value 1))))", ctx) == I(10)
    fails("(f (arg z 1))", ctx)
    fails("(f (arg x 1) (arg x 2))", ctx)


def test_grouping_evaluates_the_inner_form():
    assert last("((car (quote (1 2))))") == I(1)
    assert last("(quote ((a 1)))") == (("a", I(1)),)  # quoted data stays


def test_function_values():
    ctx = runtime()
    f = last("(function car)", ctx)
    assert f is ctx.lookup("car", RUN)
    assert last("(funcall (function car) (quote (a b)))") == "a"
    assert last("(funcall (lambda (x y) (- x y)) (y 1) (x 3))") == I(2)
    fails("(function no-such)")
    fails("(funcall 5 1)")
    fails("(funcall)")


def test_equal_on_function_values():
    assert last("(let [f (function car)] (equal f f))") == "t"
    assert last("(equal (lambda (x) x) (lambda (x) x))") == ()
    assert last("(equal (function car) (quote car))") == ()
    with pytest.raises(TyllEvalError):
        evaluate(runtime(), ("equal", ("quote", object()), ("quote", object())))


def test_macros_from_python():
    ctx = runtime()
    ctx.lists["global"]["twice"] = lambda ctx, form: [form[1]] * 2
    ctx.lists["global"]["one"] = lambda ctx, form: [I(1)]
    assert last("(let [x 0] (progn (twice (setq x (+ x 1))) x))", ctx) == I(2)
    assert last("(+ one one)", ctx) == I(2)


# ============================================================================
# Arithmetic and units
# ============================================================================

def test_arithmetic():
    assert run("(+) (+ 1 2 3) (- 5) (- 10 1 2) (*) (* 2 3 4)") == [I(0), I(6), I(-5), I(7), I(1), I(24)]
    assert last("(/ 6 3)") == I(2)
    assert last("(/ 1 2)") == Number(1, 2, -1)
    assert last("(mod -7 3)") == I(2)
    assert last("(+ 1 0.5)").value == 1.5


def test_arithmetic_errors():
    for src in ["(-)", "(/ 1)", "(/ 1 0)", "(mod 1 0)", "(+ 1 a)", "(* 1_+999999999 2)", "(* 1.5 1_+400)"]:
        fails(src)


def test_suffix_rules():
    assert last("(+ 1m 2m)") == I(3, "m")
    assert last("(* 2 3m)") == I(6, "m")
    assert last("(/ 6m 2)") == I(3, "m")
    assert last("(/ 6m 2m)") == I(3)
    assert last("(/ 6m 2 3)") == I(1, "m")
    assert last("(mod 7m 3m)") == I(1, "m")
    for src in ["(+ 1m 1)", "(+ 1km 1m)", "(* 2m 3m)", "(/ 1 2s)", "(/ 6m 2s)", "(< 1kg 2m)", "(= 1kg 1)"]:
        fails(src)


def test_comparisons():
    assert run("(< 1 2 3) (< 1 3 2) (= 2 2.0) (>= 2 2 1) (<= 1) (> 2 1)") == ["t", (), "t", "t", "t", "t"]
    fails("(<)")


def test_equal_is_structural():
    assert last("(equal (list 1 (quote (a b))) (quote (1 (a b))))") == "t"
    assert last("(equal 2 2.0)") == ()
    assert last("(equal (/ 1 2) 0.5)") == ()
    assert last("(= (/ 1 2) 0.5)") == "t"


# ============================================================================
# Predicates and lists
# ============================================================================

def test_predicates():
    assert run("(not nil) (not 1) (null nil) (atom a) (atom nil) (atom (quote (a)))") == ["t", (), "t", "t", "t", ()]
    assert last("(atom (function car))") == "t"


def test_list_functions():
    assert last("(list 1 (+ 1 1))") == (I(1), I(2))
    assert last("(cons 1 (list 2))") == (I(1), I(2))
    assert last("(car (list 1 2))") == I(1)
    assert last("(cdr (list 1 2))") == (I(2),)
    assert run("(car nil) (cdr nil)") == [(), ()]
    for src in ["(cons 1 2)", "(car 1)", "(cdr a)", "(car (function car))"]:
        fails(src)
