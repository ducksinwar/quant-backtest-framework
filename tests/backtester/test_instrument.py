import copy
import dataclasses
import pickle

import pytest
from backtester import ClassTicker, Ticker, Contract, LegState


class TestContract:
    def test_default_values(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        assert c.ticker == Ticker("SPY")
        assert c.asset_class == "equity"
        assert c.underlying == "SPY"
        assert c.instrument == "spot"
        assert c.multiplier == 1.0
        assert c.currency == "USD"
        assert c.params == {}

    def test_underlying_self_heals_to_ticker(self):
        c = Contract(
            class_ticker=ClassTicker("0700.HK"),
            ticker=Ticker("0700.HK"),
            asset_class="equity",
        )
        assert c.underlying == "0700.HK"

    def test_explicit_underlying_and_instrument_are_kept(self):
        c = Contract(
            class_ticker=ClassTicker("HIJ6"),
            ticker=Ticker("HIJ6"),
            asset_class="equity",
            underlying="HSI",
            instrument="future",
            multiplier=50.0,
        )
        assert (c.underlying, c.instrument) == ("HSI", "future")

    def test_custom_values(self):
        c = Contract(
            class_ticker=ClassTicker("0005.HK"),
            ticker=Ticker("0005.HK"),
            asset_class="equity",
            multiplier=100.0,
            currency="HKD",
            params={"sector": "financials"},
        )
        assert c.ticker == Ticker("0005.HK")
        assert c.multiplier == 100.0
        assert c.currency == "HKD"
        assert c.params == {"sector": "financials"}

    def test_params_default_factory_isolates_instances(self):
        c1 = Contract(
            class_ticker=ClassTicker("A"),
            ticker=Ticker("A"),
            asset_class="equity",
        )
        c2 = Contract(
            class_ticker=ClassTicker("B"),
            ticker=Ticker("B"),
            asset_class="equity",
        )
        # The factory still gives each contract its own mapping -- and that
        # mapping is now frozen, so "isolated" and "read-only" are the same
        # fact.
        with pytest.raises(TypeError, match="read-only"):
            c1.params["key"] = "val"
        assert c1.params == {}
        assert c2.params == {}
        assert c1.params is not c2.params

    def test_frozen(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            c.ticker = "QQQ"

    def test_futures_contract(self):
        c = Contract(
            class_ticker=ClassTicker("ES"),
            ticker=Ticker("ES"),
            asset_class="equity_future",
            multiplier=50.0,
            params={"expiry": "2025-09-19"},
        )
        assert c.asset_class == "equity_future"
        assert c.multiplier == 50.0
        assert c.params["expiry"] == "2025-09-19"


class TestContractParamsAreFrozen:
    """``Contract.params`` is read-only *and* serialisable (design_notes 3.14).

    Serialisation is a contract, and the failure mode of a naive freeze is
    protocol-dependent -- a bare ``dict`` subclass round-trips at protocols 0-1
    and fails at 2-5 -- so this is a permanent test, not a probe.
    """

    def _contract(self):
        return Contract(
            class_ticker=ClassTicker("ES"),
            ticker=Ticker("ESZ26"),
            asset_class="equity_future",
            multiplier=50.0,
            params={"strike": 5000.0, "expiry": "2025-09-19"},
        )

    @pytest.mark.parametrize(
        "protocol",
        [0, 1, 2, 3, 4, 5, pickle.DEFAULT_PROTOCOL],
    )
    def test_pickle_round_trip_at_every_protocol(self, protocol):
        contract = self._contract()
        loaded = pickle.loads(pickle.dumps(contract, protocol=protocol))
        assert loaded == contract
        assert dict(loaded.params) == {"strike": 5000.0, "expiry": "2025-09-19"}
        with pytest.raises(TypeError, match="read-only"):
            loaded.params["x"] = 1

    def test_deepcopy_is_read_only_and_equal(self):
        contract = self._contract()
        clone = copy.deepcopy(contract)
        assert clone == contract
        assert clone.params == contract.params
        assert clone.params is not contract.params
        with pytest.raises(TypeError, match="read-only"):
            clone.params["x"] = 1

    def test_replace_carries_the_new_params_and_stays_frozen(self):
        contract = self._contract()
        replaced = dataclasses.replace(contract, params={"strike": 1})
        assert replaced.params == {"strike": 1}
        assert contract.params == {"strike": 5000.0, "expiry": "2025-09-19"}
        with pytest.raises(TypeError, match="read-only"):
            replaced.params["x"] = 1

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda p: p.__setitem__("x", 1),
            lambda p: p.__delitem__("strike"),
            lambda p: p.pop("strike"),
            lambda p: p.popitem(),
            lambda p: p.clear(),
            lambda p: p.update({"x": 1}),
            lambda p: p.setdefault("x", 1),
        ],
    )
    def test_every_mutator_raises(self, mutate):
        with pytest.raises(TypeError, match="read-only"):
            mutate(self._contract().params)


