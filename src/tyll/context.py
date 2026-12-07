"""Evaluation context: expansions, functions and user data, with parent chains.

A ``Context`` turns a stream of items into a processor's result:

1. **expand**: an item that is a tuple whose head names an ``Expansion`` is
   replaced, in place, by the items that expansion returns (0..n of them),
   which are expanded again. Only the top level is expanded; subtrees are left
   alone (an expander or evaluator calls ``ctx.expand`` on them when needed).
2. **evaluate**: every expanded item that is a tuple whose head names a
   ``Function`` with an evaluator under one of the requested keys is passed to
   the first such evaluator.
3. **process**: the expanded items (not the evaluator results) go to the
   processor, whose result ``run`` returns.

Names are S-expressions, not only ``str``: ``(a b)`` built by ``tuple`` and
``[a b]`` built by a list-making ``tuple_factory`` name the same thing.

Items are not required to be S-expressions. Anything that is not a tuple with
a registered head passes through to the processor untouched. Evaluators, on
the other hand, always receive the S-expression arguments of a call.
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

# processor(ctx, items) -> anything; generator functions qualify, so run()
# returns their (lazy) generator.
Processor: TypeAlias = "Callable[[Context, Iterable[I]], R]"

# An evaluator is a processor over the call arguments (the tuple minus its
# head). Its result is ignored by run(); it fails by raising.
Evaluator: TypeAlias = "Callable[[Context, Iterator[SExpr]], object]"

# expander(ctx, args) -> the items that replace the call.
Expander: TypeAlias = "Callable[[Context, Iterator[SExpr]], Iterable[Any]]"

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


def _split(item: object) -> tuple[Hashable, Iterator[SExpr]] | None:
    """Split a call candidate into (head key, iterator over the arguments).

    Why: both expansion and evaluation need the head's key and the rest of the
    tuple; one iterator gives both without copying the arguments.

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


# ============================================================================
# Definitions
# ============================================================================

@dataclass(frozen=True, slots=True)
class Expansion:
    """Replaces a call ``(name args...)`` by ``expand(ctx, args)``, spliced in place."""

    name: SExpr
    expand: Expander


@dataclass(frozen=True, slots=True)
class Function:
    """A callable name with evaluators selected by ``run(evaluators=...)``.

    ``None`` is an ordinary key: ``evaluators[None]`` is what a plain
    ``ctx.run(items)`` calls.
    """

    name: SExpr
    evaluators: Mapping[str | None, Evaluator]


# ============================================================================
# Collections
# ============================================================================

