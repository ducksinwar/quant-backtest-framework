"""A truncated, T-1-clamped view of market data.

A :class:`DataView` is built once per loop day for the day ``T`` with
``cutoff = T - 1`` (the calendar day before ``T``), and is the only data handle
a signal receives.  Its job is narrow: enforce the no-look-ahead cutoff and
resolve dates.  Calendar truth belongs to the ``DataFeed``, which masks
holidays and reindexes each series to its calendar-valid days; the view
performs no calendar math.

* ``get_price`` **raises** when asked for an ``as_of`` after the cutoff.  The
  loop day's own close is not observable through the view.
* ``get_series`` **clamps ``end`` down to the cutoff**.  ``start`` is never
  clamped: a strategy's pre-backtest lookback must keep working, and a ``start``
  before the instrument's first data point simply returns the shorter available
  series (the ``Series.loc[start:end]`` behaviour -- no raise).
* :meth:`DataView.reference_price` is the sizing read -- the most recent
  actual observation at or before the cutoff.  The feed resolves it with the
  same calendar masking as ``get_series`` but as a backward walk over the raw
  rows (``DataFeed.get_latest_observation``), so no dense series is generated.
  It never reads the loop day's own data; there is no staleness bound.  A
  market closed for a week sizes on its first re-open day instead of silently
  skipping, and :meth:`reference_price_date` makes the observation date
  visible.

Terminology: **T-1** means the *calendar day before T* -- the cutoff, a
structural bound.

Calendar masking
----------------
The feed returns a **calendar-authoritative** series from ``get_series``: dense
on calendar-valid days with ``NaN`` where no observation exists, and no row on a
calendar-invalid day.  An explicit ``as_of`` on a calendar-invalid day has no
observation because the feed returns ``None`` for it.  ``get_price(as_of=None)``
resolves through :meth:`DataView._latest_observation`, i.e. to the most recent
**actual observation** at or before the cutoff (a trailing ``NaN`` is skipped)
via the feed's raw-row point lookup, which applies the same masking without
building the dense series; strict lookups require an explicit ``as_of``.
"""

from __future__ import annotations

import datetime


def _iso_day(value: str) -> str:
    """Normalize a date-like string to ``YYYY-MM-DD`` (single parse, explicit
    truncation of any time component).  Accepts ISO-like input: ``"2024-01-04"``,
    ``"2024-01-04 23:00:00"``, timezone-suffixed timestamps."""
    return datetime.date.fromisoformat(str(value)[:10]).isoformat()


class DataViewCutoffError(ValueError):
    """A caller asked for data at or after the loop day."""


class DataView:
    """Market data as of the previous day, for one loop day."""

    def __init__(
        self,
        data_feed,
        *,
        date: str,
        cutoff: str,
        dataset: str = "eod_prices",
    ):
        if not isinstance(date, str) or not date:
            raise ValueError("DataView.date must be a non-empty ISO date string")
        if not isinstance(cutoff, str) or not cutoff:
            raise ValueError(
                "DataView.cutoff must be a non-empty ISO date string"
            )
        # Normalise before comparing: ``_iso_day`` is this class's one date
        # parser, and raw strings sort a timestamp *after* the bare date it
        # starts with -- ``"2024-01-04" < "2024-01-04 23:00:00"`` -- so the
        # guard below would pass and the view would expose the loop day.
        try:
            date = _iso_day(date)
        except ValueError:
            raise ValueError(
                f"DataView.date {date!r} is not an ISO date"
            ) from None
        try:
            cutoff = _iso_day(cutoff)
        except ValueError:
            raise ValueError(
                f"DataView.cutoff {cutoff!r} is not an ISO date"
            ) from None
        if cutoff >= date:
            raise ValueError(
                f"DataView cutoff {cutoff!r} is not before the loop day "
                f"{date!r}; a view may never expose the loop day's own data"
            )
        self._feed = data_feed
        self._date = date
        self._cutoff = cutoff
        self._dataset = dataset

    # --- identity -------------------------------------------------------

    @property
    def date(self) -> str:
        """The loop day ``T`` (context only -- never a data entitlement)."""
        return self._date

    @property
    def cutoff(self) -> str:
        """The last date this view may expose (``T - 1``)."""
        return self._cutoff

    @property
    def dataset(self) -> str:
        return self._dataset

    # --- data access ----------------------------------------------------

    def _require_feed(self):
        if self._feed is None:
            raise RuntimeError(
                "DataView has no data feed (BacktestConfig.data_feed is "
                "None); market data is not available to this signal"
            )

    def get_price(self, ticker: str, as_of: str | None = None) -> float | None:
        """One price observation, ``as_of=None`` meaning the most recent actual
        observation at or before the cutoff.

        Raises :class:`DataViewCutoffError` when ``as_of`` is after the cutoff.
        The feed returns ``None`` for a calendar-invalid day.
        """
        self._require_feed()
        if as_of is None:
            _, as_of = self._latest_observation(ticker)
            if as_of is None:
                return None

        as_of = _iso_day(as_of)
        if as_of > self._cutoff:
            raise DataViewCutoffError(
                f"get_price({ticker!r}, {as_of!r}) is beyond the data view "
                f"cutoff {self._cutoff!r}: the loop day's own data is not "
                f"visible to a signal"
            )

        # No calendar check needed. The feed returns None for holidays.
        return self._feed.get_value(self._dataset, as_of, ticker)

    def get_series(
        self, ticker: str, start: str | None = None, end: str | None = None
    ):
        """The instrument's series, end-clamped to the cutoff.

        ``start`` / ``end`` are normalized to ``YYYY-MM-DD`` on entry (a time
        component is truncated); ``start`` is never clamped (a pre-backtest
        lookback is the caller's business) and only the end of the window is
        clamped.  The result is dense on calendar-valid days, ``NaN`` where no
        observation exists; a window that starts before the instrument's first
        data point therefore carries leading ``NaN`` rows (``dropna()`` yields
        the available part), and a window entirely beyond the cutoff is empty.
        """
        self._require_feed()
        if start is not None:
            start = _iso_day(start)
        clamped_end = (
            self._cutoff if end is None else min(_iso_day(end), self._cutoff)
        )
        return self._feed.get_series(
            self._dataset, start, clamped_end, ticker
        )

    def _latest_observation(self, ticker: str):
        """``(value, date)`` of the most recent actual observation <= cutoff.

        Delegates to the feed's point lookup: the sizing path needs one
        observation, not the dense history ``get_series`` would build.
        """
        self._require_feed()
        return self._feed.get_latest_observation(
            self._dataset, self._cutoff, ticker
        )

    def reference_price(self, ticker: str) -> float | None:
        """The **T-1 reference close** used for sizing.

        The most recent actual observation at or before the cutoff, resolved by
        ``DataFeed.get_latest_observation`` with the same calendar masking as
        the series contract (a backward walk over the raw rows).  The loop
        day's own close is unreachable by construction (the lookup is anchored
        to the cutoff).  ``None`` means there is no observation at or before the
        cutoff; it is never caused by a staleness bound (there is none).
        """
        return self._latest_observation(ticker)[0]

    def reference_price_date(self, ticker: str) -> str | None:
        """The observation date :meth:`reference_price` used, or ``None``."""
        return self._latest_observation(ticker)[1]
