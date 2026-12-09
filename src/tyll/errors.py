"""TYLL exceptions.

``TyllError`` is the root for every error the library raises, so future
evaluation and expansion errors share one base with syntax errors.
"""

from __future__ import annotations


class TyllError(Exception):
    """Base class of all TYLL errors."""


class TyllSyntaxError(TyllError, ValueError):
    """A violation of the TYLL syntax rules.

    Attributes (named like ``json.JSONDecodeError``):
        msg: the unformatted message.
        pos: 0-based character offset into the source.
        lineno: 1-based line number.
        colno: 1-based column (in characters).
        rule: the violated section of Rules.md, like ``"11.6"``.
    """

    def __init__(self, msg: str, source: str, pos: int, rule: str) -> None:
        # Line and column are computed only when an error happens, so the
        # parser carries nothing but an offset on the happy path.
        self.msg, self.pos, self.rule = msg, pos, rule
        self.lineno = source.count("\n", 0, pos) + 1
        self.colno = pos - source.rfind("\n", 0, pos)
        super().__init__(f"{self.lineno}:{self.colno}: {msg} (rule {rule})")


class TyllEvalError(TyllError):
    """An evaluation failure raised by the library itself.

    Raised by ``Context`` (expansions nested deeper than
    the ``max_depth`` of ``Context.expand``) and by ``simple_runtime`` built-ins.
    """
