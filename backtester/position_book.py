"""The T-1 read model: one immutable book of active positions.

:class:`PositionBook` is the only thing a signal or the converter reads to
answer *what do I hold right now*.  It carries the loop day that built it and
the live tree -- ``TradeSnapshot`` -> ``StructureSnapshot`` -> ``LegSnapshot``,
rebuilt from ``active_trades`` every day -- so a structure that has closed is
absent by construction.  History lives on the action log
(:class:`~backtester.action_group_log.ActionGroupLog`), whose records carry the
trade and structure ids every commit produced.  The book is read-only and holds
no live ``Trade`` / ``LegState`` references: a signal can inspect its positions
but cannot corrupt engine state through them.  Two lookups cover every reader:
``holdings`` enumerates the legs holding a ticker, ``resolve_structure`` maps a
structure id to its owning trade, and both walk the same tree in book order.
The converter reads the signed ``LegSnapshot.size`` of a structure's anchor leg
(``legs[0]``) for its partial-modification bounds.
"""

from dataclasses import dataclass, field

from backtester.instruments import Contract


@dataclass(frozen=True)
class LegSnapshot:
    ticker: str
    asset_class: str
    size: float
    entry_price: float
    current_price: float
    leg_id: str = ""
    daily_total_pnl: tuple[float, ...] = ()
    component_pnls: dict = field(default_factory=dict)
    risk_measures: dict = field(default_factory=dict)
    #: The leg's resolved identity, copied from ``LegState.contract``.  Optional
    #: so hand-built snapshot fixtures need not construct a ``Contract``;
    #: conversion asserts it is present for TARGET orders.
    contract: Contract | None = None
    #: Operational labels copied verbatim from ``LegState.tags``, duplicates
    #: included: this is live state, not a deduped analysis bag.
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class StructureSnapshot:
    """A live structure from ``active_structures``; history lives on the log."""

    legs: tuple[LegSnapshot, ...]
    structure_id: str = ""
    entry_date: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class TradeSnapshot:
    """A live trade from ``active_trades``; history lives on the log."""

    trade_id: str
    structures: tuple[StructureSnapshot, ...]
    entry_date: str | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Holding:
    """One leg the book holds, with its structural address."""

    trade_id: str
    structure_id: str
    leg: LegSnapshot


@dataclass(frozen=True)
class PositionBook:
    """The T-1 book: the loop day that built it, and its active positions.

    ``date`` is the loop day that built the book -- the day whose closes and
    risk measures the snapshots carry.  A signal reading the book the next
    morning sees this as T-1.  The book the loop starts from carries
    ``date = None``: an empty book was built by no day.  Otherwise the field
    labels the book in a traceback; no caller needs it to know which day is
    "today", because the loop day is already every caller's own argument.

    ``trades`` is the book's content, in ``active_trades`` insertion order and
    ``()`` before the first day, so no caller has to unwrap an optional.
    """

    date: str | None = None
    trades: tuple[TradeSnapshot, ...] = ()

    def holdings(self, ticker: str) -> tuple[Holding, ...]:
        """Every leg holding *ticker*, in book order (``()`` when flat).

        The enumeration is trades -> structures -> legs, i.e. the order
        ``active_trades`` was built in.  The walk accumulates instead of
        short-circuiting: a ticker held more than once -- by two structures or
        by two legs of one -- is returned in full, and choosing among the legs
        is the caller's policy.
        """
        held: list[Holding] = []
        for trade in self.trades:
            for structure in trade.structures:
                for leg in structure.legs:
                    if leg.ticker == ticker:
                        held.append(
                            Holding(
                                trade_id=trade.trade_id,
                                structure_id=structure.structure_id,
                                leg=leg,
                            )
                        )
        return tuple(held)

    def resolve_structure(
        self, structure_id: str
    ) -> tuple[str, StructureSnapshot] | None:
        """``(owner_trade_id, snapshot)`` for *structure_id*, else ``None``.

        The first match in book order wins.  Nothing else in the book is
        validated: a duplicate id across two trades resolves to the earlier
        trade instead of failing.  The engine cannot mint one -- ids are
        created once, in conversion, and a ``StructureSpec`` carries none --
        so this is a read policy, not a book-integrity check.
        """
        for trade in self.trades:
            for structure in trade.structures:
                if structure.structure_id == structure_id:
                    return trade.trade_id, structure
        return None
