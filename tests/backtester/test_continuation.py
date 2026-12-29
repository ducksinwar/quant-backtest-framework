"""Continuation: ``Backtester.run(initial_state=...)`` restores and accumulates."""

import copy
import dataclasses
from unittest.mock import MagicMock

import pandas as pd
import pytest

from backtester import (
    Action,
    ActionGroup,
    ActionGroupLog,
    ActionGroupRecord,
    ActionType,
    AssetClassConfig,
    BacktestConfig,
    Backtester,
    BacktestResult,
    BaseSignal,
    CalendarProvider,
    ClassTicker,
    ContractSpec,
    CostModel,
    CsvBackend,
    DataFeed,
    EquityCostCalculator,
    EquityPriceProvider,
    EquityPricer,
    ExecutionGroupLog,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegSpec,
    OrderMapping,
    PROVENANCE_SIGNAL,
    Side,
    StructureSpec,
    Summary,
    Ticker,
    TradeSpec,
)
from backtester.pipeline.order_mapping import OrderMappingBuilder
from support import _new_trade, _unwind


def _engine(
    simple_csv,
    signal,
    start,
    end,
    *,
    calendar_codes=None,
    risk_measures=(),
    pricer=None,
):
    backend = CsvBackend(base_dir=simple_csv)
    data_feed = DataFeed(backend)
    if pricer is None:
        pricer = EquityPricer(EquityPriceProvider(data_feed))
    config = AssetClassConfig(
        pricer=pricer,
        risk_measures=list(risk_measures),
    )
    return Backtester(
        BacktestConfig(
            signal=signal,
            start_date=start,
            end_date=end,
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=calendar_codes,
            data_feed=data_feed,
        )
    )


def _fn_signal(handler):
    signal = MagicMock()
    signal.generate_action_groups.side_effect = handler
    signal.synthesis_rules = ()
    return signal


def _quiet_signal():
    return _fn_signal(lambda data_view, log=None, book=None: [])


class _EquityWithDelta:
    """Delegate to EquityPricer, and report one real risk measure."""

    def __init__(self, inner):
        self._inner = inner

    def resolve_instrument(self, leg, trade_date):
        return self._inner.resolve_instrument(leg, trade_date)

    def price(self, contract, date):
        return self._inner.price(contract, date)

    def risk_measures(self, contract, date, measures):
        return {name: 1.0 for name in measures}

    def pricing_inputs(self, contract, date):
        return self._inner.pricing_inputs(contract, date)

    def compute_cost_exposure(self, contract, date):
        return self._inner.compute_cost_exposure(contract, date)

    def complete_contract(self, contract, date):
        return self._inner.complete_contract(contract, date)


def _two_structure_trade(size_a=100, size_b=50):
    structures = []
    for size in (size_a, size_b):
        structures.append(
            StructureSpec(
                legs=(
                    LegSpec(
                        contract_spec=ContractSpec(
                            class_ticker=ClassTicker("TEST"),
                            ticker=Ticker("TEST"),
                            asset_class="equity",
                        ),
                        side=Side.LONG,
                        size=size,
                    ),
                )
            )
        )
    return ActionGroup(
        action_group_id=None,
        actions=(
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=tuple(structures)),
            ),
        ),
    )


def _unwind_structure(position_book, trade_index, structure_index):
    trade = position_book.trades[trade_index]
    structure = trade.structures[structure_index]
    return _unwind(
        trade_id=trade.trade_id, structure_id=structure.structure_id
    )


def _equivalence_plan():
    return {
        "2024-01-02": lambda book: [_two_structure_trade()],
        "2024-01-03": lambda book: [_unwind_structure(book, 0, 1)],
        "2024-01-05": lambda book: [_new_trade("TEST", 40)],
        "2024-01-08": lambda book: [
            _new_trade(
                "TEST", 20, trade_id=book.trades[1].trade_id,
                structure_id=None,
            )
        ],
        "2024-01-09": lambda book: [_unwind()],
    }


def _plan_handler(plan):
    def handler(data_view, log=None, book=None):
        action = plan.get(data_view.date)
        return list(action(book)) if action else []

    return handler


def _norm(value):
    if isinstance(value, float) and value != value:
        return ("nan",)
    if isinstance(value, tuple):
        return tuple(_norm(item) for item in value)
    return value


