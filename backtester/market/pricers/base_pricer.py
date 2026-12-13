from abc import ABC, abstractmethod

from backtester.market.contract import Contract, LegInput


class BasePricer(ABC):
    def _build_contract(self, leg: LegInput) -> Contract:
        """Copy a resolved leg into a Contract.

        No key filtering: identity and terms arrive as separate fields, so
        there is nothing to subtract.  Every field is read directly -- a
        default here would stamp fabricated identity onto an instrument whose
        reference row never said so.
        """
        return Contract(
            class_ticker=leg.class_ticker,
            ticker=leg.ticker,
            asset_class=leg.asset_class,
            underlying=leg.underlying,
            instrument=leg.instrument,
            multiplier=leg.multiplier,
            currency=leg.currency,
            params=leg.params,
        )

    @abstractmethod
    def price(self, contract: Contract, date: str) -> float | None:
        ...

    @abstractmethod
    def risk_measures(
        self, contract: Contract, date: str, measures: list[str]
    ) -> dict[str, float] | None:
        """One value per requested measure, for this contract and date, **per
        unit**: the same convention as ``price()``, with no size and no
        multiplier applied.  The engine scales it into position risk.

        Measures must be additive -- they are summed across the legs of a
        structure -- so curve points, forwards, vols and rates belong to
        ``pricing_inputs``.
        """
        ...

    @abstractmethod
    def resolve_instrument(
        self, leg: LegInput, trade_date: str
    ) -> Contract | None:
        """Resolve a leg's terms into a possibly-partial contract.

        ``trade_date`` is the **trade date (T)** -- the anchor for calendar and
        settlement arithmetic (a ``1M`` tenor matures one month from T).  It is
        not a decision vintage: a pricer needing T-1 reference data (PIT) takes
        an explicit ``as_of``.
        """
        ...

    def complete_contract(self, contract: Contract, date: str) -> Contract:
        """Complete T-live fields at execution time.

        Default: no-op -- instruments with no T-live fields (equity, futures,
        FX forwards) are complete after ``resolve_instrument``.  A pricer with
        a T-live resolved term (an FX/OTC option's ``strike``, for instance)
        overrides this and returns
        ``dataclasses.replace(contract, params={**contract.params,
        "strike": value})`` when the term is not yet set.  Resolved T-live
        terms live in ``params``, not in separate ``Contract`` fields, so they
        remain inside the pricer cache key.
        """
        return contract

    @abstractmethod
    def pricing_inputs(
        self, contract: Contract, date: str
    ) -> dict[str, float] | None:
        ...

    @abstractmethod
    def compute_cost_exposure(
        self, contract: Contract, date: str
    ) -> dict[str, float] | None:
        ...
