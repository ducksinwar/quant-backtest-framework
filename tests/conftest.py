"""Fixtures for the test suite -- and nothing else.

pytest injects these two by name.  Constants, builders and stubs live in
``support.py``, imported explicitly: an import means a module, not a plugin,
and a conftest holding both hides hundreds of lines from every test.  A test
is ``integration`` when it reads tracked repo data under ``market_data/``;
unmarked means unit; the marker is on the class that owns the fixture.
"""

import pytest
from support import (
    _INSTRUMENTS_CSV, _SERIES_META_CSV, _UK_HOLIDAY_CSV, _US_HOLIDAY_CSV,
    write_price_csv,
)


@pytest.fixture(autouse=True)
def _restore_registries():
    """Undo any test that registers a report or a metric.

    ``REPORTS`` and ``METRIC_CALCULATORS`` are module state, and several tests
    add to them on purpose.  Restoring here means a test that fails partway
    through cannot leak an entry into every later test, and a test no longer
    has to carry its own ``try/finally`` to be safe.
    """
    from backtester import METRIC_CALCULATORS
    from backtester.analysis.reports import REPORTS

    reports = dict(REPORTS)
    metrics = dict(METRIC_CALCULATORS)
    yield
    REPORTS.clear()
    REPORTS.update(reports)
    METRIC_CALCULATORS.clear()
    METRIC_CALCULATORS.update(metrics)


@pytest.fixture
def simple_csv(tmp_path):
    base = write_price_csv(tmp_path, [
        ("2024-01-02", 100.0),
        ("2024-01-03", 101.0),
        ("2024-01-04", 102.0),
        ("2024-01-05", 103.0),
        ("2024-01-08", 104.0),
        ("2024-01-09", 105.0),
    ])
    (tmp_path / "TESTX_eod.csv").write_text(
        "date,close\n"
        "2024-01-02,100.0\n"
        "2024-01-03,101.0\n"
        "2024-01-04,102.0\n"
        "2024-01-05,103.0\n"
        "2024-01-08,104.0\n"
        "2024-01-09,105.0\n"
    )
    (tmp_path / "TESTY_eod.csv").write_text(
        "date,close\n"
        "2024-01-02,100.0\n"
        "2024-01-03,101.0\n"
        "2024-01-04,102.0\n"
        "2024-01-05,103.0\n"
        "2024-01-08,104.0\n"
        "2024-01-09,105.0\n"
    )
    (tmp_path / "instruments.csv").write_text(_INSTRUMENTS_CSV)
    (tmp_path / "series_meta.csv").write_text(_SERIES_META_CSV)
    # Deliberate duplication of tests/test_data/holidays/: the calendar
    # integration tests need a *controlled* price CSV (ticker TEST) with
    # engineered absent dates (2024-01-10/11), and tests/test_data/ has no
    # TEST_eod.csv -- only SPY_eod.csv, whose complete coverage would defeat
    # the gap assertions.  Committing a controlled TEST_eod.csv and retiring
    # simple_csv is a separate, deferred cleanup.
    holidays_dir = tmp_path / "holidays"
    holidays_dir.mkdir()
    (holidays_dir / "US.csv").write_text(_US_HOLIDAY_CSV)
    (holidays_dir / "UK.csv").write_text(_UK_HOLIDAY_CSV)
    return base