def _trade_facts(trade):
    return _norm((
        trade.entry_date,
        trade.exit_date,
        tuple(trade.tags or ()),
        tuple(
            (
                structure.entry_date,
                tuple(
                    (
                        leg.contract.class_ticker.value,
                        leg.contract.ticker.value,
                        leg.current_size,
                        leg.entry_price,
                        leg.current_price,
                        tuple(leg.daily_total_pnl),
                        tuple(
                            sorted(
                                (key, tuple(values))
                                for key, values in leg.risk_measures.items()
                            )
                        ),
                    )
                    for leg in structure.legs
                ),
            )
            for structure in trade.structure_history
        ),
    ))


def _result_facts(result):
    return (
        tuple(result.trading_days),
        result.last_processed_date,
        tuple(_trade_facts(trade) for trade in result.trade_history),
        tuple(
            (r.action_group.emission_date, r.outcome, len(r.action_group.actions))
            for r in result.action_group_log
        ),
        tuple(
            (r.date, r.outcome, len(r.order_group.orders))
            for r in result.execution_log
        ),
    )


def _state_snapshot(result):
    def trade_state(trade):
        return (
            trade.trade_id,
            trade.entry_date,
            trade.exit_date,
            tuple(trade.tags or ()),
            tuple(
                (
                    structure.structure_id,
                    structure.entry_date,
                    tuple(
                        (
                            leg.leg_id,
                            leg.current_size,
                            leg.entry_price,
                            leg.current_price,
                            tuple(leg.daily_total_pnl),
                            tuple(
                                sorted(
                                    (key, tuple(values))
                                    for key, values in leg.risk_measures.items()
                                )
                            ),
                        )
                        for leg in structure.legs
                    ),
                )
                for structure in trade.structure_history
            ),
            tuple(s.structure_id for s in trade.active_structures),
        )

    return (
        tuple(result.trading_days),
        result.last_processed_date,
        tuple(trade_state(t) for t in result.trade_history),
        tuple(trade_state(t) for t in result.active_trades),
        tuple(
            (
                r.action_group.action_group_id,
                tuple(a.action_id for a in r.action_group.actions),
                r.action_group.emission_date,
                r.outcome,
                copy.deepcopy(r.per_action_fill_status),
            )
            for r in result.action_group_log
        ),
        tuple(
            (
                r.order_group.order_group_id,
                tuple(o.order_id for o in r.order_group.orders),
                r.date,
                r.outcome,
                copy.deepcopy(r.fills),
                copy.deepcopy(r.probe_status),
            )
            for r in result.execution_log
        ),
    )


def _summary(result):
    cost_model = CostModel(
        calculators={("equity", "spot"): EquityCostCalculator(bps=2.0)}
    )
    summary = Summary({"reports": {"equity_curve": True, "metrics": True}})
    return summary.generate(
        list(result.trade_history),
        cost_model,
        list(result.trading_days),
        execution_log=result.execution_log,
        order_mapping=result.order_mapping,
    )


class TestEquivalence:
    def test_cold_run_equals_split_run(self, simple_csv):
        plan = _equivalence_plan()

        def pricer_for():
            backend = CsvBackend(base_dir=simple_csv)
            feed = DataFeed(backend)
            return _EquityWithDelta(
                EquityPricer(EquityPriceProvider(feed))
            )

        cold = _engine(
            simple_csv,
            _fn_signal(_plan_handler(plan)),
            "2024-01-02",
            "2024-01-09",
            risk_measures=["delta"],
            pricer=pricer_for(),
        ).run()

        first = _engine(
            simple_csv,
            _fn_signal(_plan_handler(plan)),
            "2024-01-02",
            "2024-01-04",
            risk_measures=["delta"],
            pricer=pricer_for(),
        ).run()
        second_bt = _engine(
            simple_csv,
            _fn_signal(_plan_handler(plan)),
            "2024-01-05",
            "2024-01-09",
            risk_measures=["delta"],
            pricer=pricer_for(),
        )
        second = second_bt.run(initial_state=first)

        assert second.trading_days == cold.trading_days
        assert second.last_processed_date == cold.last_processed_date
        assert len(second.trade_history) == len(cold.trade_history) == 2
        assert len(second.active_trades) == len(cold.active_trades) == 0
        for got, expected in zip(second.trade_history, cold.trade_history):
            assert _trade_facts(got) == _trade_facts(expected)
        # The seam trade kept one closed and one active structure.
        assert len(first.active_trades) == 1
        seam_trade = first.trade_history[0]
        assert len(seam_trade.structure_history) == 2
        assert len(seam_trade.active_structures) == 1
        assert seam_trade.exit_date is None

        # Per-leg risk measures were actually recorded and compare equal.
        cold_leg = cold.trade_history[0].structure_history[0].legs[0]
        assert cold_leg.risk_measures
        got_leg = second.trade_history[0].structure_history[0].legs[0]
        assert got_leg.risk_measures == cold_leg.risk_measures

        assert _result_facts(second) == _result_facts(cold)
        cold_summary = _summary(cold)
        second_summary = _summary(second)
        for key in ("equity_curve", "metrics"):
            pd.testing.assert_frame_equal(
                second_summary[key], cold_summary[key]
            )

    def test_continuation_first_day_unwinds_restored_position(
        self, simple_csv
    ):
        def open_first(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_first), "2024-01-02", "2024-01-04"
        ).run()
        assert len(first.active_trades) == 1

        def unwind_on_first_day(data_view, log=None, book=None):
            if data_view.date == "2024-01-05":
                assert book.date == "2024-01-04"
                assert len(book.trades) == 1
                return [_unwind(trade_id=book.trades[0].trade_id)]
            return []

        second = _engine(
            simple_csv,
            _fn_signal(unwind_on_first_day),
            "2024-01-05",
            "2024-01-08",
        ).run(initial_state=first)

        assert second.active_trades == ()
        assert len(second.trade_history) == 1
        assert second.trade_history[0].exit_date == "2024-01-05"
        assert second.trading_days == (
            "2024-01-02",
            "2024-01-03",
            "2024-01-04",
            "2024-01-05",
            "2024-01-08",
        )


