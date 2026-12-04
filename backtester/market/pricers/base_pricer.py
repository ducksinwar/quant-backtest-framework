from abc import ABC, abstractmethod

from backtester.pipeline.actions import CONTRACT_SPEC_KEYS, LEG_DICT_INFRA_KEYS
from backtester.market.identifiers import ClassTicker, Ticker
from backtester.market.contract import Contract


class BasePricer(ABC):
    #: Leg-dict keys that never become ``Contract.params``: the contract's own
    #: named fields plus the engine's plumbing keys.  Derived from the actions
    #: vocabulary instead of restated, so a key added to ``CONTRACT_SPEC_KEYS``
    #: cannot silently start leaking into ``params``.
    #:
    #: ``tags`` is the one key the two vocabularies disagree on, deliberately:
    #: ``ContractSpec.params`` reserves it (``actions.py``) while a leg dict may
    #: carry it, so it is *not* infra here and would be copied into ``params``
    #: if it ever reached ``_build_contract``.  It cannot today -- the converter
    #: assembles the leg dict from ``ContractSpec.params``, which rejects it --
    #: and subtracting it keeps the asymmetry stated rather than turning it
    #: into an accident.
    _INFRA_KEYS = frozenset(CONTRACT_SPEC_KEYS) | (LEG_DICT_INFRA_KEYS - {"tags"})

    def _build_contract(self, resolved: dict) -> Contract:
        """Wrap the resolved leg dict at the dict -> object boundary.

        All five identity fields are direct-indexed, because a resolved leg
        dict always carries them and a ``.get`` default would silently stamp
        fabricated identity -- ``asset_class`` of ``"equity"``, ``multiplier``
        of ``1.0``, ``currency`` of ``"USD"`` -- onto an instrument whose
        reference row never said so.  A missing key is a resolver bug and must
        fail here as ``KeyError`` instead of five layers later.

        ``underlying`` is the one exception: it may legitimately be absent,
        because ``Contract`` self-heals it to the instrument ticker.  It is
        read with ``.get`` and **no** default, so "not supplied" stays
        distinguishable from "supplied as ``None``".
        """
        params = {
            k: v for k, v in resolved.items() if k not in self._INFRA_KEYS
        }
        kwargs = {
            "class_ticker": ClassTicker(resolved["class_ticker"]),
            "ticker": Ticker(resolved["ticker"]),
            "asset_class": resolved["asset_class"],
            "underlying": resolved.get("underlying"),
            "instrument": resolved["instrument"],
            "multiplier": resolved["multiplier"],
            "currency": resolved["currency"],
            "params": params,
        }
        return Contract(**kwargs)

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
        self, leg_dict: dict, trade_date: str
    ) -> Contract | None:
        """Resolve ``ContractSpec`` intent into a possibly-partial contract.

        ``trade_date`` is the **trade date (T)** -- the anchor for calendar and
        settlement arithmetic (a ``1M`` tenor matures one month from T).  It is
        not a decision vintage: a pricer needing T-1 reference data (PIT) takes
        an explicit ``as_of``, so look-ahead cannot hide behind the trade date
        (design_notes §3.6, §7).
        """
        ...

    def complete_contract(self, contract: Contract, date: str) -> Contract:
        """Complete T-live fields at execution time.

        Default: no-op -- instruments with no T-live fields (equity, futures,
        FX forwards) are complete after ``resolve_instrument``.  A pricer with
        a T-live resolved term (e.g. a future FX/OTC option's ``strike``)
        overrides this and returns
        ``dataclasses.replace(contract, params={**contract.params,
        "strike": value})`` when the term is not yet set.  Resolved T-live
        terms live in ``params``, not in separate ``Contract`` fields, so they
        remain inside the pricer cache key (design_notes §3.6).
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
