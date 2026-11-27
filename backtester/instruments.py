from dataclasses import dataclass, field

from backtester.identifiers import ClassTicker, Ticker


@dataclass(frozen=True, kw_only=True)
class Contract:
    """Immutable contract definition for a financial instrument.

    Resolved identity only.  ``class_ticker`` is the reference-data key -- the
    tradable product (``ES``, ``SPY``, an option root) -- and ``ticker`` the
    one instrument (``ESZ26``, ``SPY``); both are typed so neither can be
    passed where the other is expected.  ``asset_class`` is the broad class
    (``equity``, ``fx``, ``rates``), ``instrument`` the specific one
    (``spot``, ``future``, ``option``, ``forward``, ``swap``), and
    ``underlying`` the underlying identifier.  Identity fields are stamped
    from reference data at resolve time; ``underlying`` self-heals to the
    instrument ticker when not supplied.  T-live
    resolved terms (e.g. a future FX/OTC option's ``strike``) will be written
    into ``params`` by ``pricer.complete_contract``, not as separate base
    fields -- this keeps them inside the pricer cache key (design_notes §3.6).

    The ``params`` dict is shallow-frozen -- callers must not mutate it
    after construction.  Use ``Contract`` for instrument identity only;
    mutable position-level state belongs on :class:`LegState`.
    """
    class_ticker: ClassTicker
    ticker: Ticker
    asset_class: str
    underlying: str | None = None
    instrument: str = "spot"
    multiplier: float = 1.0
    currency: str = "USD"
    params: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.underlying is None:
            object.__setattr__(self, "underlying", self.ticker.value)


@dataclass
class LegState:
    """Mutable position state for a single leg of a strategy structure.

    Holds a reference to the immutable :class:`Contract` plus mutable
    fields that change daily (price, size, P&L, risk measures, etc.).

    ``risk_measures`` is the leg's per-measure risk history: one series per
    requested measure, one value per date, each the pricer's per-unit measure
    scaled to position risk (``pricer measure × multiplier × current_size``)
    in the leg's local currency.  Values are additive across the legs of a
    structure, and index ``i`` is the structure's ``i``-th trading day.

    ``tags`` is an optional list of operational string labels assigned by
    the strategy (e.g. strategy name, asset sub‑class, alpha source), not
    part of instrument identity.  Tags are used by the summary/reporting
    layer for filtering and grouping.
    """
    contract: Contract
    leg_id: str = ""
    current_price: float = 0.0
    current_size: float = 0.0
    entry_price: float = 0.0
    daily_total_pnl: list[float] = field(default_factory=list)
    risk_measures: dict[str, list[float]] = field(default_factory=dict)
    pricing_inputs: dict[str, list[float]] = field(default_factory=dict)
    tags: list[str] | None = None

    def __repr__(self) -> str:
        return (
            f"LegState(ticker={self.contract.ticker.value!r}, "
            f"leg_id={self.leg_id!r}, size={self.current_size})"
        )
