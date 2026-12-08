"""Evaluation context: named expansion lists, functions and user data, with a parent chain.

A ``Context`` turns a stream of items into a processor's result:

1. **expand**: an item whose name (an atom itself, or the head of a tuple)
   names an ``Expansion`` in one of the requested lists is replaced, in place,
   by the items that expansion returns (0..n of them). By default the output
   is expanded again; an expansion with a ``hook`` splices ``hook``'s result
   verbatim instead. Only the top level is expanded; subtrees are left alone
   (an expander or evaluator calls ``ctx.expand`` on them when needed).
2. **evaluate**: every expanded item that is a tuple whose head names a
   ``Function`` with an evaluator under one of the requested keys is passed to
   the first such evaluator.
3. **process**: the expanded items (not the evaluator results) go to the
   processor, whose result ``run`` returns.

Expansions live in named lists (``ctx.expansions["global"]``), selected per
call like evaluators. Requested lists are tried in priority order; the first
one with a visible match wins.

Names are S-expressions, not only ``str``: ``(a b)`` built by ``tuple`` and
``[a b]`` built by a list-making ``tuple_factory`` name the same thing.

Items are not required to be S-expressions. Anything that is not a name or a
tuple with a registered head passes through to the processor untouched.
Evaluators, on the other hand, always receive the S-expression arguments of
a call.
"""

from __future__ import annotations

import reprlib
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, TypeAlias, TypeVar

from .errors import TyllEvalError
from .sexpr import Number, SExpr

I = TypeVar("I")  # run() item type
R = TypeVar("R")  # processor result type
T = TypeVar("T", "Expansion", "Function")
V = TypeVar("V")  # Lists value type

# processor(ctx, items) -> anything; generator functions qualify, so run()
# returns their (lazy) generator.
Processor: TypeAlias = "Callable[[Context, Iterable[I]], R]"

# An evaluator is a processor over the call arguments (the tuple minus its
# head). Its result is ignored by run(); it fails by raising.
Evaluator: TypeAlias = "Callable[[Context, Iterator[SExpr]], object]"

# expander(ctx, args) -> the items that replace the call. An atom item gets
# an empty args iterator.
Expander: TypeAlias = "Callable[[Context, Iterator[SExpr]], Iterable[Any]]"

# hook(ctx, output) -> the items spliced in place of the call, not expanded again.
Hook: TypeAlias = "Callable[[Context, Iterable[Any]], Iterable[Any]]"

# A block entry that hides every key it returns True for.
Predicate: TypeAlias = "Callable[[Hashable], bool]"

# ============================================================================
# Utilities
# ============================================================================

_NOT_A_NAME = object()


def name_key(x: object) -> Hashable:
    """Turn an S-expression into a hashable registry key, or ``_NOT_A_NAME``.

    Why: names are S-expressions, and tuples may be any iterable (lists from a
    custom ``tuple_factory`` are unhashable, and ``[a] != (a,)`` in Python).
    Normalizing every tuple to a Python ``tuple`` gives one key per name.
    Public, because registries and block sets are plain dicts/sets keyed by it.

    Fast path: ``str`` and ``Number`` (frozen dataclass) are their own key.
    Anything else that is not an iterable (an arbitrary run() item) is
    ``_NOT_A_NAME``, so it never matches and simply passes through.

    Iterative with an explicit stack, because heads come from input data and
    may be nested arbitrarily deep (same reason the parser is iterative).
    A nested non-S-expression element also yields ``_NOT_A_NAME``.
    A self-containing iterable never terminates (S-expressions are trees).
    """
    if isinstance(x, (str, Number)):
        return x
    if not isinstance(x, Iterable):
        return _NOT_A_NAME

    # Post-order walk. Each frame is (iterator over a tuple's elements, keys of
    # its finished elements); a frame becomes tuple(keys) when exhausted.
    stack = [(iter(x), [])]
    while True:
        it, keys = stack[-1]
        for child in it:
            if isinstance(child, (str, Number)):
                keys.append(child)
            elif isinstance(child, Iterable):
                # Descend; this frame resumes from `it` afterwards.
                stack.append((iter(child), []))
                break
            else:
                return _NOT_A_NAME
        else:
            stack.pop()
            key = tuple(keys)
            if not stack:
                return key
            stack[-1][1].append(key)


def _strict_key(name: object) -> Hashable:
    """``name_key`` that raises ``TypeError`` for a non-S-expression name.

    Why: registering such a name would store the shared ``_NOT_A_NAME``
    sentinel as a key, silently aliasing every bad name.
    """
    key = name_key(name)
    if key is _NOT_A_NAME:
        raise TypeError(f"not an S-expression name: {reprlib.repr(name)}")
    return key