class TestAliasing:
    def test_open_trade_and_active_structure_identities(self, simple_csv):
        def open_and_extend(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_and_extend), "2024-01-02", "2024-01-03"
        ).run()
        old_trade = first.active_trades[0]
        old_structure_id = old_trade.structure_history[0].structure_id

        def extend_on_restored(data_view, log=None, book=None):
            if data_view.date == "2024-01-05":
                return [
                    _new_trade(
                        "TEST", 25, trade_id=book.trades[0].trade_id,
                        structure_id=None,
                    )
                ]
            return []

        second = _engine(
            simple_csv,
            _fn_signal(extend_on_restored),
            "2024-01-04",
            "2024-01-05",
        ).run(initial_state=first)

        open_trade = next(
            t for t in second.trade_history if t.trade_id == old_trade.trade_id
        )
        assert any(open_trade is t for t in second.active_trades)
        assert open_trade is not old_trade
        assert len(open_trade.structure_history) == 2
        assert {
            s.structure_id for s in open_trade.structure_history
        } >= {old_structure_id}
        assert not any(
            s is old_trade.structure_history[0]
            for s in open_trade.structure_history
        )
        for structure in open_trade.active_structures:
            assert any(
                structure is s for s in open_trade.structure_history
            )

    def test_initial_result_is_untouched_and_isolated(self, simple_csv):
        def open_and_extend(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                return [
                    _new_trade(
                        "TEST", 30, trade_id=book.trades[0].trade_id,
                        structure_id=None,
                    )
                ]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_and_extend), "2024-01-02", "2024-01-03"
        ).run()
        before = _state_snapshot(first)
        first_ids = (
            tuple(id(t) for t in first.trade_history),
            tuple(id(t) for t in first.active_trades),
            tuple(id(r) for r in first.action_group_log),
            tuple(id(r) for r in first.execution_log),
        )

        continuation_bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        )
        second = continuation_bt.run(initial_state=first)

        assert _state_snapshot(first) == before
        assert (
            tuple(id(t) for t in first.trade_history),
            tuple(id(t) for t in first.active_trades),
            tuple(id(r) for r in first.action_group_log),
            tuple(id(r) for r in first.execution_log),
        ) == first_ids
        assert not any(
            t is original
            for t in second.trade_history
            for original in first.trade_history
        )
        assert not any(
            r is original
            for r in second.action_group_log
            for original in first.action_group_log
        )
        assert not any(
            r is original
            for r in second.execution_log
            for original in first.execution_log
        )

        second_before = _state_snapshot(second)
        first_trade = first.active_trades[0]
        first_trade.structure_history[0].legs[0].daily_total_pnl.append(999.0)
        first_trade.structure_history.append(first_trade.structure_history[0])
        first_trade.exit_date = "2099-01-01"
        first.action_group_log[0].per_action_fill_status.clear()
        first.execution_log[0].fills.clear()
        assert _state_snapshot(second) == second_before

    def test_mutating_new_result_leaves_initial_result_unchanged(
        self, simple_csv
    ):
        def open_and_emit(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_and_emit), "2024-01-02", "2024-01-03"
        ).run()
        first_before = _state_snapshot(first)

        def open_again(data_view, log=None, book=None):
            if data_view.date == "2024-01-05":
                return [_new_trade("TEST", 50)]
            return []

        second = _engine(
            simple_csv, _fn_signal(open_again), "2024-01-04", "2024-01-05"
        ).run(initial_state=first)

        second_trade = second.trade_history[0]
        second_trade.structure_history[0].legs[0].daily_total_pnl.append(
            777.0
        )
        second_trade.structure_history.clear()
        second_trade.exit_date = "2099-01-01"
        second.action_group_log[0].per_action_fill_status.clear()
        second.execution_log[0].fills.clear()

        assert _state_snapshot(first) == first_before


