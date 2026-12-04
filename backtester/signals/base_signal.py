"""The signal interface: strategies emit action groups, never orders."""

from __future__ import annotations

from abc import ABC, abstractmethod

from backtester.pipeline.action_group_log import ActionGroupLog
from backtester.pipeline.actions import ActionGroup
from backtester.pipeline.synthesis import SynthesisRule
from backtester.market.calendar_provider import CalendarProvider
from backtester.market.data_view import DataView
from backtester.market.identifiers import ClassTicker
from backtester.book.position_book import PositionBook


class BaseSignal(ABC):
    """Abstract strategy: one ``generate_action_groups`` call per loop day.

    A signal is stateless and order-unaware.  It reads market data only through
    the T-1-clamped :class:`DataView`, its emission history through the
    :class:`ActionGroupLog` and its positions through the
    :class:`PositionBook`; it returns :class:`ActionGroup` objects.  It must not
    build orders (the conversion stage does that) and must not set
    ``action_group_id`` / ``emission_date`` (the log stamps both at emission).

    A signal is calendar-aware **only for tradability**: it never rejects an
    order (the engine has no check stage), so it emits nothing at all on a day
    its instrument's market is closed.  Calendar access is optional: a signal
    constructed without a provider is calendar-blind, which is the honest
    default for a strategy that does not declare a market.

    There is no per-strategy identifier: the framework runs one signal per
    backtest, so identity is the signal instance itself.  Strategy tagging, when
    needed, is added at the §10 ingestion boundary (``StrategyRun``), not here.
    """

    #: Synthesis rules this strategy declares, in the order they should run —
    #: that order is the only ordering contract; there is no registry or
    #: canonical tuple.  An empty tuple (the default) means no mechanical
    #: synthesis.  A rule is a stateless ``SynthesisRule(name, fn)``: it
    #: declares the name its emissions are stamped with.  The engine reads this
    #: attribute directly, so a subclass that misspells an override keeps the
    #: empty default and runs no rules — declare it here.
    synthesis_rules: tuple[SynthesisRule, ...] = ()

    def __init__(
        self,
        *,
        calendar_provider: CalendarProvider | None = None,
    ) -> None:
        self._calendar = calendar_provider

    def is_tradable(
        self, date: str, class_tickers: list[ClassTicker]
    ) -> bool:
        """True iff every class ticker's calendar is open on ``date``.

        The tradable calendar is reference data, resolved per tradable product
        by ``CalendarProvider.is_instrument_tradable``.  A class ticker with
        no instrument reference row fails loudly (fail-closed).  With no
        provider the signal is calendar-blind and every date is tradable.
        """
        if self._calendar is None:
            return True
        for class_ticker in class_tickers:
            if not self._calendar.is_instrument_tradable(class_ticker, date):
                return False
        return True

    @abstractmethod
    def generate_action_groups(
        self,
        data_view: DataView,
        action_group_log: ActionGroupLog,
        position_book: PositionBook,
    ) -> list[ActionGroup]:
        ...
