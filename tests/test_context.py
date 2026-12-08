from types import MappingProxyType

import pytest

from tyll import (
    Context, Expansion, FrozenNameSet, Function, Integer, Lists, NameSet, Number, Real, Registry, TyllEvalError,
    name_key,
)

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


def const(*out):
    """Expander returning ``out``, ignoring its arguments."""
    return lambda ctx, args: out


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


def test_nameset_normalizes_and_splits_predicates():
    def pred(key):
        return False

    names = NameSet([["a", "b"], pred])
    names.add("c", Integer(2, 10, 0))
    names += "d"
    assert names == {("a", "b"), "c", Integer(2, 10, 0), "d"}
    assert names.predicates == (pred,)


def test_frozen_nameset():
    def pred(key):
        return False

    names = FrozenNameSet(["a", ["b"], pred])
    assert names == {"a", ("b",)} and names.predicates == (pred,)
    assert FrozenNameSet().predicates == ()
    with pytest.raises(AttributeError):
        names.add("c")


def test_lists_create_on_index_only():
    lists = Lists(Registry)
    assert lists.get("x") is None and "x" not in lists
    reg = lists["x"]
    assert isinstance(reg, Registry) and lists["x"] is reg


# ============================================================================
# Context construction
# ============================================================================

def test_child_data_blocks_and_depth():
    root = Context(data={"k": 1}, max_expansion_depth=7)
    c = root.child()
    assert c.parent is root and root.parent is None
    assert c.data == {} and c.data is not root.data
    assert c.max_expansion_depth == 7
    assert c.block_functions is not root.block_functions
    assert Context().max_expansion_depth == 100


def test_blocks_are_stored_without_copying():
    blocks = MappingProxyType({"global": FrozenNameSet(["x"])})
    funcs = FrozenNameSet(["f"])
    root = Context(block_expansions=blocks, block_functions=funcs)
    c = root.child(block_expansions=blocks, block_functions=funcs)
    assert root.block_expansions is blocks and c.block_expansions is blocks
    assert c.block_functions is funcs
    # A read-only mapping can't grow a list for a single context.
    with pytest.raises(KeyError):
        c.block_expansions["vars"]


def test_find_context_and_parent():
    root = Context(data={"tag": "root"})
    mid = root.child(data={"tag": "mid"})
    leaf = mid.child()
    assert leaf.find_context(lambda c: "tag" in c.data) is mid
    assert mid.find_context(lambda c: "tag" in c.data) is mid
    assert mid.find_parent(lambda c: "tag" in c.data) is root
    assert leaf.find_context(lambda c: False) is None
    assert root.find_parent(lambda c: True) is None


# ============================================================================
# Lookup
# ============================================================================

def test_parent_lookup_and_blocks():
    root = Context()
    root.functions += (f := Function("f", {}))
    root.functions += Function("g", {})
    mid = root.child()
    mid.block_functions += "g"
    leaf = mid.child()
    assert leaf.function("f") is f
    assert leaf.function("g") is None
    # A block hides the context's own definition too.
    mid.functions += Function("g", {})
    assert leaf.function("g") is None
    assert mid.function("g") is None
    # A definition below the block is visible.
    leaf.functions += (g3 := Function("g", {}))
    assert leaf.function("g") is g3


def test_predicate_blocks():
    root = Context()
    root.functions += Function(Integer(1, 10, 0), {})
    root.expansions["global"] += Expansion(Integer(1, 10, 0), const())
    leaf = root.child(
        block_expansions={"global": FrozenNameSet([Number.__instancecheck__])},
        block_functions=FrozenNameSet([Number.__instancecheck__]),
    )
    assert root.function(Integer(1, 10, 0)) is not None
    assert leaf.function(Integer(1, 10, 0)) is None
    assert leaf.expansion(Integer(1, 10, 0)) is None


def test_predicates_tolerate_non_name_keys():
    seen = []
    ctx = Context()
    ctx.block_functions += lambda key: seen.append(key) or False
    assert ctx.function(object()) is None
    assert len(seen) == 1


def test_expansion_list_priority():
    root = Context()
    root.expansions["a"] += (ea := Expansion("x", const(1)))
    leaf = root.child()
    leaf.expansions["b"] += (eb := Expansion("x", const(2)))
    # Lists outer, chain inner: the first list wins even from far up the chain.
    assert leaf.expansion("x", ("a", "b")) is ea
    assert leaf.expansion("x", ("b", "a")) is eb
    assert leaf.expansion("x") is None
    assert leaf.expansion("x", ("c",)) is None
    assert "c" not in leaf.expansions  # lookups never create lists


def test_bare_str_lists_rejected():
    ctx = Context()
    with pytest.raises(TypeError):
        ctx.expansion("x", "global")
    with pytest.raises(TypeError):
        list(ctx.expand([], "global"))
    with pytest.raises(TypeError):
        ctx.run([], expand="global")
    with pytest.raises(TypeError):
        ctx.run([], evaluators="run")


# ============================================================================
# Expansion
# ============================================================================

def test_expand_splices_top_level_only():
    ctx = Context()
    ctx.expansions["global"] += Expansion("twice", lambda ctx, args: [next(args)] * 2)
    items = [("twice", ("f", 1)), ("g", ("twice", "x")), "atom"]
    assert list(ctx.expand(items)) == [("f", 1), ("f", 1), ("g", ("twice", "x")), "atom"]


