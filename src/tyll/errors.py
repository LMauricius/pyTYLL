"""TYLL exceptions.

``TyllError`` is the root for every error the library raises, so future
evaluation and expansion errors share one base with syntax errors.
"""

from __future__ import annotations


class TyllError(Exception):
    """Base class of all TYLL errors."""


class TyllSyntaxError(TyllError, ValueError):
    """A violation of the TYLL syntax rules.

    Attributes:
        pos: 0-based character offset into the source.
        line: 1-based line number.
        column: 1-based column (in characters).
        rule: the violated section of Rules.md, like ``"11.6"``.
    """

    def __init__(self, message: str, source: str, pos: int, rule: str) -> None:
        # Line and column are computed here, only when an error happens
        # (source.count("\n", 0, pos), pos - source.rfind("\n", 0, pos)),
        # so the parser carries nothing but an offset on the happy path.
        # Final message: "<line>:<column>: <message> (rule <rule>)".
        self.pos = pos
        self.line = source.count("\n", 0, pos) + 1
        self.column = pos - source.rfind("\n", 0, pos)
        self.rule = rule
        super().__init__(f"{self.line}:{self.column}: {message} (rule {rule})")


class TyllEvalError(TyllError):
    """An evaluation failure raised by the library itself.

    Raised by ``Context`` (expansions nested deeper than
    ``Context.max_expansion_depth``) and by ``simple_runtime`` built-ins.
    """
