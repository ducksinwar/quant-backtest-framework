import dataclasses

import pytest

from backtester.pipeline.execution_log import ExecutionGroupLog
from backtester import (
    ClassTicker,
    Contract,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    Order,
    OrderGroup,
    OrderLeg,
    OrderOutcome,
    OrderSide,
    Ticker,
)


def _fill(ticker="SPY", size=5.0, price=100.0):
    return LegFill(
        contract=Contract(
            class_ticker=ClassTicker(ticker),
            ticker=Ticker(ticker),
            asset_class="equity",
        ),
        signed_size=size,
        price=price,
    )


def _order(order_id="o1"):
    return Order(
        order_id=order_id,
        legs=(
            OrderLeg(
                side=OrderSide.BUY,
                quantity=1.0,
                contract=Contract(
                    class_ticker=ClassTicker("SPY"),
                    ticker=Ticker("SPY"),
                    asset_class="equity",
                ),
            ),
        ),
    )


def _record(order_group_id="g1", **kw):
    order = _order()
    base = dict(
        order_group=OrderGroup(
            order_group_id=order_group_id, orders=(order,)
        ),
        date="2024-01-02",
        outcome=ExecutionOutcome.FILLED,
        probe_status={order.order_id: OrderOutcome.FILLED},
        fills={order.order_id: (_fill(),)},
    )
    base.update(kw)
    return ExecutionGroupRecord(**base)


class TestExecutionGroupLog:
    def test_append_returns_the_record_it_was_handed(self):
        input_record = _record()
        rec = ExecutionGroupLog().append(input_record)
        assert rec is input_record
        assert isinstance(rec, ExecutionGroupRecord)
        assert rec.order_group.order_group_id == "g1"
        assert rec.outcome is ExecutionOutcome.FILLED

    def test_blocked_record_carries_blocked_detail(self):
        rec = ExecutionGroupLog().append(_record(
            outcome=ExecutionOutcome.BLOCKED,
            fills={},
            probe_status={"o1": OrderOutcome.BLOCKED},
            blocked_code="DATA_MISSING",
        ))
        assert rec.outcome is ExecutionOutcome.BLOCKED
        assert rec.blocked_code == "DATA_MISSING"
        assert rec.fills == {}

    def test_append_rejects_a_non_record(self):
        with pytest.raises(TypeError):
            ExecutionGroupLog().append(object())

    def test_record_is_write_once(self):
        rec = ExecutionGroupLog().append(_record())
        with pytest.raises(dataclasses.FrozenInstanceError):
            rec.outcome = ExecutionOutcome.BLOCKED

    def test_one_record_per_group_and_duplicate_group_is_rejected(self):
        log = ExecutionGroupLog()
        a = log.append(_record(order_group_id="g1"))
        assert len(log) == 1 and list(log) == [a]
        with pytest.raises(RuntimeError, match="written once"):
            log.append(_record(order_group_id="g1"))

    def test_indexed_by_group(self):
        log = ExecutionGroupLog()
        rec = log.append(_record(order_group_id="g9"))
        assert log.record_for_group("g9") is rec
        assert log.record_for_group("missing") is None

    def test_records_snapshot_carries_orders_and_fills(self):
        rec = ExecutionGroupLog().append(_record())
        assert rec.order_group.orders[0].order_id == "o1"
        assert rec.fills["o1"][0].contract.ticker == Ticker("SPY")
        assert rec.fills["o1"][0].signed_size == 5.0


class TestSealing:
    """A finished run's log is write-once."""

    def test_append_after_freeze_raises(self):
        log = ExecutionGroupLog()
        log.append(_record(order_group_id="g1"))
        log.freeze()
        with pytest.raises(RuntimeError, match="is sealed"):
            log.append(_record(order_group_id="g2"))
        assert len(log) == 1

    def test_freeze_twice_is_a_no_op(self):
        log = ExecutionGroupLog()
        log.freeze()
        log.freeze()
        with pytest.raises(RuntimeError, match="is sealed"):
            log.append(_record())

    def test_freezing_an_empty_log_is_legal(self):
        # Cold start rebuilds from restored records and then seals.
        log = ExecutionGroupLog()
        log.freeze()
        assert len(log) == 0
        with pytest.raises(RuntimeError, match="is sealed"):
            log.append(_record())

    def test_reads_still_work_after_freeze(self):
        log = ExecutionGroupLog()
        rec = log.append(_record(order_group_id="g1"))
        log.freeze()
        assert log.records == (rec,)
        assert log.record_for_group("g1") is rec