class TestLogAndMappingRestore:
    def _first_run(self, simple_csv):
        def orders(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                return [_unwind()]
            return []

        return _engine(
            simple_csv, _fn_signal(orders), "2024-01-02", "2024-01-03"
        ).run()

    def test_restored_records_findable_and_facts_preserved(self, simple_csv):
        first = self._first_run(simple_csv)
        assert len(first.action_group_log) == 2
        assert len(first.execution_log) == 2
        old_action = list(first.action_group_log)
        old_execution = list(first.execution_log)

        second = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        ).run(initial_state=first)

        assert len(second.action_group_log) == len(old_action)
        assert len(second.execution_log) == len(old_execution)
        for original, restored in zip(old_action, second.action_group_log):
            assert restored is not original
            assert restored.action_group.action_group_id == (
                original.action_group.action_group_id
            )
            assert restored.action_ids == original.action_ids
            assert restored.action_group.emission_date == (
                original.action_group.emission_date
            )
            assert restored.outcome is original.outcome
            assert restored.per_action_fill_status == (
                original.per_action_fill_status
            )
            assert restored.per_action_fill_status is not (
                original.per_action_fill_status
            )
            with pytest.raises(RuntimeError):
                restored.finalize(ExecutionOutcome.FILLED, {})
        for original, restored in zip(old_execution, second.execution_log):
            assert restored is not original
            assert restored.order_group.order_group_id == (
                original.order_group.order_group_id
            )
            assert restored.date == original.date
            assert restored.outcome is original.outcome
            assert restored.fills == original.fills
            assert restored.fills is not original.fills

        class _ProbeSignal(BaseSignal):
            synthesis_rules = ()

            def generate_action_groups(self, data_view, log, book):
                if data_view.date == "2024-01-05":
                    return [_new_trade("TEST", 10)]
                return []

        bt = _engine(
            simple_csv, _ProbeSignal(), "2024-01-04", "2024-01-05"
        )
        result = bt.run(initial_state=first)

        for original in old_action:
            found = result.action_group_log
            assert any(
                r.action_group.action_group_id
                == original.action_group.action_group_id
                for r in found
            )
            assert (
                bt.action_group_log.record_for(
                    original.action_group.action_group_id
                )
                is result.action_group_log[
                    [
                        r.action_group.action_group_id
                        for r in result.action_group_log
                    ].index(original.action_group.action_group_id)
                ]
            )
        for original in old_execution:
            group_id = original.order_group.order_group_id
            assert (
                bt.execution_log.record_for_group(group_id)
                is result.execution_log[
                    [
                        r.order_group.order_group_id
                        for r in result.execution_log
                    ].index(group_id)
                ]
            )
        ids = [r.action_group.action_group_id for r in result.action_group_log]
        assert len(ids) == len(set(ids)) == 3
        action_ids = [
            aid
            for r in result.action_group_log
            for aid in r.action_ids
        ]
        assert len(action_ids) == len(set(action_ids))

    def test_restored_logs_appendable_then_sealed(self, simple_csv):
        first = self._first_run(simple_csv)

        def emit_one(data_view, log=None, book=None):
            if data_view.date == "2024-01-05":
                return [_new_trade("TEST", 10)]
            return []

        bt = _engine(
            simple_csv, _fn_signal(emit_one), "2024-01-04", "2024-01-05"
        )
        result = bt.run(initial_state=first)

        assert len(result.action_group_log) == len(first.action_group_log) + 1
        assert len(bt.action_group_log) == len(result.action_group_log)
        assert len(bt.execution_log) == len(result.execution_log)
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.action_group_log.append(
                _new_trade("TEST", 1),
                "2024-01-05",
                provenance=PROVENANCE_SIGNAL,
            )
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.execution_log.append(None)

    def test_from_records_validation(self, simple_csv):
        first = self._first_run(simple_csv)
        action_record = first.action_group_log[0]
        execution_record = first.execution_log[0]

        log = ActionGroupLog.from_records([action_record])
        assert log.records == (action_record,)
        assert log.record_for(
            action_record.action_group.action_group_id
        ) is action_record
        # Unsealed: a fresh append succeeds.
        log.append(
            _new_trade("TEST", 5),
            "2024-01-05",
            provenance=PROVENANCE_SIGNAL,
        )
        assert len(log) == 2

        with pytest.raises(TypeError):
            ActionGroupLog.from_records([object()])
        with pytest.raises(ValueError):
            ActionGroupLog.from_records([action_record, action_record])

        unstamped_group = ActionGroup(
            action_group_id=None,
            actions=(
                Action(
                    type=ActionType.UNWIND,
                    trade_id="t1",
                    structure_id="s1",
                    action_id="a1",
                ),
            ),
        )
        unstamped_record = ActionGroupRecord(unstamped_group)
        with pytest.raises(ValueError):
            ActionGroupLog.from_records([unstamped_record])

        exec_log = ExecutionGroupLog.from_records([execution_record])
        assert exec_log.records == (execution_record,)
        assert exec_log.record_for_group(
            execution_record.order_group.order_group_id
        ) is execution_record
        exec_log.append(first.execution_log[1])
        assert len(exec_log) == 2

        with pytest.raises(TypeError):
            ExecutionGroupLog.from_records([object()])
        with pytest.raises(ValueError):
            ExecutionGroupLog.from_records(
                [execution_record, execution_record]
            )
        duplicate = ExecutionGroupRecord(
            order_group=execution_record.order_group,
            date=execution_record.date,
            outcome=execution_record.outcome,
            probe_status=execution_record.probe_status,
            blocked_code=execution_record.blocked_code,
            fills=execution_record.fills,
        )
        with pytest.raises(ValueError):
            ExecutionGroupLog.from_records([execution_record, duplicate])

    def test_from_records_does_not_alias_input_container(self, simple_csv):
        first = self._first_run(simple_csv)
        action_record = first.action_group_log[0]
        execution_record = first.execution_log[0]

        action_input = [action_record]
        action_log = ActionGroupLog.from_records(action_input)
        action_input.clear()
        assert len(action_log) == 1
        assert action_log.records[0] is action_record

        exec_input = [execution_record]
        exec_log = ExecutionGroupLog.from_records(exec_input)
        exec_input.clear()
        assert len(exec_log) == 1
        assert exec_log.records[0] is execution_record

        action_log_iter = ActionGroupLog.from_records(
            rec for rec in (action_record,)
        )
        exec_log_iter = ExecutionGroupLog.from_records(
            rec for rec in (execution_record,)
        )
        assert len(action_log_iter) == 1
        assert len(exec_log_iter) == 1

    def test_from_mapping_round_trips(self, simple_csv):
        first = self._first_run(simple_csv)
        assert first.order_mapping.ownership
        assert first.order_mapping.group_pairs
        rebuilt = OrderMappingBuilder.from_mapping(first.order_mapping)
        assert rebuilt.freeze() == first.order_mapping
        assert rebuilt.freeze().ownership == first.order_mapping.ownership
        assert rebuilt.freeze().group_pairs == first.order_mapping.group_pairs


