import pytest

from tyll import Context, Expansion, Function, Integer, Real, TyllEvalError, name_key

# ============================================================================
# Helpers
# ============================================================================

def collect(ctx, items):
    """Processor returning the items it receives as a list."""
    return list(items)


def recorder(log, tag=None):
    """Evaluator appending (tag, args) to ``log``."""
    def ev(ctx, args):
        log.append((tag, list(args)))
    return ev


# ============================================================================
# name_key
# ============================================================================

def test_name_key_atoms_are_their_own_key():
    n = Integer(1, 10, 0)
    assert name_key("a") == "a"
    assert name_key(n) is n


def test_name_key_lists_and_tuples_match():
    assert name_key(["a", ["b", []]]) == name_key(("a", ("b", ()))) == ("a", ("b", ()))


def test_name_key_number_class_is_part_of_the_key():
    assert name_key(Integer(1, 10, 0)) != name_key(Real(1, 10, 0))


def test_name_key_deep_nesting_is_iterative():
    x = ()
    for _ in range(100_000):
        x = (x,)
    assert hash(name_key(x)) == hash(x)


def test_name_key_rejects_non_sexpr():
    bad = name_key(object())
    assert name_key(("a", (object(),))) is bad
    assert name_key(1) is bad


# ============================================================================
# Collections
# ============================================================================

def test_registry_add_and_iadd():
    ctx = Context()
    f, g = Function("f", {}), Function(["g", "h"], {})
    ctx.functions += f
    ctx.functions.add(g)
    assert ctx.functions["f"] is f
    assert ctx.functions[("g", "h")] is g
    assert ctx.function(("g", "h")) is g


def test_registry_rejects_bad_name():
    with pytest.raises(TypeError):
        Context().functions.add(Function(object(), {}))


def test_nameset_normalizes():
    ctx = Context()
    ctx.block_functions += ["a", "b"]
    ctx.block_functions.add("c", Integer(2, 10, 0))
    assert ctx.block_functions == {("a", "b"), "c", Integer(2, 10, 0)}


# ============================================================================
# Lookup
# ============================================================================

def test_parent_lookup_and_blocks():
    root = Context()
    root.functions += (f := Function("f", {}))
    root.functions += (g := Function("g", {}))
    mid = root.child()
    mid.block_functions += "g"
    leaf = mid.child()
    assert leaf.function("f") is f
    assert leaf.function("g") is None
    # A block hides parents only, never the context's own definition.
    mid.functions += (g2 := Function("g", {}))
    assert leaf.function("g") is g2


def test_parent_chains_are_separate():
    a, b = Context(), Context()
    a.functions += Function("x", {})
    b.expansions += Expansion("x", lambda ctx, args: ())
    ctx = Context(expansions_parent=a, functions_parent=b)
    assert ctx.function("x") is None
    assert ctx.expansion("x") is None
    ctx = Context(expansions_parent=b, functions_parent=a)
    assert ctx.function("x") is not None
    assert ctx.expansion("x") is not None


def test_child_data_and_depth():
    root = Context(data={"k": 1}, max_expansion_depth=7)
    c = root.child()
    assert c.data == {} and c.data is not root.data
    assert c.max_expansion_depth == 7
    assert Context().max_expansion_depth == 100


# ============================================================================
# Expansion
# ============================================================================

def test_expand_splices_top_level_only():
    ctx = Context()
    ctx.expansions += Expansion("twice", lambda ctx, args: [next(args)] * 2)
    items = [("twice", ("f", 1)), ("g", ("twice", "x")), "atom"]
    assert list(ctx.expand(items)) == [("f", 1), ("f", 1), ("g", ("twice", "x")), "atom"]


def test_expand_output_is_reexpanded_and_may_be_empty():
    ctx = Context()
    ctx.expansions += Expansion("drop", lambda ctx, args: ())
    ctx.expansions += Expansion("wrap", lambda ctx, args: [("drop",), *args])
    assert list(ctx.expand([("wrap", "a", "b"), ("drop", 1)])) == ["a", "b"]


