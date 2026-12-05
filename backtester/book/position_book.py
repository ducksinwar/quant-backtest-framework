"""The T-1 read model: one immutable book of active positions.

:class:`PositionBook` is the only thing a signal or the converter reads to
answer *what do I hold right now*.  It carries the loop day that built it and
the live tree -- ``TradeSnapshot`` -> ``StructureSnapshot`` -> ``LegSnapshot``,
rebuilt from ``active_trades`` every day -- so a structure that has closed is
absent by construction.  History lives on the action log
(:class:`~backtester.pipeline.action_group_log.ActionGroupLog`), whose records
carry the trade and structure ids every commit produced.  The book is
read-only and holds no live ``Trade`` / ``LegState`` references: a signal can
inspect its positions but cannot corrupt engine state through them.  Two
lookups cover every reader: ``holdings`` enumerates the legs holding a ticker,
``resolve_structure`` maps a structure id to its owning trade, and both walk
the same tree in book order.  The converter reads the signed
``LegSnapshot.size`` of a structure's anchor leg (``legs[0]``) for its
partial-modification bounds.

``build_position_book`` is the projection itself: one walk of the live tree,
beside the type it builds.
"""

import math
from dataclasses import dataclass, field

from backtester.book.leg_state import LegState
from backtester.book.trade import Trade
from backtester.market.contract import Contract


@dataclass(frozen=True, kw_only=True)
class LegSnapshot:
    """One leg as the T-1 book shows it.

    ``kw_only=True`` for two reasons: it matches :class:`Contract`, and it makes
    a field insertion or removal invisible to callers -- a positional ninth
    argument could otherwise bind to a different field than intended, silently,
    because dataclasses do not type-check arguments.

    ``contract`` is the leg's resolved identity and its only copy: ``ticker``
    and ``asset_class`` are read-only views of it, so no two fields can
    disagree.
    """

    contract: Contract
    size: float
    entry_price: float
    current_price: float
    leg_id: str = ""
    risk_measures: dict = field(default_factory=dict)
    #: A copy of the leg's daily P&L series, taken when the book is built.  Kept
    #: because the snapshot is the signal-facing read model and a trailing-stop
    #: rule needs the series; appending to the live leg afterwards must not
    #: change it.
    daily_total_pnl: tuple[float, ...] = ()
    #: Scaffolding for P&L decomposition (design_notes §3.12), the same
    #: convention as ``AssetClassConfig.pnl_calculator``: the engine leaves it
    #: empty.
    component_pnls: dict = field(default_factory=dict)
    #: Operational labels copied verbatim from ``LegState.tags``, duplicates
    #: included: this is live state, not a deduped analysis bag.
    tags: tuple[str, ...] = ()

    @property
    def ticker(self) -> str:
        """The instrument symbol, from ``contract`` -- the only copy of identity."""
        return self.contract.ticker.value

    @property
    def asset_class(self) -> str:
        return self.contract.asset_class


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


def build_position_book(active_trades: list[Trade], date: str) -> PositionBook:
    """The book at *date*: one snapshot per active trade."""
    trade_snapshots = []
    for trade in active_trades:
        structure_snapshots = []
        for structure in trade.active_structures:
            leg_snapshots = []
            for leg_state in structure.legs:
                leg_snap = LegSnapshot(
                    size=leg_state.current_size,
                    entry_price=leg_state.entry_price,
                    current_price=leg_state.current_price,
                    leg_id=leg_state.leg_id,
                    risk_measures=_snapshot_risk_measures(leg_state),
                    contract=leg_state.contract,
                    daily_total_pnl=tuple(leg_state.daily_total_pnl),
                    tags=_tag_tuple(leg_state.tags),
                )
                leg_snapshots.append(leg_snap)
            structure_snapshots.append(
                StructureSnapshot(
                    legs=tuple(leg_snapshots),
                    structure_id=structure.structure_id,
                    entry_date=structure.entry_date,
                    tags=_tag_tuple(structure.tags),
                )
            )
        trade_snapshots.append(
            TradeSnapshot(
                trade_id=trade.trade_id,
                structures=tuple(structure_snapshots),
                entry_date=trade.entry_date,
                tags=_tag_tuple(trade.tags),
            )
        )

    return PositionBook(date=date, trades=tuple(trade_snapshots))


def _snapshot_risk_measures(leg_state: LegState) -> dict[str, float]:
    """The leg's risk measures as of the snapshot date, one scalar each.

    ``LegState.risk_measures`` holds a per-measure time series aligned to
    the daily P&L series, and ``compute_risk_measures`` has already
    appended this date's value, so the last element is the one the snapshot
    carries.  Each stored value is position-level risk (money), not a
    per-unit greek.  A fresh dict is built (never the mutable series), and a
    measure whose latest value is missing (``NaN``) is omitted rather than
    handing the signal a ``NaN``.
    """
    measures: dict[str, float] = {}
    for name, series in leg_state.risk_measures.items():
        if not series:
            continue
        value = series[-1]
        if value is None or math.isnan(value):
            continue
        measures[name] = value
    return measures


def _tag_tuple(value) -> tuple[str, ...]:
    """Normalise a live tag list to a tuple; ``None`` becomes ``()``.

    Normalisation only: duplicates are preserved, so a snapshot's tags are
    exactly the tags the ``Trade`` / ``StrategyStructure`` / ``LegState``
    holds.  Dedupe must not be folded in here -- it would make
    ``LegSnapshot.tags`` disagree with ``LegState.tags``.
    """
    return tuple(value or ())
