from backtester.market.contract import LegInput
from backtester.market.pricers.base_pricer import BasePricer


class EquityPricer(BasePricer):
    def __init__(self, provider):
        super().__init__()
        self.provider = provider

    def price(self, contract, date: str) -> float | None:
        return self.provider.get_price(contract.ticker.value, date)

    def risk_measures(
        self, contract, date: str, measures: list[str]
    ) -> dict[str, float] | None:
        """Spot equity exposes no additive measure; returns ``{}``."""
        return {}

    def resolve_instrument(self, leg: LegInput, trade_date: str):
        return self._build_contract(leg)

    def pricing_inputs(self, contract, date: str) -> dict[str, float] | None:
        return {}

    def compute_cost_exposure(
        self, contract, date: str
    ) -> dict[str, float] | None:
        price = self.provider.get_price(contract.ticker.value, date)
        if price is None:
            return None
        return {"notional_per_unit": price}