class TestSignalSwap:
    def _first_run(self, simple_csv):
        def open_first(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        return _engine(
            simple_csv, _fn_signal(open_first), "2024-01-02", "2024-01-03"
        ).run()

    def _probe_signal(self, seen):
        class _ProbeSignal(BaseSignal):
            synthesis_rules = ()

            def __init__(self):
                super().__init__()

            def generate_action_groups(self, data_view, log, book):
                seen.append(
                    {
                        "date": data_view.date,
                        "book_date": book.date,
                        "trades": [
                            (
                                t.trade_id,
                                [s.structure_id for s in t.structures],
                            )
                            for t in book.trades
                        ],
                        "log_len": len(log),
                        "log_ids": [
                            r.action_group.action_group_id for r in log
                        ],
                    }
                )
                if data_view.date == "2024-01-05":
                    return [_new_trade("TEST", 10)]
                return []

        return _ProbeSignal()

    def test_different_signal_sees_restored_book(self, simple_csv):
        first = self._first_run(simple_csv)
        old_trade = first.active_trades[0]
        seen = []
        signal = self._probe_signal(seen)
        assert signal is not first

        second = _engine(
            simple_csv, signal, "2024-01-04", "2024-01-05"
        ).run(initial_state=first)

        assert [entry["date"] for entry in seen] == [
            "2024-01-04",
            "2024-01-05",
        ]
        assert seen[0]["book_date"] == first.last_processed_date == "2024-01-03"
        assert seen[0]["trades"] == [
            (
                old_trade.trade_id,
                [s.structure_id for s in old_trade.structure_history],
            )
        ]
        assert seen[0]["log_len"] == len(first.action_group_log)
        assert seen[0]["log_ids"] == [
            r.action_group.action_group_id for r in first.action_group_log
        ]
        assert len(second.trade_history) == 2

    def test_prior_ids_unchanged_after_signal_swap(self, simple_csv):
        first = self._first_run(simple_csv)
        old_record = first.action_group_log[0]
        old_id = old_record.action_group.action_group_id
        old_action_ids = old_record.action_ids
        old_exec_id = first.execution_log[0].order_group.order_group_id

        seen = []
        second = _engine(
            simple_csv,
            self._probe_signal(seen),
            "2024-01-04",
            "2024-01-05",
        ).run(initial_state=first)

        restored = next(
            r
            for r in second.action_group_log
            if r.action_group.action_group_id == old_id
        )
        assert restored.action_ids == old_action_ids
        new_ids = [
            r.action_group.action_group_id
            for r in second.action_group_log
            if r.action_group.action_group_id != old_id
        ]
        assert len(new_ids) == 1
        assert new_ids[0] != old_id
        restored_exec_ids = [
            r.order_group.order_group_id for r in second.execution_log
        ]
        assert old_exec_id in restored_exec_ids
        assert len(restored_exec_ids) == len(set(restored_exec_ids)) == 2


class TestContiguityAndEdges:
    def _quiet_first(self, simple_csv, start="2024-01-02", end="2024-01-03",
                     codes=None):
        return _engine(
            simple_csv, _quiet_signal(), start, end, calendar_codes=codes
        ).run()

    def test_gap_raises(self, simple_csv):
        first = self._quiet_first(simple_csv)
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-05", "2024-01-09"
        )
        with pytest.raises(ValueError, match="not contiguous"):
            bt.run(initial_state=first)

    def test_overlap_raises(self, simple_csv):
        first = self._quiet_first(simple_csv)
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-03", "2024-01-05"
        )
        with pytest.raises(ValueError, match="overlaps"):
            bt.run(initial_state=first)
        earlier = _engine(
            simple_csv, _quiet_signal(), "2024-01-02", "2024-01-05"
        )
        with pytest.raises(ValueError, match="overlaps"):
            earlier.run(initial_state=first)

    def test_non_empty_continuation_with_start_after_end_raises(
        self, simple_csv
    ):
        first = self._quiet_first(simple_csv)
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-08", "2024-01-05"
        )
        with pytest.raises(ValueError, match="empty continuation window"):
            bt.run(initial_state=first)

    def test_backward_and_overlapping_empty_ranges_raise(self, simple_csv):
        first = self._quiet_first(simple_csv)
        backward = _engine(
            simple_csv, _quiet_signal(), "2024-01-07", "2024-01-06"
        )
        with pytest.raises(ValueError, match="empty continuation window"):
            backward.run(initial_state=first)

        later = self._quiet_first(
            simple_csv, start="2024-01-02", end="2024-01-08"
        )
        overlapping = _engine(
            simple_csv, _quiet_signal(), "2024-01-06", "2024-01-07"
        )
        with pytest.raises(ValueError, match="empty continuation window"):
            overlapping.run(initial_state=later)

    def test_single_code_holiday_next_day_works(self, simple_csv):
        first = self._quiet_first(
            simple_csv,
            start="2024-01-02",
            end="2024-01-03",
            codes=["US"],
        )
        assert first.trading_days == ("2024-01-02", "2024-01-03")
        bt = _engine(
            simple_csv,
            _quiet_signal(),
            "2024-01-04",
            "2024-01-05",
            calendar_codes=["US"],
        )
        result = bt.run(initial_state=first)
        assert result.trading_days == (
            "2024-01-02",
            "2024-01-03",
            "2024-01-05",
        )
        assert bt.trading_days == list(result.trading_days)

    def test_union_calendar_treats_single_code_holiday_as_trading_day(
        self, simple_csv
    ):
        first = self._quiet_first(
            simple_csv,
            start="2024-01-02",
            end="2024-01-03",
            codes=["US", "UK"],
        )
        bt = _engine(
            simple_csv,
            _quiet_signal(),
            "2024-01-04",
            "2024-01-05",
            calendar_codes=["US", "UK"],
        )
        result = bt.run(initial_state=first)
        assert result.trading_days == (
            "2024-01-02",
            "2024-01-03",
            "2024-01-04",
            "2024-01-05",
        )
        assert "2024-01-04" in result.trading_days

    def test_weekend_span_is_contiguous(self, simple_csv):
        first = self._quiet_first(
            simple_csv, start="2024-01-02", end="2024-01-05"
        )
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-06", "2024-01-09"
        )
        result = bt.run(initial_state=first)
        assert result.trading_days == (
            "2024-01-02",
            "2024-01-03",
            "2024-01-04",
            "2024-01-05",
            "2024-01-08",
            "2024-01-09",
        )

    def _first_with_closed_trade(self, simple_csv):
        def orders(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                return [_unwind()]
            return []

        return _engine(
            simple_csv, _fn_signal(orders), "2024-01-02", "2024-01-05"
        ).run()

    def test_valid_forward_empty_window_returns_independent_copy(
        self, simple_csv
    ):
        first = self._first_with_closed_trade(simple_csv)
        first_before = _state_snapshot(first)
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-06", "2024-01-07"
        )
        result = bt.run(initial_state=first)

        assert result is not first
        assert result.last_processed_date == first.last_processed_date == "2024-01-05"
        assert result.trading_days == first.trading_days
        assert result.trade_history
        assert not any(
            got is original
            for got in result.trade_history
            for original in first.trade_history
        )
        assert not any(
            got is original
            for got in result.active_trades
            for original in first.active_trades
        )
        assert not any(
            got is original
            for got in result.action_group_log
            for original in first.action_group_log
        )
        assert not any(
            got is original
            for got in result.execution_log
            for original in first.execution_log
        )
        assert result.order_mapping == first.order_mapping
        assert _state_snapshot(first) == first_before

        assert bt.active_trades == list(result.active_trades)
        assert bt.trade_history == list(result.trade_history)
        assert bt.trading_days == list(result.trading_days)
        assert bt.action_group_log.records == result.action_group_log
        assert bt.execution_log.records == result.execution_log
        assert bt.order_mapping is result.order_mapping
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.action_group_log.append(
                _new_trade("TEST", 1),
                "2024-01-08",
                provenance=PROVENANCE_SIGNAL,
            )
        with pytest.raises(RuntimeError, match="is sealed"):
            bt.execution_log.append(None)

        summary = _summary(result)
        assert "equity_curve" in summary

        result.trade_history[0].structure_history[0].legs[0].daily_total_pnl.append(
            5.0
        )
        assert _state_snapshot(first) == first_before

    def test_wholly_empty_initial_state_behaves_as_cold_start(
        self, simple_csv
    ):
        empty = _engine(
            simple_csv, _quiet_signal(), "2024-01-06", "2024-01-07"
        ).run()
        assert empty.trading_days == ()
        assert empty.last_processed_date == ""
        assert empty.trade_history == ()
        assert empty.active_trades == ()
        assert empty.action_group_log == ()
        assert empty.execution_log == ()
        assert empty.order_mapping == OrderMapping()

        def orders(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            if data_view.date == "2024-01-03":
                return [_unwind()]
            return []

        warm_bt = _engine(
            simple_csv, _fn_signal(orders), "2024-01-02", "2024-01-05"
        )
        warm = warm_bt.run(initial_state=empty)
        cold = _engine(
            simple_csv, _fn_signal(orders), "2024-01-02", "2024-01-05"
        ).run()

        assert warm.trading_days == cold.trading_days
        assert _result_facts(warm) == _result_facts(cold)
        assert len(warm.trade_history) == len(cold.trade_history) == 1
        assert len(warm.action_group_log) == len(cold.action_group_log)

    def test_cold_start_with_start_after_end_returns_empty_result(
        self, simple_csv
    ):
        result = _engine(
            simple_csv, _quiet_signal(), "2024-01-05", "2024-01-02"
        ).run()
        assert result.trading_days == ()
        assert result.last_processed_date == ""
        assert result.trade_history == ()
        assert result.action_group_log == ()
        assert result.execution_log == ()
        assert result.order_mapping == OrderMapping()

    def test_active_trade_not_identical_to_history_raises(self, simple_csv):
        # Open a trade so active_trades is populated.
        def open_first(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_first), "2024-01-02", "2024-01-03"
        ).run()
        trade = first.active_trades[0]
        wrong = dataclasses.replace(
            first,
            trade_history=(copy.deepcopy(trade),),
            active_trades=(trade,),
        )
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        )
        before = bt.active_trades
        with pytest.raises(ValueError, match="not the same object"):
            bt.run(initial_state=wrong)
        assert bt.active_trades == before == []
        assert len(bt.action_group_log) == 0

    def test_active_trade_without_active_structures_raises(self, simple_csv):
        def open_first(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_first), "2024-01-02", "2024-01-03"
        ).run()
        trade = copy.deepcopy(first.active_trades[0])
        trade.active_structures.clear()
        wrong = dataclasses.replace(
            first, trade_history=(trade,), active_trades=(trade,)
        )
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        )
        with pytest.raises(ValueError, match="no active structures"):
            bt.run(initial_state=wrong)

    def test_unfinalized_action_record_raises(self, simple_csv):
        log = ActionGroupLog()
        record = log.append(
            _new_trade("TEST", 100),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        assert record.outcome is None
        wrong = BacktestResult(
            trade_history=(),
            trading_days=("2024-01-02",),
            active_trades=(),
            last_processed_date="2024-01-02",
            execution_log=(),
            action_group_log=(record,),
            order_mapping=OrderMapping(),
        )
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-03", "2024-01-05"
        )
        with pytest.raises(ValueError, match="unfinalized"):
            bt.run(initial_state=wrong)

    def test_last_processed_date_mismatch_raises(self, simple_csv):
        first = self._quiet_first(simple_csv)
        wrong = dataclasses.replace(first, last_processed_date="2024-01-02")
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        )
        with pytest.raises(ValueError, match="last_processed_date"):
            bt.run(initial_state=wrong)

    def test_half_empty_result_raises(self, simple_csv):
        def open_first(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_first), "2024-01-02", "2024-01-03"
        ).run()
        no_calendar = BacktestResult(
            trade_history=first.trade_history,
            trading_days=(),
            active_trades=(),
            last_processed_date="",
            execution_log=(),
            action_group_log=(),
            order_mapping=OrderMapping(),
        )
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        )
        with pytest.raises(ValueError, match="non-empty trading_days"):
            bt.run(initial_state=no_calendar)

        empty_last = dataclasses.replace(first, last_processed_date="")
        with pytest.raises(ValueError, match="last_processed_date"):
            bt.run(initial_state=empty_last)

    def test_wrong_initial_state_type_raises(self, simple_csv):
        bt = _engine(
            simple_csv, _quiet_signal(), "2024-01-04", "2024-01-05"
        )
        with pytest.raises(TypeError):
            bt.run(initial_state="not a BacktestResult")
        with pytest.raises(TypeError):
            bt.run(initial_state=123)


