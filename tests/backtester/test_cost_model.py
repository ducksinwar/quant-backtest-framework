import pandas as pd
import pytest

from backtester.pipeline.execution_log import ExecutionGroupLog
from backtester import (
    BaseCostCalculator,
    ClassTicker,
    Contract,
    CostModel,
    EquityCostCalculator,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    Order,
    OrderGroup,
    OrderLeg,
    OrderMapping,
    OrderOutcome,
    OrderSide,
    Ticker,
)


def _fill(ticker, size, price):
    return LegFill(
        contract=Contract(
            class_ticker=ClassTicker(ticker),
            ticker=Ticker(ticker),
            asset_class="equity",
        ),
        signed_size=size,
        price=price,
    )


def _order(order_id, ticker, size):
    return Order(
        order_id=order_id,
        legs=(
            OrderLeg(
                side=OrderSide.BUY if size >= 0 else OrderSide.SELL,
                quantity=abs(size),
                contract=Contract(
                    class_ticker=ClassTicker(ticker),
                    ticker=Ticker(ticker),
                    asset_class="equity",
                ),
            ),
        ),
    )


def _record(order, fills, *, date="2024-01-15", outcome=ExecutionOutcome.FILLED):
    return ExecutionGroupRecord(
        order_group=OrderGroup(orders=(order,)),
        date=date,
        outcome=outcome,
        probe_status={order.order_id: OrderOutcome.FILLED},
        fills={order.order_id: fills} if outcome is ExecutionOutcome.FILLED else {},
    )


def _mapping(edges):
    return OrderMapping(ownership=tuple(edges))


class TestBaseCostCalculator:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            BaseCostCalculator()


class TestEquityCostCalculator:
    def test_bps_on_absolute_notional(self):
        calculator = EquityCostCalculator(bps=2.0)
        fills = (_fill("SPY", 100.0, 450.0),)
        expected = 450.0 * 100.0 * 2.0 / 10000.0
        assert calculator.compute_cost("o1", fills) == pytest.approx(expected)

    def test_absolute_notional_charges_a_short_positive_cost(self):
        calculator = EquityCostCalculator(bps=2.0)
        fills = (_fill("SPY", -100.0, 450.0),)
        expected = 450.0 * 100.0 * 2.0 / 10000.0
        assert calculator.compute_cost("o1", fills) == pytest.approx(expected)

    def test_close_charges_positive_cost(self):
        calculator = EquityCostCalculator(bps=2.0)
        fills = (_fill("SPY", -100.0, 455.0),)
        assert calculator.compute_cost("o1", fills) == pytest.approx(
            455.0 * 100.0 * 2.0 / 10000.0
        )

    def test_multi_leg_notional_sums_legs(self):
        calculator = EquityCostCalculator(bps=2.0)
        fills = (_fill("SPY", 10.0, 100.0), _fill("QQQ", -5.0, 200.0))
        expected = (1000.0 + 1000.0) * 2.0 / 10000.0
        assert calculator.compute_cost("o1", fills) == pytest.approx(expected)


