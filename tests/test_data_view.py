"""DataView: the T-1 window, cutoff enforcement and feed-masked data.

The ``DataFeed`` masks calendar-invalid rows and reindexes valid days, so
``DataView`` performs no calendar math: it enforces the cutoff and resolves
dates only.  The committed fixtures hold 12 anomalous rows (2800.HK 2013-08-14
+ 6 more; SXRT.DE 2015-12-25 + 4 more).  These are masked from both
``get_value`` and ``get_series``; ``TestRealAnomalousDay`` pins the masking on
the real files.
"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backtester import CsvBackend, DataFeed, DataView, DataViewCutoffError

#: The real anomalous day: the HK calendar closes 2013-08-14 while the price
#: series has a row for it.
ANOMALY_DAY = "2013-08-14"
ANOMALY_PREV = "2013-08-13"
#: A loop day right after it (2013-08-15 is a Thursday).
ANOMALY_LOOP_DAY = "2013-08-15"

MARKET_DATA_DIR = Path(__file__).resolve().parents[1] / "market_data"


@pytest.fixture
def env(tmp_path):
    """A tiny market that mirrors the real anomaly on the same dates.

    ``2013-08-14`` is listed as an HK holiday *and* has a price row, exactly as
    ``market_data/holidays/HK.csv`` + ``market_data/2800.HK_eod.csv`` do.
    """
    (tmp_path / "holidays").mkdir()
    (tmp_path / "holidays" / "HK.csv").write_text(f"date\n{ANOMALY_DAY}\n")
    (tmp_path / "instruments.csv").write_text(
        "class_ticker,underlying,asset_class,instrument,currency,"
        "multiplier,tradable_calendar\n"
        "TEST,TEST,equity,spot,USD,1.0,HK\n"
    )
    (tmp_path / "series_meta.csv").write_text(
        "ticker,calendar\nTEST,HK\n"
    )
    (tmp_path / "TEST_eod.csv").write_text(
        "date,close\n"
        "2013-08-09,100.0\n"
        "2013-08-12,101.0\n"
        f"{ANOMALY_PREV},102.0\n"
        f"{ANOMALY_DAY},103.0\n"
        f"{ANOMALY_LOOP_DAY},104.0\n"
    )
    return DataFeed(CsvBackend(base_dir=str(tmp_path)))


def _view(
    feed,
    date=ANOMALY_LOOP_DAY,
    cutoff=ANOMALY_DAY,
):
    return DataView(
        feed,
        date=date,
        cutoff=cutoff,
    )


class TestConstruction:
    def test_exposes_date_and_cutoff(self):
        view = _view(None)
        assert view.date == ANOMALY_LOOP_DAY
        assert view.cutoff == ANOMALY_DAY
        assert view.dataset == "eod_prices"

    def test_cutoff_on_or_after_the_loop_day_is_rejected(self):
        with pytest.raises(ValueError, match="not before the loop day"):
            _view(None, date=ANOMALY_DAY, cutoff=ANOMALY_DAY)
        with pytest.raises(ValueError, match="not before the loop day"):
            _view(None, date="2013-08-15", cutoff="2013-08-16")

    @pytest.mark.parametrize("field", ["date", "cutoff"])
    def test_empty_dates_are_rejected(self, field):
        kwargs = {"date": ANOMALY_LOOP_DAY, "cutoff": ANOMALY_DAY, field: ""}
        with pytest.raises(ValueError):
            DataView(None, **kwargs)

    def test_a_timestamp_loop_day_rejects_the_cutoff_it_starts_with(self):
        # Raw string comparison put "2024-01-04" before "2024-01-04 23:00:00",
        # so the guard passed and the view exposed the loop day.
        with pytest.raises(ValueError, match="not before the loop day"):
            _view(None, date="2024-01-04 23:00:00", cutoff="2024-01-04")

    def test_a_non_iso_date_is_rejected_with_its_field_named(self):
        with pytest.raises(ValueError, match=r"DataView\.date '2024-1-4'"):
            _view(None, date="2024-1-4", cutoff="2024-01-03")
        with pytest.raises(ValueError, match=r"DataView\.cutoff '2024-1-4'"):
            _view(None, date="2024-01-04", cutoff="2024-1-4")

    def test_calendar_code_for_is_gone(self):
        # Scoping resolves the series' data calendar in the feed; there is
        # no per-view ticker -> code map any more.
        assert not hasattr(_view(None), "calendar_code_for")

    def test_calendar_parameter_is_gone(self):
        # Calendar masking is the feed's job; the view takes no calendar.
        import inspect

        params = inspect.signature(DataView.__init__).parameters
        assert "calendar" not in params


class TestCutoffEnforcement:
    def test_get_price_raises_beyond_the_cutoff(self):
        feed = MagicMock()
        view = _view(feed)
        with pytest.raises(DataViewCutoffError) as excinfo:
            view.get_price("TEST", ANOMALY_LOOP_DAY)
        assert isinstance(excinfo.value, ValueError)
        assert ANOMALY_DAY in str(excinfo.value)
        feed.get_value.assert_not_called()

    def test_get_price_raises_for_a_date_after_the_loop_day_too(self):
        view = _view(MagicMock())
        with pytest.raises(DataViewCutoffError):
            view.get_price("TEST", "2014-01-01")

    def test_get_price_at_the_cutoff_is_allowed(self, env):
        # The anomaly day is an HK holiday; the feed masks it.
        view = _view(env)
        assert view.get_price("TEST", ANOMALY_PREV) == 102.0
        assert view.get_price("TEST", ANOMALY_DAY) is None
        # With no explicit date, the default skips the masked cutoff day and
        # resolves to the prior actual observation.
        assert view.get_price("TEST") == 102.0

    def test_get_series_clamps_end_to_the_cutoff(self, env):
        view = _view(env)
        for end in (None, "2014-01-01"):
            series = view.get_series("TEST", "2013-01-01", end)
            available = series.dropna()
            assert list(available.index) == [
                "2013-08-09",
                "2013-08-12",
                ANOMALY_PREV,
            ]
            assert series.index[-1] == ANOMALY_PREV

    def test_get_series_beyond_the_cutoff_is_empty_not_an_error(self, env):
        view = _view(env)
        assert view.get_series("TEST", "2013-09-01", "2013-10-01").empty


class TestSeriesWindow:
    def test_start_is_never_clamped_and_a_short_series_is_returned(self, env):
        """A pre-backtest lookback keeps working; leading rows are NaN."""
        view = _view(env)
        series = view.get_series("TEST", "1990-01-01", ANOMALY_PREV)
        available = series.dropna()
        assert list(available.index) == [
            "2013-08-09", "2013-08-12", ANOMALY_PREV
        ]
        assert series.index[0] == "1990-01-01"  # dense, NaN-padded

    def test_holiday_rows_are_masked_from_the_series(self, env):
        """The anomaly day is an HK holiday and its row is excluded."""
        view = _view(env)
        series = view.get_series("TEST", "2013-08-01", None)
        assert ANOMALY_DAY not in series.index
        assert series.index[-1] == ANOMALY_PREV

    def test_series_start_after_end_is_empty(self, env):
        view = _view(env)
        assert view.get_series("TEST", ANOMALY_DAY, ANOMALY_PREV).empty

    def test_unknown_ticker_raises(self, env):
        view = _view(env)
        with pytest.raises(FileNotFoundError, match="series_meta"):
            view.get_series("NOPE", None, None)


class TestIsoNormalization:
    """Date-like arguments are normalized to ``YYYY-MM-DD`` on entry."""

    def test_get_price_normalizes_a_time_component(self, env):
        view = _view(env)
        assert view.get_price("TEST", f"{ANOMALY_PREV} 23:59:59") == 102.0

    def test_get_price_normalizes_a_timezone_suffix(self, env):
        view = _view(env)
        assert (
            view.get_price("TEST", f"{ANOMALY_PREV}T12:00:00+08:00") == 102.0
        )

    def test_get_series_normalizes_both_bounds(self, env):
        view = _view(env)
        series = view.get_series(
            "TEST",
            f"{ANOMALY_PREV} 00:00:00",
            f"{ANOMALY_DAY} 23:59:59",
        )
        assert list(series.index) == [ANOMALY_PREV]

    def test_get_series_end_beyond_cutoff_still_clamps(self, env):
        view = _view(env)
        series = view.get_series(
            "TEST", "2013-08-09 00:00:00", "2014-01-01 00:00:00"
        )
        assert series.index[-1] == ANOMALY_PREV


class TestReferencePrice:
    """``reference_price`` is the T-1 sizing read; there is no look-ahead."""

    def test_returns_the_t_minus_1_close_when_t_is_present(self, env):
        """Test A: T's row (104.0) is unreadable; cutoff is a holiday (masked)."""
        view = _view(env)
        assert env.get_value("eod_prices", ANOMALY_LOOP_DAY, "TEST") == 104.0
        with pytest.raises(DataViewCutoffError):
            view.get_price("TEST", view.date)
        # The cutoff day is an HK holiday, so the last observation is 08-13.
        assert view.reference_price("TEST") == 102.0

    def test_falls_back_to_an_earlier_row_when_t_minus_1_is_missing(self, env):
        """Test B: no rows on 08-17/08-16, so the last row (08-15) is used."""
        view = _view(env, date="2013-08-18", cutoff="2013-08-17")
        assert view.reference_price("TEST") == 104.0

    def test_none_when_there_is_no_observation_at_or_before_the_cutoff(self, env):
        """Test C: no observation at or before the cutoff."""
        view = _view(env, date="2013-08-09", cutoff="2013-08-08")
        assert view.reference_price("TEST") is None

    def test_requires_a_feed(self):
        with pytest.raises(RuntimeError, match="no data feed"):
            _view(None).reference_price("TEST")

    def test_a_typoed_dataset_raises_on_the_sizing_path(self, env):
        # ``reference_price`` is the sizing read.  A typo'd dataset used to
        # return ``(None, None)`` here, which a signal reads as "no price" and
        # silently skips the entry.
        view = DataView(
            env, date=ANOMALY_LOOP_DAY, cutoff=ANOMALY_DAY,
            dataset="eod_price",
        )
        with pytest.raises(ValueError, match="unknown dataset"):
            view.reference_price("TEST")


