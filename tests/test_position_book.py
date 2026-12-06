"""Split out of test_backtester.py; class bodies unchanged."""

import dataclasses
import types
import warnings
from pathlib import Path
from unittest.mock import MagicMock
import numpy as np
import pandas as pd
import pytest
import backtester.engine.backtester as engine_module
from backtester import (
    Action,
    ActionGroup,
    ActionGroupLog,
    ActionType,
    AggregationContext,
    AssetClassConfig,
    BacktestConfig,
    Backtester,
    BacktestResult,
    CalendarProvider,
    ClassTicker,
    Contract,
    ContractSpec,
    CsvBackend,
    DataFeed,
    EquityPriceProvider,
    EquityPricer,
    ExecutionBackend,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    LegSnapshot,
    LegSpec,
    LegState,
    Order,
    OrderGroup,
    OrderLeg,
    OrderMapping,
    OrderOutcome,
    OrderSide,
    PositionBook,
    PROVENANCE_SIGNAL,
    Side,
    StrategyStructure,
    StructureSnapshot,
    StructureSpec,
    Summary,
    SynthesisRule,
    Ticker,
    Trade,
    TradeSnapshot,
    TradeSpec,
)
from backtester.pipeline.execution import signed_order_quantity
from backtester.pipeline.execution_log import ExecutionGroupLog
from backtester.book.position_book import build_position_book
from backtester.engine.commit import (
    _build_structure_from_order,
    commit_order_group,
)
from backtester.engine.pnl import compute_daily_pnl
from backtester.engine.risk import compute_risk_measures
from backtester.pipeline.order_conversion import action_group_to_order_group
from backtester.signals.sma_crossover import SMACrossoverSignal
from support import MARKET_DATA_DIR, write_price_csv
from support import (
    _new_trade,
    _make_mock_signal,
    _bare_engine,
    _RiskPricer,
)


