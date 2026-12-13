"""Instrument identity: the resolved record and the pricer's input type.

``Contract`` is the immutable resolved product record: the identity the
converter stamps from reference data.  ``LegInput`` is what a pricer
receives -- that identity plus the spec's terms -- so a pricer never has
to import the action schema to describe its own arguments.
"""

from dataclasses import dataclass, field
from typing import Mapping

from backtester.market.identifiers import ClassTicker, Ticker

_READ_ONLY = "Contract.params is read-only"


class _FrozenParams(dict):
    """A dict whose mutators raise.  Picklable, unlike ``MappingProxyType``.

    Unpickling a dict subclass repopulates it through ``__setitem__``, which
    this class overrides, so without ``__reduce__`` ``pickle.loads`` would
    fail.  ``__reduce__`` rebuilds from a plain dict instead, so every pickle
    protocol round-trips and ``copy.deepcopy`` works too.  Serialisation is a
    contract (design_notes §3.14), so this is pinned by a test rather than
    left to a probe.
    """

    def __init__(self, values=()):
        super().__init__(values)

    def __reduce__(self):
        # Unpickling a dict subclass repopulates via __setitem__, which raises.
        # Rebuild from a plain dict instead, then re-freeze in __init__.
        return (_FrozenParams, (dict(self),))

    def __setitem__(self, key, value):
        raise TypeError(_READ_ONLY)

    def __delitem__(self, key):
        raise TypeError(_READ_ONLY)

    def pop(self, *args, **kwargs):
        raise TypeError(_READ_ONLY)

    def popitem(self, *args, **kwargs):
        raise TypeError(_READ_ONLY)

    def clear(self):
        raise TypeError(_READ_ONLY)

    def update(self, *args, **kwargs):
        raise TypeError(_READ_ONLY)

    def setdefault(self, *args, **kwargs):
        raise TypeError(_READ_ONLY)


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
    instrument ticker when not supplied.  Terms resolved only at execution
    time (*T-live*) belong in ``params``, written by
    ``pricer.complete_contract``, not added as separate base fields: they stay
    inside the pricer cache key there.

    ``params`` is frozen at construction (a shallow freeze: the mapping cannot
    be rebound or mutated, its values are not copied).  Use ``Contract`` for
    instrument identity only; mutable position-level state belongs on
    :class:`LegState`.
    """
    class_ticker: ClassTicker
    ticker: Ticker
    asset_class: str
    underlying: str | None = None
    instrument: str = "spot"
    multiplier: float = 1.0
    currency: str = "USD"
    params: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self):
        if self.underlying is None:
            object.__setattr__(self, "underlying", self.ticker.value)
        object.__setattr__(self, "params", _FrozenParams(self.params))


@dataclass(frozen=True, kw_only=True)
class LegInput:
    """What a pricer receives: resolved identity plus the spec's terms.

    ``market`` owns this type because it is the pricer's input, and a pricer
    must not import the action schema to describe its own arguments.

    It restates ``Contract``'s fields rather than taking a partial
    ``Contract``, because the input carries intent terms -- a tenor, a delta --
    that a ``Contract`` may never hold; a test pins the two field sets equal.

    The seven identity fields are stamped from reference data at
    conversion; the spec's advisory hints do not reach them.  ``params``
    carries the spec's terms, which a pricer may resolve -- a tenor into a
    maturity date -- and must not forward as intent.
    """
    class_ticker: ClassTicker
    ticker: Ticker
    asset_class: str
    underlying: str | None
    instrument: str
    multiplier: float
    currency: str
    params: Mapping[str, object]

    def __post_init__(self):
        if not isinstance(self.class_ticker, ClassTicker):
            raise TypeError("LegInput.class_ticker must be a ClassTicker")
        if not isinstance(self.ticker, Ticker):
            raise TypeError("LegInput.ticker must be a Ticker")
        object.__setattr__(self, "params", _FrozenParams(self.params))
