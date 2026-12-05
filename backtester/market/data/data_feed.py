import pandas as pd

from backtester.market.calendar_provider import ALL_CODE, is_valid_calendar_day
from backtester.market.identifiers import ClassTicker


class DataFeed:
    """The calendar-clean market-data contract.

    The backend is a **dumb storage adapter**: it returns raw rows and
    reference metadata.  This class orchestrates calendar masking and
    reindexing on top of those raw rows, so the clean contract is the same
    for every backend (CSV today, SQL later) and the backend never duplicates
    calendar logic (§8.1).
    """

    def __init__(self, backend):
        self._backend = backend

    def get_value(
        self, dataset: str, date: str, ticker: str = None, **params
    ) -> float | None:
        if dataset != "eod_prices":
            raise ValueError(
                f"unknown dataset {dataset!r}; the only dataset is 'eod_prices'"
            )
        if ticker is None:
            return None
        # Calendar first: an unmapped ticker is a configuration error and must
        # surface from series_meta, not as a raw-loader miss.
        code = self._backend.get_series_calendar(ticker)
        if code != ALL_CODE:
            holidays = self._backend.get_holiday_dates(code)
            if not is_valid_calendar_day(date, holidays):
                return None

        raw = self._backend.get_raw_series(dataset, ticker, **params)
        if raw is None or len(raw) == 0:
            return None
        try:
            value = raw.loc[date]
        except KeyError:
            return None
        if pd.isna(value):
            return None
        return float(value)

    def get_series(
        self,
        dataset: str,
        start: str | None,
        end: str | None,
        ticker: str = None,
        **params,
    ) -> pd.Series:
        if dataset != "eod_prices":
            raise ValueError(
                f"unknown dataset {dataset!r}; the only dataset is 'eod_prices'"
            )
        if ticker is None:
            return pd.Series(dtype=float)
        code = self._backend.get_series_calendar(ticker)
        raw = self._backend.get_raw_series(dataset, ticker, **params)
        if raw is None or len(raw) == 0:
            return pd.Series(dtype=float)

        # One-sided bounds are anchored to the raw index's own extent, never
        # wall-clock time.
        if start is None and end is None:
            range_start, range_end = raw.index[0], raw.index[-1]
        elif start is None:
            range_start, range_end = raw.index[0], end
        elif end is None:
            range_start, range_end = start, raw.index[-1]
        else:
            range_start, range_end = start, end

        if code == ALL_CODE:
            valid_days = [
                d.strftime("%Y-%m-%d")
                for d in pd.date_range(range_start, range_end)
            ]
        else:
            holidays = self._backend.get_holiday_dates(code)
            valid_days = [
                d.strftime("%Y-%m-%d")
                for d in pd.date_range(range_start, range_end)
                if is_valid_calendar_day(d.strftime("%Y-%m-%d"), holidays)
            ]
        return raw.reindex(valid_days)

    def get_latest_observation(
        self,
        dataset: str,
        cutoff: str,
        ticker: str | None,
        **params,
    ) -> tuple[float | None, str | None]:
        """``(price, date)`` of the most recent actual observation <= cutoff.

        A point lookup, not a series read: it walks the stored rows backwards
        from the last row at or before ``cutoff``, skipping calendar-invalid
        days and ``NaN`` values.  The dense ``pd.date_range`` / ``reindex`` of
        ``get_series`` is never built, so resolving one day's reference price
        costs one binary search plus the trailing gaps instead of rebuilding
        the instrument's full history.  Masking matches ``get_series``:
        ``"all"`` short-circuits before the holiday lookup, a missing/empty raw
        series degrades to ``(None, None)``, and an unmapped ticker raises from
        ``series_meta.csv``.

        Duplicate dates: unlike ``get_series`` (whose ``reindex`` raises), this
        method returns the later row.  This is a deliberate choice for
        robustness.
        """
        if dataset != "eod_prices":
            raise ValueError(
                f"unknown dataset {dataset!r}; the only dataset is 'eod_prices'"
            )
        if ticker is None:
            return None, None

        code = self._backend.get_series_calendar(ticker)
        raw = self._backend.get_raw_series(dataset, ticker, **params)
        if raw is None or len(raw) == 0:
            return None, None

        # Stored rows are normally date-ordered; the reindex path used to
        # impose order implicitly, so enforce it here where it does not hold.
        if not raw.index.is_monotonic_increasing:
            raw = raw.sort_index()

        cutoff = str(cutoff)[:10]
        # ``side="right"`` makes the cutoff itself inclusive without copying a
        # prefix of the index.
        idx = raw.index.searchsorted(cutoff, side="right")
        if idx == 0:
            return None, None

        holidays = (
            None
            if code == ALL_CODE
            else self._backend.get_holiday_dates(code)
        )

        for i in range(idx - 1, -1, -1):
            date = str(raw.index[i])[:10]
            value = raw.iloc[i]
            if holidays is not None and not is_valid_calendar_day(
                date, holidays
            ):
                continue
            if not pd.isna(value):
                return float(value), date

        return None, None

    def get_holiday_dates(self, code: str) -> frozenset[str]:
        """Holiday dates for calendar *code* (see ``CalendarProvider``, §3.5).

        Raises ``FileNotFoundError`` for an unknown code: a calendar code is a
        configuration identifier, not a ticker to degrade on.  ``get_value`` /
        ``get_series`` / ``get_latest_observation`` likewise raise for an
        unmapped ticker (no ``series_meta.csv`` row); a *known* ticker with a
        missing CSV degrades to ``None`` / an empty series.
        """
        return self._backend.get_holiday_dates(code)

    def get_series_calendar(self, ticker: str) -> str:
        """Data calendar code for this price series.

        Raises ``FileNotFoundError`` for a ticker without a
        ``series_meta.csv`` row: like a calendar code, the series calendar is
        reference data, not a ticker to degrade on.
        """
        return self._backend.get_series_calendar(ticker)

    def get_instrument_metadata(self, class_ticker: ClassTicker) -> dict:
        """Reference row for this tradable product.

        ``class_ticker`` is the reference-data key -- the tradable product
        code: a product root (``ES``), a spot symbol (``SPY``) or an option
        root.  A contract code may currently act as its own class key until
        futures resolution lands.  Returns ``{underlying, asset_class,
        instrument, currency, multiplier, tradable_calendar}``; the key is
        **not** included.  Raises ``FileNotFoundError`` when the row is
        missing.
        """
        return self._backend.get_instrument_metadata(class_ticker)
