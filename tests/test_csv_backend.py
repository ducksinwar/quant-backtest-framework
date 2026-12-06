import os
from pathlib import Path

import pandas as pd
import pytest
from backtester import CsvBackend, ClassTicker

_REPO_ROOT = Path(__file__).parents[1]


@pytest.fixture
def backend():
    return CsvBackend(base_dir=str(_REPO_ROOT / "market_data"))


@pytest.fixture
def test_backend():
    return CsvBackend(base_dir=str(Path(__file__).parent / "test_data"))


class TestCsvBackend:
    """``get_raw_series`` is a dumb storage read: no calendar filtering."""

    def test_get_raw_series_returns_series(self, backend):
        series = backend.get_raw_series("eod_prices", "SPY")
        assert isinstance(series, pd.Series)
        assert len(series) > 0
        assert "2024-01-02" in series.index

    def test_get_raw_series_unknown_dataset_raises(self, backend):
        # The backend is a dumb read, not a forgiving one: a dataset that does
        # not exist is refused, while a missing ticker still degrades.
        with pytest.raises(ValueError, match="unknown dataset"):
            backend.get_raw_series("unknown_dataset", "SPY")

    def test_get_raw_series_ticker_none_returns_none(self, backend):
        assert backend.get_raw_series("eod_prices", None) is None

    def test_get_raw_series_unmapped_ticker_returns_none(self, backend):
        # The raw backend does not read series_meta: a fileless ticker degrades.
        assert backend.get_raw_series("eod_prices", "NONEXISTENT") is None

    def test_get_raw_series_includes_every_stored_row(self, backend):
        # No calendar masking: raw rows are returned verbatim.
        series = backend.get_raw_series("eod_prices", "SPY")
        assert series.index.is_monotonic_increasing
        assert series.loc["2024-01-02"] > 0

    def test_get_raw_series_returns_a_holiday_row_verbatim(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n2024-01-04\n")
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nTEST,US\n")
        (tmp_path / "TEST_eod.csv").write_text(
            "date,close\n2024-01-03,101.0\n2024-01-04,102.0\n"
        )
        raw = CsvBackend(base_dir=str(tmp_path)).get_raw_series(
            "eod_prices", "TEST"
        )
        assert raw.loc["2024-01-04"] == 102.0

    def test_csv_caching(self, backend):
        series1 = backend.get_raw_series("eod_prices", "SPY")
        series2 = backend.get_raw_series("eod_prices", "SPY")
        assert series1 is series2

    def test_known_spy_price(self, test_backend):
        series = test_backend.get_raw_series("eod_prices", "SPY")
        assert series.loc["1993-01-29"] == pytest.approx(24.113256454467773)

    def test_empty_raw_returns_none(self, tmp_path):
        (tmp_path / "E_eod.csv").write_text("date,close\n")
        assert CsvBackend(base_dir=str(tmp_path)).get_raw_series(
            "eod_prices", "E"
        ) is None

    def test_zero_byte_csv_degrades(self, tmp_path):
        (tmp_path / "Z_eod.csv").write_text("")
        assert CsvBackend(base_dir=str(tmp_path)).get_raw_series(
            "eod_prices", "Z"
        ) is None


class TestCsvBackendHolidays:
    """``get_holiday_dates``: the ``holidays/{CODE}.csv`` half of the contract.

    Fixtures live in ``tests/test_data/holidays/`` (mirroring ``market_data``):
    US.csv holds 2024-01-04 and 2024-02-02; UK.csv holds 2024-01-05 and
    2024-01-06 (the latter a Saturday); EXTRA_COLS.csv adds ``name``/``note``
    columns.
    """

    def test_returns_normalized_holiday_set(self, test_backend):
        holidays = test_backend.get_holiday_dates("US")
        assert isinstance(holidays, frozenset)
        assert holidays == frozenset({"2024-01-04", "2024-02-02"})

    def test_weekend_row_is_returned_verbatim(self, test_backend):
        # The backend does not editorialize: the provider's business-day base
        # is what makes a Saturday holiday inert.
        assert "2024-01-06" in test_backend.get_holiday_dates("UK")

    def test_missing_code_raises_file_not_found(self, test_backend):
        with pytest.raises(FileNotFoundError) as excinfo:
            test_backend.get_holiday_dates("NOPE")
        message = str(excinfo.value)
        assert "NOPE" in message
        assert "NOPE.csv" in message
        assert "holidays" in message

    def test_missing_code_raises_every_time(self, test_backend):
        # Failures are not cached as a "no holidays" result.
        for _ in range(2):
            with pytest.raises(FileNotFoundError):
                test_backend.get_holiday_dates("NOPE")

    def test_empty_string_code_raises(self, test_backend):
        with pytest.raises(FileNotFoundError):
            test_backend.get_holiday_dates("")

    def test_returns_cached_identical_object(self, test_backend):
        assert test_backend.get_holiday_dates("US") is test_backend.get_holiday_dates("US")

    def test_holiday_file_is_read_once(self, test_backend, monkeypatch):
        calls = []
        real_read_csv = pd.read_csv

        def _counting_read_csv(*args, **kwargs):
            calls.append(args[0])
            return real_read_csv(*args, **kwargs)

        monkeypatch.setattr(pd, "read_csv", _counting_read_csv)
        test_backend.get_holiday_dates("US")
        test_backend.get_holiday_dates("US")
        test_backend.get_holiday_dates("UK")
        assert len(calls) == 2

    def test_extra_columns_are_warned_once_per_instance(self, test_backend):
        with pytest.warns(UserWarning, match="ignored by the pipeline"):
            holidays = test_backend.get_holiday_dates("EXTRA_COLS")
        assert holidays == frozenset({"2024-01-04", "2024-01-06"})
        # Cached: a second call neither re-reads nor re-warns.
        assert test_backend.get_holiday_dates("EXTRA_COLS") is holidays

    def test_cache_is_not_shared_between_instances(self):
        test_data = str(Path(__file__).parent / "test_data")
        first = CsvBackend(base_dir=test_data)
        second = CsvBackend(base_dir=test_data)
        assert first.get_holiday_dates("US") == second.get_holiday_dates("US")
        assert first.get_holiday_dates("US") is not second.get_holiday_dates("US")

    def test_price_and_holiday_caches_are_separate_namespaces(self, tmp_path):
        """A ticker and a calendar code may share a name (``DE``: Deere vs Germany).

        Regression test for a shared-cache collision: the two datasets must
        return independent, correct results for the same key.
        """
        (tmp_path / "US_eod.csv").write_text("date,close\n2024-01-02,100.0\n")
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nUS,US\n")
        holidays_dir = tmp_path / "holidays"
        holidays_dir.mkdir()
        (holidays_dir / "US.csv").write_text("date\n2024-07-04\n")
        backend = CsvBackend(base_dir=str(tmp_path))

        assert backend.get_raw_series("eod_prices", "US").loc["2024-01-02"] == 100.0
        assert backend.get_holiday_dates("US") == frozenset({"2024-07-04"})

        # Order-independence: neither lookup evicts or corrupts the other.
        assert backend.get_raw_series("eod_prices", "US").loc["2024-01-02"] == 100.0
        assert backend.get_holiday_dates("US") == frozenset({"2024-07-04"})

    def test_null_date_cell_raises_value_error(self, tmp_path):
        """An empty date cell must never become an inert ``nan`` in the set."""
        holidays_dir = tmp_path / "holidays"
        holidays_dir.mkdir()
        # "NA" is in pandas' default na_values, so this row yields a null cell;
        # a blank line would be skipped by read_csv and never reach the check.
        (holidays_dir / "NULL.csv").write_text("date\n2024-01-04\nNA\n")
        backend = CsvBackend(base_dir=str(tmp_path))

        with pytest.raises(ValueError) as excinfo:
            backend.get_holiday_dates("NULL")
        message = str(excinfo.value)
        assert "NULL.csv" in message
        assert "empty date cell" in message


class TestReferenceData:
    """``get_series_calendar`` / ``get_instrument_metadata`` (reference data).

    Fixtures live in ``tests/test_data/``: ``instruments.csv`` holds SPY;
    ``series_meta.csv`` holds SPY and VIX -- VIX is a *data-only* series with a
    calendar but no instrument row.
    """

    def test_series_calendar_is_loaded(self, test_backend):
        assert test_backend.get_series_calendar("SPY") == "US"

    def test_instrument_metadata_shape_and_no_ticker_key(self, test_backend):
        meta = test_backend.get_instrument_metadata(ClassTicker("SPY"))
        assert meta == {
            "underlying": "SPY",
            "asset_class": "equity",
            "instrument": "spot",
            "currency": "USD",
            "multiplier": 1.0,
            "tradable_calendar": "US",
        }
        assert "ticker" not in meta

    def test_reference_rows_are_cached(self, test_backend):
        assert test_backend.get_instrument_metadata(ClassTicker("SPY")) == (
            test_backend.get_instrument_metadata(ClassTicker("SPY"))
        )

    def test_missing_instrument_row_raises(self, test_backend):
        with pytest.raises(FileNotFoundError) as excinfo:
            test_backend.get_instrument_metadata(ClassTicker("VIX"))
        assert "VIX" in str(excinfo.value)
        assert "instruments.csv" in str(excinfo.value)

    def test_data_only_series_has_a_calendar_but_no_instrument(
        self, test_backend
    ):
        assert test_backend.get_series_calendar("VIX") == "US"
        with pytest.raises(FileNotFoundError):
            test_backend.get_instrument_metadata(ClassTicker("VIX"))

    def test_missing_series_row_raises(self, test_backend):
        with pytest.raises(FileNotFoundError) as excinfo:
            test_backend.get_series_calendar("NOPE")
        assert "NOPE" in str(excinfo.value)
        assert "series_meta.csv" in str(excinfo.value)

    def test_missing_reference_files_raise(self, tmp_path):
        backend = CsvBackend(base_dir=str(tmp_path))
        with pytest.raises(FileNotFoundError, match="instruments.csv"):
            backend.get_instrument_metadata(ClassTicker("SPY"))
        with pytest.raises(FileNotFoundError, match="series_meta.csv"):
            backend.get_series_calendar("SPY")

    def test_duplicate_ticker_fails_loud(self, tmp_path):
        (tmp_path / "instruments.csv").write_text(
            "class_ticker,underlying,asset_class,instrument,currency,"
            "multiplier,tradable_calendar\n"
            "SPY,SPY,equity,spot,USD,1.0,US\n"
            "SPY,SPX,equity,spot,USD,1.0,US\n"
        )
        backend = CsvBackend(base_dir=str(tmp_path))
        with pytest.raises(ValueError, match="repeats class_ticker"):
            backend.get_instrument_metadata(ClassTicker("SPY"))

    def test_missing_required_column_fails_loud(self, tmp_path):
        (tmp_path / "series_meta.csv").write_text("ticker\nSPY\n")
        backend = CsvBackend(base_dir=str(tmp_path))
        with pytest.raises(ValueError, match="calendar"):
            backend.get_series_calendar("SPY")
