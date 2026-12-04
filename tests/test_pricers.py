from unittest.mock import MagicMock

import pytest
from backtester import ClassTicker, Ticker, Contract, BasePricer, EquityPricer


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
        leg_dict = {
            "class_ticker": "SPY", "ticker": "SPY", "size": 100,
            "asset_class": "equity", "instrument": "spot",
            "multiplier": 1.0, "currency": "USD",
        }
        result = pricer.resolve_instrument(leg_dict, "2024-01-15")
        assert isinstance(result, Contract)
        assert result.ticker == Ticker("SPY")
        assert result.asset_class == "equity"
        assert "size" not in result.params

    def test_resolve_instrument_preserves_extra_keys(self, pricer):
        leg_dict = {
            "class_ticker": "0700.HK", "ticker": "0700.HK",
            "size": 1000, "asset_class": "equity", "instrument": "spot",
            "multiplier": 1.0, "currency": "HKD",
        }
        result = pricer.resolve_instrument(leg_dict, "2024-01-15")
        assert isinstance(result, Contract)
        assert result.ticker == Ticker("0700.HK")
        assert result.currency == "HKD"
        assert result.multiplier == 1.0

    def test_complete_contract_is_a_noop_by_default(self, pricer, contract):
        assert pricer.complete_contract(contract, "2024-01-15") is contract

    def test_underlying_and_instrument_are_infrastructure_keys(self):
        pricer = EquityPricer(MagicMock())
        c = pricer.resolve_instrument(
            {
                "class_ticker": "SPY",
                "ticker": "SPY",
                "asset_class": "equity",
                "underlying": "SPY",
                "instrument": "spot",
                "multiplier": 1.0,
                "currency": "USD",
                "size": 100,
            },
            "2024-01-15",
        )
        assert c.underlying == "SPY"
        assert c.instrument == "spot"
        assert "underlying" not in c.params
        assert "instrument" not in c.params

    def test_tags_and_cost_leg_are_no_longer_infrastructure_keys(self):
        # After the restructure the leg dict is built from ``ContractSpec``,
        # which carries neither field; a stray one now reaches params.
        pricer = EquityPricer(MagicMock())
        c = pricer.resolve_instrument(
            {
                "class_ticker": "SPY", "ticker": "SPY", "size": 100,
                "asset_class": "equity", "instrument": "spot",
                "multiplier": 1.0, "currency": "USD",
            },
            "2024-01-15",
        )
        assert "tags" not in c.params
        assert "cost_leg" not in c.params

    def test_a_missing_identity_field_is_a_key_error(self):
        # No fabricated identity: a resolved leg dict that omits one of the
        # four stamped fields fails here, not five layers downstream.
        # ``underlying`` is the exception -- ``Contract`` self-heals it.
        pricer = EquityPricer(MagicMock())
        for missing in ("asset_class", "instrument", "multiplier", "currency"):
            leg_dict = {
                "class_ticker": "SPY", "ticker": "SPY", "size": 100,
                "asset_class": "equity", "instrument": "spot",
                "multiplier": 1.0, "currency": "USD",
            }
            del leg_dict[missing]
            with pytest.raises(KeyError):
                pricer.resolve_instrument(leg_dict, "2024-01-15")

    def test_a_missing_underlying_self_heals(self):
        pricer = EquityPricer(MagicMock())
        c = pricer.resolve_instrument(
            {
                "class_ticker": "SPY", "ticker": "SPY", "size": 100,
                "asset_class": "equity", "instrument": "spot",
                "multiplier": 1.0, "currency": "USD",
            },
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
