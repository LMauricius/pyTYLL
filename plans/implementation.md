# [Task] Implement Context and SimpleRuntime
    done: true

Fill the approved skeletons of `context.py` and `simple_runtime.py` in three commits, one chat each.
The API is frozen: implement the flow comments, don't redesign.
Read `plans/notes.md` before starting any of them.

## [Task] Commit 1: implement Context
    done: true

Fill every `...` body in `src/tyll/context.py` following its flow comments, and rewrite `tests/test_context.py` for the new API.

Checklist:
- `_keys`, `_match`, `NameSet`, `FrozenNameSet`, `Lists`, `Context.__init__`, `child`, `find_context`, `find_parent`, `expansion`, `function`, `_lookup_expansion`, `expand`, `run`.
- Keep the old tests' intent where it still applies (name_key, registries, depth limit, one-shot items, eager run, lazy generator processor).
- New tests: named lists and their priority, atoms expanding with no arguments, `hook` splicing verbatim, blocks hiding own definitions, predicate blocks, shared `FrozenNameSet` and read-only block mappings, blocks passed to the constructor and `child`, `find_*`, bare `str` rejected for `expand` and `evaluators`.

Fixes:
- [Issue] Tests describe the previous API

## [Task] Commit 2: implement SimpleRuntime
    done: true

Fill every `...` body in `src/tyll/simple_runtime.py` following its flow comments.
Don't fill the `sexpr.py` stubs: arithmetic, comparisons and truth tests stay broken until they exist.

Blocked by:
- [Task] Commit 1: implement Context

## [Task] Commit 3: test SimpleRuntime
    done: true

Write `tests/test_simple_runtime.py`, update the known issues and the status line of `CLAUDE.md`.

Checklist:
- Build input as Python tuples by hand: the parser is still a skeleton.
- Mark tests that need `Number.value` or `is_nil` with `pytest.mark.xfail(reason="sexpr stubs")`.
- Cover positional, named and mixed arguments, every binding error, lexical scope and closures, recursion, `setq` rules, the name checks, pass-through of unevaluable expressions, `funcall`/`function`/`lambda`, `equal` on Function values, suffix rules, and the `RecursionError` conversion in `evaluate_all`.
- Close or update the issues in `plans/known-issues/` that the implementation resolved or changed.

Blocked by:
- [Task] Commit 2: implement SimpleRuntime