def test_atoms_expand_with_no_arguments():
    got = []
    ctx = Context()
    ctx.expansions["global"] += Expansion("x", lambda ctx, args: got.append(list(args)) or ["hit"])
    assert list(ctx.expand(["x", ("x",), "y"])) == ["hit", "hit", "y"]
    assert got == [[], []]


def test_expand_output_is_reexpanded_and_may_be_empty():
    ctx = Context()
    ctx.expansions["global"] += Expansion("drop", const())
    ctx.expansions["global"] += Expansion("wrap", lambda ctx, args: [("drop",), *args])
    assert list(ctx.expand([("wrap", "a", "b"), ("drop", 1)])) == ["a", "b"]


def test_hook_output_is_spliced_verbatim():
    ctx = Context()
    ctx.expansions["global"] += Expansion("x", const("never"))
    ctx.expansions["global"] += Expansion("h", const("x", "y"), hook=lambda ctx, out: [*out, "z"])
    assert list(ctx.expand([("h",)])) == ["x", "y", "z"]


def test_expand_uses_requested_lists():
    ctx = Context()
    ctx.expansions["a"] += Expansion("x", const("from a"))
    ctx.expansions["b"] += Expansion("x", const("from b"))
    ctx.expansions["b"] += Expansion("y", const("y from b"))
    assert list(ctx.expand(["x", "y"], ("a", "b"))) == ["from a", "y from b"]
    assert list(ctx.expand(["x"], ("b",))) == ["from b"]
    assert list(ctx.expand(["x"])) == ["x"]


def test_expand_matches_list_built_names():
    ctx = Context()
    ctx.expansions["global"] += Expansion(("a", "b"), const("hit"))
    assert list(ctx.expand([[["a", "b"], 1]])) == ["hit"]


def test_expand_depth_limit():
    ctx = Context(max_expansion_depth=5)
    ctx.expansions["global"] += Expansion("loop", const(("loop",)))
    with pytest.raises(TyllEvalError):
        list(ctx.expand([("loop",)]))


def test_expand_depth_limit_is_exact():
    # Chain e1 -> e2 -> ... -> eN -> "end": N nested expansions.
    def chain(n):
        ctx = Context(max_expansion_depth=3)
        for i in range(1, n + 1):
            out = (f"e{i + 1}",) if i < n else "end"
            ctx.expansions["global"] += Expansion(f"e{i}", const(out))
        return list(ctx.expand([("e1",)]))
    assert chain(3) == ["end"]
    with pytest.raises(TyllEvalError):
        chain(4)


def test_expand_is_lazy():
    ctx = Context()
    ctx.expansions["global"] += Expansion("boom", lambda ctx, args: 1 / 0)
    out = ctx.expand(["a", ("boom",)])
    assert next(out) == "a"
    with pytest.raises(ZeroDivisionError):
        next(out)


def test_expand_passes_one_shot_and_foreign_items_untouched():
    ctx = Context()
    ctx.expansions["global"] += Expansion("x", const("hit"))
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
    ctx.functions += Function("f", {"run": recorder(log)})
    assert ctx.run([("f", 1, 2), ("g",), "a"]) is True
    assert log == [(None, [1, 2])]
    assert ctx.run([("g",)]) is False


def test_run_never_calls_bare_atoms():
    log = []
    ctx = Context()
    ctx.functions += Function("f", {"run": recorder(log)})
    assert ctx.run(["f"]) is False
    assert log == []


def test_run_named_evaluator_skips_functions_without_it():
    log = []
    ctx = Context()
    ctx.functions += Function("f", {"check": recorder(log, "f")})
    ctx.functions += Function("g", {"run": recorder(log, "g")})
    assert ctx.run([("f", 1), ("g", 2)], evaluators=["check"]) is True
    assert log == [("f", [1])]
    assert ctx.run([("g", 2)], evaluators=["check"]) is False


def test_run_first_listed_evaluator_wins():
    log = []
    ctx = Context()
    ctx.functions += Function("f", {"fast": recorder(log, "fast"), "run": recorder(log, "run")})
    ctx.functions += Function("g", {"run": recorder(log, "g")})
    assert ctx.run([("f", 1), ("g", 2)], evaluators=["fast", "run"]) is True
    assert log == [("fast", [1]), ("g", [2])]
    log.clear()
    assert ctx.run([("f", 1)], evaluators=["run", "fast"]) is True
    assert log == [("run", [1])]


def test_run_processor_gets_expanded_items():
    log = []
    ctx = Context()
    ctx.expansions["global"] += Expansion("both", lambda ctx, args: [("f", *args), "tail"])
    ctx.functions += Function("f", {"run": recorder(log)})
    assert ctx.run([("both", 1)], processor=collect) == [("f", 1), "tail"]
    assert log == [(None, [1])]


def test_run_evaluators_finish_before_processor():
    seen = []

    def boom(ctx, args):
        raise ValueError("bad")

    def processor(ctx, items):
        seen.append(items)

    ctx = Context()
    ctx.functions += Function("ok", {"run": lambda ctx, args: None})
    ctx.functions += Function("bad", {"run": boom})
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
    root.functions += Function("f", {"run": recorder(log)})
    child = root.child()
    assert child.run([("f",)]) is True
    child.block_functions += "f"
    assert child.run([("f",)]) is False
