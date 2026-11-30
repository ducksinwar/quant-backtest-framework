"""Typed identifiers: one name, one scope.

``ClassTicker`` names a tradable product and is the reference-data key.
``Ticker`` names one tradeable instrument.  They are distinct types so a
caller cannot pass one where the other is expected; equality with a plain
``str`` is deliberately false.
"""

from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class ClassTicker:
    """The tradable product code: ``ES``, ``SPY``, an option root."""

    value: str

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, order=True)
class Ticker:
    """One tradeable instrument's symbol: ``ESZ26``, ``SPY``."""

    value: str

    def __str__(self) -> str:
        return self.value