class TestReferencePriceMaskedSeries:
    """``reference_price`` is the last observation of the masked series."""

    def test_masks_the_freshest_observation_and_reports_its_date(self, env):
        view = _view(env)
        assert view.reference_price("TEST") == 102.0
        assert view.reference_price_date("TEST") == ANOMALY_PREV

    def test_reads_through_the_feed_point_lookup(self):
        feed = MagicMock()
        feed.get_latest_observation.return_value = (12.5, ANOMALY_PREV)
        view = _view(feed)
        assert view.reference_price("TEST") == 12.5
        assert view.reference_price_date("TEST") == ANOMALY_PREV
        feed.get_latest_observation.assert_called_with(
            "eod_prices", ANOMALY_DAY, "TEST"
        )
        feed.get_series.assert_not_called()

    def test_full_outage_returns_none_and_none_date(self, env):
        view = _view(env, date="2013-08-09", cutoff="2013-08-08")
        assert view.reference_price("TEST") is None
        assert view.reference_price_date("TEST") is None

    def test_no_staleness_bound_exists(self):
        view = _view(None)
        assert not hasattr(view, "_max_staleness_days")
        with pytest.raises(TypeError):
            DataView(
                None,
                date=ANOMALY_LOOP_DAY,
                cutoff=ANOMALY_DAY,
                max_staleness_days=7,
            )


