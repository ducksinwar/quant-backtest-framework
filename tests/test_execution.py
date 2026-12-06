import copy
import pickle
import warnings

import pytest

from backtester import (
    AssetClassConfig,
    BasePricer,
    ClassTicker,
    Contract,
    ExecutionBackend,
    ExecutionContext,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    LegState,
    Order,
    OrderGroup,
    OrderLeg,
    OrderOutcome,
    OrderSide,
    SimulatedExecution,
    StrategyStructure,
    Ticker,
    Trade,
)


class _StubPricer:
    def __init__(self, prices, exposure=None):
        self.prices = prices
        self.exposure = exposure
        self.completion_calls = []

    def complete_contract(self, contract, date):
        self.completion_calls.append(contract.ticker)
        return contract

    def resolve_instrument(self, leg_dict, trade_date):
        return Contract(
            class_ticker=ClassTicker(leg_dict.get("class_ticker", "")),
            ticker=Ticker(leg_dict.get("ticker", "")),
            asset_class=leg_dict.get("asset_class", "equity"),
        )

    def price(self, contract, date):
        return self.prices.get(contract.ticker.value)


def _ctx(pricer, date="2024-01-02"):
    return ExecutionContext(
        date=date,
        asset_class_configs={
            ("equity", "spot"): AssetClassConfig(pricer=pricer)
        },
    )


def _contract(ticker, asset_class="equity"):
    return Contract(
        class_ticker=ClassTicker(ticker),
        ticker=Ticker(ticker),
        asset_class=asset_class,
    )


def _leg(ticker, size, asset_class="equity"):
    return OrderLeg(
        side=OrderSide.BUY if size >= 0 else OrderSide.SELL,
        quantity=abs(size),
        contract=_contract(ticker, asset_class),
    )


def _new_group(legs, *, order_id="o1"):
    return OrderGroup(
        orders=(Order(order_id=order_id, legs=tuple(legs)),)
    )


class TestExecutionBackendInterface:
    def test_is_abstract(self):
        with pytest.raises(TypeError):
            ExecutionBackend()

    def test_simulated_execution_is_a_backend(self):
        assert isinstance(SimulatedExecution(), ExecutionBackend)

    def test_complete_contract_defaults_to_noop(self):
        class _Pricer(BasePricer):
            def price(self, contract, date):
                return 1.0

            def risk_measures(self, contract, date, measures):
                return {}

            def resolve_instrument(self, leg_dict, trade_date):
                return Contract(
                    class_ticker=ClassTicker("X"),
                    ticker=Ticker("X"),
                    asset_class="equity",
                )

            def pricing_inputs(self, contract, date):
                return {}

            def compute_cost_exposure(self, contract, date):
                return None

        c = Contract(
            class_ticker=ClassTicker("X"),
            ticker=Ticker("X"),
            asset_class="equity",
        )
        assert _Pricer().complete_contract(c, "2024-01-02") is c


class TestSimulatedExecution:
    def test_missing_data_blocks_the_whole_group(self):
        p = _StubPricer({})  # no price -> None
        record = SimulatedExecution().execute_group(
            _new_group([_leg("SPY", 5)]), _ctx(p)
        )
        assert record.outcome is ExecutionOutcome.BLOCKED
        assert record.blocked_code == "DATA_MISSING"
        assert record.fills == {}
        assert record.probe_status == {"o1": OrderOutcome.BLOCKED}

    def test_fill_carries_completed_contract_and_signed_size(self):
        p = _StubPricer({"SPY": 100.0})
        record = SimulatedExecution().execute_group(
            _new_group([_leg("SPY", 5)]), _ctx(p)
        )
        assert record.outcome is ExecutionOutcome.FILLED
        (fill,) = record.fills["o1"]
        assert isinstance(fill, LegFill)
        assert fill.contract.ticker == Ticker("SPY")
        assert fill.signed_size == 5.0
        assert fill.price == 100.0
        assert p.completion_calls == [Ticker("SPY")]

    def test_record_carries_the_group_it_was_handed(self):
        p = _StubPricer({"SPY": 100.0})
        group = _new_group([_leg("SPY", 5)], order_id="o9")
        record = SimulatedExecution().execute_group(group, _ctx(p))
        assert record.order_group is group
        assert record.order_group.order_group_id == group.order_group_id
        assert record.order_group.orders == group.orders
        assert record.date == "2024-01-02"

    def test_multi_leg_fill_preserves_sign(self):
        p = _StubPricer({"SPY": 10.0, "QQQ": 20.0})
        record = SimulatedExecution().execute_group(
            _new_group([_leg("SPY", 5), _leg("QQQ", -3)]), _ctx(p)
        )
        assert [
            (f.contract.ticker.value, f.signed_size, f.price)
            for f in record.fills["o1"]
        ] == [("SPY", 5.0, 10.0), ("QQQ", -3.0, 20.0)]

    def test_unknown_asset_class_raises(self):
        p = _StubPricer({})
        group = _new_group([_leg("SPY", 5, asset_class="crypto")])
        with pytest.raises(ValueError, match="Unknown instrument"):
            SimulatedExecution().execute_group(group, _ctx(p))

    def test_probe_uses_the_tuple_key(self):
        p = _StubPricer({"SPY": 100.0})
        group = _new_group([_leg("SPY", 5)])
        assert (
            SimulatedExecution().execute_group(group, _ctx(p)).outcome
            is ExecutionOutcome.FILLED
        )

    def test_probe_does_not_match_a_bare_asset_class_key(self):
        p = _StubPricer({"SPY": 100.0})
        ctx = ExecutionContext(
            date="2024-01-02",
            asset_class_configs={"equity": AssetClassConfig(pricer=p)},
        )
        with pytest.raises(ValueError, match="Unknown instrument"):
            SimulatedExecution().execute_group(
                _new_group([_leg("SPY", 5)]), ctx
            )

    def test_pricer_is_called_once_per_leg_on_a_fill(self):
        p = _StubPricer({"SPY": 100.0})
        calls = []
        orig = p.price

        def counting(contract, date):
            calls.append((contract.ticker.value, date))
            return orig(contract, date)

        p.price = counting
        SimulatedExecution().execute_group(
            _new_group([_leg("SPY", 5)]), _ctx(p)
        )
        assert calls == [("SPY", "2024-01-02")]


