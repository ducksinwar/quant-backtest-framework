from pathlib import Path

import pandas as pd
import pytest
from backtester import ALL_CODE, CsvBackend, DataFeed, ClassTicker


@pytest.fixture
def data_feed():
    # Anchored on this file: the base directory never comes from the CWD.
    backend = CsvBackend(base_dir=str(Path(__file__).parents[1] / "market_data"))
    return DataFeed(backend)


@pytest.mark.integration
class TestDataFeed:
    def test_get_value_returns_a_price(self, data_feed):
        val = data_feed.get_value("eod_prices", "2024-01-02", "SPY")
        assert val == 458.8092041015625

    def test_get_value_returns_none_for_missing(self, data_feed):
        val = data_feed.get_value("eod_prices", "1980-01-01", "SPY")
        assert val is None

    def test_get_series_returns_a_series(self, data_feed):
        series = data_feed.get_series("eod_prices", "2024-01-02", "2024-01-10", "SPY")
        assert isinstance(series, pd.Series)
        assert len(series) > 0
        assert series.index[0] == "2024-01-02"

    def test_get_series_unknown_dataset_raises(self, data_feed):
        # A typo'd dataset names something that does not exist; it is not
        # "no data", so it is refused rather than answered with an empty series.
        with pytest.raises(ValueError, match="unknown dataset 'unknown'"):
            data_feed.get_series("unknown", "2024-01-02", "2024-01-10", "SPY")

    def test_get_value_unknown_dataset_raises(self, data_feed):
        with pytest.raises(ValueError, match="unknown dataset"):
            data_feed.get_value("unknown_dataset", "2024-01-02", "SPY")

    def test_the_dataset_guard_fires_before_the_ticker_guard(self, data_feed):
        # ``ticker is None`` is a legitimate "no value"; a dataset that does
        # not exist is not.  Dataset first, so a missing ticker cannot mask a
        # typo'd dataset.
        with pytest.raises(ValueError, match="unknown dataset"):
            data_feed.get_value("unknown_dataset", "2024-01-02", None)

    def test_get_value_ticker_none(self, data_feed):
        val = data_feed.get_value("eod_prices", "2024-01-02", None)
        assert val is None

    def test_get_series_ticker_none(self, data_feed):
        series = data_feed.get_series("eod_prices", None, None, None)
        assert isinstance(series, pd.Series)
        assert len(series) == 0

    def test_unmapped_ticker_raises(self, data_feed):
        with pytest.raises(FileNotFoundError, match="series_meta"):
            data_feed.get_value("eod_prices", "2024-01-02", "NONEXISTENT")
        with pytest.raises(FileNotFoundError, match="series_meta"):
            data_feed.get_series("eod_prices", None, None, "NONEXISTENT")


@pytest.mark.integration
class TestDataFeedHolidays:
    """``DataFeed.get_holiday_dates`` delegates like every other dataset."""

    def test_delegates_to_backend(self, data_feed):
        # This fixture's base_dir is the repo's market_data, whose US.csv
        # starts in 2000.
        holidays = data_feed.get_holiday_dates("US")
        assert isinstance(holidays, frozenset)
        assert "2000-01-17" in holidays
        assert all(len(d) == 10 and d[4] == "-" and d[7] == "-" for d in holidays)

    def test_unknown_code_raises_rather_than_returning_empty(self, data_feed):
        # The deliberate contract asymmetry: prices degrade to None, calendar
        # codes fail loudly because they are configuration identifiers.
        with pytest.raises(FileNotFoundError):
            data_feed.get_holiday_dates("NOPE")


@pytest.mark.integration
class TestDataFeedReference:
    """``get_series_calendar`` / ``get_instrument_metadata`` delegate."""

    def test_series_calendar_delegates(self, data_feed):
        assert data_feed.get_series_calendar("SPY") == "US"

    def test_instrument_metadata_delegates(self, data_feed):
        meta = data_feed.get_instrument_metadata(ClassTicker("SPY"))
        assert meta["instrument"] == "spot"
        assert meta["asset_class"] == "equity"

    def test_missing_rows_raise(self, data_feed):
        with pytest.raises(FileNotFoundError):
            data_feed.get_series_calendar("NOPE")
        with pytest.raises(FileNotFoundError):
            data_feed.get_instrument_metadata(ClassTicker("NOPE"))


