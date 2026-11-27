"""SMACrossoverSignal emits action groups; BaseSignal carries no strategy id."""

from unittest.mock import MagicMock

import pandas as pd
import pytest

from backtester.action_group_log import ActionGroupLog
from backtester.actions import ActionGroup, ActionType, PROVENANCE_SIGNAL, Side
from backtester.data_view import DataView
from backtester.identifiers import ClassTicker, Ticker
from backtester.position_book import (
    LegSnapshot,
    PositionBook,
    StructureSnapshot,
    TradeSnapshot,
)
from backtester.signals.base_signal import BaseSignal
from backtester.signals.sma_crossover import SMACrossoverSignal


def _position_book(ticker="SPY", trade_id="trade_1", structure_id="S1", size=100.0):
    leg = LegSnapshot(
        ticker=ticker,
        asset_class="equity",
        size=size,
        entry_price=450.0,
        current_price=455.0,
        leg_id="L1",
    )
    structure = StructureSnapshot(legs=(leg,), structure_id=structure_id)
    trade = TradeSnapshot(trade_id=trade_id, structures=(structure,))
    return PositionBook(date="2024-06-14", trades=(trade,))


class TestBaseSignal:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            BaseSignal()

    def test_cannot_instantiate_partial(self):
        class PartialSignal(BaseSignal):
            pass

        with pytest.raises(TypeError):
            PartialSignal()

    def test_identity_is_the_instance(self):
        class MySignal(BaseSignal):
            def generate_action_groups(
                self, data_view, action_group_log, position_book
            ):
                return []

        assert MySignal() is not MySignal()
        assert set(vars(MySignal())) == {"_calendar"}

    def test_the_signal_interface_is_generate_action_groups(self):
        assert hasattr(BaseSignal, "generate_action_groups")
        assert getattr(
            BaseSignal.generate_action_groups, "__isabstractmethod__", False
        )


class _StubCalendar:
    """``is_instrument_tradable`` over an explicit ``(ticker, date)`` set.

    The set is declared with plain symbols and normalized to class tickers at
    this boundary, so the cases read as the market names they constrain.
    """

    def __init__(self, closed=()):
        self.closed = {(ClassTicker(ticker), date) for ticker, date in closed}

    def is_instrument_tradable(self, class_ticker, date):
        return (class_ticker, date) not in self.closed


class _RaisingCalendar:
    """Stands in for a provider whose reference row is missing (fail-loud)."""

    def is_instrument_tradable(self, class_ticker, date):
        raise FileNotFoundError(
            f"No instrument reference row: {class_ticker.value!r}"
        )


class _TradableSignal(BaseSignal):
    def generate_action_groups(self, data_view, action_group_log, position_book):
        return []


class TestIsTradable:
    def test_is_calendar_blind_without_a_provider(self):
        signal = _TradableSignal()
        assert signal.is_tradable("2024-06-15", [ClassTicker("SPY")]) is True

    def test_open_day_is_tradable(self):
        signal = _TradableSignal(calendar_provider=_StubCalendar())
        assert signal.is_tradable("2024-06-14", [ClassTicker("SPY")]) is True

    def test_closed_day_is_not_tradable(self):
        signal = _TradableSignal(
            calendar_provider=_StubCalendar({("SPY", "2024-06-14")})
        )
        assert signal.is_tradable("2024-06-14", [ClassTicker("SPY")]) is False

    def test_every_ticker_must_be_open(self):
        signal = _TradableSignal(
            calendar_provider=_StubCalendar({("2800.HK", "2024-06-14")})
        )
        assert signal.is_tradable(
            "2024-06-14", [ClassTicker("SPY"), ClassTicker("2800.HK")]
        ) is False

    def test_missing_reference_row_fails_loud(self):
        signal = _TradableSignal(calendar_provider=_RaisingCalendar())
        with pytest.raises(FileNotFoundError):
            signal.is_tradable("2024-06-14", [ClassTicker("QQQ")])

    def test_calendar_blind_branch_is_preserved(self):
        signal = _TradableSignal()
        assert signal.is_tradable(
            "2024-06-15", [ClassTicker("SPY"), ClassTicker("QQQ")]
        ) is True


