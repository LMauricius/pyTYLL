from types import MappingProxyType

import pytest

from tyll import Context, FrozenNameSet, NameSet, Number, TyllEvalError

# ============================================================================
# Helpers
# ============================================================================

def collect(ctx, items):
    """Processor returning the items it receives as a list."""
    return list(items)


def recorder(log, tag=None):
    """Evaluator appending (tag, arguments) to ``log``."""
    def ev(ctx, form):
        log.append((tag, list(form[1:])))
    return ev


def const(*out):
    """Expander returning ``out``, ignoring its form."""
    return lambda ctx, form: out


# ============================================================================
# Collections
# ============================================================================

def test_tuple_names():
    ctx = Context()
    ctx.lists["run"][("g", "h")] = g = const()
    assert ctx.lookup(("g", "h"), "run") is g


def test_nameset_normalizes_and_splits_predicates():
    def pred(key):
        return False

    names = NameSet([("a", "b"), pred])
    names.add("c", Number(2, 10, 0))
    names += "d"
    assert names == {("a", "b"), "c", Number(2, 10, 0), "d"}
    assert names.predicates == (pred,)


def test_frozen_nameset():
    def pred(key):
        return False

    names = FrozenNameSet(["a", ("b",), pred])
    assert names == {"a", ("b",)} and names.predicates == (pred,)
    assert FrozenNameSet().predicates == ()
    with pytest.raises(AttributeError):
        names.add("c")


# ============================================================================
# Context construction
# ============================================================================

def test_child_type_and_blocks():
    class Sub(Context):
        __slots__ = ()

    root = Sub()
    c = root.child()
    assert c.parent is root and root.parent is None and type(c) is Sub
    assert c.blocks is not root.blocks


def test_blocks_are_stored_without_copying():
    blocks = MappingProxyType({"global": FrozenNameSet(["x"])})
    root = Context(blocks=blocks)
    c = root.child(blocks=blocks)
    assert root.blocks is blocks and c.blocks is blocks
    # A read-only mapping can't grow a list for a single context.
    with pytest.raises(KeyError):
        c.blocks["vars"]


# ============================================================================
# Lookup
# ============================================================================

def test_parent_lookup_and_blocks():
    root = Context()
    root.lists["run"]["f"] = f = const()
    root.lists["run"]["g"] = const()
    mid = root.child()
    mid.blocks["run"] += "g"
    leaf = mid.child()
    assert leaf.lookup("f", "run") is f
    assert leaf.lookup("g", "run") is None
    # A block hides the context's own definition too.
    mid.lists["run"]["g"] = const()
    assert leaf.lookup("g", "run") is None
    assert mid.lookup("g", "run") is None
    # A definition below the block is visible.
    leaf.lists["run"]["g"] = g3 = const()
    assert leaf.lookup("g", "run") is g3


def test_predicate_blocks():
    root = Context()
    root.lists["run"][Number(1, 10, 0)] = const()
    root.lists["global"][Number(1, 10, 0)] = const()
    numbers = FrozenNameSet([Number.__instancecheck__])
    leaf = root.child(blocks={"global": numbers, "run": numbers})
    assert root.lookup(Number(1, 10, 0), "run") is not None
    assert leaf.lookup(Number(1, 10, 0), "run") is None
    assert leaf.lookup(Number(1, 10, 0)) is None


def test_predicates_tolerate_non_name_keys():
    seen = []
    ctx = Context()
    ctx.blocks["run"] += lambda key: seen.append(key) or False
    assert ctx.lookup(object(), "run") is None
    assert len(seen) == 1


def test_expansion_list_priority():
    root = Context()
    root.lists["a"]["x"] = ea = const(1)
    leaf = root.child()
    leaf.lists["b"]["x"] = eb = const(2)
    # Lists outer, chain inner: the first list wins even from far up the chain.
    assert leaf.lookup("x", ("a", "b")) is ea
    assert leaf.lookup("x", ("b", "a")) is eb
    assert leaf.lookup("x") is None
    assert leaf.lookup("x", ("c",)) is None
    assert "c" not in leaf.lists  # lookups never create lists


def test_bare_str_list_names():
    ctx = Context()
    ctx.lists["a"]["x"] = e = const(1)
    assert ctx.lookup("x", "a") is e
    assert list(ctx.expand(["x"], "a")) == [1]


# ============================================================================
# Expansion
# ============================================================================

def test_expand_splices_top_level_only():
    ctx = Context()
    ctx.lists["global"]["twice"] = lambda ctx, form: [form[1]] * 2
    items = [("twice", ("f", 1)), ("g", ("twice", "x")), "atom"]
    assert list(ctx.expand(items)) == [("f", 1), ("f", 1), ("g", ("twice", "x")), "atom"]


