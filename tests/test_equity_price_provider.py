from pathlib import Path

import pytest
from backtester import CsvBackend, DataFeed, EquityPriceProvider


@pytest.fixture
def provider():
    backend = CsvBackend(
        base_dir=str(Path(__file__).parents[1] / "market_data")
    )
    feed = DataFeed(backend)
    return EquityPriceProvider(feed)


@pytest.fixture
def test_provider():
    backend = CsvBackend(base_dir=str(Path(__file__).parent / "test_data"))
    feed = DataFeed(backend)
    return EquityPriceProvider(feed)


class TestEquityPriceProvider:
    def test_get_price_returns_float(self, provider):
        price = provider.get_price("SPY", "2024-01-02")
        assert price == 458.8092041015625

    def test_get_price_missing_date_returns_none(self, provider):
        price = provider.get_price("SPY", "1980-01-01")
        assert price is None

    def test_get_price_missing_ticker_raises(self, provider):
        with pytest.raises(FileNotFoundError, match="series_meta"):
            provider.get_price("NONEXISTENT", "2024-01-02")

    def test_get_price_known_value(self, test_provider):
        price = test_provider.get_price("SPY", "1993-01-29")
        assert price == pytest.approx(24.113256454467773)

    def test_get_price_hk_ticker(self, test_provider):
        # A tracked HK series, not market_data/0005.HK_eod.csv: that file is
        # gitignored, so the test only passed on the machine that had it.
        price = test_provider.get_price("0005.HK", "2024-01-02")
        assert price == 66.5