def _keys(items: Iterable[str]) -> tuple[str, ...]:
    """Materialize ``run``'s ``expand``/``evaluators`` arguments.

    Why: a bare ``str`` would silently iterate as one-character keys, so it
    is a ``TypeError``.
    """
    # isinstance(items, str) -> TypeError; else tuple(items).
    if isinstance(items, str):
        raise TypeError(f"expected an iterable of names, got the str {items!r}")
    return tuple(items)


def _split(item: object) -> tuple[Hashable, Iterator[SExpr]] | None:
    """Split a call candidate into (head key, iterator over the arguments).

    Why: function calls need the head's key and the rest of the tuple; one
    iterator gives both without copying the arguments.

    None for atoms (``str``/``Number`` first, since ``str`` is iterable), nil,
    non-iterables, and heads that are not names.

    A one-shot iterator (``iter(item) is item``) is never a call: reading its
    head would consume it before the processor gets it. Re-iterable items are
    safe to inspect; an evaluator that consumes its arguments' items must hand
    the processor something re-iterable itself.
    """
    if isinstance(item, (str, Number)) or not isinstance(item, Iterable):
        return None
    it = iter(item)
    if it is item:
        return None
    for head in it:
        key = name_key(head)
        return None if key is _NOT_A_NAME else (key, it)
    return None  # nil


_NO_ARGS: Iterator[Any] = iter(())  # exhausted forever, so one shared instance is safe


def _match(item: object) -> tuple[Hashable, Iterator[SExpr]] | None:
    """``_split`` that also matches atoms, with no arguments.

    Why: expansions name atoms too (``x`` as well as ``(x ...)``); functions
    keep using ``_split``, so a bare atom is never a call.
    """
    # str/Number -> (item, _NO_ARGS) (an atom is its own key); else _split(item).
    if isinstance(item, (str, Number)):
        return item, _NO_ARGS
    return _split(item)


# ============================================================================
# Definitions
# ============================================================================

@dataclass(frozen=True, slots=True)
class Expansion:
    """Replaces an atom ``name`` or a call ``(name args...)`` by ``expand(ctx, args)``.

    ``hook`` None (default): the output is spliced in and expanded again, on
    ``Context.expand``'s own stack (iterative and depth-limited; a hook that
    called ``ctx.expand`` would chain generators instead, costing O(depth)
    per item and Python recursion).
    ``hook`` given: ``hook(ctx, output)`` is spliced in verbatim.
    """

    name: SExpr
    expand: Expander
    hook: Hook | None = None


@dataclass(frozen=True, slots=True)
class Function:
    """A callable name with evaluators selected by ``run(evaluators=...)``."""

    name: SExpr
    evaluators: Mapping[str, Evaluator]


# ============================================================================
# Collections
# ============================================================================

class Registry(dict[Hashable, T]):
    """Expansions or functions of one list: a plain ``dict`` keyed by ``name_key(item.name)``.

    Adds only insertion by item: ``reg += item`` / ``reg.add(*items)`` (a
    same-name item replaces the old one). Every other ``dict`` operation takes
    a key; for ``str``/``Number`` names the key is the name itself
    (``reg["print"]``), other names go through ``name_key``.
    """

    __slots__ = ()

    def add(self, *items: T) -> None:
        for item in items:
            self[_strict_key(item.name)] = item

    def __iadd__(self, item: T) -> Registry[T]:
        self.add(item)
        return self


class NameSet(set[Hashable]):
    """Blocked names of one context: a plain ``set`` of ``name_key`` keys, plus predicates.

    ``add(*entries)`` and ``names += entry`` take names (normalized) or
    predicates (any callable; stored in ``predicates``). Other ``set``
    operations take keys, like ``Registry``.

    ``predicates`` is a tuple, rebuilt on add (rare), so lookups iterate it
    without copying and an empty one costs a single falsy test.
    """

    __slots__ = ("predicates",)

    def __init__(self, entries: Iterable[object] = ()) -> None:
        # super().__init__(); self.predicates = (); self.add(*entries)
        super().__init__()
        self.predicates: tuple[Predicate, ...] = ()
        self.add(*entries)

    def add(self, *entries: object) -> None:
        # callable(e) -> self.predicates += (e,); else super().add(_strict_key(e)).
        # Names are never callable (str, Number, iterables), so the split is exact.
        for e in entries:
            if callable(e):
                self.predicates += (e,)
            else:
                super().add(_strict_key(e))

    def __iadd__(self, entry: object) -> NameSet:
        self.add(entry)
        return self