class TestNoFeed:
    """A view without a feed fails loudly instead of silently returning None."""

    def test_get_price_requires_a_feed(self):
        with pytest.raises(RuntimeError, match="no data feed"):
            _view(None).get_price("TEST", ANOMALY_DAY)

    def test_get_series_requires_a_feed(self):
        with pytest.raises(RuntimeError, match="no data feed"):
            _view(None).get_series("TEST")


class TestGetPriceDefault:
    def test_uses_the_last_actual_observation(self, env):
        """The feed masks the holiday, so the default read is 08-13."""
        view = _view(env)
        assert view.get_price("TEST") == 102.0

    def test_price_on_a_calendar_invalid_day_is_none(self, env):
        view = _view(env)
        assert view.get_price("TEST", ANOMALY_DAY) is None

    def test_unmapped_ticker_fails_loud(self, env):
        view = _view(env)
        with pytest.raises(FileNotFoundError, match="series_meta"):
            view.get_price("NOPE")


class TestTrailingGap:
    """``get_price(as_of=None)`` skips a trailing ``NaN`` on a valid day."""

    @pytest.fixture
    def feed(self, tmp_path):
        # ``2024-06-12`` is calendar-valid but has no observation; without the
        # trailing skip the reference would be that row.
        (tmp_path / "holidays").mkdir()
        (tmp_path / "holidays" / "US.csv").write_text("date\n")
        (tmp_path / "series_meta.csv").write_text(
            "ticker,calendar\nTEST,US\n"
        )
        (tmp_path / "TEST_eod.csv").write_text(
            "date,close\n"
            "2024-06-10,10.0\n"
            "2024-06-11,20.0\n"
            "2024-06-12,\n"
        )
        return DataFeed(CsvBackend(base_dir=str(tmp_path)))

    def test_get_price_skips_the_trailing_nan_day(self, feed):
        view = _view(feed, date="2024-06-13", cutoff="2024-06-12")
        # ``as_of=None`` resolves to the prior actual observation, 06-11.
        assert view.get_price("TEST") == 20.0
        assert view.reference_price("TEST") == 20.0
        assert view.reference_price_date("TEST") == "2024-06-11"


@pytest.mark.skipif(
    not (MARKET_DATA_DIR / "2800.HK_eod.csv").exists()
    or not (MARKET_DATA_DIR / "holidays" / "HK.csv").exists(),
    reason="repo market_data fixtures are not present",
)
class TestRealAnomalousDay:
    """The regression that motivated 'get_series never filters by calendar'."""

    @pytest.fixture
    def feed(self):
        return DataFeed(CsvBackend(base_dir=str(MARKET_DATA_DIR)))

    @pytest.fixture
    def view(self, feed):
        return DataView(
            feed,
            date=ANOMALY_LOOP_DAY,
            cutoff=ANOMALY_DAY,
        )

    def test_the_anomaly_exists_in_the_committed_fixtures(self, feed):
        assert ANOMALY_DAY in feed.get_holiday_dates("HK")
        assert ANOMALY_DAY not in feed.get_series(
            "eod_prices", None, None, "2800.HK"
        ).index
        assert feed.get_value("eod_prices", ANOMALY_DAY, "2800.HK") is None

    def test_series_masks_the_row_the_calendar_calls_a_holiday(self, view, feed):
        series = view.get_series("2800.HK", "2013-01-01", None)
        assert ANOMALY_DAY not in series.index
        assert series.index[-1] == ANOMALY_PREV

    def test_default_price_is_the_previous_observable_day(self, view, feed):
        assert view.get_price("2800.HK") == feed.get_value(
            "eod_prices", ANOMALY_PREV, "2800.HK"
        )
