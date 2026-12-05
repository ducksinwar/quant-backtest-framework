import os
import warnings

import pandas as pd

from backtester.market.identifiers import ClassTicker


class CsvBackend:
    def __init__(self, base_dir: str):
        self._base_dir = base_dir
        # Raw price series and holiday sets are cached in *separate*
        # namespaces.  The separation is structural, not conventional: a
        # ticker and a calendar code may legitimately have the same name
        # (``DE`` is both Deere on the NYSE and the German calendar code), so
        # a shared dict would let one dataset return the other's object.
        self._raw_series_cache: dict[str, pd.Series | None] = {}
        self._holiday_cache: dict[str, frozenset[str]] = {}
        self._warned_holiday_files: set[str] = set()
        self._instrument_cache: dict[str, dict] | None = None
        self._series_meta_cache: dict[str, str] | None = None

    def _load_raw_csv(self, ticker: str) -> pd.Series | None:
        if ticker in self._raw_series_cache:
            return self._raw_series_cache[ticker]

        filename = f"{ticker}_eod.csv"
        filepath = os.path.join(self._base_dir, filename)
        try:
            df = pd.read_csv(filepath, parse_dates=["date"])
        except FileNotFoundError:
            self._raw_series_cache[ticker] = None
            return None
        except pd.errors.EmptyDataError:
            # Present but zero-byte: a data condition (no observations), not a
            # configuration error.  Degrade like a missing file.
            self._raw_series_cache[ticker] = None
            return None

        if df.empty:
            # Present with a header but no rows: same "no observations"
            # condition.  Checked before the .dt accessor, which would raise
            # AttributeError on an empty object-dtype column.
            self._raw_series_cache[ticker] = None
            return None

        df["date"] = df["date"].dt.strftime("%Y-%m-%d")
        series = pd.Series(df["close"].values, index=df["date"])
        self._raw_series_cache[ticker] = series
        return series

    def _load_holidays(self, code: str) -> frozenset[str]:
        """Holiday dates for *code* from ``{base_dir}/holidays/{CODE}.csv``.

        Mirrors ``_load_raw_csv``: the backend owns the storage-path convention, the
        parsing and the per-code cache.  Unlike the price loaders there is no
        "missing means empty" branch -- a requested calendar code whose file
        does not exist raises ``FileNotFoundError`` naming the code and the
        expected path, because calendar codes are configuration identifiers and
        a typo must fail loudly rather than silently produce business days.
        """
        if code in self._holiday_cache:
            return self._holiday_cache[code]

        filepath = os.path.join(self._base_dir, "holidays", f"{code}.csv")
        try:
            df = pd.read_csv(filepath)
        except FileNotFoundError:
            raise FileNotFoundError(
                f"No holiday calendar file for code {code!r}: expected "
                f"'{filepath}'. Check the code for typos or add the file."
            ) from None

        if "date" not in df.columns:
            raise ValueError(
                f"Holiday file '{filepath}' has no 'date' column "
                f"(found columns: {list(df.columns)})."
            )
        if df["date"].isna().any():
            raise ValueError(
                f"Holiday file '{filepath}' has empty date cell(s); every row "
                f"must name a holiday as YYYY-MM-DD. A null cell would become "
                f"an inert entry that never matches a real date."
            )

        extra_columns = [c for c in df.columns if c != "date"]
        if extra_columns and filepath not in self._warned_holiday_files:
            self._warned_holiday_files.add(filepath)
            warnings.warn(
                f"Holiday file '{filepath}' contains additional column(s) "
                f"{extra_columns} that are not consumed in Phase 2 "
                f"(reserved for future half-day/hours support).",
                # The stack at warn time is:
                #   _load_holidays(1) -> CsvBackend.get_holiday_dates(2)
                #   -> DataFeed.get_holiday_dates(3) -> provider method(4)
                #   -> caller(5)
                # stacklevel=4 attributes the warning to the provider method,
                # which is the stable boundary: anything deeper varies with the
                # consumer, and stacklevel=2 would blame this backend method.
                stacklevel=4,
            )

        # The `date` column is read by name, never by position.
        normalized = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        holidays = frozenset(normalized)
        self._holiday_cache[code] = holidays
        return holidays

    def get_raw_series(
        self, dataset: str, ticker: str = None, **params
    ) -> pd.Series | None:
        """The ticker's stored price rows, verbatim.

        This is a **dumb storage read**: every stored row is returned as-is,
        including rows on days a calendar would call invalid.  Calendar
        masking and reindexing are orchestrated by ``DataFeed`` (§8.1), so a
        future ``SqlBackend`` can serve raw rows without duplicating that
        logic.  An unknown dataset raises; a missing ticker degrades to
        ``None``, as does a mapped ticker with no observations
        (missing/empty CSV).
        """
        if dataset != "eod_prices":
            raise ValueError(
                f"unknown dataset {dataset!r}; the only dataset is 'eod_prices'"
            )
        if ticker is None:
            return None
        return self._load_raw_csv(ticker)

    def get_holiday_dates(self, code: str) -> frozenset[str]:
        """Full holiday set for calendar *code* (``{base_dir}/holidays/{CODE}.csv``).

        Returns a ``frozenset`` so a caller cannot mutate the cached set.  In
        Phase 2 the whole file is returned; point-in-time vintages would add an
        ``as_of`` parameter here rather than a new dataset name.
        """
        return self._load_holidays(code)

    # --- reference data -------------------------------------------------

    def _load_instruments(self) -> dict[str, dict]:
        """Instrument rows from ``{base_dir}/instruments.csv`` (cached).

        Follows the ``holidays/{CODE}.csv`` precedent: the backend owns the
        path, the parsing and the cache.  A missing file, a missing required
        column, a null cell or a duplicate class ticker fails loudly --
        reference data is not a ticker lookup that may degrade to ``None``.
        """
        if self._instrument_cache is not None:
            return self._instrument_cache

        filepath = os.path.join(self._base_dir, "instruments.csv")
        try:
            df = pd.read_csv(filepath)
        except FileNotFoundError:
            raise FileNotFoundError(
                f"No instrument reference file: expected '{filepath}'. "
                f"Add it or check the base_dir."
            ) from None

        required = [
            "class_ticker",
            "underlying",
            "asset_class",
            "instrument",
            "currency",
            "multiplier",
            "tradable_calendar",
        ]
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise ValueError(
                f"Instrument file '{filepath}' is missing column(s) {missing} "
                f"(found columns: {list(df.columns)})."
            )
        if df[required].isna().any().any():
            raise ValueError(
                f"Instrument file '{filepath}' has empty cell(s); every row "
                f"must name a complete instrument."
            )
        duplicates = df["class_ticker"][
            df["class_ticker"].duplicated()
        ].tolist()
        if duplicates:
            raise ValueError(
                f"Instrument file '{filepath}' repeats class_ticker(s) "
                f"{duplicates}; the class_ticker must uniquely identify a row."
            )

        instruments: dict[str, dict] = {}
        for row in df.itertuples(index=False):
            instruments[str(row.class_ticker)] = {
                "underlying": str(row.underlying),
                "asset_class": str(row.asset_class),
                "instrument": str(row.instrument),
                "currency": str(row.currency),
                "multiplier": float(row.multiplier),
                "tradable_calendar": str(row.tradable_calendar),
            }
        self._instrument_cache = instruments
        return instruments

    def _load_series_meta(self) -> dict[str, str]:
        """``{ticker: data calendar code}`` from ``{base_dir}/series_meta.csv``."""
        if self._series_meta_cache is not None:
            return self._series_meta_cache

        filepath = os.path.join(self._base_dir, "series_meta.csv")
        try:
            df = pd.read_csv(filepath)
        except FileNotFoundError:
            raise FileNotFoundError(
                f"No series metadata file: expected '{filepath}'. "
                f"Add it or check the base_dir."
            ) from None

        missing = [c for c in ("ticker", "calendar") if c not in df.columns]
        if missing:
            raise ValueError(
                f"Series metadata file '{filepath}' is missing column(s) "
                f"{missing} (found columns: {list(df.columns)})."
            )
        if df[["ticker", "calendar"]].isna().any().any():
            raise ValueError(
                f"Series metadata file '{filepath}' has empty cell(s); every "
                f"row must name a ticker and a calendar code."
            )
        duplicates = df["ticker"][df["ticker"].duplicated()].tolist()
        if duplicates:
            raise ValueError(
                f"Series metadata file '{filepath}' repeats ticker(s) "
                f"{duplicates}; the ticker must uniquely identify a row."
            )

        meta = {
            str(row.ticker): str(row.calendar)
            for row in df.itertuples(index=False)
        }
        self._series_meta_cache = meta
        return meta

    def get_series_calendar(self, ticker: str) -> str:
        """Data calendar code for *ticker* (fail loud on a missing row)."""
        meta = self._load_series_meta()
        try:
            return meta[ticker]
        except KeyError:
            filepath = os.path.join(self._base_dir, "series_meta.csv")
            raise FileNotFoundError(
                f"No series metadata row for ticker {ticker!r}: expected it in "
                f"'{filepath}'."
            ) from None

    def get_instrument_metadata(self, class_ticker: ClassTicker) -> dict:
        """Reference row for *class_ticker* (fail loud on a missing row)."""
        instruments = self._load_instruments()
        try:
            return dict(instruments[class_ticker.value])
        except KeyError:
            filepath = os.path.join(self._base_dir, "instruments.csv")
            raise FileNotFoundError(
                f"No instrument reference row for ticker "
                f"{class_ticker.value!r}: expected it in '{filepath}'."
            ) from None