class FrozenNameSet(frozenset[Hashable]):
    """An immutable ``NameSet``: safe to share between contexts.

    Why: blocks are per context; a runtime creating many scopes with the
    same blocks shares one instance instead of allocating a set per scope.
    """

    __slots__ = ("predicates",)

    def __new__(cls, entries: Iterable[object] = ()) -> FrozenNameSet:
        # Split entries like NameSet.add: names -> frozenset.__new__(cls, keys),
        # callables -> self.predicates (a slot assigned once, right here;
        # frozenset immutability covers the names only).
        keys, predicates = [], []
        for e in entries:
            if callable(e):
                predicates.append(e)
            else:
                keys.append(_strict_key(e))
        self = frozenset.__new__(cls, keys)
        self.predicates = tuple(predicates)
        return self


class Lists(dict[str, V]):
    """Named lists of one context (``ctx.expansions``, ``ctx.block_expansions``).

    ``lists[name]`` creates a missing list (``ctx.expansions["vars"] += exp``);
    lookups use ``.get``, which never creates, so walking a chain allocates
    nothing.
    """

    __slots__ = ("_factory",)

    def __init__(self, factory: Callable[[], V]) -> None:
        # super().__init__(); self._factory = factory
        super().__init__()
        self._factory = factory

    def __missing__(self, name: str) -> V:
        # self[name] = value = self._factory(); return value
        self[name] = value = self._factory()
        return value


# ============================================================================
# Context
# ============================================================================

