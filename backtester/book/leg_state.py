"""Mutable position state: ``LegState`` and the alignment rule for its series."""

from dataclasses import dataclass, field

from backtester.market.contract import Contract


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


def append_day(
    store: dict[str, list[float]], today: dict[str, float], prior_len: int
) -> None:
    """Append one day's values to a per-leg series store, keeping it aligned.

    A key first seen today is padded with ``prior_len`` NaNs so every series in
    the store stays index-aligned with ``daily_total_pnl``; a key the store
    already holds but ``today`` omits gets a NaN, so an absent observation is a
    hole in the series rather than a silent carry-forward of yesterday's value.
    """
    for key, value in today.items():
        if key not in store:
            store[key] = [float("nan")] * prior_len
        store[key].append(value)
    for key in store:
        if key not in today:
            store[key].append(float("nan"))
