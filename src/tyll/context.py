"""Evaluation context: named lists of definitions, with a parent chain.

A definition is a plain callable ``(ctx, form)``; only the list it is in
tells a macro from a function. ``Context.run`` turns a stream of items into
a lazy stream of items (a ``Run``):

1. **expand**: an item whose name (an atom itself, or the head of a tuple)
   is defined in one of the expansion lists is replaced, in place, by the
   items its definition returns (0..n of them), which are expanded again.
   Only the top level is expanded; subtrees are left alone (a definition
   calls ``ctx.expand`` on them when needed).
2. **call**: every expanded item that is a tuple whose head is defined in
   one of the call lists is passed to that definition when the item is
   pulled; the item itself (not the result) is yielded.

Lists are selected per call (``run(items, lists="global", calls="run")``).
Requested lists are tried in priority order; the first one with a visible
match wins.

Names are hashable S-expressions, not only ``str``: ``(a b)`` names a thing too.

Items are not required to be S-expressions. Anything that is not a name or a
tuple with a registered head passes through untouched.
Expanders and evaluators receive the whole item (the form), head included.
"""

from __future__ import annotations

import reprlib
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from typing import Any, TypeAlias, TypeVar

from .errors import TyllEvalError
from .sexpr import SExpr

I = TypeVar("I")  # run() item type

# definition(ctx, form): in an expansion list it returns the items that
# replace the form (an atom or a call); in a call list it gets a call, its
# result is ignored by run(), and it fails by raising.
Definition: TypeAlias = "Callable[[Context, SExpr], Any]"

# A block entry that hides every key it returns True for.
Predicate: TypeAlias = "Callable[[Hashable], bool]"

# ============================================================================
# Utilities
# ============================================================================

def _keys(items: str | tuple[str, ...]) -> tuple[str, ...]:
    """Wrap a lone list name, like ``isinstance`` takes one type or a tuple.

    Why: a bare ``str`` would otherwise iterate as one-character names.
    """
    return (items,) if isinstance(items, str) else items


def _name(item: object) -> object:
    """The name an expansion is looked up by: the head of a non-empty tuple, else the item.

    Why: expansions name atoms too (``x`` as well as ``(x ...)``). A foreign
    item is never registered, so it simply misses.
    """
    return item[0] if isinstance(item, tuple) and item else item


# ============================================================================
# Collections
# ============================================================================

