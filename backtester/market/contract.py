"""Instrument identity: ``Contract``, the immutable resolved product record."""

from dataclasses import dataclass, field
from typing import Mapping

from backtester.market.identifiers import ClassTicker, Ticker

_READ_ONLY = "Contract.params is read-only"


class _FrozenParams(dict):
    """A dict whose mutators raise.  Picklable, unlike ``MappingProxyType``.

    A plain ``dict`` subclass is *not* picklable at the default protocol:
    unpickling a dict subclass repopulates it through ``__setitem__``, which
    this class overrides, so ``pickle.loads`` fails with ``TypeError: Contract
    .params is read-only`` at protocols 2-5 (``pickle.DEFAULT_PROTOCOL`` is 4)
    while protocols 0-1 happen to work.  ``__reduce__`` rebuilds from a plain
    dict instead, so every protocol round-trips and ``copy.deepcopy`` works
    too.  Serialisation is a contract (design_notes §3.14), so this is pinned
    by a test rather than left to a probe.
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
    instrument ticker when not supplied.  T-live
    resolved terms (e.g. a future FX/OTC option's ``strike``) will be written
    into ``params`` by ``pricer.complete_contract``, not as separate base
    fields -- this keeps them inside the pricer cache key (design_notes §3.6).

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