def test_expand_matches_list_built_names():
    ctx = Context()
    ctx.expansions += Expansion(("a", "b"), lambda ctx, args: ["hit"])
    assert list(ctx.expand([[["a", "b"], 1]])) == ["hit"]


def test_expand_depth_limit():
    ctx = Context(max_expansion_depth=5)
    ctx.expansions += Expansion("loop", lambda ctx, args: [("loop",)])
    with pytest.raises(TyllEvalError):
        list(ctx.expand([("loop",)]))


def test_expand_depth_limit_is_exact():
    # Chain e1 -> e2 -> ... -> eN -> "end": N nested expansions.
    def chain(n):
        ctx = Context(max_expansion_depth=3)
        for i in range(1, n + 1):
            out = [(f"e{i + 1}",)] if i < n else ["end"]
            ctx.expansions += Expansion(f"e{i}", lambda ctx, args, out=out: out)
        return list(ctx.expand([("e1",)]))
    assert chain(3) == ["end"]
    with pytest.raises(TyllEvalError):
        chain(4)


def test_expand_passes_one_shot_and_foreign_items_untouched():
    ctx = Context()
    ctx.expansions += Expansion("x", lambda ctx, args: ["hit"])
    gen = iter(["x", 1])
    obj = object()
    out = list(ctx.expand([gen, obj, (), ("x",)]))
    assert out == [gen, obj, (), "hit"]
    assert list(gen) == ["x", 1]  # not consumed


# ============================================================================
# run
# ============================================================================

def test_run_default_evaluator_and_return_value():
    log = []
    ctx = Context()
    ctx.functions += Function("f", {None: recorder(log)})
    assert ctx.run([("f", 1, 2), ("g",), "a"]) is True
    assert log == [(None, [1, 2])]
    assert ctx.run([("g",)]) is False


def test_run_named_evaluator_skips_functions_without_it():
    log = []
    ctx = Context()
    ctx.functions += Function("f", {"check": recorder(log, "f")})
    ctx.functions += Function("g", {None: recorder(log, "g")})
    assert ctx.run([("f", 1), ("g", 2)], ["check"]) is True
    assert log == [("f", [1])]
    assert ctx.run([("g", 2)], ["check"]) is False


def test_run_first_listed_evaluator_wins():
    log = []
    ctx = Context()
    ctx.functions += Function("f", {"fast": recorder(log, "fast"), None: recorder(log, None)})
    ctx.functions += Function("g", {None: recorder(log, "g")})
    assert ctx.run([("f", 1), ("g", 2)], ["fast", None]) is True
    assert log == [("fast", [1]), ("g", [2])]
    log.clear()
    assert ctx.run([("f", 1)], [None, "fast"]) is True
    assert log == [(None, [1])]


def test_run_rejects_bare_str_evaluators():
    with pytest.raises(TypeError):
        Context().run([], "check")


def test_run_processor_gets_expanded_items():
    log = []
    ctx = Context()
    ctx.expansions += Expansion("both", lambda ctx, args: [("f", *args), "tail"])
    ctx.functions += Function("f", {None: recorder(log)})
    assert ctx.run([("both", 1)], processor=collect) == [("f", 1), "tail"]
    assert log == [(None, [1])]


def test_run_evaluators_finish_before_processor():
    seen = []

    def boom(ctx, args):
        raise ValueError("bad")

    def processor(ctx, items):
        seen.append(items)

    ctx = Context()
    ctx.functions += Function("ok", {None: lambda ctx, args: None})
    ctx.functions += Function("bad", {None: boom})
    with pytest.raises(ValueError):
        ctx.run([("ok",), ("bad",)], processor=processor)
    assert seen == []


def test_run_returns_generator_processor_lazily():
    def gen(ctx, items):
        for x in items:
            yield x * 2

    out = Context().run([1, 2], processor=gen)
    assert list(out) == [2, 4]


def test_run_inherited_function_and_block():
    log = []
    root = Context()
    root.functions += Function("f", {None: recorder(log)})
    child = root.child()
    assert child.run([("f",)]) is True
    child.block_functions += "f"
    assert child.run([("f",)]) is False