class NameSet(set[Hashable]):
    """Blocked names of one context: a plain ``set`` of names, plus predicates.

    ``add(*entries)`` and ``names += entry`` take names or predicates (any
    callable; stored in ``predicates``).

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
        # callable(e) -> self.predicates += (e,); else super().add(e).
        # Names are never callable (str, Number, tuples), so the split is exact.
        for e in entries:
            if callable(e):
                self.predicates += (e,)
            else:
                super().add(e)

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
                keys.append(e)
        self = frozenset.__new__(cls, keys)
        self.predicates = tuple(predicates)
        return self


# ============================================================================
# Context
# ============================================================================

class Context:
    """Named lists of definitions, with one parent chain.

    Lookup of a name in one list walks ``self -> parent -> ...``; at each context:

    1. the block set of that list: a blocked name (or a predicate match)
       ends the lookup with None, hiding the context's own definition too;
    2. the context's own definition, if any, wins;
    3. otherwise the parent is asked.

    Blocks come first, so a leaf block set stops a lookup before any climbing.
    Block sets may be ``FrozenNameSet`` and ``blocks`` any ``Mapping`` (a
    read-only one is safe to share between contexts).

    Attributes:
        parent: the next context of the chain, or None.
        lists: own lists (``defaultdict`` of ``dict``, name -> definition).
        blocks: block set per list (``defaultdict`` of ``NameSet``).
    """

    __slots__ = ("lists", "blocks", "parent")

    def __init__(
        self, *, parent: Context | None = None, blocks: Mapping[str, NameSet | FrozenNameSet] | None = None
    ) -> None:
        # blocks: given -> stored as is (no copy, so a shared read-only
        # mapping of frozen sets costs nothing per context).
        self.parent = parent
        self.lists: defaultdict[str, dict[Hashable, Definition]] = defaultdict(dict)
        self.blocks = defaultdict(NameSet) if blocks is None else blocks

    def child(self, blocks: Mapping[str, NameSet | FrozenNameSet] | None = None) -> Context:
        """A new context of ``type(self)`` with ``self`` as parent (subclasses add their own state).

        The child gets its own blocks (fresh when None; given ones are stored as is).
        """
        return type(self)(parent=self, blocks=blocks)

    # ------------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------------

    def lookup(self, name: object, lists: str | tuple[str, ...] = "global") -> Definition | None:
        """The visible definition of ``name`` in the first list (priority order) that has one."""
        for list_name in _keys(lists):
            if (found := self._lookup(name, list_name)) is not None:
                return found
        return None

    def _lookup(self, key: Hashable, name: str) -> Definition | None:
        # Hot path (every atom and call head of a runtime): one direct loop,
        # no getattr dispatch, no predicate call per level.
        # ctx = self; while ctx:
        #   blk = ctx.blocks.get(name)   # .get: never creates a list
        #   if blk is not None and (key in blk or any predicate p(key)):
        #       return None                         # plain for loop, no genexpr
        #   reg = ctx.lists.get(name)
        #   if reg is not None and (found := reg.get(key)) is not None: return found
        #   ctx = ctx.parent
        # return None
        ctx = self
        try:
            while ctx is not None:
                blk = ctx.blocks.get(name)
                if blk is not None:
                    if key in blk:
                        return None
                    for p in blk.predicates:
                        if p(key):
                            return None
                reg = ctx.lists.get(name)
                if reg is not None and (found := reg.get(key)) is not None:
                    return found
                ctx = ctx.parent
        except TypeError:  # an unhashable key is never registered
            pass
        return None

    # ------------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------------

    def run(
        self,
        items: Iterable[I],
        lists: str | tuple[str, ...] = "global",
        calls: str | tuple[str, ...] = "run",
        max_depth: int = 100,
    ) -> Run:
        """Lazily expand the top level of ``items`` with ``lists`` and call the definitions in ``calls``.

        ``max_depth`` limits expansions producing expansions; it guards ``(a) -> (a)``.
        Definition errors propagate when their item is pulled.
        """
        result = Run()
        result._items = self._run(result, iter(items), _keys(lists), _keys(calls), max_depth)
        return result

    def expand(self, items: Iterable[I], lists: str | tuple[str, ...] = "global", max_depth: int = 100) -> Run:
        """``run`` without calls."""
        return self.run(items, lists, (), max_depth)

    def _run(
        self, result: Run, items: Iterator[I], names: tuple[str, ...], calls: tuple[str, ...], max_depth: int
    ) -> Iterator[I | Any]:
        """The generator behind a ``Run``; sets ``result.matched``.

        Flow, with stack = [items] (an explicit stack of iterators, so
        splicing is lazy and nesting is bounded by max_depth, not by Python
        recursion):
        - next item of the top iterator; exhausted -> pop; empty stack -> stop;
        - _name(item) -> a visible expansion in the first matching list:
          len(stack) > max_depth -> TyllEvalError;
          push iter(exp(self, item)), so its output is expanded too;
        - otherwise a non-empty tuple whose head is visible in ``calls`` ->
          call it with (self, item); then yield item.
        """
        stack: list[Iterator[Any]] = [items]
        while stack:
            for item in stack[-1]:
                key = _name(item)
                exp = None
                for list_name in names:
                    if (exp := self._lookup(key, list_name)) is not None:
                        break
                if exp is not None:
                    # stack[0] is the input, so len(stack) - 1 expansions are open.
                    if len(stack) > max_depth:
                        raise TyllEvalError(f"expansions nested deeper than {max_depth}: {reprlib.repr(item)}")
                    result.matched = True
                    stack.append(iter(exp(self, item)))
                    break  # continue with the new top iterator
                if calls and isinstance(item, tuple) and item and (fn := self.lookup(item[0], calls)) is not None:
                    result.matched = True
                    fn(self, item)
                yield item
            else:
                stack.pop()


class Run:
    """The result of ``Context.run``: iterate it once for the items.

    ``matched`` is True as soon as one item used an expansion or a call, so
    it means "so far" until the iteration ends.
    """

    __slots__ = ("matched", "_items")

    def __init__(self) -> None:
        self.matched = False

    def __iter__(self) -> Iterator[Any]:
        # The generator itself, so a loop pays no extra call per item.
        # Memory: the generator's frame refers back to this object; the cycle
        # breaks when the generator finishes, and a run abandoned halfway is
        # freed by the cyclic collector instead of by reference counting.
        return self._items
