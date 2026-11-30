"""Instrument identity: ``Contract``, the immutable resolved product record."""

from dataclasses import dataclass, field

from backtester.market.identifiers import ClassTicker, Ticker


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