class TestGroupAtomicity:
    def test_one_failure_blocks_the_whole_group(self):
        p = _StubPricer({"SPY": 100.0})  # QQQ has no price
        group = OrderGroup(orders=(
            Order(order_id="o_good", legs=(_leg("SPY", 5),)),
            Order(order_id="o_bad", legs=(_leg("QQQ", 5),)),
        ))
        with pytest.warns(UserWarning, match="data not available"):
            record = SimulatedExecution().execute_group(group, _ctx(p))

        assert record.outcome is ExecutionOutcome.BLOCKED
        assert record.fills == {}
        assert record.probe_status == {
            "o_good": OrderOutcome.FILLED,
            "o_bad": OrderOutcome.BLOCKED,
        }
        assert record.blocked_code == "DATA_MISSING"

    def test_all_passing_probes_fill_every_order(self):
        p = _StubPricer({"SPY": 100.0, "QQQ": 20.0})
        group = OrderGroup(orders=(
            Order(order_id="o1", legs=(_leg("SPY", 5),)),
            Order(order_id="o2", legs=(_leg("QQQ", 3),)),
        ))
        record = SimulatedExecution().execute_group(group, _ctx(p))
        assert record.outcome is ExecutionOutcome.FILLED
        assert set(record.fills) == {"o1", "o2"}
        assert record.fills["o1"][0].price == 100.0
        assert record.fills["o2"][0].price == 20.0


class TestSimulatedExecutionUnwindSign:
    def test_closing_a_long_fills_negative(self):
        p = _StubPricer({"SPY": 100.0})
        record = SimulatedExecution().execute_group(
            _new_group([_leg("SPY", -100)]), _ctx(p)
        )
        assert record.fills["o1"][0].signed_size == -100.0

    def test_closing_a_short_fills_positive(self):
        p = _StubPricer({"SPY": 100.0})
        record = SimulatedExecution().execute_group(
            _new_group([_leg("SPY", 100)]), _ctx(p)
        )
        assert record.fills["o1"][0].signed_size == 100.0


class TestExecutionGroupRecordConstruction:
    """The record is complete when it is built, so the log can just store it."""

    def test_source_dicts_are_copied_at_construction(self):
        group = _new_group([_leg("SPY", 5)])
        probe_status = {"o1": OrderOutcome.FILLED}
        fills = {"o1": (LegFill(_contract("SPY"), 5.0, 100.0),)}
        record = ExecutionGroupRecord(
            order_group=group,
            date="2024-01-02",
            outcome=ExecutionOutcome.FILLED,
            probe_status=probe_status,
            fills=fills,
        )

        probe_status.clear()
        fills.clear()

        assert record.probe_status == {"o1": OrderOutcome.FILLED}
        assert set(record.fills) == {"o1"}

    def test_record_is_picklable_and_deepcopyable(self):
        p = _StubPricer({"SPY": 100.0})
        record = SimulatedExecution().execute_group(
            _new_group([_leg("SPY", 5)]), _ctx(p)
        )
        assert pickle.loads(pickle.dumps(record)) == record
        assert copy.deepcopy(record) == record


class TestProbeTickerGuard:
    """A pricer may complete a contract, but not into a different instrument."""

    def test_a_changed_ticker_is_refused(self):
        class _ReticketingPricer(_StubPricer):
            def complete_contract(self, contract, date):
                return Contract(
                    class_ticker=ClassTicker("OTHER"),
                    ticker=Ticker("OTHER"),
                    asset_class="equity",
                )

        pricer = _ReticketingPricer({"SPY": 100.0})

        with pytest.raises(
            RuntimeError, match="complete_contract changed",
        ):
            SimulatedExecution().execute_group(
                _new_group([_leg("SPY", 5)]), _ctx(pricer)
            )