class TestSnapshots:
    def test_leg_snapshot_frozen(self):
        ls = LegSnapshot(
            contract=Contract(
                class_ticker=ClassTicker("SPY"),
                ticker=Ticker("SPY"),
                asset_class="equity",
            ),
            size=100.0, entry_price=450.0, current_price=455.0,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            ls.size = 200.0

    def test_position_book_builds_from_trades(self):
        leg = LegSnapshot(
            contract=Contract(
                class_ticker=ClassTicker("SPY"),
                ticker=Ticker("SPY"),
                asset_class="equity",
            ),
            size=100.0, entry_price=450.0, current_price=455.0,
        )
        structure = StructureSnapshot(legs=(leg,))
        trade = TradeSnapshot(trade_id="t1", structures=(structure,))
        book = PositionBook(date="2024-01-15", trades=(trade,))
        assert book.date == "2024-01-15"
        assert book.trades[0].trade_id == "t1"
        assert book.trades[0].structures[0].legs[0].ticker == "SPY"


def _state_leg(ticker="TEST", size=100.0, leg_id="L1", tags=None):
    return LegState(
        contract=Contract(
            class_ticker=ClassTicker(ticker),
            ticker=Ticker(ticker),
            asset_class="equity",
        ),
        leg_id=leg_id,
        current_size=size,
        entry_price=100.0,
        current_price=105.0,
        tags=tags,
    )


class TestSnapshotLifecycleAndTagBags:
    """The live tree carries dates and tags at all three levels."""

    def test_three_snapshot_levels_carry_entry_date_and_tags(self):
        bt = _bare_engine()
        structure = StrategyStructure(
            structure_id="S1",
            legs=[_state_leg(tags=["leg_a"])],
            tags=["struct_a"],
        )
        trade = Trade(trade_id="T1", tags=["trade_a"])
        trade.add_structure(structure, "2024-01-05")
        bt._active_trades = [trade]

        snap = build_position_book(bt.active_trades, "2024-01-05").trades[0]
        assert snap.entry_date == "2024-01-05"
        assert snap.tags == ("trade_a",)
        assert snap.structures[0].entry_date == "2024-01-05"
        assert snap.structures[0].tags == ("struct_a",)
        assert snap.structures[0].legs[0].tags == ("leg_a",)

    def test_snapshot_drops_a_structure_that_has_fully_closed(self):
        bt = _bare_engine()
        closed = StrategyStructure(
            structure_id="S_CLOSED",
            legs=[_state_leg(tags=["old_leg"])],
            tags=["old"],
        )
        live = StrategyStructure(
            structure_id="S_LIVE",
            legs=[_state_leg("QQQ", leg_id="L2", tags=["new_leg"])],
            tags=["new"],
        )
        trade = Trade(trade_id="T1")
        trade.add_structure(closed, "2024-01-02")
        trade.add_structure(live, "2024-01-03")
        trade.apply_deltas(
            closed, "2024-01-04", ((-100.0, closed.legs[0].current_price),)
        )

        assert [s.structure_id for s in trade.active_structures] == ["S_LIVE"]
        assert [s.structure_id for s in trade.structure_history] == [
            "S_CLOSED", "S_LIVE",
        ]
        assert [leg.current_size for leg in closed.legs] == [0.0]

        bt._active_trades = [trade]

        live_only = build_position_book(bt.active_trades, "2024-01-04").trades[0]
        assert [s.structure_id for s in live_only.structures] == ["S_LIVE"]

    def test_snapshot_preserves_duplicate_leg_tags(self):
        bt = _bare_engine()
        structure = StrategyStructure(
            structure_id="S1", legs=[_state_leg(tags=["dup", "dup"])]
        )
        trade = Trade(trade_id="T1")
        trade.add_structure(structure, "2024-01-05")
        bt._active_trades = [trade]

        snap = build_position_book(bt.active_trades, "2024-01-05").trades[0]
        assert snap.structures[0].legs[0].tags == ("dup", "dup")

    def test_missing_entry_date_is_none_never_empty_string(self):
        bt = _bare_engine()
        trade = Trade(trade_id="T1")  # no structure yet: entry_date is None
        bt._active_trades = [trade]

        snap = build_position_book(bt.active_trades, "2024-01-05").trades[0]
        assert snap.entry_date is None
        assert snap.entry_date != ""


class TestBacktesterPositionBook:
    """The T-1 position book is always built and passed; no flag gates it."""

    def _run(self, simple_csv, signal, start="2024-01-02", end="2024-01-05"):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        bt_config = BacktestConfig(
            signal=signal,
            start_date=start,
            end_date=end,
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        return Backtester(bt_config).run()

    def test_book_and_log_are_always_passed(self, simple_csv):
        captured = []

        def capture(data_view, action_group_log, position_book):
            captured.append((data_view, action_group_log, position_book))
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = capture
        self._run(simple_csv, signal)

        assert len(captured) == 4  # 2024-01-02 .. 2024-01-05
        for data_view, action_group_log, position_book in captured:
            assert data_view.cutoff < data_view.date
            assert isinstance(position_book, PositionBook)
            assert isinstance(action_group_log, ActionGroupLog)

    def test_book_holds_the_open_position_from_the_next_day(self, simple_csv):
        captured = []

        def capture(data_view, action_group_log, position_book):
            captured.append((data_view.date, position_book))
            if data_view.date == "2024-01-02":
                return [
                    _new_trade("TEST", 100)
                ]
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = capture
        self._run(simple_csv, signal)

        books = dict(captured)
        assert books["2024-01-02"].trades == ()  # nothing held yet
        book = books["2024-01-03"]
        holding = book.holdings("TEST")[0]
        assert holding is not None
        assert holding.leg.size == 100.0
        assert holding.structure_id
        assert (
            book.resolve_structure(holding.structure_id)[0]
            == holding.trade_id
        )

    def test_action_group_log_grows_across_the_run(self, simple_csv):
        seen_lengths = []

        def capture(data_view, action_group_log, position_book):
            seen_lengths.append(len(action_group_log))
            if data_view.date == "2024-01-02":
                return [
                    _new_trade("TEST", 100)
                ]
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = capture
        self._run(simple_csv, signal)

        # The live log: empty before the first emission and one record
        # richer from the next day on.
        assert seen_lengths == [0, 1, 1, 1]


class TestBacktesterSnapshotSemantics:
    def test_snapshot_contains_t_minus_1_prices(self, simple_csv):
        """Verify that snapshots built BEFORE PnL contain T-1 close prices."""
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        captured_states = []
        call_count = [0]

        def step_side_effect(data_view, action_group_log=None, position_book=None):
            if position_book.trades:
                captured_states.append((data_view.date, position_book))
            call_count[0] += 1
            if call_count[0] == 1:
                return [
                    _new_trade("TEST", 100)
                ]
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = step_side_effect

        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        bt.run()

        assert len(captured_states) >= 2

        # First snapshot: on or after entry date, should see position
        found_position = False
        for date_str, book in captured_states:
            if book.trades:
                trade = book.trades[0]
                if trade.structures:
                    leg = trade.structures[0].legs[0]
                    found_position = True
                    assert leg.ticker == "TEST"
                    assert leg.size == 100.0
                    # On entry day (2024-01-02), the snapshot for that day
                    # is built BEFORE PnL, so current_price should be the
                    # entry price (100.0), not the next day's close.
                    if date_str == "2024-01-03" or date_str == "2024-01-02":
                        assert leg.current_price == 100.0, (
                            f"Snapshot on {date_str} should show T-1 close "
                            f"(100.0), got {leg.current_price}"
                        )
        assert found_position, "The book should contain the opened position"


class TestSnapshotRiskMeasures:
    """``LegSnapshot.risk_measures`` carries the leg's computed risk (2.4).

    The engine always computed the measures into ``LegState.risk_measures``;
    the snapshot used to hardcode ``{}``, so a signal could never see them.
    """

    def _run(self, simple_csv, pricer, signal):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        config = AssetClassConfig(pricer=pricer, risk_measures=["delta"])
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        bt.run()
        return bt

    @staticmethod
    def _orders():
        return {"2024-01-02": [_new_trade("TEST", 100)]}

    def test_signal_sees_risk_measures_in_the_book(self, simple_csv):
        captured = {}

        def capture(data_view, action_group_log, position_book):
            captured[data_view.date] = position_book
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = capture
        self._run(simple_csv, _RiskPricer(), signal)

        holding = captured["2024-01-03"].holdings("TEST")[0]
        assert holding is not None
        assert holding.leg.risk_measures == {"delta": 50.0}

    def test_build_position_book_copies_the_latest_values(self, simple_csv):
        bt = self._run(
            simple_csv,
            _RiskPricer(),
            _make_mock_signal(orders_lookup=self._orders()),
        )
        book = build_position_book(bt.active_trades, "2024-01-05")
        leg = book.trades[0].structures[0].legs[0]
        assert leg.risk_measures == {"delta": 50.0}

        leg_state = bt.active_trades[0].active_structures[0].legs[0]
        assert leg_state.risk_measures["delta"] == pytest.approx([50.0] * 4)
        # A fresh dict: mutating the snapshot must not touch the series.
        leg.risk_measures["delta"] = 0.0
        assert leg_state.risk_measures["delta"][-1] == pytest.approx(50.0)

    def test_missing_latest_value_is_omitted(self, simple_csv):
        bt = self._run(
            simple_csv,
            _RiskPricer(gappy=True),
            _make_mock_signal(orders_lookup=self._orders()),
        )
        leg_state = bt.active_trades[0].active_structures[0].legs[0]
        assert np.isnan(leg_state.risk_measures["delta"][-1])

        book = build_position_book(bt.active_trades, "2024-01-05")
        leg = book.trades[0].structures[0].legs[0]
        assert leg.risk_measures == {}
