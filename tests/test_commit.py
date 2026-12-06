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
    _group,
    _new_trade,
    _unwind,
    _make_mock_signal,
    _INSTRUMENTS_CSV,
    _SERIES_META_CSV,
    _engine_with_signal,
    _bare_backtester,
)


class TestCommitPreconditionTripwire:
    """The commit guard fires independently of the upstream guards."""

    def _engine(self, simple_csv):
        backend = CsvBackend(base_dir=simple_csv)
        data_feed = DataFeed(backend)
        pricer = EquityPricer(EquityPriceProvider(data_feed))
        config = AssetClassConfig(pricer=pricer, risk_measures=[])
        bt_config = BacktestConfig(
            signal=_make_mock_signal(orders_lookup={}),
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        self._bt_config = bt_config
        return Backtester(bt_config)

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
            config=self._bt_config,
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
                self._bt_config.asset_class_configs, order_group, record,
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
                self._bt_config.asset_class_configs, order_group, record,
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
                self._bt_config.asset_class_configs, order_group, record,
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
                self._bt_config.asset_class_configs, order_group, record,
                "2024-01-03",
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
    """A full-structure UNWIND closes every leg, regardless of sign."""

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
    """Each structure's P&L window is its own accrual, not the trade's."""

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


class TestCommitFillCountGuard:
    """``commit`` is the package's only fill-count check (F11b)."""

    def _record_and_group(self, bt, bt_config):
        record = bt.action_group_log.append(
            _new_trade("TEST", 40.0), "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        ctx = AggregationContext(
            date="2024-01-02",
            action_group_log=ActionGroupLog(),
            execution_log=None,
            position_book=PositionBook(),
            calendar=None,
            config=bt_config,
        )
        order_group = action_group_to_order_group(
            record.action_group, ctx, bt._order_mapping_builder,
        )
        return record, order_group

    def test_a_creating_order_with_fewer_fills_than_legs_is_refused(
        self, simple_csv,
    ):
        # A modification path would hit ``_assert_fills_match`` instead, whose
        # message is "leg count does not match its fills" -- a different guard.
        bt, bt_config = _bare_backtester(simple_csv)
        record, order_group = self._record_and_group(bt, bt_config)
        order = order_group.orders[0]
        trade_id = bt._order_mapping_builder.trade_for_order(order.order_id)
        structure_id = bt._order_mapping_builder.structure_for_order(
            order.order_id
        )
        assert len(order.legs) == 1
        record.finalize(
            ExecutionOutcome.FILLED,
            {record.action_ids[0]: {trade_id: {structure_id: ()}}},
        )

        with pytest.raises(RuntimeError, match="fill count does not match"):
            commit_order_group(
                bt.active_trades, bt.trade_history,
                bt._order_mapping_builder, bt_config.asset_class_configs,
                order_group, record, "2024-01-02",
            )