class Registry(dict[Hashable, T]):
    """Expansions or functions of one context: a plain ``dict`` keyed by ``name_key(item.name)``.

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
    """Blocked names of one context: a plain ``set`` of ``name_key`` keys.

    ``add(*names)`` and ``names += name`` normalize; other ``set`` operations
    take keys, like ``Registry``.
    """

    __slots__ = ()

    def add(self, *names: object) -> None:
        for name in names:
            super().add(_strict_key(name))

    def __iadd__(self, name: object) -> NameSet:
        self.add(name)
        return self


# ============================================================================
# Context
# ============================================================================

class Context:
    """Expansions, functions and user data, with separate parent chains.

    Lookup of a name walks ``self -> parent -> ...`` along the chain of the
    member kind: a context's own definition wins; otherwise a name in its
    ``block_*`` set hides every parent definition; otherwise the parent is
    asked. Blocks never hide the context's own definitions.

    Parents are set at construction only, so the chains cannot form cycles.

    Attributes:
        expansions, functions: own definitions (``Registry``).
        block_expansions, block_functions: names hidden from parents (``NameSet``).
        data: free user data (a ``dict``), untouched by the library.
        max_expansion_depth: nesting limit of expansions producing expansions
            (default 100); guards ``(a) -> (a)``.
    """

    __slots__ = (
        "expansions", "functions", "block_expansions", "block_functions",
        "data", "max_expansion_depth", "_expansions_parent", "_functions_parent",
    )

    def __init__(
        self,
        *,
        expansions_parent: Context | None = None,
        functions_parent: Context | None = None,
        data: dict[Any, Any] | None = None,
        max_expansion_depth: int = 100,
    ) -> None:
        self.expansions: Registry[Expansion] = Registry()
        self.functions: Registry[Function] = Registry()
        self.block_expansions = NameSet()
        self.block_functions = NameSet()
        # A fresh dict per context, never a shared default.
        self.data = {} if data is None else data
        self.max_expansion_depth = max_expansion_depth
        self._expansions_parent = expansions_parent
        self._functions_parent = functions_parent

    @property
    def expansions_parent(self) -> Context | None:
        return self._expansions_parent

    @property
    def functions_parent(self) -> Context | None:
        return self._functions_parent

    def child(self, data: dict[Any, Any] | None = None) -> Context:
        """A new context with ``self`` as both parents.

        The child gets its own ``data`` (fresh when None) and inherits
        ``max_expansion_depth``.
        """
        return Context(
            expansions_parent=self,
            functions_parent=self,
            data=data,
            max_expansion_depth=self.max_expansion_depth,
        )

    # ------------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------------

    def expansion(self, name: object) -> Expansion | None:
        """The visible expansion for ``name``, or None."""
        return self._lookup(name_key(name), "expansions", "block_expansions", "_expansions_parent")

    def function(self, name: object) -> Function | None:
        """The visible function for ``name``, or None."""
        return self._lookup(name_key(name), "functions", "block_functions", "_functions_parent")

    def _lookup(self, key: Hashable, member: str, block: str, parent: str) -> Any:
        # Member names select the kind, so both chains share one walk.
        ctx: Context | None = self
        while ctx is not None:
            found = getattr(ctx, member).get(key)
            if found is not None:
                return found
            if key in getattr(ctx, block):
                return None
            ctx = getattr(ctx, parent)
        return None

    # ------------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------------

    def expand(self, items: Iterable[I]) -> Iterator[I | Any]:
        """Lazily expand the top level of ``items``.

        Flow, with stack = [iter(items)] (an explicit stack of iterators, so
        splicing is lazy and nesting is bounded by max_expansion_depth, not
        by Python recursion):
        - next item of the top iterator; exhausted -> pop; empty stack -> stop;
        - _split(item) -> head names a visible expansion:
          len(stack) > max_expansion_depth -> TyllEvalError;
          push iter(exp.expand(self, args)), so its output is expanded too;
        - otherwise yield item.
        """
        stack = [iter(items)]
        while stack:
            for item in stack[-1]:
                split = _split(item)
                exp = split and self._lookup(split[0], "expansions", "block_expansions", "_expansions_parent")
                if exp is None:
                    yield item
                    continue
                # len(stack) - 1 expansions are open; pushing adds one more.
                if len(stack) > self.max_expansion_depth:
                    raise TyllEvalError(
                        f"expansions nested deeper than {self.max_expansion_depth} "
                        f"(at {reprlib.repr(split[0])})"
                    )
                # Descend; the current iterator resumes once this output ends.
                stack.append(iter(exp.expand(self, split[1])))
                break
            else:
                stack.pop()

    def run(
        self,
        input: Iterable[I],
        evaluators: Iterable[str | None] = (None,),
        processor: Processor[Any, R] | None = None,
    ) -> R | bool:
        """Expand ``input``, call function evaluators, then process.

        Flow:
        - keys = tuple(evaluators), in priority order; a bare ``str`` is a
          TypeError (it would silently iterate as one-character keys);
        - items = list(self.expand(input)): eager, so every evaluator runs (and
          may fail) before the processor sees anything;
        - called = False; for each item: _split -> visible function -> the
          first key in ``keys`` it has an evaluator for -> call it with
          (self, args); called = True (a function with none of the keys is
          skipped; results are the evaluator's business, run ignores them);
        - processor given -> return processor(self, items);
          else return called.
        Evaluator errors propagate unchanged.
        """
        if isinstance(evaluators, str):
            raise TypeError("evaluators must be an iterable of keys, not a str")
        keys = tuple(evaluators)
        items = list(self.expand(input))

        called = False
        for item in items:
            split = _split(item)
            if split is None:
                continue
            fn = self._lookup(split[0], "functions", "block_functions", "_functions_parent")
            if fn is None:
                continue
            # First requested key the function implements wins.
            ev = next((e for k in keys if (e := fn.evaluators.get(k)) is not None), None)
            if ev is None:
                continue
            ev(self, split[1])
            called = True

        return called if processor is None else processor(self, items)