class Context:
    """Expansion lists, functions and user data, with one parent chain.

    Lookup of a name in one list (or in the functions) walks
    ``self -> parent -> ...``; at each context:

    1. the block set of that list: a blocked name (or a predicate match)
       ends the lookup with None, hiding the context's own definition too;
    2. the context's own definition, if any, wins;
    3. otherwise the parent is asked.

    Blocks come first, so a leaf block set stops a lookup before any climbing.
    Block sets may be ``FrozenNameSet`` and ``block_expansions`` any
    ``Mapping`` (a read-only one is safe to share between contexts).

    The parent is set at construction only, so the chain cannot form cycles.

    Attributes:
        expansions: own expansion lists (``Lists`` of ``Registry``).
        functions: own functions (``Registry``).
        block_expansions: block set per expansion list (``Lists`` of ``NameSet``).
        block_functions: blocked function names (``NameSet``).
        data: free user data (a ``dict``), untouched by the library.
        max_expansion_depth: nesting limit of expansions producing expansions
            (default 100); guards ``(a) -> (a)``.
    """

    __slots__ = (
        "expansions", "functions", "block_expansions", "block_functions",
        "data", "max_expansion_depth", "_parent",
    )

    def __init__(
        self,
        *,
        parent: Context | None = None,
        data: dict[Any, Any] | None = None,
        block_expansions: Mapping[str, NameSet | FrozenNameSet] | None = None,
        block_functions: NameSet | FrozenNameSet | None = None,
        max_expansion_depth: int = 100,
    ) -> None:
        # expansions = Lists(Registry); functions = Registry();
        # block_expansions: given -> stored as is (no copy, so a shared
        #   read-only mapping of frozen sets costs nothing per context);
        #   None -> Lists(NameSet);
        # block_functions: given -> as is; None -> NameSet();
        # data: a fresh dict when None, never a shared default.
        self._parent = parent
        self.expansions: Lists[Registry[Expansion]] = Lists(Registry)
        self.functions: Registry[Function] = Registry()
        self.block_expansions = Lists(NameSet) if block_expansions is None else block_expansions
        self.block_functions = NameSet() if block_functions is None else block_functions
        self.data = {} if data is None else data
        self.max_expansion_depth = max_expansion_depth

    @property
    def parent(self) -> Context | None:
        return self._parent

    def child(
        self,
        data: dict[Any, Any] | None = None,
        block_expansions: Mapping[str, NameSet | FrozenNameSet] | None = None,
        block_functions: NameSet | FrozenNameSet | None = None,
    ) -> Context:
        """A new context with ``self`` as parent.

        The child gets its own ``data`` (fresh when None) and blocks (fresh
        when None; given ones are stored as is), and inherits
        ``max_expansion_depth``.
        """
        return Context(
            parent=self, data=data, block_expansions=block_expansions,
            block_functions=block_functions, max_expansion_depth=self.max_expansion_depth,
        )

    def find_context(self, predicate: Callable[[Context], bool]) -> Context | None:
        """The first of ``self``, ``parent``, ... that ``predicate`` accepts, or None."""
        ctx = self
        while ctx is not None and not predicate(ctx):
            ctx = ctx._parent
        return ctx

    def find_parent(self, predicate: Callable[[Context], bool]) -> Context | None:
        """``find_context`` starting at the parent."""
        # self._parent and self._parent.find_context(predicate)
        return self._parent and self._parent.find_context(predicate)

    # ------------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------------

    def expansion(self, name: object, lists: Iterable[str] = ("global",)) -> Expansion | None:
        """The visible expansion for ``name`` in the first list (priority order) that has one."""
        # key = name_key(name); for each list: found = self._lookup_expansion(key, list)
        # -> return the first non-None.
        key = name_key(name)
        for list_name in _keys(lists):
            if (found := self._lookup_expansion(key, list_name)) is not None:
                return found
        return None

    def function(self, name: object) -> Function | None:
        """The visible function for ``name``, or None."""
        # Same walk as _lookup_expansion over functions/block_functions.
        key = name_key(name)
        ctx = self
        while ctx is not None:
            blk = ctx.block_functions
            if key in blk:
                return None
            for p in blk.predicates:
                if p(key):
                    return None
            if (found := ctx.functions.get(key)) is not None:
                return found
            ctx = ctx._parent
        return None

    def _lookup_expansion(self, key: Hashable, name: str) -> Expansion | None:
        # Hot path (every atom and call head of a runtime): one direct loop,
        # no getattr dispatch, no find_context (a predicate call per level).
        # ctx = self; while ctx:
        #   blk = ctx.block_expansions.get(name)   # .get: never creates a list
        #   if blk is not None and (key in blk or any predicate p(key)):
        #       return None                         # plain for loop, no genexpr
        #   reg = ctx.expansions.get(name)
        #   if reg is not None and (found := reg.get(key)) is not None: return found
        #   ctx = ctx._parent
        # return None
        # _NOT_A_NAME is a valid miss key: never registered, so it never matches.
        ctx = self
        while ctx is not None:
            blk = ctx.block_expansions.get(name)
            if blk is not None:
                if key in blk:
                    return None
                for p in blk.predicates:
                    if p(key):
                        return None
            reg = ctx.expansions.get(name)
            if reg is not None and (found := reg.get(key)) is not None:
                return found
            ctx = ctx._parent
        return None

    # ------------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------------

    def expand(self, items: Iterable[I], lists: Iterable[str] = ("global",)) -> Iterator[I | Any]:
        """Lazily expand the top level of ``items`` with the given lists.

        Flow, with names = _keys(lists) (once) and stack = [iter(items)] (an
        explicit stack of iterators, so splicing is lazy and nesting is
        bounded by max_expansion_depth, not by Python recursion):
        - next item of the top iterator; exhausted -> pop; empty stack -> stop;
        - _match(item) -> a visible expansion in the first matching list:
          - hook None: len(stack) > max_expansion_depth -> TyllEvalError;
            push iter(exp.expand(self, args)), so its output is expanded too;
          - hook given: yield from exp.hook(self, exp.expand(self, args));
        - otherwise yield item.
        """
        names = _keys(lists)
        limit = self.max_expansion_depth
        stack: list[Iterator[Any]] = [iter(items)]
        while stack:
            for item in stack[-1]:
                m = _match(item)
                exp = None
                if m is not None:
                    key, args = m
                    for list_name in names:
                        if (exp := self._lookup_expansion(key, list_name)) is not None:
                            break
                if exp is None:
                    yield item
                elif exp.hook is None:
                    # stack[0] is the input, so len(stack) - 1 expansions are open.
                    if len(stack) > limit:
                        raise TyllEvalError(f"expansions nested deeper than {limit}: {reprlib.repr(item)}")
                    stack.append(iter(exp.expand(self, args)))
                    break  # continue with the new top iterator
                else:
                    yield from exp.hook(self, exp.expand(self, args))
            else:
                stack.pop()

    def run(
        self,
        input: Iterable[I],
        expand: Iterable[str] = ("global",),
        evaluators: Iterable[str] = ("run",),
        processor: Processor[Any, R] | None = None,
    ) -> R | bool:
        """Expand ``input``, call function evaluators, then process.

        Flow:
        - lists = _keys(expand); keys = _keys(evaluators), in priority order;
        - items = list(self.expand(input, lists)): eager, so every evaluator
          runs (and may fail) before the processor sees anything;
        - called = False; for each item: _split (tuples only) -> visible
          function -> the first key in ``keys`` it has an evaluator for ->
          call it with (self, args); called = True (a function with none of
          the keys is skipped; results are the evaluator's business);
        - processor given -> return processor(self, items); else return called.
        Evaluator errors propagate unchanged.
        """
        lists = _keys(expand)
        keys = _keys(evaluators)
        items = list(self.expand(input, lists))
        called = False
        for item in items:
            split = _split(item)
            if split is None:
                continue
            fn = self.function(split[0])
            if fn is None:
                continue
            evs = fn.evaluators
            for k in keys:
                if (ev := evs.get(k)) is not None:
                    ev(self, split[1])
                    called = True
                    break
        return processor(self, items) if processor is not None else called
