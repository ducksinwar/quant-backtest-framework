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

#: Committed fixtures (the example's dataset).
MARKET_DATA_DIR = Path(__file__).resolve().parents[1] / "market_data"


def _group(action):
    return ActionGroup(
        action_group_id=None,
        actions=(action,),
    )


def _group_of(*actions):
    return ActionGroup(
        action_group_id=None,
        actions=tuple(actions),
    )


def _new_trade(ticker, size, *, asset_class="equity", multiplier=None,
               tags=(), trade_id=None, structure_id="S1"):
    """A NEW action: open a trade, or extend one when ``trade_id`` is set."""
    spec_kwargs = {"asset_class": asset_class}
    if multiplier is not None:
        spec_kwargs["multiplier"] = multiplier
    if trade_id is not None and structure_id is not None:
        action = Action(
            type=ActionType.NEW,
            trade_id=trade_id,
            structure_id=structure_id,
            size=size,
        )
        return _group(action)
    structure = StructureSpec(
        legs=(
            LegSpec(
                ContractSpec(
                    class_ticker=ClassTicker(ticker),
                    ticker=Ticker(ticker),
                    **spec_kwargs,
                ),
                Side.LONG if size >= 0 else Side.SHORT,
                abs(size),
            ),
        ),
        tags=tuple(tags),
    )
    if trade_id is None:
        action = Action(
            type=ActionType.NEW,
            spec=TradeSpec(structures=(structure,), tags=tuple(tags)),
        )
    else:
        action = Action(
            type=ActionType.NEW, spec=structure, trade_id=trade_id
        )
    return _group(action)


def _unwind(trade_id=None, structure_id=None, size=None):
    return _group(
        Action(
            type=ActionType.UNWIND,
            trade_id=trade_id,
            structure_id=structure_id,
            size=size,
        )
    )


def _make_mock_signal(orders_lookup=None):
    """Create a mock signal that returns pre-programmed action groups per date.

    The lookup values are already ActionGroups built by ``_new_trade`` /
    ``_unwind``.  The interface is
    ``generate_action_groups(data_view, action_group_log, position_book)``:
    the lookup is keyed by ``data_view.date`` (the loop day) and the T-1
    position book carries the snapshot the loop builds.

    ``synthesis_rules`` is declared explicitly: the engine reads it directly,
    so a mock without it hands a child mock to ``Synthesis(...)``.
    """
    mock = MagicMock()

    def generate_action_groups(data_view, action_group_log=None, position_book=None):
        groups = (orders_lookup or {}).get(data_view.date, [])
        return list(groups)

    mock.generate_action_groups.side_effect = generate_action_groups
    mock.synthesis_rules = ()
    return mock


def _make_csv(tmp_path, rows):
    """Write a tiny CSV for testing and return path."""
    csv_path = tmp_path / "TEST_eod.csv"
    csv_path.write_text("date,close\n" + "\n".join(f"{d},{p}" for d, p in rows))
    return str(tmp_path)


#: Holiday fixture content for the ``simple_csv`` temp base_dir.  The price CSV
#: and its ``holidays/`` subdir must now live in the *same* base_dir, because the
#: backend owns both path conventions.
_US_HOLIDAY_CSV = "date\n2024-01-04\n2024-02-02\n"
_UK_HOLIDAY_CSV = "date\n2024-01-05\n2024-01-06\n"


#: Reference data for the ``simple_csv`` temp base_dir.  ``TEST`` is the plain
#: instrument; ``TESTY`` is a second *ticker on TEST's underlying*, which is the
#: only legal way to build a multi-leg structure (the four identity fields must
#: match); ``TESTX`` carries a 50x multiplier so multiplier P&L is still
#: exercised under reference authority; ``TESTFX`` has an (equity, option) row
#: with no matching config entry; ``X`` backs the missing-price test.
_INSTRUMENTS_CSV = (
    "class_ticker,underlying,asset_class,instrument,currency,"
    "multiplier,tradable_calendar\n"
    "TEST,TEST,equity,spot,USD,1.0,US\n"
    "TESTY,TEST,equity,spot,USD,1.0,US\n"
    "TESTX,TESTX,equity,spot,USD,50.0,US\n"
    "TESTFX,TESTFX,equity,option,USD,1.0,US\n"
    "X,X,equity,spot,USD,1.0,US\n"
)
_SERIES_META_CSV = (
    "ticker,calendar\n"
    "TEST,US\n"
    "TESTY,US\n"
    "TESTX,US\n"
    "TESTFX,US\n"
    "X,US\n"
)


@pytest.fixture
def simple_csv(tmp_path):
    base = _make_csv(tmp_path, [
        ("2024-01-02", 100.0),
        ("2024-01-03", 101.0),
        ("2024-01-04", 102.0),
        ("2024-01-05", 103.0),
        ("2024-01-08", 104.0),
        ("2024-01-09", 105.0),
    ])
    (tmp_path / "TESTX_eod.csv").write_text(
        "date,close\n"
        "2024-01-02,100.0\n"
        "2024-01-03,101.0\n"
        "2024-01-04,102.0\n"
        "2024-01-05,103.0\n"
        "2024-01-08,104.0\n"
        "2024-01-09,105.0\n"
    )
    (tmp_path / "TESTY_eod.csv").write_text(
        "date,close\n"
        "2024-01-02,100.0\n"
        "2024-01-03,101.0\n"
        "2024-01-04,102.0\n"
        "2024-01-05,103.0\n"
        "2024-01-08,104.0\n"
        "2024-01-09,105.0\n"
    )
    (tmp_path / "instruments.csv").write_text(_INSTRUMENTS_CSV)
    (tmp_path / "series_meta.csv").write_text(_SERIES_META_CSV)
    # Deliberate duplication of tests/test_data/holidays/: the calendar
    # integration tests need a *controlled* price CSV (ticker TEST) with
    # engineered absent dates (2024-01-10/11), and tests/test_data/ has no
    # TEST_eod.csv -- only SPY_eod.csv, whose complete coverage would defeat
    # the gap assertions.  Committing a controlled TEST_eod.csv and retiring
    # simple_csv is a separate, deferred cleanup.
    holidays_dir = tmp_path / "holidays"
    holidays_dir.mkdir()
    (holidays_dir / "US.csv").write_text(_US_HOLIDAY_CSV)
    (holidays_dir / "UK.csv").write_text(_UK_HOLIDAY_CSV)
    return base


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


def _bare_engine() -> Backtester:
    """An engine with no run state; the snapshot builder reads no config."""
    return Backtester(
        BacktestConfig(
            signal=None,
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={},
            calendar_provider=None,
        )
    )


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