class TestSMACrossoverSignal:
    @pytest.fixture
    def feed(self):
        return MagicMock()

    @pytest.fixture
    def signal(self):
        return SMACrossoverSignal(
            short_window=5,
            long_window=20,
            tickers=["SPY"],
            notional=100_000.0,
        )

    @pytest.fixture
    def action_group_log(self):
        return ActionGroupLog()

    @pytest.fixture
    def flat_book(self):
        return PositionBook()

    def make_price_series(self, prices, end_date="2024-06-14"):
        dates = pd.date_range(end=end_date, periods=len(prices), freq="B")
        dates_str = [d.strftime("%Y-%m-%d") for d in dates]
        return pd.Series(prices, index=dates_str)

    def rising_series(self):
        """A series whose short SMA ends above its long SMA."""
        combined = [min(s, l) for s, l in zip(range(100, 130), range(90, 120))]
        combined[-10:] = [500] * 10
        combined[-6:] = [600] * 6
        return self.make_price_series(combined)

    def falling_series(self):
        """A series whose short SMA ends below its long SMA."""
        return self.make_price_series([500] * 30 + [100] * 30)

    def make_view(self, feed, series, price_series=None, date="2024-06-15"):
        """Alpha reads a bounded ``get_series`` window; sizing reads the feed's
        point lookup, so no dense series is built for the reference price."""
        if price_series is None:
            price_series = series
        feed.get_series.side_effect = (
            lambda dataset, start, end, ticker=None, **p: series
        )

        def latest(dataset, cutoff, ticker, **params):
            sliced = price_series.loc[:cutoff].dropna()
            if sliced.empty:
                return None, None
            return float(sliced.iloc[-1]), str(sliced.index[-1])

        feed.get_latest_observation.side_effect = latest
        return DataView(feed, date=date, cutoff="2024-06-14")

    def test_signal_holds_no_market_data_feed(self, signal):
        """Ruling: the feed lives in the view, not in the signal."""
        for name in ("_data_feed", "data_feed"):
            assert not hasattr(signal, name)

    def test_new_group_when_short_above_long_and_flat(
        self, signal, feed, action_group_log, flat_book
    ):
        view = self.make_view(feed, self.rising_series())

        groups = signal.generate_action_groups(
            view, action_group_log, flat_book
        )

        assert len(groups) == 1
        group = groups[0]
        assert isinstance(group, ActionGroup)
        assert group.provenance == PROVENANCE_SIGNAL
        # Signals own neither identifier; the loop stamps both at emission.
        assert group.action_group_id is None
        assert group.emission_date is None

        action = group.actions[0]
        assert action.type is ActionType.NEW
        assert action.trade_id is None
        assert action.structure_id is None

        structure = action.spec.structures[0]
        leg = structure.legs[0]
        assert leg.contract_spec.ticker == Ticker("SPY")
        assert leg.contract_spec.asset_class is None
        assert leg.contract_spec.currency is None
        assert leg.side is Side.LONG
        last = self.rising_series().dropna().iloc[-1]
        assert leg.size == 100_000.0 / last
        assert (
            structure.reference_price_date
            == self.rising_series().index[-1]
        )

    def test_entry_tags_ride_the_trade_spec(
        self, signal, feed, action_group_log, flat_book
    ):
        series = self.rising_series()
        view = self.make_view(feed, series)

        group = signal.generate_action_groups(
            view, action_group_log, flat_book
        )[0]

        clean = series.dropna()
        short_sma = clean.rolling(window=5).mean().iloc[-1]
        long_sma = clean.rolling(window=20).mean().iloc[-1]
        assert group.actions[0].spec.tags == (
            f"short_ma:{short_sma:.2f}",
            f"long_ma:{long_sma:.2f}",
        )

    def test_alpha_series_comes_through_the_data_view(
        self, signal, feed, action_group_log, flat_book
    ):
        view = self.make_view(feed, self.rising_series())

        signal.generate_action_groups(view, action_group_log, flat_book)

        # The first read is the alpha lookback; sizing resolves through the
        # feed's point lookup, not a series read.
        args = feed.get_series.call_args_list[0].args
        expected_start = (
            pd.Timestamp("2024-06-15") - pd.Timedelta(days=120)
        ).strftime("%Y-%m-%d")
        assert args == ("eod_prices", expected_start, "2024-06-14", "SPY")

    def test_entry_size_uses_the_t_minus_1_reference_price(
        self, signal, feed, action_group_log, flat_book
    ):
        """Sizing is fractional and reads the T-1 reference close."""
        series = self.rising_series()
        priced = self.make_price_series([100.0] * 29 + [250.0])
        view = self.make_view(feed, series, price_series=priced)

        group = signal.generate_action_groups(
            view, action_group_log, flat_book
        )[0]

        assert group.actions[0].spec.structures[0].legs[0].size == 400.0
        assert (
            group.actions[0].spec.structures[0].reference_price_date
            == priced.index[-1]
        )
        feed.get_latest_observation.assert_called_with(
            "eod_prices", "2024-06-14", "SPY"
        )

    def _gated_signal(self, closed):
        return SMACrossoverSignal(
            short_window=5,
            long_window=20,
            tickers=["SPY"],
            notional=100_000.0,
            calendar_provider=_StubCalendar(closed),
        )

    def test_no_emission_on_a_closed_market_day(
        self, feed, action_group_log, flat_book
    ):
        signal = self._gated_signal({("SPY", "2024-06-15")})
        view = self.make_view(feed, self.rising_series())

        assert signal.generate_action_groups(
            view, action_group_log, flat_book
        ) == []
        feed.get_series.assert_not_called()
        feed.get_latest_observation.assert_not_called()

    def test_an_unwind_is_suppressed_on_a_closed_market_day(
        self, feed, action_group_log
    ):
        signal = self._gated_signal({("SPY", "2024-06-15")})
        view = self.make_view(feed, self.falling_series())

        assert signal.generate_action_groups(
            view, action_group_log, _position_book()
        ) == []

    def test_an_open_market_day_emits_as_usual(
        self, feed, action_group_log, flat_book
    ):
        signal = self._gated_signal(set())
        view = self.make_view(feed, self.rising_series())

        assert len(
            signal.generate_action_groups(view, action_group_log, flat_book)
        ) == 1

    def test_no_entry_when_the_price_is_missing(
        self, signal, feed, action_group_log, flat_book
    ):
        series = self.rising_series()
        no_price = pd.Series(
            [float("nan")] * 5, index=series.index[-5:]
        )
        view = self.make_view(feed, series, price_series=no_price)

        assert signal.generate_action_groups(
            view, action_group_log, flat_book
        ) == []

    def test_unwind_group_carries_no_structure(
        self, signal, feed, action_group_log
    ):
        view = self.make_view(feed, self.falling_series())
        group = signal.generate_action_groups(
            view, action_group_log, _position_book()
        )[0]
        assert group.actions[0].spec is None

    def test_unwind_group_when_short_below_long_and_in_position(
        self, signal, feed, action_group_log
    ):
        view = self.make_view(feed, self.falling_series())

        groups = signal.generate_action_groups(
            view, action_group_log, _position_book()
        )

        assert len(groups) == 1
        action = groups[0].actions[0]
        assert action.type is ActionType.UNWIND
        assert action.structure_id == "S1"
        assert action.spec is None
        assert action.size is None
        # The holding supplies both addresses; the signal passes them through.
        assert action.trade_id == "trade_1"

    def test_unwind_group_addresses_the_held_short_structure(
        self, signal, feed, action_group_log
    ):
        view = self.make_view(feed, self.falling_series())

        group = signal.generate_action_groups(
            view, action_group_log, _position_book(size=-100.0)
        )[0]

        assert group.actions[0].type is ActionType.UNWIND
        assert group.actions[0].structure_id == "S1"

    def test_a_ticker_held_twice_makes_the_exit_raise(
        self, signal, feed, action_group_log
    ):
        """The signal's premise is one holding per ticker; two is a bug."""
        first = _position_book(trade_id="trade_1", structure_id="S1")
        second = _position_book(trade_id="trade_2", structure_id="S2")
        book = PositionBook(
            date="2024-06-14",
            trades=first.trades + second.trades,
        )
        view = self.make_view(feed, self.falling_series())

        with pytest.raises(RuntimeError, match=r"'SPY' has 2 holdings"):
            signal.generate_action_groups(view, action_group_log, book)

    def test_no_group_when_above_and_in_position(
        self, signal, feed, action_group_log
    ):
        view = self.make_view(feed, self.make_price_series(list(range(100, 160))))

        assert signal.generate_action_groups(
            view, action_group_log, _position_book()
        ) == []

    def test_no_group_when_below_and_flat(
        self, signal, feed, action_group_log, flat_book
    ):
        view = self.make_view(
            feed, self.make_price_series(list(range(159, 99, -1)))
        )

        assert signal.generate_action_groups(
            view, action_group_log, flat_book
        ) == []

    def test_no_group_on_an_empty_series(
        self, signal, feed, action_group_log, flat_book
    ):
        view = self.make_view(feed, pd.Series([], dtype=float))

        assert signal.generate_action_groups(
            view, action_group_log, flat_book
        ) == []

    def test_no_group_when_there_are_too_few_points(
        self, signal, feed, action_group_log, flat_book
    ):
        view = self.make_view(feed, self.make_price_series([450.0] * 10))

        assert signal.generate_action_groups(
            view, action_group_log, flat_book
        ) == []

    def test_no_group_for_a_different_ticker(
        self, signal, feed, action_group_log
    ):
        view = self.make_view(feed, self.falling_series())

        book = _position_book(ticker="AAPL")

        assert signal.generate_action_groups(
            view, action_group_log, book
        ) == []

    def test_one_group_per_ticker_in_ticker_order(
        self, feed, action_group_log, flat_book
    ):
        signal = SMACrossoverSignal(
            short_window=5,
            long_window=20,
            tickers=["SPY", "QQQ"],
            notional=100_000.0,
        )
        view = self.make_view(feed, self.rising_series())

        groups = signal.generate_action_groups(
            view, action_group_log, flat_book
        )

        assert [
            g.actions[0].spec.structures[0].legs[0].contract_spec.ticker.value
            for g in groups
        ] == ["SPY", "QQQ"]

    def test_signal_returns_action_groups_never_target_trade_dicts(
        self, signal, feed, action_group_log, flat_book
    ):
        view = self.make_view(feed, self.rising_series())

        groups = signal.generate_action_groups(
            view, action_group_log, flat_book
        )

        assert all(isinstance(g, ActionGroup) for g in groups)
        assert not any(isinstance(g, dict) for g in groups)
