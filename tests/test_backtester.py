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
    _unwind,
    _make_mock_signal,
    _bare_engine,
    _RiskPricer,
    _engine_with_signal,
    _bare_backtester,
)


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

    def test_the_engine_has_no_calendar_gate(self, simple_csv):
        """No engine gate; the masked holiday row blocks at execution."""
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])

        # 2024-01-04 is a US holiday, has a price row, and the US+UK union
        # keeps the day: execution blocks on the masked price, not on a gate.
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
    """The real SMA example once, over a window that still spans both exits.

    The full 2000-2025 run cost 72 s for one fixture.  2008-01-01 is the
    earliest start that leaves the 50-day window warm before the 2009 dates,
    and 2008-06-12 is the first HK exit the narrowed run reproduces -- from
    there on its 2800.HK exits are the full run's first nine, so the two dates
    the gating tests pin (2009-01-29, 2012-04-05) are still inside the window.
    """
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
            start_date="2008-01-01",
            end_date="2012-06-30",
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


@pytest.mark.integration
class TestSmaCalendarGating:
    """Real repo prices and the real HK calendar; skipped without fixtures."""

    FOUR = ("2009-01-26", "2009-01-27", "2009-01-28", "2012-04-04")

    def test_no_action_group_record_exists_on_the_four_hk_closed_days(
        self, sma_run
    ):
        """An absence, so its non-vacuity rests on the run emitting at all.

        The two exit dates pinned in ``test_the_trades_close_on_the_next_open
        _day`` prove the run reaches those days: 2009-01-29 closes the
        position opened before the 01-26/27/28 holidays, and 2012-04-05 the
        one held through 04-04.
        """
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
        """No rejection path: 80 records, every one carries its facts."""
        bt, _result, _warnings = sma_run
        records = bt.action_group_log.records
        assert len(records) == 80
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

    def _engine(self, key, pricer=None, risk_measures=(),
                record_pricing_inputs=False):
        pricer = _RecordingPricer() if pricer is None else pricer
        signal = MagicMock()
        signal.synthesis_rules = ()
        bt_config = BacktestConfig(
            signal=signal,
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={
                key: AssetClassConfig(
                    pricer=pricer,
                    risk_measures=list(risk_measures),
                    record_pricing_inputs=record_pricing_inputs,
                )
            },
            calendar_provider=CalendarProvider(MagicMock()),
            data_feed=MagicMock(),
        )
        self._bt_config = bt_config
        bt = Backtester(bt_config)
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
        compute_daily_pnl(bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03")
        assert pricer.price_calls == ["2024-01-03"]

    def test_pnl_rejects_a_bare_asset_class_key(self):
        bt, _pricer = self._engine("equity")
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_daily_pnl(bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03")

    def test_risk_uses_the_tuple_key(self):
        bt, pricer = self._engine(("equity", "spot"), risk_measures=["delta"])
        compute_risk_measures(bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03")
        assert pricer.valuation_calls == ["2024-01-03"]

    def test_risk_none_is_missing_data_and_pads_nan(self):
        # ``None`` from a pricer is the sanctioned data-missing signal: the
        # existing series gets a NaN and nothing raises.  An empty dict is a
        # different case (see ``test_risk_partial_dict_raises``).
        pricer = _NoRiskPricer()
        bt, _pricer = self._engine(
            ("equity", "spot"), pricer=pricer, risk_measures=["delta"],
        )
        leg = bt.active_trades[0].active_structures[0].legs[0]
        leg.risk_measures["delta"] = [1.0]

        compute_risk_measures(
            bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03"
        )

        assert pricer.valuation_calls == ["2024-01-03"]
        assert len(leg.risk_measures["delta"]) == 2
        assert np.isnan(leg.risk_measures["delta"][-1])

    def test_risk_empty_dict_raises(self):
        # The complement of the ``None`` branch: a dict means the pricer
        # answered, so a measure it omits cannot be supplied.
        bt, _pricer = self._engine(
            ("equity", "spot"), pricer=_EmptyRiskPricer(),
            risk_measures=["delta"],
        )
        with pytest.raises(ValueError, match=r"returned no \['delta'\]"):
            compute_risk_measures(
                bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03"
            )

    def test_risk_bare_key_raises_like_pnl(self):
        bt, pricer = self._engine("equity", risk_measures=["delta"])
        leg = bt.active_trades[0].active_structures[0].legs[0]
        # The risk path now refuses an unknown config exactly as the P&L path
        # does: same exception, same message, and the pricer is never asked.
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_risk_measures(
                bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03"
            )
        with pytest.raises(ValueError, match="Unknown instrument"):
            compute_daily_pnl(
                bt.active_trades, self._bt_config.asset_class_configs, "2024-01-03"
            )
        assert pricer.valuation_calls == []
        assert leg.risk_measures == {}

    def test_commit_pricing_inputs_use_the_tuple_key(self):
        bt, _pricer = self._engine(
            ("equity", "spot"), record_pricing_inputs=True,
        )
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
            self._bt_config.asset_class_configs,
        )
        assert structure.legs[0].pricing_inputs == {"spot": [101.0]}


# --- corrective regression tests (multi-leg close, staggered Summary,
# --- re-entrancy, whole-book commit, tags wiring) ----------------------


def _orders_engine(simple_csv, orders, start="2024-01-02", end="2024-01-05"):
    return _engine_with_signal(
        simple_csv,
        lambda data_view, action_group_log=None, position_book=None: list(
            orders.get(data_view.date, [])
        ),
        start,
        end,
    )


class TestRunReentrancy:
    """A second run starts from clean run-scoped state."""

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
        # early-returns before the daily loop.  These two assignments stay
        # private on purpose: the same instance must reset, and a freshly
        # constructed Backtester could not show that.
        bt._config.start_date, bt._config.end_date = "2024-01-06", "2024-01-07"
        empty = bt.run()
        assert empty.trading_days == ()
        assert bt.action_group_log.records == ()
        assert bt.execution_log.records == ()
        assert bt.active_trades == []
        assert bt.trade_history == []

        bt._config.start_date, bt._config.end_date = "2024-01-02", "2024-01-05"
        third = bt.run()
        assert len(third.trade_history) == 1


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


class TestBacktesterPropertiesRefuseAssignment:
    """The run owns its state; the properties are reads, not handles (F10)."""

    PROPERTIES = (
        "active_trades",
        "trade_history",
        "trading_days",
        "action_group_log",
        "execution_log",
        "order_mapping",
    )

    @pytest.mark.parametrize("name", PROPERTIES)
    def test_the_property_refuses_assignment(self, simple_csv, name):
        bt, _ = _bare_backtester(simple_csv)

        with pytest.raises(AttributeError):
            setattr(bt, name, None)


def test_every_exported_name_resolves():
    """``__all__`` is the package's promise; a typo in it is a broken import."""
    import backtester

    missing = [name for name in backtester.__all__ if not hasattr(backtester, name)]

    assert missing == []
    assert len(backtester.__all__) == len(set(backtester.__all__))