def test_expanders_receive_the_whole_form():
    got = []
    ctx = Context()
    ctx.lists["global"]["x"] = lambda ctx, form: got.append(form) or ["hit"]
    assert list(ctx.expand(["x", ("x",), "y"])) == ["hit", "hit", "y"]
    assert got == ["x", ("x",)]


def test_expand_output_is_reexpanded_and_may_be_empty():
    ctx = Context()
    ctx.lists["global"]["drop"] = const()
    ctx.lists["global"]["wrap"] = lambda ctx, form: [("drop",), *form[1:]]
    assert list(ctx.expand([("wrap", "a", "b"), ("drop", 1)])) == ["a", "b"]


def test_expand_uses_requested_lists():
    ctx = Context()
    ctx.lists["a"]["x"] = const("from a")
    ctx.lists["b"]["x"] = const("from b")
    ctx.lists["b"]["y"] = const("y from b")
    assert list(ctx.expand(["x", "y"], ("a", "b"))) == ["from a", "y from b"]
    assert list(ctx.expand(["x"], ("b",))) == ["from b"]
    assert list(ctx.expand(["x"])) == ["x"]


def test_unhashable_heads_never_match():
    ctx = Context()
    ctx.lists["global"][("a", "b")] = const("hit")
    assert list(ctx.expand([(["a", "b"], 1)])) == [(["a", "b"], 1)]


def test_expand_depth_limit():
    ctx = Context()
    ctx.lists["global"]["loop"] = const(("loop",))
    with pytest.raises(TyllEvalError):
        list(ctx.expand([("loop",)], max_depth=5))


def test_expand_depth_limit_is_exact():
    # Chain e1 -> e2 -> ... -> eN -> "end": N nested expansions.
    def chain(n):
        ctx = Context()
        for i in range(1, n + 1):
            out = (f"e{i + 1}",) if i < n else "end"
            ctx.lists["global"][f"e{i}"] = const(out)
        return list(ctx.expand([("e1",)], max_depth=3))
    assert chain(3) == ["end"]
    with pytest.raises(TyllEvalError):
        chain(4)


def test_expand_is_lazy():
    ctx = Context()
    ctx.lists["global"]["boom"] = lambda ctx, form: 1 / 0
    out = ctx.expand(["a", ("boom",)])
    assert next(out) == "a"
    with pytest.raises(ZeroDivisionError):
        next(out)


def test_expand_passes_one_shot_and_foreign_items_untouched():
    ctx = Context()
    ctx.lists["global"]["x"] = const("hit")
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
    ctx.lists["run"]["f"] = recorder(log)
    assert ctx.run([("f", 1, 2), ("g",), "a"]) is True
    assert log == [(None, [1, 2])]
    assert ctx.run([("g",)]) is False


def test_run_never_calls_bare_atoms():
    log = []
    ctx = Context()
    ctx.lists["run"]["f"] = recorder(log)
    assert ctx.run(["f"]) is False
    assert log == []


def test_run_named_evaluator_skips_functions_without_it():
    log = []
    ctx = Context()
    ctx.lists["check"]["f"] = recorder(log, "f")
    ctx.lists["run"]["g"] = recorder(log, "g")
    assert ctx.run([("f", 1), ("g", 2)], evaluators=["check"]) is True
    assert log == [("f", [1])]
    assert ctx.run([("g", 2)], evaluators=["check"]) is False


def test_run_first_listed_evaluator_wins():
    log = []
    ctx = Context()
    ctx.lists["fast"]["f"] = recorder(log, "fast")
    ctx.lists["run"]["f"] = recorder(log, "run")
    ctx.lists["run"]["g"] = recorder(log, "g")
    assert ctx.run([("f", 1), ("g", 2)], evaluators=["fast", "run"]) is True
    assert log == [("fast", [1]), ("g", [2])]
    log.clear()
    assert ctx.run([("f", 1)], evaluators=["run", "fast"]) is True
    assert log == [("run", [1])]


def test_run_processor_gets_expanded_items():
    log = []
    ctx = Context()
    ctx.lists["global"]["both"] = lambda ctx, form: [("f", *form[1:]), "tail"]
    ctx.lists["run"]["f"] = recorder(log)
    assert ctx.run([("both", 1)], processor=collect) == [("f", 1), "tail"]
    assert log == [(None, [1])]


def test_run_evaluators_finish_before_processor():
    seen = []

    def boom(ctx, form):
        raise ValueError("bad")

    def processor(ctx, items):
        seen.append(items)

    ctx = Context()
    ctx.lists["run"]["ok"] = lambda ctx, form: None
    ctx.lists["run"]["bad"] = boom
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
    root.lists["run"]["f"] = recorder(log)
    child = root.child()
    assert child.run([("f",)]) is True
    child.blocks["run"] += "f"
    assert child.run([("f",)]) is False