# Unmarked on purpose: this class uses tmp dirs, not repo fixtures.
class TestCalendarMasking:
    """``DataFeed`` masks calendar-invalid rows and reindexes valid days.

    The backend is raw storage: ``get_raw_series`` returns every stored row.
    This suite pins the clean contract at the orchestration layer, where it
    belongs (§8.1).
    """

    def _feed(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n2024-01-04\n")
        (tmp_path / "holidays" / "WEEKDAY.csv").write_text("date\n")
        (tmp_path / "series_meta.csv").write_text(
            "ticker,calendar\nTEST,US\nCRYPTO,all\nFX,WEEKDAY\n"
        )
        (tmp_path / "TEST_eod.csv").write_text(
            "date,close\n"
            "2024-01-02,100.0\n"
            "2024-01-03,101.0\n"
            "2024-01-04,102.0\n"
            "2024-01-05,103.0\n"
        )
        (tmp_path / "CRYPTO_eod.csv").write_text(
            "date,close\n"
            "2024-01-05,10.0\n"
            "2024-01-06,11.0\n"
            "2024-01-07,12.0\n"
        )
        (tmp_path / "FX_eod.csv").write_text(
            "date,close\n"
            "2024-01-05,1.10\n"
            "2024-01-06,1.11\n"
            "2024-01-08,1.12\n"
        )
        return DataFeed(CsvBackend(base_dir=str(tmp_path)))

    def test_backend_is_raw_feed_is_clean(self, tmp_path):
        feed = self._feed(tmp_path)
        raw = feed._backend.get_raw_series("eod_prices", "TEST")
        assert "2024-01-04" in raw.index
        assert "2024-01-04" not in feed.get_series(
            "eod_prices", None, None, "TEST"
        ).index

    def test_get_value_masks_a_holiday_row(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_value("eod_prices", "2024-01-03", "TEST") == 101.0
        assert feed.get_value("eod_prices", "2024-01-04", "TEST") is None

    def test_get_series_excludes_a_holiday_row(self, tmp_path):
        feed = self._feed(tmp_path)
        series = feed.get_series("eod_prices", None, None, "TEST")
        assert list(series.index) == [
            "2024-01-02", "2024-01-03", "2024-01-05"
        ]
        assert series.loc["2024-01-05"] == 103.0

    def test_get_series_reindexes_a_valid_day_gap_to_nan(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n")
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nGAP,US\n")
        (tmp_path / "GAP_eod.csv").write_text(
            "date,close\n2024-01-02,1.0\n2024-01-04,3.0\n"
        )
        feed = DataFeed(CsvBackend(base_dir=str(tmp_path)))
        series = feed.get_series(
            "eod_prices", "2024-01-02", "2024-01-04", "GAP"
        )
        assert list(series.index) == [
            "2024-01-02", "2024-01-03", "2024-01-04"
        ]
        assert pd.isna(series.loc["2024-01-03"])

    def test_all_code_includes_weekends(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_value("eod_prices", "2024-01-06", "CRYPTO") == 11.0
        series = feed.get_series(
            "eod_prices", "2024-01-05", "2024-01-07", "CRYPTO"
        )
        assert list(series.index) == [
            "2024-01-05", "2024-01-06", "2024-01-07"
        ]

    def test_weekday_code_excludes_weekends(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_value("eod_prices", "2024-01-06", "FX") is None
        series = feed.get_series(
            "eod_prices", "2024-01-05", "2024-01-08", "FX"
        )
        assert list(series.index) == ["2024-01-05", "2024-01-08"]

    def test_all_short_circuits_before_holiday_lookup(self, tmp_path):
        feed = self._feed(tmp_path)
        feed._backend.get_holiday_dates = lambda code: (_ for _ in ()).throw(
            AssertionError("all must not load holidays")
        )
        assert feed.get_value("eod_prices", "2024-01-06", "CRYPTO") == 11.0
        assert list(
            feed.get_series(
                "eod_prices", "2024-01-06", "2024-01-07", "CRYPTO"
            ).index
        ) == ["2024-01-06", "2024-01-07"]
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-06", "CRYPTO"
        ) == (11.0, "2024-01-06")

    def test_unmapped_ticker_raises_from_calendar_before_raw_load(
        self, tmp_path
    ):
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nSPY,US\n")
        feed = DataFeed(CsvBackend(base_dir=str(tmp_path)))
        with pytest.raises(FileNotFoundError) as excinfo:
            feed.get_value("eod_prices", "2024-01-02", "NOPE")
        assert "series_meta.csv" in str(excinfo.value)
        assert "NOPE" in str(excinfo.value)
        with pytest.raises(FileNotFoundError, match="series_meta"):
            feed.get_series("eod_prices", None, None, "NOPE")

    def test_one_sided_bounds_anchor_to_raw_index(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n")
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nT,US\n")
        (tmp_path / "T_eod.csv").write_text(
            "date,close\n"
            "2024-01-02,1.0\n2024-01-03,2.0\n2024-01-04,3.0\n"
            "2024-01-05,4.0\n"
        )
        feed = DataFeed(CsvBackend(base_dir=str(tmp_path)))
        head = feed.get_series("eod_prices", None, "2024-01-04", "T")
        assert list(head.index) == [
            "2024-01-02", "2024-01-03", "2024-01-04"
        ]
        tail = feed.get_series("eod_prices", "2024-01-03", None, "T")
        assert list(tail.index) == [
            "2024-01-03", "2024-01-04", "2024-01-05"
        ]

    def test_empty_raw_returns_empty_before_index_access(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n")
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nE,US\n")
        (tmp_path / "E_eod.csv").write_text("date,close\n")
        feed = DataFeed(CsvBackend(base_dir=str(tmp_path)))
        assert feed.get_series("eod_prices", None, None, "E").empty
        assert feed.get_value("eod_prices", "2024-01-02", "E") is None

    def test_zero_byte_csv_degrades(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n")
        (tmp_path / "series_meta.csv").write_text("ticker,calendar\nZ,US\n")
        (tmp_path / "Z_eod.csv").write_text("")
        feed = DataFeed(CsvBackend(base_dir=str(tmp_path)))
        assert feed.get_series("eod_prices", None, None, "Z").empty
        assert feed.get_value("eod_prices", "2024-01-02", "Z") is None

    def test_all_code_constant_is_the_feed_constant(self):
        # The feed's ALL_CODE short-circuit uses the shared provider constant.
        assert ALL_CODE == "all"


class TestLatestObservation:
    """``get_latest_observation`` is a point lookup, not a dense series read.

    It must agree with the dense form (``get_series(None, cutoff).dropna()``)
    while walking raw rows backwards instead of reindexing the whole history.
    """

    def _feed(self, tmp_path):
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n2024-01-04\n")
        (tmp_path / "series_meta.csv").write_text(
            "ticker,calendar\n"
            "TEST,US\nCRYPTO,all\nGAP,US\nNAN,US\nMISSING,US\n"
        )
        (tmp_path / "TEST_eod.csv").write_text(
            "date,close\n"
            "2024-01-02,100.0\n"
            "2024-01-03,101.0\n"
            "2024-01-04,999.0\n"
            "2024-01-05,103.0\n"
        )
        (tmp_path / "CRYPTO_eod.csv").write_text(
            "date,close\n2024-01-05,10.0\n2024-01-06,11.0\n"
        )
        (tmp_path / "GAP_eod.csv").write_text(
            "date,close\n2024-01-08,1.0\n2024-01-09,2.0\n2024-01-10,\n"
        )
        (tmp_path / "NAN_eod.csv").write_text(
            "date,close\n2024-01-02,\n2024-01-03,\n"
        )
        return DataFeed(CsvBackend(base_dir=str(tmp_path)))

    def test_matches_the_dense_form(self, tmp_path):
        feed = self._feed(tmp_path)
        cutoffs = [
            "2023-12-29",
            "2024-01-02",
            "2024-01-03",
            "2024-01-04",
            "2024-01-05",
            "2024-01-06",
            "2024-01-10",
        ]
        for ticker in ("TEST", "CRYPTO", "GAP", "NAN"):
            for cutoff in cutoffs:
                dense = feed.get_series(
                    "eod_prices", None, cutoff, ticker
                ).dropna()
                expected = (
                    (None, None)
                    if dense.empty
                    else (float(dense.iloc[-1]), str(dense.index[-1]))
                )
                assert feed.get_latest_observation(
                    "eod_prices", cutoff, ticker
                ) == expected, (ticker, cutoff)

    def test_skips_a_trailing_nan(self, tmp_path):
        feed = self._feed(tmp_path)
        # 2024-01-10 is a valid day whose row is NaN; 01-09 is the observation.
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-10", "GAP"
        ) == (2.0, "2024-01-09")

    def test_skips_a_holiday_row(self, tmp_path):
        feed = self._feed(tmp_path)
        # The raw file has 999.0 on the US holiday 2024-01-04.
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-04", "TEST"
        ) == (101.0, "2024-01-03")

    def test_all_code_allows_a_weekend_observation(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-07", "CRYPTO"
        ) == (11.0, "2024-01-06")

    def test_full_outage_returns_none_none(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-05", "NAN"
        ) == (None, None)
        # A mapped ticker with no CSV is a data condition, not a config error.
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-05", "MISSING"
        ) == (None, None)

    def test_cutoff_before_all_data_returns_none_none(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_latest_observation(
            "eod_prices", "2023-12-31", "TEST"
        ) == (None, None)

    def test_cutoff_is_inclusive(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-03", "TEST"
        ) == (101.0, "2024-01-03")

    def test_unmapped_ticker_raises_naming_series_meta(self, tmp_path):
        feed = self._feed(tmp_path)
        with pytest.raises(FileNotFoundError) as excinfo:
            feed.get_latest_observation("eod_prices", "2024-01-03", "NOPE")
        assert "series_meta.csv" in str(excinfo.value)
        assert "NOPE" in str(excinfo.value)

    def test_never_builds_the_dense_series(self, tmp_path, monkeypatch):
        feed = self._feed(tmp_path)

        def _no_dense(*args, **kwargs):
            raise AssertionError(
                "get_latest_observation must not build a date range"
            )

        monkeypatch.setattr(
            "backtester.market.data.data_feed.pd.date_range", _no_dense
        )
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-05", "TEST"
        ) == (103.0, "2024-01-05")

    def test_ticker_none_degrades_and_unknown_dataset_raises(self, tmp_path):
        feed = self._feed(tmp_path)
        assert feed.get_latest_observation(
            "eod_prices", "2024-01-05", None
        ) == (None, None)
        # This is the sizing path: a typo'd dataset used to read as "no
        # price", which a signal takes as a reason to skip the entry.
        with pytest.raises(ValueError, match="unknown dataset 'unknown'"):
            feed.get_latest_observation("unknown", "2024-01-05", "TEST")
