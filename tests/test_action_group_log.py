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
    _engine_with_signal,
)


def _group_of(*actions):
    return ActionGroup(
        action_group_id=None,
        actions=tuple(actions),
    )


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
        bt_config = BacktestConfig(
            signal=_make_mock_signal(),
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
        self._bt_config = bt_config
        return Backtester(bt_config)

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
            config=self._bt_config if bt is not None else None,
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
    """Two same-day actions may not target one structure."""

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
