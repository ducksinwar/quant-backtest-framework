"""A report's config schema: one validator per key it reads.

A report declares ``config_schema`` -- key -> the validator that key's value
must satisfy -- so every report states its contract in one place and
``spec_validation`` holds no per-report knowledge.

**Traversal is not here.**  A validator checks one value's shape.  The walker
decides what to do with the sub-configs a value reports as ``children``,
because recursion, the error path and the cycle guard belong to the tree, and a
validator that recursed would have to import the registry.

**Two methods, no order.**  ``children`` must be total: called on a value
``check`` would have rejected, it returns ``()`` rather than raising.  That way
the two calls are independent and no caller has to know which comes first.

**Why ``report_name`` and ``key`` are parameters.**  Each validator owns its own
message, so a new validator can word its error as its shape deserves.  Hoisting
a shared ``f"{report}.{key} at {where}: "`` prefix into the walker would flatten
every message into one template -- do not "clean up" these two away.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Iterable


class ConfigValue(ABC):
    """One config key's value contract."""

    @abstractmethod
    def check(self, report_name: str, key: str, value, where: str) -> None:
        """Raise if *value* is not acceptable for ``report_name.key``.

        ``where`` is the walker's formatted location, for the message only;
        nothing here knows about paths.
        """

    def children(self, value) -> Iterable[tuple[str, object]]:
        """Sub-configs this value carries, for the walker to validate in turn.

        Total by contract: a value this validator does not understand yields
        ``()``, so this is safe to call without ``check`` having run.
        """
        return ()


@dataclass(frozen=True)
class Tokens(ConfigValue):
    """A non-empty list of names drawn from a set, or from one built on access.

    ``tokens`` is a frozenset, or a zero-argument callable returning one.  The
    callable form exists for the metric vocabulary, which is built from a
    registry that is added to at runtime, so the set must be resolved on each
    check rather than frozen into the declaration.
    """

    tokens: "frozenset[str] | Callable[[], frozenset[str]]"

    def __post_init__(self):
        if not callable(self.tokens):
            object.__setattr__(self, "tokens", frozenset(self.tokens))

    def _resolve(self) -> frozenset[str]:
        return self.tokens() if callable(self.tokens) else self.tokens

    def check(self, report_name, key, value, where):
        if isinstance(value, str) or not isinstance(value, (list, tuple)):
            raise TypeError(
                f"{report_name}.{key} at {where} must be a list of keys, got "
                f"{type(value).__name__}"
            )
        if not value:
            raise ValueError(
                f"{report_name}.{key} at {where} must name at least one key; "
                f"omit the key to ask for all of them"
            )
        vocabulary = self._resolve()
        for item in value:
            if not isinstance(item, str) or item not in vocabulary:
                raise ValueError(
                    f"{report_name}.{key} names unknown key {item!r} at "
                    f"{where}; valid keys are {sorted(vocabulary)}"
                )


@dataclass(frozen=True)
class OneOf(ConfigValue):
    """A string drawn from a fixed set."""

    values: frozenset[str]

    def __post_init__(self):
        object.__setattr__(self, "values", frozenset(self.values))

    def check(self, report_name, key, value, where):
        if not isinstance(value, str) or value not in self.values:
            raise ValueError(
                f"{report_name}.{key} at {where} must be one of "
                f"{sorted(self.values)}, got {value!r}"
            )


@dataclass(frozen=True)
class Int(ConfigValue):
    """An integer, optionally bounded.  ``bool`` is not an integer here."""

    minimum: int | None = None
    maximum: int | None = None

    def check(self, report_name, key, value, where):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(
                f"{report_name}.{key} at {where} must be an int, got "
                f"{type(value).__name__}"
            )
        if self.minimum is not None and value < self.minimum:
            raise ValueError(
                f"{report_name}.{key} at {where} must be at least "
                f"{self.minimum}, got {value!r}"
            )
        if self.maximum is not None and value > self.maximum:
            raise ValueError(
                f"{report_name}.{key} at {where} must be at most "
                f"{self.maximum}, got {value!r}"
            )


@dataclass(frozen=True)
class SubReports(ConfigValue):
    """A non-empty mapping of report name to that report's own config."""

    def check(self, report_name, key, value, where):
        if not isinstance(value, dict):
            raise TypeError(
                f"{report_name}.{key} at {where} must be a dict of report "
                f"name -> config, got {type(value).__name__}"
            )
        if not value:
            raise ValueError(
                f"{report_name}.{key} at {where} must name at least one "
                f"report; omit the key to ask for all of them"
            )

    def children(self, value):
        return value.items() if isinstance(value, dict) else ()