class TestProperties:
    def test_properties_mirror_cumulative_result(self, simple_csv):
        def open_first(data_view, log=None, book=None):
            if data_view.date == "2024-01-02":
                return [_new_trade("TEST", 100)]
            return []

        first = _engine(
            simple_csv, _fn_signal(open_first), "2024-01-02", "2024-01-03"
        ).run()

        def emit_second(data_view, log=None, book=None):
            if data_view.date == "2024-01-05":
                return [_new_trade("TEST", 40)]
            return []

        bt = _engine(
            simple_csv, _fn_signal(emit_second), "2024-01-04", "2024-01-05"
        )
        result = bt.run(initial_state=first)

        assert bt.trade_history == list(result.trade_history)
        assert bt.active_trades == list(result.active_trades)
        assert len(bt.trade_history) == 2
        assert bt.trading_days == list(result.trading_days) == [
            "2024-01-02",
            "2024-01-03",
            "2024-01-04",
            "2024-01-05",
        ]
        assert bt.action_group_log.records == result.action_group_log
        assert bt.execution_log.records == result.execution_log
        assert bt.order_mapping is result.order_mapping
        assert (
            bt.order_mapping.ownership[: len(first.order_mapping.ownership)]
            == first.order_mapping.ownership
        )
        assert len(bt.order_mapping.ownership) > len(
            first.order_mapping.ownership
        )
