"""Order schema: Order / OrderLeg / OrderSide / OrderGroup / OrderOutcome."""

import dataclasses

import pytest

from backtester.identifiers import ClassTicker, Ticker
from backtester.instruments import Contract
from backtester.orders import (
    Order,
    OrderGroup,
    OrderLeg,
    OrderOutcome,
    OrderSide,
)


def _contract(ticker="SPY"):
    return Contract(
        class_ticker=ClassTicker(ticker),
        ticker=Ticker(ticker),
        asset_class="equity",
    )


def _leg(**kwargs):
    kwargs.setdefault("side", OrderSide.BUY)
    kwargs.setdefault("quantity", 100.0)
    kwargs.setdefault("contract", _contract())
    return OrderLeg(**kwargs)


def _order(legs=None, **kwargs):
    return Order(
        order_id="o1",
        legs=(_leg(),) if legs is None else legs,
        **kwargs,
    )


class TestOrderSide:
    def test_values(self):
        assert [s.value for s in OrderSide] == ["BUY", "SELL"]

    def test_coerces_from_string(self):
        assert OrderSide("BUY") is OrderSide.BUY
        assert OrderSide("SELL") is OrderSide.SELL


class TestOrderLeg:
    def test_constructs_with_required_fields(self):
        leg = _leg()
        assert leg.contract.ticker == Ticker("SPY")
        assert leg.side is OrderSide.BUY
        assert leg.quantity == 100.0

    def test_side_is_coerced_from_string(self):
        assert _leg(side="SELL").side is OrderSide.SELL

    def test_contract_must_be_a_contract(self):
        with pytest.raises(TypeError, match="Contract"):
            _leg(contract="SPY")

    @pytest.mark.parametrize("quantity", [0, -1.0])
    def test_non_positive_quantity_is_rejected(self, quantity):
        with pytest.raises(ValueError, match="positive magnitude"):
            _leg(quantity=quantity)

    def test_is_frozen(self):
        leg = _leg()
        with pytest.raises(dataclasses.FrozenInstanceError):
            leg.quantity = 1.0

    def test_has_no_ticker_or_lineage_fields(self):
        leg = _leg()
        assert not hasattr(leg, "ticker")
        assert not hasattr(leg, "asset_class")
        assert not hasattr(leg, "tags")
        assert not hasattr(leg, "params")
        assert not hasattr(leg, "cost_leg")


class TestOrder:
    def test_constructs_with_id_and_legs(self):
        leg = _leg()
        order = _order(legs=(leg,))
        assert order.order_id == "o1"
        assert order.legs == (leg,)

    def test_requires_at_least_one_leg(self):
        with pytest.raises(ValueError, match="at least one leg"):
            _order(legs=())

    @pytest.mark.parametrize("bad", [{"side": "BUY"}, "SPY", None])
    def test_legs_must_hold_order_legs(self, bad):
        with pytest.raises(TypeError, match="OrderLeg"):
            _order(legs=(bad,))

    def test_is_frozen(self):
        order = _order()
        with pytest.raises(dataclasses.FrozenInstanceError):
            order.order_id = "o2"

    def test_carries_no_lineage_or_book_target(self):
        order = _order()
        assert not hasattr(order, "action_id")
        assert not hasattr(order, "structure_id")
        assert not hasattr(order, "trade_id")


class TestOrderOutcome:
    def test_values(self):
        assert [o.value for o in OrderOutcome] == ["FILLED", "BLOCKED"]

    def test_coerces_from_string(self):
        assert OrderOutcome("FILLED") is OrderOutcome.FILLED
        assert OrderOutcome("BLOCKED") is OrderOutcome.BLOCKED


class TestOrderGroup:
    def test_constructs_with_a_minted_id(self):
        group = OrderGroup(orders=(_order(),))
        assert len(group.order_group_id) == 32
        int(group.order_group_id, 16)
        assert len(group.orders) == 1

    def test_requires_at_least_one_order(self):
        with pytest.raises(ValueError, match="at least one order"):
            OrderGroup()

    def test_orders_must_hold_order_objects(self):
        with pytest.raises(TypeError, match="Order objects"):
            OrderGroup(orders=({"Action": "UNWIND"},))

    def test_is_frozen(self):
        group = OrderGroup(orders=(_order(),))
        with pytest.raises(dataclasses.FrozenInstanceError):
            group.orders = ()

    def test_two_groups_are_not_equal(self):
        assert OrderGroup(orders=(_order(),)) != OrderGroup(orders=(_order(),))