class TestBacktesterBasic:
    def test_backtester_opens_and_closes_trade(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)

        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
            "2024-01-05": [
                _unwind()
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)

        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )

        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)

        assert len(history) == 1
        trade = history[0]
        assert trade.entry_date == "2024-01-02"
        assert trade.exit_date is not None
        assert len(trade.structure_history) == 1

    def test_trade_history_returned(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        signal = _make_mock_signal(orders_lookup={})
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
        result = bt.run()
        history = list(result.trade_history)
        assert history == []

    def test_entry_and_exit_dates_set(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-03": [
                _new_trade("TEST", 100)
            ],
            "2024-01-08": [
                _unwind()
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)

        assert len(history) == 1
        trade = history[0]
        assert trade.entry_date == "2024-01-03"
        assert trade.exit_date == "2024-01-08"


class TestBacktesterPnl:
    def test_pnl_accumulation(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)

        trade = history[0]
        leg = trade.structure_history[0].legs[0]
        assert len(leg.daily_total_pnl) > 0
        assert leg.current_price == 105.0
        assert leg.entry_price == 100.0

    def test_pnl_with_multiplier(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TESTX", 10)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)

        trade = history[0]
        leg = trade.structure_history[0].legs[0]
        assert leg.contract.multiplier == 50.0
        assert len(leg.daily_total_pnl) > 0

    def test_pnl_nan_on_missing_price(self, simple_csv):
        """A genuine data gap on a trading day still produces NaN."""
        data_feed = DataFeed(CsvBackend(base_dir=simple_csv))

        class GappyProvider:
            def get_price(self, ticker, date):
                if date == "2024-02-02":
                    return None
                return {"2024-02-01": 100.0, "2024-02-02": 101.0, "2024-02-05": 103.0}.get(date)

        pricer = EquityPricer(GappyProvider())
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        signal = _make_mock_signal(
            orders_lookup={
                "2024-02-01": [
                    _new_trade("X", 100)
                ],
            },
        )

        # simulation_calendar_codes=None declares "no holiday calendars", so
        # 2024-02-02 -- a Friday on which the provider has no price -- is a
        # simulated day and exercises the genuine missing-price path.  This
        # test is about the missing-price path, not calendars.  The feed is
        # supplied only for the instrument reference lookup at conversion; the
        # pricer reads its own (gappy) provider.
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-02-01",
            end_date="2024-02-05",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)

        leg = history[0].structure_history[0].legs[0]
        assert len(leg.daily_total_pnl) >= 2
        assert any(np.isnan(x) for x in leg.daily_total_pnl)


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


class TestBacktesterUnknownInstrument:
    def test_raises_on_an_instrument_with_no_config_entry(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TESTFX", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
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
        with pytest.raises(ValueError, match="Unknown instrument"):
            bt.run()


class TestBacktesterDataAvailability:
    def test_new_order_blocked_when_price_is_none(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)

        class GappyPricer:
            def resolve_instrument(self, leg_dict, trade_date):
                return Contract(
                    class_ticker=ClassTicker(leg_dict["class_ticker"]),
                    ticker=Ticker(leg_dict["ticker"]),
                    asset_class="equity",
                )

            def price(self, contract, date):
                if date == "2024-01-03":
                    return None
                return 100.0

            def risk_measures(self, contract, date, measures):
                return {}

            def pricing_inputs(self, contract, date):
                return {}

            def compute_cost_exposure(self, contract, date):
                return {"notional_per_unit": 100.0}

            def complete_contract(self, contract, date):
                return contract

        pricer = GappyPricer()
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-03": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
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
        with pytest.warns(UserWarning, match="data not available"):
            result = bt.run()
        history = list(result.trade_history)
        assert history == []

        # The group became orders handed to execution; the block is the order
        # outcome and the execution-log status.
        records = bt.action_group_log.records
        assert len(records) == 1
        record = records[0]
        assert record.outcome is ExecutionOutcome.BLOCKED
        assert record.per_action_fill_status == {}

        exec_records = bt.execution_log.records
        assert len(exec_records) == 1
        assert exec_records[0].outcome is ExecutionOutcome.BLOCKED
        assert exec_records[0].blocked_code == "DATA_MISSING"
        assert exec_records[0].fills == {}
        assert (
            bt.order_mapping.action_group_for_order_group(
                exec_records[0].order_group.order_group_id
            )
            == records[0].action_group.action_group_id
        )

    def test_unwind_order_not_rejected_when_price_available(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
            "2024-01-05": [
                _unwind()
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)
        assert len(history) == 1
        assert history[0].exit_date is not None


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


class _RiskPricer:
    """Pricer stub: one real measure, per unit, instead of ``{}``."""

    def __init__(self, measure="delta", value=0.5, gappy=False):
        self._measure = measure
        self._value = value
        self._gappy = gappy
        self._calls = 0

    def resolve_instrument(self, leg_dict, trade_date):
        return Contract(
            class_ticker=ClassTicker(leg_dict["class_ticker"]),
            ticker=Ticker(leg_dict["ticker"]),
            asset_class="equity",
            multiplier=leg_dict["multiplier"],
        )

    def price(self, contract, date):
        return 100.0

    def risk_measures(self, contract, date, measures):
        self._calls += 1
        if self._gappy and self._calls > 1:
            # "Observed, but missing": the pricer answered and the value is
            # NaN.  (``None`` would mean the data itself is missing; an empty
            # dict would now be a pricer that cannot supply the measure, which
            # the engine refuses.)
            return {self._measure: float("nan")}
        return {self._measure: self._value}

    def pricing_inputs(self, contract, date):
        return {}

    def compute_cost_exposure(self, contract, date):
        return None

    def complete_contract(self, contract, date):
        return contract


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


class TestRiskMeasureRecording:
    """The stored value is position risk, not the pricer's per-unit measure."""

    @staticmethod
    def _run(simple_csv, orders, end="2024-01-05"):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        config = AssetClassConfig(pricer=_RiskPricer(), risk_measures=["delta"])
        bt = Backtester(
            BacktestConfig(
                signal=_make_mock_signal(orders_lookup=orders),
                start_date="2024-01-02",
                end_date=end,
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        return bt.run(), bt

    def test_multiplier_scales_the_stored_measure(self, simple_csv):
        _result, bt = self._run(
            simple_csv, {"2024-01-02": [_new_trade("TESTX", 100)]}
        )
        leg_state = bt.active_trades[0].active_structures[0].legs[0]
        # 0.5 per unit x 50 (TESTX) x 100 units, one value per day.
        assert leg_state.risk_measures["delta"] == pytest.approx([2500.0] * 4)

        book = build_position_book(bt.active_trades, "2024-01-05")
        leg = book.trades[0].structures[0].legs[0]
        assert leg.risk_measures == {"delta": 2500.0}

    def test_closing_day_is_padded_with_zero(self, simple_csv):
        result, bt = self._run(
            simple_csv,
            {
                "2024-01-02": [_new_trade("TEST", 100)],
                "2024-01-04": [_unwind()],
            },
        )
        leg_state = bt.trade_history[0].structure_history[0].legs[0]
        series = leg_state.risk_measures["delta"]
        assert series, "the leg recorded no risk measure at all"
        # Two live days, then the flat close: the series must stay aligned
        # with daily_total_pnl, and a closed position's risk is zero.
        assert len(series) == 3
        assert series == pytest.approx([50.0, 50.0, 0.0])

        summary = Summary({"reports": {"trade_summary": True}})
        results = summary.generate(
            list(result.trade_history), None,
            trading_days=list(result.trading_days),
        )
        assert "trade_summary" in results


class TestBacktesterCostExposure:
    def _run(self, simple_csv, orders, start, end):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        bt = Backtester(
            BacktestConfig(
                signal=_make_mock_signal(orders_lookup=orders),
                start_date=start,
                end_date=end,
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        return bt, bt.run()

    def test_filled_new_order_records_a_fill_with_completed_contract(
        self, simple_csv
    ):
        orders = {"2024-01-02": [_new_trade("TEST", 100)]}
        bt, result = self._run(
            simple_csv, orders, "2024-01-02", "2024-01-05"
        )
        assert len(result.trade_history) == 1
        structure = result.trade_history[0].structure_history[0]
        assert not hasattr(structure, "event_log")

        (rec,) = result.execution_log
        assert rec.outcome is ExecutionOutcome.FILLED
        (fills,) = rec.fills.values()
        assert len(fills) == 1
        (fill,) = fills
        assert isinstance(fill, LegFill)
        assert fill.contract.ticker == Ticker("TEST")
        assert fill.signed_size == 100.0
        # Entry price is the T close from the execution record, not a re-price.
        assert structure.legs[0].entry_price == fill.price
        # ``current_price`` then advances with the daily mark-to-market loop.
        assert structure.legs[0].current_price != fill.price

    def test_filled_unwind_records_a_closing_fill(self, simple_csv):
        orders = {
            "2024-01-02": [_new_trade("TEST", 100)],
            "2024-01-05": [_unwind()],
        }
        bt, result = self._run(
            simple_csv, orders, "2024-01-02", "2024-01-09"
        )
        assert len(result.trade_history) == 1
        assert len(result.execution_log) == 2
        open_rec, close_rec = result.execution_log
        (open_fills,) = open_rec.fills.values()
        (close_fills,) = close_rec.fills.values()
        assert open_fills[0].signed_size == 100.0
        assert close_fills[0].signed_size == -100.0
        assert result.trade_history[0].exit_date == "2024-01-05"


class TestBacktesterRecordPricingInputs:
    def test_pricing_inputs_not_recorded_when_flag_false(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, record_pricing_inputs=False)

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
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
        result = bt.run()
        history = list(result.trade_history)

        leg = history[0].structure_history[0].legs[0]
        assert leg.pricing_inputs == {}

    def test_pricing_inputs_recorded_when_flag_true(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, record_pricing_inputs=True)

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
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
        result = bt.run()
        history = list(result.trade_history)

        leg = history[0].structure_history[0].legs[0]
        assert len(leg.daily_total_pnl) >= 1
        assert isinstance(leg.pricing_inputs, dict)


class TestBacktesterPricingInputsNanPadding:
    def test_pricing_inputs_nan_padded_for_missing_keys(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)

        class GappyInputsPricer:
            def __init__(self):
                self._call_count = 0

            def resolve_instrument(self, leg_dict, trade_date):
                return Contract(
                    class_ticker=ClassTicker(leg_dict["class_ticker"]),
                    ticker=Ticker(leg_dict["ticker"]),
                    asset_class="equity",
                )

            def price(self, contract, date):
                return 100.0 + self._call_count

            def risk_measures(self, contract, date, measures):
                return {}

            def pricing_inputs(self, contract, date):
                self._call_count += 1
                if self._call_count == 1:
                    return {"spot": 100.0}
                if self._call_count == 2:
                    return {}
                if self._call_count == 3:
                    return {"spot": 102.0, "rate": 0.05}
                if self._call_count == 4:
                    return {"spot": 104.0}
                return {}

            def compute_cost_exposure(self, contract, date):
                return {"notional_per_unit": 100.0}

            def complete_contract(self, contract, date):
                return contract

        pricer = GappyInputsPricer()
        config = AssetClassConfig(
            pricer=pricer, risk_measures=[], record_pricing_inputs=True,
        )

        orders = {
            "2024-01-02": [_new_trade("TEST", 100)],
        }
        signal = _make_mock_signal(orders_lookup=orders)
        bt_config = BacktestConfig(
            signal=signal, start_date="2024-01-02", end_date="2024-01-08",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()
        history = list(result.trade_history)

        leg = history[0].structure_history[0].legs[0]
        spot = leg.pricing_inputs.get("spot", [])
        assert len(spot) == 5
        assert spot == pytest.approx(
            [100.0, float("nan"), 102.0, 104.0, float("nan")], nan_ok=True,
        )

        rate = leg.pricing_inputs.get("rate", [])
        assert len(rate) == 5
        assert rate == pytest.approx(
            [float("nan"), float("nan"), 0.05, float("nan"), float("nan")],
            nan_ok=True,
        )


class TestBacktesterOrderRejectionWarning:
    def test_order_rejection_emits_warning(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)

        class GappyPricer:
            def resolve_instrument(self, leg_dict, trade_date):
                return Contract(
                    class_ticker=ClassTicker(leg_dict["class_ticker"]),
                    ticker=Ticker(leg_dict["ticker"]),
                    asset_class="equity",
                )

            def price(self, contract, date):
                if date == "2024-01-03":
                    return None
                return 100.0

            def risk_measures(self, contract, date, measures):
                return {}

            def pricing_inputs(self, contract, date):
                return {}

            def compute_cost_exposure(self, contract, date):
                return {"notional_per_unit": 100.0}

            def complete_contract(self, contract, date):
                return contract

        pricer = GappyPricer()
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-03": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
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
        with pytest.warns(UserWarning, match="data not available"):
            bt.run()


class TestUnwindShapeEquivalence:
    """Per-structure UNWIND == whole-trade UNWIND, execution-identical.

    Both forms are representable as action groups; this converts both into
    ``Order`` groups and drives them through the engine's check -> execute ->
    commit path to prove the equivalence on a single-structure trade.
    """

    def _engine(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        return Backtester(
            BacktestConfig(
                signal=_make_mock_signal(),
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )

    def _ctx_for(self, trade=None, bt=None):
        if trade is None:
            books = PositionBook()
        else:
            leg = LegSnapshot(
                size=100.0,
                entry_price=100.0,
                current_price=105.0,
                leg_id="L1",
                contract=Contract(
                    class_ticker=ClassTicker("TEST"),
                    ticker=Ticker("TEST"),
                    asset_class="equity",
                ),
            )
            structure = StructureSnapshot(
                legs=(leg,),
                structure_id=trade.active_structures[0].structure_id,
            )
            books = PositionBook(
                date="2024-01-05",
                trades=(
                    TradeSnapshot(trade_id=trade.trade_id,
                                  structures=(structure,)),
                ),
            )
        return AggregationContext(
            date="2024-01-03",
            action_group_log=ActionGroupLog(),
            execution_log=None,
            position_book=books,
            calendar=None,
            config=bt._config if bt is not None else None,
        )

    def _dispatch(self, bt, group, date, trade=None):
        from backtester import SimulatedExecution

        record = bt.action_group_log.append(
            group, date, provenance=PROVENANCE_SIGNAL
        )
        ctx = self._ctx_for(trade, bt)
        order_group = action_group_to_order_group(
            record.action_group, ctx, bt._order_mapping_builder,
        )
        bt._dispatch_order_group(
            record, order_group, date, SimulatedExecution()
        )
        return record

    def _engine_with_open_trade(self, simple_csv):
        bt = self._engine(simple_csv)
        self._dispatch(bt, _new_trade("TEST", 100), "2024-01-02")
        return bt, bt.active_trades[0]

    def test_per_structure_unwind_reproduces_whole_trade_unwind(
        self, simple_csv
    ):
        whole_bt, whole_trade = self._engine_with_open_trade(simple_csv)
        self._dispatch(
            whole_bt,
            _unwind(trade_id=whole_trade.trade_id),
            "2024-01-03",
            trade=whole_trade,
        )

        per_bt, per_trade = self._engine_with_open_trade(simple_csv)
        structure_id = per_trade.active_structures[0].structure_id
        self._dispatch(
            per_bt,
            _unwind(trade_id=per_trade.trade_id, structure_id=structure_id),
            "2024-01-03",
            trade=per_trade,
        )

        assert whole_trade.entry_date == per_trade.entry_date == "2024-01-02"
        assert whole_trade.exit_date == per_trade.exit_date == "2024-01-03"
        assert whole_trade.active_structures == per_trade.active_structures
        assert whole_trade.active_structures == []
        assert whole_bt.active_trades == per_bt.active_trades == []

        whole_recs = whole_bt.execution_log.records
        per_recs = per_bt.execution_log.records
        assert len(whole_recs) == len(per_recs) == 2
        for whole_rec, per_rec in zip(whole_recs, per_recs):
            assert whole_rec.outcome is per_rec.outcome
            whole_fills = [
                f for fills in whole_rec.fills.values() for f in fills
            ]
            per_fills = [
                f for fills in per_rec.fills.values() for f in fills
            ]
            assert [f.signed_size for f in whole_fills] == [
                f.signed_size for f in per_fills
            ]
            assert [f.price for f in whole_fills] == [
                f.price for f in per_fills
            ]

        assert (
            whole_trade.structure_history[0].legs[0].current_size
            == per_trade.structure_history[0].legs[0].current_size
            == 0.0
        )


class TestDuplicateStructureMods:
    """B3a: two same-day actions may not target one structure."""

    def _engine(self, simple_csv, side_effect):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = side_effect
        return Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )

    def _two_structure_trade(self):
        structure = StructureSpec(
            legs=(
                LegSpec(
                    ContractSpec(
                        class_ticker=ClassTicker("TEST"),
                        ticker=Ticker("TEST"),
                        asset_class="equity",
                    ),
                    Side.LONG,
                    10.0,
                ),
            )
        )
        return _group(
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=(structure, structure)),
            )
        )

    def test_two_groups_targeting_same_structure_raise(self, simple_csv):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                return [
                    _unwind(
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    ),
                    _unwind(
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    ),
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        with pytest.raises(ValueError, match="targeted by multiple actions"):
            bt.run()

    def test_two_groups_targeting_distinct_structures_succeed(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [self._two_structure_trade()]
            if data_view.date == "2024-01-03":
                trade = position_book.trades[0]
                return [
                    _unwind(
                        trade_id=trade.trade_id,
                        structure_id=structure.structure_id,
                    )
                    for structure in trade.structures
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        result = bt.run()

        assert len(result.trade_history) == 1
        assert result.trade_history[0].exit_date == "2024-01-03"
        assert bt.active_trades == []

    def test_whole_trade_unwind_then_structure_unwind_raises(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                return [
                    _unwind(trade_id=holding.trade_id),
                    _unwind(
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    ),
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        with pytest.raises(ValueError, match="targeted by multiple actions"):
            bt.run()

    def test_whole_book_unwind_then_any_structure_unwind_raises(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                return [
                    _unwind(),
                    _unwind(
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    ),
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        with pytest.raises(ValueError, match="targeted by multiple actions"):
            bt.run()


class TestMultiActionGroups:
    """A group may carry several actions; commit applies them in order."""

    def _engine(self, simple_csv, side_effect):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = side_effect
        return Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )

    @staticmethod
    def _extend(trade_id, size=10.0):
        return Action(
            type=ActionType.NEW,
            spec=StructureSpec(
                legs=(
                    LegSpec(
                        ContractSpec(
                            class_ticker=ClassTicker("TEST"),
                            ticker=Ticker("TEST"),
                            asset_class="equity",
                        ),
                        Side.LONG,
                        size,
                    ),
                )
            ),
            trade_id=trade_id,
        )

    def test_multi_action_group_roll_commits(self, simple_csv):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                return [
                    _group_of(
                        Action(
                            type=ActionType.UNWIND,
                            trade_id=holding.trade_id,
                            structure_id=holding.structure_id,
                        ),
                        self._extend(holding.trade_id),
                    )
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        result = bt.run()

        record = bt.action_group_log.records[-1]
        assert len(record.action_group.actions) == 2
        assert len(record.action_ids) == 2
        assert (
            len(result.order_mapping.orders_for_action(record.action_ids[0]))
            == 1
        )
        exec_record = result.execution_log[-1]
        assert len(exec_record.order_group.orders) == 2

        trade = result.trade_history[0]
        assert len(trade.active_structures) == 1
        assert trade.active_structures[0] is trade.structure_history[1]
        assert trade.exit_date is None
        assert bt.active_trades == [trade]

    def test_multi_action_group_partial_unwind_then_add(self, simple_csv):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                return [
                    _group_of(
                        Action(
                            type=ActionType.UNWIND,
                            trade_id=holding.trade_id,
                            structure_id=holding.structure_id,
                            size=40,
                        ),
                        self._extend(holding.trade_id),
                    )
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        result = bt.run()

        trade = result.trade_history[0]
        assert len(trade.active_structures) == 2
        assert trade.active_structures[0].legs[0].current_size == 60.0
        assert trade.active_structures[1] is trade.structure_history[1]
        assert trade.exit_date is None

    def test_multi_action_group_flip_commits(self, simple_csv):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                new_trade = Action(
                    type=ActionType.NEW,
                    spec=TradeSpec(
                        structures=(
                            StructureSpec(
                                legs=(
                                    LegSpec(
                                        ContractSpec(
                                            class_ticker=ClassTicker("TEST"),
                                            ticker=Ticker("TEST"),
                                            asset_class="equity",
                                        ),
                                        Side.LONG,
                                        50.0,
                                    ),
                                )
                            ),
                        )
                    ),
                )
                return [
                    _group_of(
                        Action(
                            type=ActionType.UNWIND,
                            trade_id=holding.trade_id,
                            structure_id=holding.structure_id,
                        ),
                        new_trade,
                    )
                ]
            return []

        bt = self._engine(simple_csv, side_effect)
        result = bt.run()

        assert len(result.trade_history) == 2
        closed, opened = result.trade_history
        assert closed.exit_date == "2024-01-03"
        assert opened.exit_date is None
        assert bt.active_trades == [opened]

    def test_duplicate_structure_targets_across_actions_rejected(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                unwind = Action(
                    type=ActionType.UNWIND,
                    trade_id=holding.trade_id,
                    structure_id=holding.structure_id,
                )
                return [_group_of(unwind, unwind)]
            return []

        bt = self._engine(simple_csv, side_effect)
        with pytest.raises(ValueError, match="targeted by multiple actions"):
            bt.run()


class TestCommitPreconditionTripwire:
    """B3b: the commit guard fires independently of the upstream guards."""

    def _engine(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        return Backtester(
            BacktestConfig(
                signal=_make_mock_signal(orders_lookup={}),
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )

    def _open_trade(self, bt, size=40.0):
        from backtester import SimulatedExecution

        record = bt.action_group_log.append(
            _new_trade("TEST", size),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        ctx = AggregationContext(
            date="2024-01-02",
            action_group_log=ActionGroupLog(),
            execution_log=None,
            position_book=PositionBook(),
            calendar=None,
            config=bt._config,
        )
        order_group = action_group_to_order_group(
            record.action_group, ctx, bt._order_mapping_builder,
        )
        bt._dispatch_order_group(
            record, order_group, "2024-01-02", SimulatedExecution()
        )
        return bt.active_trades[0]

    def _order_group(self, record, structure_id, trade_id, ticker="TEST",
                     quantity=10.0):
        contract = Contract(
            class_ticker=ClassTicker(ticker),
            ticker=Ticker(ticker),
            asset_class="equity",
        )
        order = Order(
            order_id="order-1",
            legs=(
                OrderLeg(OrderSide.SELL, quantity, contract),
            ),
        )
        self._test_bt._order_mapping_builder.add_order(
            "order-1", record.action_ids[0], trade_id, structure_id
        )
        return OrderGroup(orders=(order,))

    def _finalize_filled(self, record, structure_id, trade_id, ticker,
                         quantity, price=100.0):
        contract = Contract(
            class_ticker=ClassTicker(ticker),
            ticker=Ticker(ticker),
            asset_class="equity",
        )
        record.finalize(
            ExecutionOutcome.FILLED,
            {
                record.action_ids[0]: {
                    trade_id: {
                        structure_id: (
                            LegFill(contract, -quantity, price),
                        )
                    }
                }
            },
        )

    def test_commit_raises_when_trade_missing(self, simple_csv):
        bt = self._engine(simple_csv)
        self._test_bt = bt
        record = bt.action_group_log.append(
            _unwind(trade_id="missing"),
            "2024-01-03",
            provenance=PROVENANCE_SIGNAL,
        )
        order_group = self._order_group(
            record, "structure-1", "missing"
        )
        self._finalize_filled(
            record, "structure-1", "missing", "TEST", 10.0
        )
        with pytest.raises(ValueError, match="is not in the live book"):
            commit_order_group(
                bt.active_trades, bt.trade_history, bt._order_mapping_builder,
                bt._config.asset_class_configs, order_group, record,
                "2024-01-03",
            )

    def test_commit_raises_when_structure_missing(self, simple_csv):
        bt = self._engine(simple_csv)
        self._test_bt = bt
        trade = self._open_trade(bt)
        record = bt.action_group_log.append(
            _unwind(trade_id=trade.trade_id, structure_id="missing"),
            "2024-01-03",
            provenance=PROVENANCE_SIGNAL,
        )
        order_group = self._order_group(
            record, "missing", trade.trade_id
        )
        self._finalize_filled(
            record, "missing", trade.trade_id, "TEST", 10.0
        )
        with pytest.raises(ValueError, match="is not active"):
            commit_order_group(
                bt.active_trades, bt.trade_history, bt._order_mapping_builder,
                bt._config.asset_class_configs, order_group, record,
                "2024-01-03",
            )

    def test_commit_raises_when_unmatched_leg_ticker(self, simple_csv):
        """The fill's contract ticker is not in the target structure."""
        bt = self._engine(simple_csv)
        self._test_bt = bt
        trade = self._open_trade(bt)
        structure = trade.active_structures[0]
        record = bt.action_group_log.append(
            _unwind(
                trade_id=trade.trade_id,
                structure_id=structure.structure_id,
            ),
            "2024-01-03",
            provenance=PROVENANCE_SIGNAL,
        )
        order_group = self._order_group(
            record,
            structure.structure_id,
            trade.trade_id,
            ticker="WRONG_TICKER",
        )
        self._finalize_filled(
            record, structure.structure_id, trade.trade_id, "WRONG_TICKER",
            10.0,
        )
        with pytest.raises(RuntimeError, match="does not match structure leg"):
            commit_order_group(
                bt.active_trades, bt.trade_history, bt._order_mapping_builder,
                bt._config.asset_class_configs, order_group, record,
                "2024-01-03",
            )

    def test_commit_raises_when_unwind_exceeds_size(self, simple_csv):
        bt = self._engine(simple_csv)
        self._test_bt = bt
        trade = self._open_trade(bt, size=40.0)
        structure = trade.active_structures[0]
        record = bt.action_group_log.append(
            _unwind(
                trade_id=trade.trade_id,
                structure_id=structure.structure_id,
            ),
            "2024-01-03",
            provenance=PROVENANCE_SIGNAL,
        )
        order_group = self._order_group(
            record,
            structure.structure_id,
            trade.trade_id,
            quantity=60.0,
        )
        self._finalize_filled(
            record, structure.structure_id, trade.trade_id, "TEST", 60.0
        )
        with pytest.raises(RuntimeError, match="would flip"):
            commit_order_group(
                bt.active_trades, bt.trade_history, bt._order_mapping_builder,
                bt._config.asset_class_configs, order_group, record,
                "2024-01-03",
            )


class TestBacktesterActionGroupLog:
    """The loop's action-group pipeline: emission, finalize and the id chain."""

    def test_dispatched_record_carries_the_order_id(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        result = bt.run()

        records = bt.action_group_log.records
        assert result.action_group_log == records
        assert len(records) == 1
        record = records[0]
        assert record.action_group.actions[0].type is ActionType.NEW
        assert record.action_group.emission_date == "2024-01-02"
        assert len(record.action_group.action_group_id) == 32
        assert record.outcome is ExecutionOutcome.FILLED
        assert set(record.per_action_fill_status) == set(record.action_ids)
        assert len(record.action_ids) == len(record.action_group.actions)
        # Every accessor hands back the same live record, and the order id
        # never entered the legacy dict that execution consumed.
        assert bt.action_group_log.record_for(record.action_group.action_group_id) is record
        assert bt.action_group_log.records[-1] is record
        assert len(result.trade_history) == 1

    def test_no_action_groups_on_a_quiet_day(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        signal = _make_mock_signal(orders_lookup={})
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        bt.run()

        assert bt.action_group_log.records == ()
        assert len(bt.action_group_log) == 0

    def test_whole_trade_unwind_round_trips_through_the_loop(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings("TEST")[0]
                assert holding is not None
                return [_unwind(trade_id=holding.trade_id)]
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = side_effect
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        result = bt.run()

        assert len(result.trade_history) == 1
        assert result.trade_history[0].exit_date == "2024-01-03"
        assert bt.active_trades == []
        # Two ways into the same trade, both answered in emission order:
        # the creating group through its fill map, the UNWIND through its
        # action, each once.
        creation, whole = bt.action_group_log.records
        assert whole.action_group.actions[0].type is ActionType.UNWIND
        assert (
            whole.action_group.actions[0].trade_id
            == result.trade_history[0].trade_id
        )
        assert creation.action_group.actions[0].trade_id is None
        assert bt.action_group_log.by_trade(
            whole.action_group.actions[0].trade_id
        ) == (creation, whole)


def _two_structure_create():
    """One NEW action creating one trade with two single-leg structures."""
    return _group(
        Action(
            type=ActionType.NEW,
            spec=TradeSpec(
                structures=(
                    StructureSpec(
                        legs=(
                            LegSpec(
                                ContractSpec(
                                    class_ticker=ClassTicker("TEST"),
                                    ticker=Ticker("TEST"),
                                    asset_class="equity",
                                ),
                                Side.LONG,
                                10.0,
                            ),
                        )
                    ),
                    StructureSpec(
                        legs=(
                            LegSpec(
                                ContractSpec(
                                    class_ticker=ClassTicker("TESTX"),
                                    ticker=Ticker("TESTX"),
                                    asset_class="equity",
                                ),
                                Side.LONG,
                                5.0,
                            ),
                        )
                    ),
                )
            ),
        )
    )


class TestPerActionFillStatusDepth:
    """The fill map nests action -> trade -> structure at the book's depth."""

    def test_a_filled_group_nests_trade_above_structure(self, simple_csv):
        bt = _engine_with_signal(
            simple_csv,
            lambda data_view, action_group_log=None, position_book=None: (
                [_two_structure_create()]
                if data_view.date == "2024-01-02"
                else []
            ),
        )
        result = bt.run()

        (record,) = bt.action_group_log.records
        (action_id,) = record.action_ids
        per_trade = record.per_action_fill_status[action_id]
        trade = result.trade_history[0]
        (trade_id,) = per_trade
        assert trade_id == trade.trade_id
        assert set(per_trade[trade_id]) == {
            structure.structure_id for structure in trade.structure_history
        }
        assert len(per_trade[trade_id]) == 2

    def test_two_creating_actions_keep_their_trades_separate(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date != "2024-01-02":
                return []
            return [
                _group_of(
                    Action(type=ActionType.NEW, spec=TradeSpec(structures=(
                        StructureSpec(legs=(LegSpec(
                            ContractSpec(
                                class_ticker=ClassTicker("TEST"),
                                ticker=Ticker("TEST"),
                                asset_class="equity",
                            ),
                            Side.LONG, 10.0,
                        ),)),
                    ))),
                    Action(type=ActionType.NEW, spec=TradeSpec(structures=(
                        StructureSpec(legs=(LegSpec(
                            ContractSpec(
                                class_ticker=ClassTicker("TESTX"),
                                ticker=Ticker("TESTX"),
                                asset_class="equity",
                            ),
                            Side.LONG, 5.0,
                        ),)),
                    ))),
                )
            ]

        bt = _engine_with_signal(simple_csv, side_effect)
        result = bt.run()

        (record,) = bt.action_group_log.records
        first, second = record.action_ids
        assert len(record.per_action_fill_status[first]) == 1
        assert len(record.per_action_fill_status[second]) == 1
        assert (
            set(record.per_action_fill_status[first])
            | set(record.per_action_fill_status[second])
        ) == {trade.trade_id for trade in result.trade_history}

    def test_a_whole_book_unwind_keeps_both_structures_under_the_trade(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_two_structure_create()]
            if data_view.date == "2024-01-03":
                return [_unwind()]
            return []

        bt = _engine_with_signal(simple_csv, side_effect)
        result = bt.run()

        creation, unwind = bt.action_group_log.records
        (create_action,) = creation.action_ids
        (trade_id,) = creation.per_action_fill_status[create_action]
        (unwind_action,) = unwind.action_ids
        per_trade = unwind.per_action_fill_status[unwind_action]
        assert set(per_trade) == {trade_id}
        assert len(per_trade[trade_id]) == 2
        assert set(per_trade[trade_id]) == {
            structure.structure_id
            for structure in result.trade_history[0].structure_history
        }

    def test_a_created_structure_is_findable_by_by_structure(
        self, simple_csv
    ):
        bt = _engine_with_signal(
            simple_csv,
            lambda data_view, action_group_log=None, position_book=None: (
                [_two_structure_create()]
                if data_view.date == "2024-01-02"
                else []
            ),
        )
        result = bt.run()

        (record,) = bt.action_group_log.records
        created = {
            structure.structure_id
            for structure in result.trade_history[0].structure_history
        }
        assert created
        for structure_id in created:
            # The creating action names no structure: only its fill map knows.
            assert bt.action_group_log.by_structure(structure_id) == (record,)


class TestBacktesterExecutionSeam:
    """The loop's execution seam: record -> log -> trade linkage (5b-1)."""

    def _run(self, simple_csv, orders, start, end):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        bt = Backtester(
            BacktestConfig(
                signal=_make_mock_signal(orders_lookup=orders),
                start_date=start,
                end_date=end,
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        return bt, bt.run()

    def test_fill_writes_execution_log_and_trade_linkage(self, simple_csv):
        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
        }
        bt, result = self._run(simple_csv, orders, "2024-01-02", "2024-01-05")

        assert len(result.trade_history) == 1
        trade = result.trade_history[0]
        exec_records = result.execution_log
        assert len(exec_records) == 1
        rec = exec_records[0]
        assert rec.outcome is ExecutionOutcome.FILLED
        assert rec.date == "2024-01-02"
        (fills,) = rec.fills.values()
        assert fills and fills[0].contract.ticker == Ticker("TEST")
        assert fills[0].signed_size == 100.0

        # trade <-> execution linkage via the frozen mapping
        assert result.order_mapping is not None
        assert (
            result.order_mapping.action_group_for_order_group(
                rec.order_group.order_group_id
            )
            == bt.action_group_log.records[0].action_group.action_group_id
        )
        assert (
            result.order_mapping.trade_for_order(
                rec.order_group.orders[0].order_id
            )
            == trade.trade_id
        )
        assert not hasattr(trade, "order_id")
        assert not hasattr(trade, "fill_id")

    def test_built_but_blocked_structure_is_never_persisted(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)

        class GappyPricer:
            def resolve_instrument(self, leg_dict, trade_date):
                return Contract(
                    class_ticker=ClassTicker(leg_dict["class_ticker"]),
                    ticker=Ticker(leg_dict["ticker"]),
                    asset_class="equity",
                )

            def price(self, contract, date):
                return None if date == "2024-01-03" else 100.0

            def risk_measures(self, contract, date, measures):
                return {}

            def pricing_inputs(self, contract, date):
                return {}

            def compute_cost_exposure(self, contract, date):
                return {"notional_per_unit": 100.0}

            def complete_contract(self, contract, date):
                return contract

        config = AssetClassConfig(pricer=GappyPricer(), risk_measures=[])
        orders = {
            "2024-01-03": [
                _new_trade("TEST", 100)
            ],
        }
        bt = Backtester(
            BacktestConfig(
                signal=_make_mock_signal(orders_lookup=orders),
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        with pytest.warns(UserWarning, match="data not available"):
            result = bt.run()

        # Nothing was added then removed -- the build is discarded before
        # persistence, so no trade exists and no orphan structure does.
        assert list(result.trade_history) == []
        assert bt.active_trades == []
        assert len(bt.execution_log) == 1
        assert (
            bt.execution_log.records[0].outcome is ExecutionOutcome.BLOCKED
        )

    def test_unwind_passes_fill_prices_to_apply_deltas(
        self, simple_csv, monkeypatch
    ):
        from backtester import StrategyStructure

        events = []
        original_apply = StrategyStructure.apply_deltas

        def applying(self, leg_deltas):
            events.append(("unwind", tuple(leg_deltas)))
            return original_apply(self, leg_deltas)

        monkeypatch.setattr(StrategyStructure, "apply_deltas", applying)

        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        orders = {
            "2024-01-02": [_new_trade("TEST", 100)],
            "2024-01-05": [_unwind()],
        }
        bt = Backtester(
            BacktestConfig(
                signal=_make_mock_signal(orders_lookup=orders),
                start_date="2024-01-02",
                end_date="2024-01-09",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
            )
        )
        result = bt.run()

        # Each fill's execution price travels with its delta as a pair; nothing
        # is written to the leg's mark before apply_deltas runs.
        assert events and events[0][0] == "unwind"
        _, close_rec = result.execution_log
        (close_fills,) = close_rec.fills.values()
        assert events[0][1] == tuple(
            (fill.signed_size, fill.price) for fill in close_fills
        )


class TestCalendarGating:
    """Calendar gating is signal-side; the engine has no check stage."""

    def test_engine_no_longer_gates_on_the_calendar(self, simple_csv):
        """No engine gate; the masked holiday row blocks at execution."""
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        # 2024-01-04 is a US holiday, has a price row, and the US+UK union
        # keeps the day.  The retired check chain used to reject this.
        signal = _make_mock_signal(
            orders_lookup={"2024-01-04": [_new_trade("TEST", 100)]}
        )
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-09",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=["US", "UK"],
                data_feed=data_feed,
            )
        )
        result = bt.run()

        # TEST's data calendar is US, which masks 2024-01-04, so execution
        # blocks on data availability rather than being gated by the engine.
        assert list(result.trade_history) == []
        assert bt.execution_log.records[0].outcome is ExecutionOutcome.BLOCKED

    def test_a_missing_price_still_blocks_at_execution(self, simple_csv):
        """A consistent-closed day has no row, so execution blocks + warns."""
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        signal = _make_mock_signal(
            orders_lookup={"2024-02-02": [_new_trade("TEST", 100)]}
        )
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-02-05",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=["US", "UK"],
                data_feed=data_feed,
            )
        )
        with pytest.warns(UserWarning, match="data not available"):
            result = bt.run()

        assert list(result.trade_history) == []
        record = bt.action_group_log.records[0]
        assert record.outcome is ExecutionOutcome.BLOCKED
        assert bt.execution_log.records[0].outcome is ExecutionOutcome.BLOCKED

    def test_a_mock_signal_is_calendar_blind(self, simple_csv):
        # The signal never gates, but the feed masks the holiday row, so
        # execution blocks on data availability rather than filling.
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        signal = _make_mock_signal(
            orders_lookup={"2024-01-04": [_new_trade("TEST", 100)]}
        )
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-09",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=["US", "UK"],
                data_feed=data_feed,
            )
        )
        with pytest.warns(UserWarning, match="data not available"):
            assert list(bt.run().trade_history) == []


@pytest.fixture(scope="module")
def sma_run():
    """The real SMA example once; the four HK-closed dates are pinned on it."""
    if not (MARKET_DATA_DIR / "2800.HK_eod.csv").exists():
        pytest.skip("repo market_data fixtures are not present")
    backend = CsvBackend(base_dir=str(MARKET_DATA_DIR))
    data_feed = DataFeed(backend)
    tickers = ["SPY", "QQQ", "2800.HK", "SXRT.DE"]
    pricer = EquityPricer(EquityPriceProvider(data_feed))
    calendar = CalendarProvider(data_feed)
    signal = SMACrossoverSignal(
        short_window=20,
        long_window=50,
        tickers=tickers,
        notional=100_000,
        calendar_provider=calendar,
    )
    bt = Backtester(
        BacktestConfig(
            signal=signal,
            start_date="2000-01-01",
            end_date="2025-12-31",
            asset_class_configs={
                ("equity", "spot"): AssetClassConfig(
                    pricer=pricer, risk_measures=[]
                )
            },
            calendar_provider=calendar,
            simulation_calendar_codes=["US", "HK", "DE"],
            data_feed=data_feed,
        )
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = bt.run()
    return bt, result, [str(w.message) for w in caught]


class TestSmaCalendarGating:
    FOUR = ("2009-01-26", "2009-01-27", "2009-01-28", "2012-04-04")

    def test_no_action_group_record_exists_on_the_four_hk_closed_days(
        self, sma_run
    ):
        bt, _result, _warnings = sma_run
        emitted = {
            record.action_group.emission_date
            for record in bt.action_group_log.records
        }
        for day in self.FOUR:
            assert day not in emitted

    def test_the_trades_close_on_the_next_open_day(self, sma_run):
        """Pre-C reject -> T+1 re-emit; post-C non-emission -> same exit."""
        _bt, result, _warnings = sma_run
        exits = {
            trade.exit_date
            for trade in result.trade_history
            if trade.structure_history[0].legs[0].contract.ticker == Ticker("2800.HK")
        }
        assert "2009-01-29" in exits  # next HK open after 01-26/27/28
        assert "2012-04-05" in exits  # next HK open after 04-04

    def test_every_record_is_finalized_and_none_rejected(self, sma_run):
        """No rejection path: 457 records, every one carries its facts."""
        bt, _result, _warnings = sma_run
        records = bt.action_group_log.records
        assert len(records) == 457
        assert all(
            record.outcome is ExecutionOutcome.FILLED for record in records
        )

    def test_the_run_emits_no_warnings(self, sma_run):
        _bt, _result, caught = sma_run
        assert caught == []


class TestCalendarIntegration:
    """The CalendarProvider, not the price data, defines the simulation loop."""

    def test_calendar_is_authoritative_over_data_derived_days(self, simple_csv):
        """A calendar holiday is skipped even though the price CSV has it,
        and a calendar trading day with no price data is still iterated."""
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        orders = {
            "2024-01-02": [
                _new_trade("TEST", 100)
            ],
        }
        signal = _make_mock_signal(orders_lookup=orders)

        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-11",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=["US"],
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()

        # 2024-01-04 exists in the price CSV (close 102.0) but US.csv marks
        # it a holiday, so the feed masks it from the series.
        assert "2024-01-04" not in data_feed.get_series(
            "eod_prices", None, None, "TEST"
        ).index
        assert "2024-01-04" not in result.trading_days

        # The calendar runs to 2024-01-11: 01-06/07 are a weekend, 01-04 is a
        # holiday, and 01-10/01-11 are business days with no price data at all.
        # Under the old data-derived calendar those last two could never appear.
        assert result.trading_days == (
            "2024-01-02",
            "2024-01-03",
            "2024-01-05",
            "2024-01-08",
            "2024-01-09",
            "2024-01-10",
            "2024-01-11",
        )

        trade = list(result.trade_history)[0]
        leg = trade.structure_history[0].legs[0]
        # Entry day (0.0) plus one PnL entry per subsequent simulated day.
        assert len(leg.daily_total_pnl) == 7
        # 2024-01-10/11 lie outside the price CSV -> NaN; current_price is
        # frozen at the last valid mark (105.0 on 2024-01-09).
        assert np.isnan(leg.daily_total_pnl[5])
        assert np.isnan(leg.daily_total_pnl[6])
        assert leg.current_price == 105.0

    def test_union_calendar_keeps_single_code_holiday(self, simple_csv):
        """A day closed in one code but open in another stays in the union."""
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        provider = EquityPriceProvider(data_feed)
        pricer = EquityPricer(provider)
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        signal = _make_mock_signal(orders_lookup={})

        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=["US", "UK"],
            data_feed=data_feed,
        )
        bt = Backtester(bt_config)
        result = bt.run()

        # US is closed 2024-01-04, UK is closed 2024-01-05; neither is a
        # holiday in *every* code, so the union keeps both.
        assert "2024-01-04" in result.trading_days
        assert "2024-01-05" in result.trading_days

        us_only = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=["US"],
            data_feed=data_feed,
        )
        us_only_days = Backtester(us_only).run().trading_days
        assert "2024-01-04" not in us_only_days


class _RecordingPricer:
    """Records PnL/risk pricing calls; supplies one pricing input."""

    def __init__(self):
        self.price_calls = []
        self.valuation_calls = []

    def price(self, contract, date):
        self.price_calls.append(date)
        return 101.0

    def risk_measures(self, contract, date, measures):
        self.valuation_calls.append(date)
        return {"delta": 1.0}

    def pricing_inputs(self, contract, date):
        return {"spot": 101.0}

    def complete_contract(self, contract, date):
        return contract


class _NoRiskPricer:
    """Pricer stub whose risk step reports *data missing* (``None``)."""

    def __init__(self):
        self.valuation_calls = []

    def risk_measures(self, contract, date, measures):
        self.valuation_calls.append(date)
        return None


class _EmptyRiskPricer:
    """Pricer stub that answers, but supplies none of the requested measures."""

    def risk_measures(self, contract, date, measures):
        return {}


class TestTupleKeyedDispatch:
    """Every asset_class_configs lookup uses (asset_class, instrument)."""

    def _engine(self, key):
        pricer = _RecordingPricer()
        signal = MagicMock()
        signal.synthesis_rules = ()
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-05",
                asset_class_configs={key: AssetClassConfig(pricer=pricer)},
                calendar_provider=CalendarProvider(MagicMock()),
                data_feed=MagicMock(),
            )
        )
        leg = LegState(
            contract=Contract(
                class_ticker=ClassTicker("TEST"),
                ticker=Ticker("TEST"),
                asset_class="equity",
            ),
            current_size=100.0,
            current_price=100.0,
        )
        leg.daily_total_pnl.append(0.0)
        structure = StrategyStructure(structure_id="s1", legs=[leg])
        trade = Trade(trade_id="t1")
        trade.add_structure(structure, "2024-01-02")
        bt._active_trades = [trade]
        return bt, pricer

    def test_pnl_uses_the_tuple_key(self):
        bt, pricer = self._engine(("equity", "spot"))
        compute_daily_pnl(bt.active_trades, bt._config.asset_class_configs, "2024-01-03")
        assert pricer.price_calls == ["2024-01-03"]

    def test_pnl_rejects_a_bare_asset_class_key(self):
        bt, _pricer = self._engine("equity")
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_daily_pnl(bt.active_trades, bt._config.asset_class_configs, "2024-01-03")

    def test_risk_uses_the_tuple_key(self):
        bt, pricer = self._engine(("equity", "spot"))
        bt._config.asset_class_configs[("equity", "spot")].risk_measures = [
            "delta"
        ]
        compute_risk_measures(bt.active_trades, bt._config.asset_class_configs, "2024-01-03")
        assert pricer.valuation_calls == ["2024-01-03"]

    def test_risk_none_is_missing_data_and_pads_nan(self):
        # ``None`` from a pricer is the sanctioned data-missing signal: the
        # existing series gets a NaN and nothing raises.  An empty dict is a
        # different case (see ``test_risk_partial_dict_raises``).
        bt, _pricer = self._engine(("equity", "spot"))
        cfg = bt._config.asset_class_configs[("equity", "spot")]
        pricer = _NoRiskPricer()
        cfg.pricer = pricer
        cfg.risk_measures = ["delta"]
        leg = bt.active_trades[0].active_structures[0].legs[0]
        leg.risk_measures["delta"] = [1.0]

        compute_risk_measures(
            bt.active_trades, bt._config.asset_class_configs, "2024-01-03"
        )

        assert pricer.valuation_calls == ["2024-01-03"]
        assert len(leg.risk_measures["delta"]) == 2
        assert np.isnan(leg.risk_measures["delta"][-1])

    def test_risk_empty_dict_raises(self):
        # The complement of the ``None`` branch: a dict means the pricer
        # answered, so a measure it omits cannot be supplied.
        bt, _pricer = self._engine(("equity", "spot"))
        cfg = bt._config.asset_class_configs[("equity", "spot")]
        cfg.pricer = _EmptyRiskPricer()
        cfg.risk_measures = ["delta"]
        with pytest.raises(ValueError, match=r"returned no \['delta'\]"):
            compute_risk_measures(
                bt.active_trades, bt._config.asset_class_configs, "2024-01-03"
            )

    def test_risk_bare_key_raises(self):
        bt, pricer = self._engine("equity")
        bare_key = "equity"
        bt._config.asset_class_configs[bare_key].risk_measures = ["delta"]
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_risk_measures(
                bt.active_trades, bt._config.asset_class_configs, "2024-01-03"
            )
        assert pricer.valuation_calls == []

    def test_risk_bare_key_raises_like_pnl(self):
        bt, pricer = self._engine("equity")
        bt._config.asset_class_configs["equity"].risk_measures = ["delta"]
        leg = bt.active_trades[0].active_structures[0].legs[0]
        # The risk path now refuses an unknown config exactly as the P&L path
        # does: same exception, same message, and the pricer is never asked.
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_risk_measures(
                bt.active_trades, bt._config.asset_class_configs, "2024-01-03"
            )
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_daily_pnl(
                bt.active_trades, bt._config.asset_class_configs, "2024-01-03"
            )
        assert pricer.valuation_calls == []
        assert leg.risk_measures == {}

    def test_commit_pricing_inputs_use_the_tuple_key(self):
        bt, _pricer = self._engine(("equity", "spot"))
        cfg = bt._config.asset_class_configs[("equity", "spot")]
        cfg.record_pricing_inputs = True
        order = Order(
            order_id="o1",
            legs=(
                OrderLeg(
                    side=OrderSide.BUY,
                    quantity=1.0,
                    contract=Contract(
                        class_ticker=ClassTicker("TEST"),
                        ticker=Ticker("TEST"),
                        asset_class="equity",
                    ),
                ),
            ),
        )
        bt._order_mapping_builder.add_order("o1", "a1", "t1", "s1")
        fill = LegFill(
            contract=Contract(
                class_ticker=ClassTicker("TEST"),
                ticker=Ticker("TEST"),
                asset_class="equity",
            ),
            signed_size=1.0,
            price=100.0,
        )
        record = types.SimpleNamespace(
            per_action_fill_status={"a1": {"t1": {"s1": (fill,)}}}
        )
        structure = _build_structure_from_order(
            order,
            "2024-01-03",
            None,
            record,
            (
                LegSpec(
                    ContractSpec(
                        class_ticker=ClassTicker("TEST"),
                        ticker=Ticker("TEST"),
                    ),
                    Side.LONG,
                    1.0,
                ),
            ),
            bt._order_mapping_builder,
            bt._config.asset_class_configs,
        )
        assert structure.legs[0].pricing_inputs == {"spot": [101.0]}


# --- corrective regression tests (multi-leg close, staggered Summary,
# --- re-entrancy, whole-book commit, tags wiring) ----------------------


def _engine_with_signal(
    simple_csv, side_effect, start="2024-01-02", end="2024-01-05"
):
    backend = CsvBackend(base_dir=simple_csv)
    data_feed = DataFeed(backend)
    pricer = EquityPricer(EquityPriceProvider(data_feed))
    config = AssetClassConfig(pricer=pricer, risk_measures=[])
    signal = _make_mock_signal()
    signal.generate_action_groups.side_effect = side_effect
    return Backtester(
        BacktestConfig(
            signal=signal,
            start_date=start,
            end_date=end,
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
    )


def _orders_engine(simple_csv, orders, start="2024-01-02", end="2024-01-05"):
    return _engine_with_signal(
        simple_csv,
        lambda data_view, action_group_log=None, position_book=None: list(
            orders.get(data_view.date, [])
        ),
        start,
        end,
    )


def _open_then_modify(simple_csv, sizes, modify):
    """Open one structure on 01-02, then apply ``modify(holding)`` on 01-03.

    ``sizes`` is ``[(ticker, signed_size), ...]``.  The modification action is
    built from the live holding, so a partial/unwind case does not hard-code
    the minted trade and structure ids.
    """

    def side_effect(data_view, action_group_log=None, position_book=None):
        if data_view.date == "2024-01-02":
            legs = tuple(
                LegSpec(
                    ContractSpec(
                        class_ticker=ClassTicker(ticker),
                        ticker=Ticker(ticker),
                        asset_class="equity",
                    ),
                    Side.LONG if size >= 0 else Side.SHORT,
                    abs(size),
                )
                for ticker, size in sizes
            )
            return [
                _group(
                    Action(
                        type=ActionType.NEW,
                        spec=TradeSpec(structures=(StructureSpec(legs=legs),)),
                    )
                )
            ]
        if data_view.date == "2024-01-03":
            return [modify(position_book.holdings(sizes[0][0])[0])]
        return []

    bt = _engine_with_signal(simple_csv, side_effect, end="2024-01-05")
    return bt, bt.run()


class TestMultiLegFullClose:
    """B1: a full-structure UNWIND closes every leg, regardless of sign."""

    @staticmethod
    def _leg(ticker, size):
        return LegSpec(
            ContractSpec(
                class_ticker=ClassTicker(ticker),
                ticker=Ticker(ticker),
                asset_class="equity",
            ),
            Side.LONG if size >= 0 else Side.SHORT,
            abs(size),
        )

    def _run(self, simple_csv, sizes):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                structure = StructureSpec(
                    legs=tuple(self._leg(t, s) for t, s in sizes)
                )
                return [
                    _group(
                        Action(
                            type=ActionType.NEW,
                            spec=TradeSpec(structures=(structure,)),
                        )
                    )
                ]
            if data_view.date == "2024-01-03":
                holding = position_book.holdings(sizes[0][0])[0]
                return [
                    _unwind(
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    )
                ]
            return []

        bt = _engine_with_signal(simple_csv, side_effect)
        return bt, bt.run()

    def _assert_full_close(self, bt, result):
        trade = result.trade_history[0]
        structure = trade.structure_history[0]
        assert [leg.current_size for leg in structure.legs] == [0.0, 0.0]
        assert structure not in trade.active_structures
        assert structure in trade.structure_history
        assert trade.exit_date == "2024-01-03"
        assert bt.active_trades == []
        close_record = result.execution_log[-1]
        assert close_record.outcome is ExecutionOutcome.FILLED
        assert len(close_record.fills) == 1

    def test_same_sign_multi_leg_full_close(self, simple_csv):
        bt, result = self._run(simple_csv, [("TEST", 10), ("TESTY", 5)])
        self._assert_full_close(bt, result)

    def test_opposing_sign_multi_leg_full_close(self, simple_csv):
        bt, result = self._run(simple_csv, [("TEST", 10), ("TESTY", -5)])
        structure = result.trade_history[0].structure_history[0]
        # Explicitly pin no half-close: both legs are flat.
        assert all(leg.current_size == 0.0 for leg in structure.legs)
        self._assert_full_close(bt, result)


class TestMultiLegPartialModification:
    """A homogeneous multi-leg modification lands per leg through commit.

    The pre-fix engine refused this path outright; these two cases are what
    exercise it past conversion, so a per-leg drift from what was executed is
    caught at the book rather than at the converter.
    """

    SIZES = [("TEST", 10), ("TESTY", 20)]

    def test_multi_leg_partial_add_lands_per_leg(self, simple_csv):
        bt, result = _open_then_modify(
            simple_csv,
            self.SIZES,
            lambda holding: _new_trade(
                "TEST", 5,
                trade_id=holding.trade_id,
                structure_id=holding.structure_id,
            ),
        )
        trade = result.trade_history[0]
        structure = trade.structure_history[0]
        assert [leg.current_size for leg in structure.legs] == [15.0, 30.0]
        assert structure in trade.active_structures
        assert trade.exit_date is None
        assert bt.active_trades == [trade]

    def test_multi_leg_partial_unwind_lands_per_leg(self, simple_csv):
        bt, result = _open_then_modify(
            simple_csv,
            self.SIZES,
            lambda holding: _unwind(
                trade_id=holding.trade_id,
                structure_id=holding.structure_id,
                size=4,
            ),
        )
        trade = result.trade_history[0]
        structure = trade.structure_history[0]
        assert [leg.current_size for leg in structure.legs] == [6.0, 12.0]
        assert structure in trade.active_structures
        assert trade.exit_date is None
        assert bt.active_trades == [trade]


class _FillAtPriceBackend(ExecutionBackend):
    """A backend that fills every leg at a caller-chosen price per date.

    The engine still marks the book from the real pricer, so the fill price and
    ``leg.current_price`` differ by construction -- which is the only way to
    see which one ``apply_deltas`` consumed.
    """

    def __init__(self, prices_by_date):
        self._prices = dict(prices_by_date)

    def execute_group(self, order_group, ctx):
        fills = {}
        probe_status = {}
        for order in order_group.orders:
            fills[order.order_id] = tuple(
                LegFill(
                    contract=leg.contract,
                    signed_size=signed_order_quantity(leg),
                    price=self._prices[ctx.date],
                )
                for leg in order.legs
            )
            probe_status[order.order_id] = OrderOutcome.FILLED
        return ExecutionGroupRecord(
            order_group=order_group,
            date=ctx.date,
            outcome=ExecutionOutcome.FILLED,
            probe_status=probe_status,
            fills=fills,
        )


class TestCommitUsesTheFillPriceNotTheMark:
    """The fill price re-weights entry_price; the leg's mark is never written.

    Open 100 units on day 1 at 100.0, then partial-add 50 on day 3 at 200.0
    while the pricer has already marked the leg at 120.0.  The fill-weighted
    entry price is ``133.333...``; threading ``leg.current_price`` would give
    ``106.666...`` instead.
    """

    #: The pricer's closes: the mark on the add date is 120.0, the fill 200.0.
    CLOSES = [
        ("2024-01-02", 100.0),
        ("2024-01-03", 110.0),
        ("2024-01-04", 120.0),
    ]
    FILLS = {"2024-01-02": 100.0, "2024-01-04": 200.0}

    def _base_dir(self, tmp_path):
        (tmp_path / "TEST_eod.csv").write_text(
            "date,close\n" + "\n".join(f"{d},{p}" for d, p in self.CLOSES)
        )
        (tmp_path / "instruments.csv").write_text(_INSTRUMENTS_CSV)
        (tmp_path / "series_meta.csv").write_text(_SERIES_META_CSV)
        # A holiday-free window: a masked close would freeze the mark and
        # weaken the fill-vs-mark assertion below.
        holidays_dir = tmp_path / "holidays"
        holidays_dir.mkdir()
        (holidays_dir / "US.csv").write_text("date\n2024-02-02\n")
        return str(tmp_path)

    def test_entry_price_uses_the_fill_price_and_the_mark_survives(
        self, tmp_path
    ):
        base = self._base_dir(tmp_path)
        data_feed = DataFeed(CsvBackend(base_dir=base))
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-04":
                holding = position_book.holdings("TEST")[0]
                return [
                    _new_trade(
                        "TEST", 50,
                        trade_id=holding.trade_id,
                        structure_id=holding.structure_id,
                    )
                ]
            return []

        signal = _make_mock_signal()
        signal.generate_action_groups.side_effect = side_effect
        bt = Backtester(
            BacktestConfig(
                signal=signal,
                start_date="2024-01-02",
                end_date="2024-01-04",
                asset_class_configs={("equity", "spot"): config},
                calendar_provider=CalendarProvider(data_feed),
                simulation_calendar_codes=None,
                data_feed=data_feed,
                execution_backend=_FillAtPriceBackend(self.FILLS),
            )
        )
        result = bt.run()

        trade = result.trade_history[0]
        structure = trade.active_structures[0]
        leg = structure.legs[0]
        assert leg.current_size == 150.0
        # (100.0 * 100 + 200.0 * 50) / 150 -- the two execution prices.
        assert leg.entry_price == pytest.approx(133.33333333333333)
        # The mark-weighted answer would have been 106.666..., not 133.333....
        assert leg.entry_price != pytest.approx(106.66666666666667)
        # The mark still comes from the pricer, never from the fill.
        assert leg.current_price == pricer.price(leg.contract, "2024-01-04")
        assert leg.current_price == pytest.approx(120.0)


class TestApplyDeltasCommit:
    """Commit-path closes: exact and under-close.

    A *tolerance* close is book-level only.  There is no pre-commit quantity
    check any more: an over-close reaches ``apply_deltas`` and fails there as a
    sign flip, so the magnitude bound and the flip are one guard, not two.
    """

    def test_exact_close_zeroes_every_leg_and_exits(self, simple_csv):
        bt, result = _open_then_modify(
            simple_csv,
            [("TEST", 10)],
            lambda holding: _unwind(
                trade_id=holding.trade_id,
                structure_id=holding.structure_id,
            ),
        )
        trade = result.trade_history[0]
        structure = trade.structure_history[0]
        assert [leg.current_size for leg in structure.legs] == [0.0]
        assert structure not in trade.active_structures
        assert structure in trade.structure_history
        assert trade.exit_date == "2024-01-03"
        assert bt.active_trades == []

    def test_under_close_keeps_the_structure_live(self, simple_csv):
        bt, result = _open_then_modify(
            simple_csv,
            [("TEST", 10)],
            lambda holding: _unwind(
                trade_id=holding.trade_id,
                structure_id=holding.structure_id,
                size=4,
            ),
        )
        trade = result.trade_history[0]
        structure = trade.structure_history[0]
        assert [leg.current_size for leg in structure.legs] == [6.0]
        assert structure in trade.active_structures
        assert trade.exit_date is None


class TestStaggeredStructureCloseSummary:
    """B2: each structure's P&L window is its own accrual, not the trade's."""

    def _run(self, simple_csv):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [
                    _group(
                        Action(
                            type=ActionType.NEW,
                            spec=TradeSpec(
                                structures=(
                                    StructureSpec(
                                        legs=(
                                            LegSpec(
                                                ContractSpec(
                                                    class_ticker=ClassTicker("TEST"),
                                                    ticker=Ticker("TEST"),
                                                    asset_class="equity",
                                                ),
                                                Side.LONG,
                                                10.0,
                                            ),
                                        )
                                    ),
                                    StructureSpec(
                                        legs=(
                                            LegSpec(
                                                ContractSpec(
                                                    class_ticker=ClassTicker("TESTX"),
                                                    ticker=Ticker("TESTX"),
                                                    asset_class="equity",
                                                ),
                                                Side.LONG,
                                                5.0,
                                            ),
                                        )
                                    ),
                                )
                            ),
                        )
                    )
                ]
            if data_view.date in {"2024-01-03", "2024-01-08"}:
                trade = position_book.trades[0]
                return [
                    _unwind(
                        trade_id=trade.trade_id,
                        structure_id=trade.structures[0].structure_id,
                    )
                ]
            return []

        bt = _engine_with_signal(
            simple_csv, side_effect, end="2024-01-08"
        )
        return bt.run()

    def test_staggered_close_summary_aligns_each_structure(
        self, simple_csv, monkeypatch
    ):
        from backtester.analysis.reports import REPORTS, BaseReport

        result = self._run(simple_csv)
        captured = {}

        class RowProbeReport(BaseReport):
            def build(self, summary, trades, dataset, report_config,
                      output_name):
                captured["base"] = dataset.base
                return {output_name: pd.DataFrame([{"probe": True}])}

        # Registered before construction: the spec is validated against
        # ``REPORTS`` as it stands, so the probe has to be there first.
        monkeypatch.setitem(REPORTS, "row_probe", RowProbeReport)
        summary = Summary(
            {"reports": {"equity_curve": True, "row_probe": True}}
        )
        generated = summary.generate(
            list(result.trade_history), None, list(result.trading_days),
        )
        ec = generated["equity_curve"]
        # US calendar: 01-04 is a holiday, 01-06/07 a weekend.
        assert list(ec.index) == [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-08",
        ]

        trade = result.trade_history[0]
        s1_id = trade.structure_history[0].structure_id
        s2_id = trade.structure_history[1].structure_id
        by_id = {d["structure_id"]: d for d in captured["base"]}

        assert list(by_id[s1_id]["gross"].index) == [
            "2024-01-02", "2024-01-03",
        ]
        assert by_id[s1_id]["gross"].sum() == pytest.approx(10.0)
        assert list(by_id[s2_id]["gross"].index) == [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-08",
        ]
        # Fixture-derived values: TESTX carries a 50x multiplier (reference
        # data), and 01-04 remains a loop day (simulation_calendar_codes is
        # None) but has no observation, so its P&L is NaN -- skipped by the
        # pandas sum, i.e. 0 for aggregation.
        assert by_id[s2_id]["gross"].sum() == pytest.approx(1000.0)

        # Final cumulative P&L is the sum of both structures' realised P&L.
        assert ec.loc["2024-01-08", "gross"] == pytest.approx(1010.0)
        # Structure 1 contributes nothing after 2024-01-03: the daily
        # increments from the third row onward are structure 2 alone
        # (0 on the observation-less 01-04, then 500, then 250).
        assert ec["gross"].diff().iloc[2:].tolist() == pytest.approx(
            [0.0, 500.0, 250.0]
        )


class TestRunReentrancy:
    """B3: a second run starts from clean run-scoped state."""

    ORDERS = {
        "2024-01-02": [_new_trade("TEST", 100)],
        "2024-01-03": [_unwind()],
    }

    def _equity(self, result):
        summary = Summary({"reports": {"equity_curve": True}})
        return summary.generate(
            list(result.trade_history), None, list(result.trading_days),
        )["equity_curve"]

    def test_run_is_reentrant_and_empty_run_resets_state(self, simple_csv):
        bt = _orders_engine(simple_csv, self.ORDERS)
        first = bt.run()
        first_ids = {id(trade) for trade in bt.trade_history}
        second = bt.run()

        assert len(second.trade_history) == len(first.trade_history) == 1
        assert not any(id(trade) in first_ids for trade in bt.trade_history)
        assert [
            len(leg.daily_total_pnl)
            for trade in second.trade_history
            for structure in trade.structure_history
            for leg in structure.legs
        ] == [
            len(leg.daily_total_pnl)
            for trade in first.trade_history
            for structure in trade.structure_history
            for leg in structure.legs
        ]
        fresh = _orders_engine(simple_csv, self.ORDERS).run()
        pd.testing.assert_frame_equal(
            self._equity(second), self._equity(fresh)
        )

        # An empty-calendar run must clear run-scoped state even though it
        # early-returns before the daily loop.
        bt._config.start_date = "2024-01-06"
        bt._config.end_date = "2024-01-07"
        empty = bt.run()
        assert empty.trading_days == ()
        assert bt.action_group_log.records == ()
        assert bt.execution_log.records == ()
        assert bt.active_trades == []
        assert bt.trade_history == []

        bt._config.start_date = "2024-01-02"
        bt._config.end_date = "2024-01-05"
        third = bt.run()
        assert len(third.trade_history) == 1


class TestWholeBookUnwindCommit:
    """Whole-book UNWIND closes every trade and structure atomically."""

    def test_whole_book_unwind_closes_all_trades_and_structures(
        self, simple_csv
    ):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                two_structure = _group(
                    Action(
                        type=ActionType.NEW,
                        spec=TradeSpec(
                            structures=(
                                StructureSpec(
                                    legs=(
                                        LegSpec(
                                            ContractSpec(
                                                class_ticker=ClassTicker("TEST"),
                                                ticker=Ticker("TEST"),
                                                asset_class="equity",
                                            ),
                                            Side.LONG,
                                            10.0,
                                        ),
                                    )
                                ),
                                StructureSpec(
                                    legs=(
                                        LegSpec(
                                            ContractSpec(
                                                class_ticker=ClassTicker("TESTX"),
                                                ticker=Ticker("TESTX"),
                                                asset_class="equity",
                                            ),
                                            Side.LONG,
                                            5.0,
                                        ),
                                    )
                                ),
                            )
                        ),
                    )
                )
                return [two_structure, _new_trade("TESTX", 7)]
            if data_view.date == "2024-01-03":
                return [_unwind()]
            return []

        bt = _engine_with_signal(simple_csv, side_effect)
        result = bt.run()

        assert len(result.trade_history) == 2
        for trade in result.trade_history:
            assert trade.exit_date == "2024-01-03"
            for structure in trade.structure_history:
                for leg in structure.legs:
                    assert leg.current_size == 0.0
        assert [
            len(trade.structure_history) for trade in result.trade_history
        ] == [2, 1]
        assert bt.active_trades == []
        close_record = result.execution_log[-1]
        assert close_record.outcome is ExecutionOutcome.FILLED
        assert len(close_record.order_group.orders) == 3


class TestLegSpecTagsWiring:
    """LegSpec.tags must reach LegState.tags at commit."""

    def test_leg_spec_tags_reach_leg_state(self, simple_csv):
        def side_effect(data_view, action_group_log=None, position_book=None):
            if data_view.date == "2024-01-02":
                return [
                    _group(
                        Action(
                            type=ActionType.NEW,
                            spec=TradeSpec(
                                structures=(
                                    StructureSpec(
                                        legs=(
                                            LegSpec(
                                                ContractSpec(
                                                    class_ticker=ClassTicker("TEST"),
                                                    ticker=Ticker("TEST"),
                                                    asset_class="equity",
                                                ),
                                                Side.LONG,
                                                10.0,
                                                tags=("alpha", "hedge"),
                                            ),
                                        )
                                    ),
                                )
                            ),
                        )
                    )
                ]
            return []

        bt = _engine_with_signal(simple_csv, side_effect)
        result = bt.run()
        leg_state = result.trade_history[0].structure_history[0].legs[0]
        assert leg_state.tags == ["alpha", "hedge"]


# --- synthesis stage ---------------------------------------------------


def _synthesised_group(ticker, size):
    """A group shaped the way a synthesis rule emits one: no stamp."""
    structure = StructureSpec(
        legs=(
            LegSpec(
                ContractSpec(
                    class_ticker=ClassTicker(ticker),
                    ticker=Ticker(ticker),
                    asset_class="equity",
                ),
                Side.LONG,
                size,
            ),
        )
    )
    return ActionGroup(
        actions=(
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=(structure,)),
            ),
        ),
    )


class TestSynthesisStage:
    """Synthesis runs between the log and conversion, on every loop day."""

    def _config(self, simple_csv, signal):
        data_feed = DataFeed(CsvBackend(base_dir=simple_csv))
        return BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-09",
            asset_class_configs={
                ("equity", "spot"): AssetClassConfig(
                    pricer=EquityPricer(EquityPriceProvider(data_feed)),
                    risk_measures=[],
                )
            },
            calendar_provider=CalendarProvider(data_feed),
            data_feed=data_feed,
        )

    def test_a_quiet_day_still_runs_synthesis_and_executes(self, simple_csv):
        """A signal that emits nothing must not skip the synthesis stage."""
        signal = _make_mock_signal(orders_lookup={})

        def auto_unwind(records, ctx):
            assert records == ()
            if ctx.date != "2024-01-02":
                return []
            return [_synthesised_group("TEST", 100)]

        signal.synthesis_rules = (SynthesisRule("auto_unwind", auto_unwind),)
        bt = Backtester(self._config(simple_csv, signal))

        result = bt.run()

        assert [trade.entry_date for trade in result.trade_history] == [
            "2024-01-02"
        ]
        assert len(result.active_trades) == 1
        assert len(result.execution_log) == 1
        (record,) = bt.action_group_log.records
        # The rule's declared name, stamped by the log.
        assert record.action_group.provenance == "auto_unwind"
        assert record.outcome is ExecutionOutcome.FILLED

    def test_a_declared_rule_adds_an_order_group_in_the_same_loop(
        self, simple_csv
    ):
        signal = _make_mock_signal(
            orders_lookup={"2024-01-02": [_new_trade("TEST", 100)]}
        )

        def hedge_rebalance(records, ctx):
            if ctx.date != "2024-01-02":
                return []
            return [_synthesised_group("TESTY", 50)]

        signal.synthesis_rules = (
            SynthesisRule("hedge_rebalance", hedge_rebalance),
        )
        bt = Backtester(self._config(simple_csv, signal))

        result = bt.run()

        assert len(result.trade_history) == 2
        assert len(result.execution_log) == 2
        signal_record, rule_record = bt.action_group_log.records
        for record in (signal_record, rule_record):
            assert record.outcome is ExecutionOutcome.FILLED
            assert set(record.per_action_fill_status) == set(record.action_ids)
        assert signal_record.action_group.provenance == PROVENANCE_SIGNAL
        assert rule_record.action_group.provenance == "hedge_rebalance"
        assert sorted(
            leg.contract.ticker.value
            for trade in result.trade_history
            for structure in trade.structure_history
            for leg in structure.legs
        ) == ["TEST", "TESTY"]

    def test_conversion_must_produce_one_order_group_per_record(
        self, simple_csv, monkeypatch
    ):
        signal = _make_mock_signal(
            orders_lookup={"2024-01-02": [_new_trade("TEST", 100)]}
        )
        original = engine_module.build_order_groups

        def truncating(records, ctx, mapping_builder=None):
            assert len(records) > 0, "the guard needs a day with records"
            return original(records, ctx, mapping_builder)[:-1]

        monkeypatch.setattr(engine_module, "build_order_groups", truncating)
        bt = Backtester(self._config(simple_csv, signal))

        with pytest.raises(
            RuntimeError, match="one order group per record"
        ):
            bt.run()


class TestBacktesterStateIsReadOnly:
    def test_state_reads_but_does_not_assign_from_outside(self):
        """The engine owns its book.

        The positive read keeps this honest: the guard is a missing setter on a
        published name, not a renamed attribute a caller can no longer find.
        """
        bt = _bare_engine()
        assert bt.action_group_log is not None
        assert bt.active_trades == []
        with pytest.raises(AttributeError):
            bt.active_trades = []

    def test_a_finished_run_seals_both_logs(self, simple_csv):
        bt = _orders_engine(
            simple_csv, {"2024-01-02": [_new_trade("TEST", 100)]}
        )
        bt.run()

        # The properties still hand back the logs; they are just read-only.
        assert bt.action_group_log.records
        assert bt.execution_log.records
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.action_group_log.append(
                _new_trade("TEST", 1),
                "2024-01-03",
                provenance=PROVENANCE_SIGNAL,
            )

    def test_an_empty_calendar_run_seals_both_logs(self, simple_csv):
        bt = _orders_engine(simple_csv, {}, start="2024-01-06", end="2024-01-07")

        result = bt.run()

        assert result.trading_days == ()
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.action_group_log.append(
                _new_trade("TEST", 1),
                "2024-01-03",
                provenance=PROVENANCE_SIGNAL,
            )
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.execution_log.append(None)

    def test_an_empty_run_returns_an_empty_mapping(self, simple_csv):
        bt = _orders_engine(
            simple_csv, {}, start="2024-01-06", end="2024-01-07"
        )

        result = bt.run()

        assert isinstance(result.order_mapping, OrderMapping)
        assert result.order_mapping.ownership == ()
        assert result.order_mapping.group_pairs == ()
        # The property and the result are one object: an empty run is the same
        # shape as a normal one, not a result-only mapping the engine cannot
        # reach.
        assert bt.order_mapping is result.order_mapping
        # The field has no default any more: a result cannot omit the mapping.
        with pytest.raises(TypeError):
            BacktestResult(
                trade_history=(),
                trading_days=(),
                active_trades=(),
                last_processed_date="",
            )