class TestCostModel:
    def test_compute_costs_with_equity_calculator(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        result = model.compute_costs((record,), mapping)

        assert "s1" in result
        series = result["s1"]
        assert isinstance(series, pd.Series)
        assert series.index[0] == "2024-01-15"
        assert series.iloc[0] == pytest.approx(450.0 * 100.0 * 2.0 / 10000.0)

    def test_compute_costs_empty_records(self):
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        assert model.compute_costs((), OrderMapping()) == {}

    def test_blocked_records_are_skipped(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(
            order, (), outcome=ExecutionOutcome.BLOCKED
        )
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        assert model.compute_costs((record,), mapping) == {}

    def test_missing_calculator_raises(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({("crypto", "spot"): EquityCostCalculator(bps=2.0)})
        # A missing calculator is a configuration error, not a sanctioned
        # skip: it would make net == gross with nothing said.
        with pytest.raises(ValueError, match="No cost calculator"):
            model.compute_costs((record,), mapping)

    def test_a_covering_calculator_still_produces_a_cost(self):
        # The raise must not swallow the working path.
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        result = model.compute_costs((record,), mapping)
        assert result["s1"].iloc[0] == pytest.approx(
            450.0 * 100.0 * 2.0 / 10000.0
        )

    def test_same_day_aggregation_within_a_structure(self):
        o1 = _order("o1", "SPY", 100.0)
        o2 = _order("o2", "SPY", 50.0)
        records = (
            _record(o1, (_fill("SPY", 100.0, 450.0),)),
            _record(o2, (_fill("SPY", 50.0, 450.0),)),
        )
        mapping = _mapping(
            [("o1", "a1", "t1", "s1"), ("o2", "a1", "t1", "s1")]
        )
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        result = model.compute_costs(records, mapping)

        series = result["s1"]
        assert len(series) == 1
        expected = (450.0 * 100.0 + 450.0 * 50.0) * 2.0 / 10000.0
        assert series.iloc[0] == pytest.approx(expected)

    def test_costs_are_keyed_by_structure_not_leg(self):
        o1 = _order("o1", "SPY", 100.0)
        o2 = _order("o2", "AAPL", 10.0)
        records = (
            _record(o1, (_fill("SPY", 100.0, 450.0),)),
            _record(o2, (_fill("AAPL", 10.0, 200.0),), date="2024-01-16"),
        )
        mapping = _mapping(
            [("o1", "a1", "t1", "s1"), ("o2", "a2", "t2", "s2")]
        )
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        result = model.compute_costs(records, mapping)
        assert set(result) == {"s1", "s2"}
        assert result["s1"].loc["2024-01-15"] == pytest.approx(
            450.0 * 100.0 * 2.0 / 10000.0
        )
        assert result["s2"].loc["2024-01-16"] == pytest.approx(
            200.0 * 10.0 * 2.0 / 10000.0
        )

    def test_order_without_a_mapping_edge_fails_loud(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        with pytest.raises(KeyError):
            model.compute_costs((record,), OrderMapping())

    def test_a_filled_record_with_no_fills_for_the_order_is_refused(self):
        order = _order("o1", "SPY", 100.0)
        record = ExecutionGroupRecord(
            order_group=OrderGroup(orders=(order,)),
            date="2024-01-15",
            outcome=ExecutionOutcome.FILLED,
            probe_status={order.order_id: OrderOutcome.FILLED},
            fills={},
        )
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        # A FILLED record that names no fills cannot be costed at zero: the
        # series would be understated and the workbook would show no sign.
        with pytest.raises(ValueError, match="o1.*no fills"):
            model.compute_costs((record,), mapping)

    def test_an_ownership_edge_with_no_structure_is_refused(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        mapping = _mapping([("o1", "a1", "t1", None)])
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        # ``OrderMapping`` permits an explicit ``None`` structure id; the cost
        # has nowhere to land, so the order is refused rather than dropped.
        with pytest.raises(ValueError, match="o1.*structure_id"):
            model.compute_costs((record,), mapping)

    def test_calculator_is_keyed_by_the_tuple(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        assert "s1" in model.compute_costs((record,), mapping)

    def test_a_bare_asset_class_key_does_not_match(self):
        order = _order("o1", "SPY", 100.0)
        record = _record(order, (_fill("SPY", 100.0, 450.0),))
        mapping = _mapping([("o1", "a1", "t1", "s1")])
        model = CostModel({"equity": EquityCostCalculator(bps=2.0)})
        # A bare asset-class key is not the (asset_class, instrument) pair, so
        # the pair is uncovered -- which is now a raise, not a skip.
        with pytest.raises(ValueError, match="No cost calculator"):
            model.compute_costs((record,), mapping)