class TestLegState:
    def test_requires_contract(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        assert ls.contract is c
        assert ls.leg_id == ""
        assert ls.current_price == 0.0
        assert ls.current_size == 0.0
        assert ls.entry_price == 0.0
        assert ls.daily_total_pnl == []
        assert ls.risk_measures == {}
        assert ls.pricing_inputs == {}
        assert ls.tags is None

    def test_custom_values(self):
        c = Contract(
            class_ticker=ClassTicker("AAPL"),
            ticker=Ticker("AAPL"),
            asset_class="equity",
        )
        ls = LegState(
            contract=c,
            leg_id="leg_001",
            current_price=150.0,
            current_size=100.0,
            entry_price=148.0,
            tags=["alpha", "momentum"],
        )
        assert ls.contract.ticker == Ticker("AAPL")
        assert ls.leg_id == "leg_001"
        assert ls.current_price == 150.0
        assert ls.current_size == 100.0
        assert ls.entry_price == 148.0
        assert ls.tags == ["alpha", "momentum"]

    def test_tags_default_none(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        assert ls.tags is None

    def test_daily_total_pnl_append(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        ls.daily_total_pnl.append(150.0)
        ls.daily_total_pnl.append(-50.0)
        assert ls.daily_total_pnl == [150.0, -50.0]

    def test_current_price_update(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        ls.current_price = 450.75
        assert ls.current_price == 450.75

    def test_current_size_update(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        ls.current_size = 100.0
        assert ls.current_size == 100.0

    def test_entry_price_update(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        ls.entry_price = 440.25
        assert ls.entry_price == 440.25

    def test_risk_measures_setdefault(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        ls.risk_measures.setdefault("delta", []).append(0.55)
        ls.risk_measures.setdefault("delta", []).append(0.56)
        assert ls.risk_measures["delta"] == [0.55, 0.56]

    def test_pricing_inputs_default_factory_isolates_instances(self):
        c1 = Contract(
            class_ticker=ClassTicker("A"),
            ticker=Ticker("A"),
            asset_class="equity",
        )
        c2 = Contract(
            class_ticker=ClassTicker("B"),
            ticker=Ticker("B"),
            asset_class="equity",
        )
        ls1 = LegState(contract=c1, pricing_inputs={"iv": [22.0]})
        ls2 = LegState(contract=c2)
        assert ls2.pricing_inputs == {}

    def test_pricing_inputs_setdefault_isolates_instances(self):
        c1 = Contract(
            class_ticker=ClassTicker("A"),
            ticker=Ticker("A"),
            asset_class="equity",
        )
        c2 = Contract(
            class_ticker=ClassTicker("B"),
            ticker=Ticker("B"),
            asset_class="equity",
        )
        ls1 = LegState(contract=c1)
        ls1.pricing_inputs.setdefault("iv", []).append(1.0)
        ls2 = LegState(contract=c2)
        assert ls2.pricing_inputs == {}

    def test_repr_shows_key_fields(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c, leg_id="abc123", current_size=50.0)
        r = repr(ls)
        assert "SPY" in r
        assert "abc123" in r
        assert "50.0" in r

    def test_pricing_inputs_append(self):
        c = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        ls = LegState(contract=c)
        ls.pricing_inputs.setdefault("implied_vol", []).append(22.5)
        ls.pricing_inputs.setdefault("implied_vol", []).append(23.0)
        assert ls.pricing_inputs["implied_vol"] == [22.5, 23.0]
