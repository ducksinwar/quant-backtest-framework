from dataclasses import fields
from unittest.mock import MagicMock

import pytest
from backtester import (
    BasePricer,
    ClassTicker,
    Contract,
    EquityPricer,
    LegInput,
    Ticker,
)


class TestBasePricer:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            BasePricer()

    def test_cannot_instantiate_partial_implementation(self):
        class PartialPricer(BasePricer):
            def price(self, contract, date):
                return 100.0

        with pytest.raises(TypeError):
            PartialPricer()


class TestLegInputShape:
    def test_leg_input_and_contract_carry_the_same_fields(self):
        """The pricer's input deliberately restates Contract's fields, so
        a field added to one and not the other is fabrication waiting to
        happen: the missing side would take its default instead of a
        value."""
        assert {f.name for f in fields(Contract)} == {
            f.name for f in fields(LegInput)
        }


class TestEquityPricer:
    @pytest.fixture
    def mock_provider(self):
        return MagicMock()

    @pytest.fixture
    def pricer(self, mock_provider):
        return EquityPricer(mock_provider)

    @pytest.fixture
    def contract(self):
        return Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )

    def test_price_delegates_to_provider(self, pricer, mock_provider, contract):
        mock_provider.get_price.return_value = 450.75
        result = pricer.price(contract, "2024-01-15")
        mock_provider.get_price.assert_called_once_with("SPY", "2024-01-15")
        assert result == 450.75

    def test_price_returns_none_when_provider_returns_none(
        self, pricer, mock_provider, contract
    ):
        mock_provider.get_price.return_value = None
        result = pricer.price(contract, "2024-01-15")
        assert result is None

    def test_risk_measures_returns_empty_dict(self, pricer, contract):
        result = pricer.risk_measures(contract, "2024-01-15", ["delta"])
        assert result == {}

    def test_risk_measures_returns_empty_dict_for_no_measures(
        self, pricer, contract
    ):
        result = pricer.risk_measures(contract, "2024-01-15", [])
        assert result == {}

    def test_resolve_instrument_pass_through(self, pricer):
        leg = LegInput(
            class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
            asset_class="equity", underlying="SPY", instrument="spot",
            multiplier=1.0, currency="USD", params={"strike": 100.0},
        )
        result = pricer.resolve_instrument(leg, "2024-01-15")
        assert isinstance(result, Contract)
        assert result.ticker == Ticker("SPY")
        assert result.asset_class == "equity"
        assert result.multiplier == 1.0
        assert result.currency == "USD"
        assert dict(result.params) == {"strike": 100.0}

    def test_resolve_instrument_preserves_extra_keys(self, pricer):
        leg = LegInput(
            class_ticker=ClassTicker("0700.HK"), ticker=Ticker("0700.HK"),
            asset_class="equity", underlying="0700.HK", instrument="spot",
            multiplier=1.0, currency="HKD",
            params={"tenor": "1M", "strike": 400.0},
        )
        result = pricer.resolve_instrument(leg, "2024-01-15")
        assert isinstance(result, Contract)
        assert result.ticker == Ticker("0700.HK")
        assert result.currency == "HKD"
        assert result.multiplier == 1.0
        assert dict(result.params) == {"tenor": "1M", "strike": 400.0}
        assert list(result.params) == ["tenor", "strike"]

    def test_complete_contract_is_a_noop_by_default(self, pricer, contract):
        assert pricer.complete_contract(contract, "2024-01-15") is contract

    def test_underlying_and_instrument_become_contract_fields(self):
        pricer = EquityPricer(MagicMock())
        c = pricer.resolve_instrument(
            LegInput(
                class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
                asset_class="equity", underlying="SPY", instrument="spot",
                multiplier=1.0, currency="USD", params={},
            ),
            "2024-01-15",
        )
        assert c.underlying == "SPY"
        assert c.instrument == "spot"
        assert "underlying" not in c.params
        assert "instrument" not in c.params

    def test_a_string_identifier_is_refused(self):
        with pytest.raises(TypeError):
            LegInput(
                class_ticker="SPY", ticker=Ticker("SPY"),
                asset_class="equity", underlying="SPY", instrument="spot",
                multiplier=1.0, currency="USD", params={},
            )

    def test_a_missing_underlying_self_heals(self):
        pricer = EquityPricer(MagicMock())
        c = pricer.resolve_instrument(
            LegInput(
                class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
                asset_class="equity", underlying=None, instrument="spot",
                multiplier=1.0, currency="USD", params={},
            ),
            "2024-01-15",
        )
        assert c.underlying == "SPY"

    def test_pricing_inputs_returns_empty_dict(self, pricer, contract):
        result = pricer.pricing_inputs(contract, "2024-01-15")
        assert result == {}

    def test_compute_cost_exposure_fetches_from_provider(
        self, pricer, mock_provider, contract
    ):
        mock_provider.get_price.return_value = 450.75
        result = pricer.compute_cost_exposure(contract, "2024-01-15")
        mock_provider.get_price.assert_called_with("SPY", "2024-01-15")
        assert result == {"notional_per_unit": 450.75}

    def test_compute_cost_exposure_fetches_from_provider_not_state(
        self, pricer, mock_provider
    ):
        contract = Contract(
            class_ticker=ClassTicker("AAPL"),
            ticker=Ticker("AAPL"),
            asset_class="equity",
        )
        mock_provider.get_price.return_value = 175.0
        result = pricer.compute_cost_exposure(contract, "2024-06-01")
        mock_provider.get_price.assert_called_once_with("AAPL", "2024-06-01")
        assert result == {"notional_per_unit": 175.0}

    def test_equity_pricer_is_instance_of_base_pricer(self, mock_provider):
        pricer = EquityPricer(mock_provider)
        assert isinstance(pricer, BasePricer)
