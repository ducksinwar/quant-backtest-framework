import pandas as pd

from backtester.pipeline.actions import (
    Action,
    ActionGroup,
    ActionType,
    ContractSpec,
    LegSpec,
    PROVENANCE_SIGNAL,
    Side,
    StructureSpec,
    TradeSpec,
)
from backtester.market.identifiers import ClassTicker, Ticker
from backtester.signals.base_signal import BaseSignal


class SMACrossoverSignal(BaseSignal):
    """Long-only SMA crossover over a fixed ticker list (the reference example).

    Per ticker, evaluated independently: emit a ``NEW`` action group when the
    short SMA is above the long SMA and the strategy holds nothing, and an
    ``UNWIND`` action group for the held structure when it crosses back below.
    Nothing else is emitted -- the signal is stateless and derives "am I in this
    position?" from the T-1 position book it is handed.

    Entry sizing converts the target notional into **fractional** shares with
    ``notional / price``, where ``price`` is
    :meth:`~backtester.market.data_view.DataView.reference_price` -- the T-1 reference
    close (the most recent actual observation at or before the cutoff, from the
    masked series).  The observation date rides the new structure's
    ``reference_price_date`` via ``DataView.reference_price_date``.
    The signal holds **no market-data feed of its own**: every read goes through
    the ``DataView``.  The existing guards are preserved: a missing or
    non-positive price skips the entry, and a non-positive computed size skips
    it too (reachable only for a non-positive ``notional``).

    Calendar gating is signal-side: per ticker, the entry/unwind is skipped
    entirely unless :meth:`BaseSignal.is_tradable` says the market is open on
    the loop day.  There is no engine check stage to reject the order later,
    so emitting nothing is what keeps a closed day silent (``stderr == 0``).
    """

    def __init__(
        self,
        short_window: int,
        long_window: int,
        tickers: list[str],
        notional: float,
        *,
        calendar_provider=None,
    ):
        super().__init__(
            calendar_provider=calendar_provider,
        )
        self.short_window = short_window
        self.long_window = long_window
        self.tickers = tickers
        self.notional = notional

    def generate_action_groups(
        self, data_view, action_group_log, position_book
    ) -> list[ActionGroup]:
        """One action group per ticker that wants a change, in ticker order.

        ``action_group_log`` is the strategy's own emission history; this signal
        is stateless and does not read it, but the interface carries it for
        cooldown / duplicate-suppression rules.
        """
        groups: list[ActionGroup] = []
        for ticker in self.tickers:
            group = self._group_for_ticker(
                ticker, data_view, position_book
            )
            if group is not None:
                groups.append(group)
        return groups

    def _group_for_ticker(
        self, ticker: str, data_view, position_book
    ) -> ActionGroup | None:
        current_date = data_view.date
        if not self.is_tradable(current_date, [self._class_of(ticker)]):
            return None
        lookback = self.long_window + 100
        lookback_date = (
            pd.Timestamp(current_date) - pd.Timedelta(days=lookback)
        ).strftime("%Y-%m-%d")
        prev_date = (
            pd.Timestamp(current_date) - pd.Timedelta(days=1)
        ).strftime("%Y-%m-%d")

        series = data_view.get_series(ticker, lookback_date, prev_date)
        if series.empty:
            return None

        series = series.dropna()
        if len(series) < self.long_window:
            return None

        short_sma = series.rolling(window=self.short_window).mean()
        long_sma = series.rolling(window=self.long_window).mean()

        last_short = short_sma.iloc[-1]
        last_long = long_sma.iloc[-1]
        if pd.isna(last_short) or pd.isna(last_long):
            return None

        held = position_book.holdings(ticker)

        if last_short > last_long and not held:
            price = data_view.reference_price(ticker)
            if price is None or price <= 0:
                return None
            reference_price_date = data_view.reference_price_date(ticker)
            if reference_price_date is None:
                # No reference observation means no valid sizing; never emit
                # with a None reference_price_date as a substitute.
                return None
            shares = self.notional / price
            if shares <= 0:
                return None
            return ActionGroup(
                action_group_id=None,
                provenance=PROVENANCE_SIGNAL,
                actions=(
                    Action(
                        type=ActionType.NEW,
                        spec=TradeSpec(
                            structures=(
                                StructureSpec(
                                    legs=(
                                        LegSpec(
                                            contract_spec=self._long_spec(
                                                ticker
                                            ),
                                            side=Side.LONG,
                                            size=shares,
                                        ),
                                    ),
                                    reference_price_date=(
                                        reference_price_date
                                    ),
                                ),
                            ),
                            tags=(
                                f"short_ma:{last_short:.2f}",
                                f"long_ma:{last_long:.2f}",
                            ),
                        ),
                    ),
                ),
            )

        if last_short <= last_long and held:
            if len(held) != 1:
                raise RuntimeError(
                    f"ticker {ticker!r} has {len(held)} holdings in the T-1 "
                    f"position book; SMACrossoverSignal assumes one"
                )
            holding = held[0]
            # The holding carries both addresses; pass them explicitly so the
            # converter never has to resolve the trade from the book.
            return ActionGroup(
                action_group_id=None,
                provenance=PROVENANCE_SIGNAL,
                actions=(
                    Action(
                        type=ActionType.UNWIND,
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    ),
                ),
            )

        return None

    def _class_of(self, ticker: str) -> ClassTicker:
        """The configured symbol as a class ticker.

        The single point where class and instance are asserted to coincide:
        ``instruments.csv`` keys on the tradable product code, and for the
        spot instruments this signal trades the configured symbol *is* that
        code.  Futures break the coincidence and will resolve a tenor here.
        """
        return ClassTicker(ticker)

    def _long_spec(self, ticker: str) -> ContractSpec:
        """The spec a new long leg opens with."""
        return ContractSpec(
            class_ticker=self._class_of(ticker),
            ticker=Ticker(ticker),
        )
