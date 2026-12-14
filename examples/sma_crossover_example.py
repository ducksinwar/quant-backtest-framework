"""End-to-end 20/50-day SMA crossover example.

Runs the strategy on SPY, QQQ, 2800.HK and SXRT.DE from 2000 to 2025 over
the union of the US, HK and DE calendars, converts P&L to USD, prints the
metrics, equity curve and the first 10 trade summary rows, and writes
``results/backtest_results.xlsx``.  Run it from the repository root with::

    python examples/sma_crossover_example.py

The script puts the repository root on ``sys.path`` before importing
``backtester``, so it also runs from any directory and works from a fresh
clone before ``pip install -e .``.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtester import (
    AssetClassConfig,
    BacktestConfig,
    Backtester,
    CalendarProvider,
    CostModel,
    CsvBackend,
    DataFeed,
    EquityCostCalculator,
    EquityPriceProvider,
    EquityPricer,
    FxRateProvider,
    Summary,
)
from backtester.signals.sma_crossover import SMACrossoverSignal

DATA_DIR = ROOT / "market_data"
RESULTS_PATH = ROOT / "results" / "backtest_results.xlsx"


def _make_sma_filter(threshold: float = 1.0):
    """Return a filter that excludes trades whose short_ma / long_ma
    SMA values differ by less than *threshold*."""
    def _filter(trade) -> bool:
        if not trade.tags:
            return True
        vals: dict[str, float] = {}
        for tag in trade.tags:
            if ":" in tag:
                k, v = tag.split(":", 1)
                try:
                    vals[k] = float(v)
                except ValueError:
                    pass
        short = vals.get("short_ma")
        long = vals.get("long_ma")
        if short is None or long is None:
            return True
        return abs(long - short) >= threshold
    return _filter


def main():
    csv_path = DATA_DIR / "SPY_eod.csv"
    if not csv_path.exists():
        print(f"Error: {csv_path} not found.", file=sys.stderr)
        sys.exit(1)

    # 1. Data backend and feed
    backend = CsvBackend(base_dir=str(DATA_DIR))
    data_feed = DataFeed(backend)

    # 2. Typed provider + pricer.  The pricer does no calendar work: calendars
    #    come from reference data behind the backend, applied by the DataFeed's
    #    masked series and the signal's tradability gate.
    provider = EquityPriceProvider(data_feed)
    equity_pricer = EquityPricer(provider)

    # 3. Calendar: SPY/QQQ are US, 2800.HK is HK, SXRT.DE is DE.  The
    # simulation calendar is the *union* of these three markets, so a day
    # that is a holiday in only one market is still simulated.  Holiday files
    # live behind the same backend as prices:
    # market_data/holidays/{US,HK,DE}.csv.  The provider is built before the
    # signal because the signal gates on it.
    calendar_provider = CalendarProvider(data_feed)

    # 4. Signal
    tickers = ["SPY", "QQQ", "2800.HK", "SXRT.DE"]
    notional = 100_000
    signal = SMACrossoverSignal(
        short_window=20,
        long_window=50,
        tickers=tickers,
        notional=notional,
        calendar_provider=calendar_provider,
    )

    # 5. Backtester config
    config = BacktestConfig(
        signal=signal,
        start_date="2000-01-01",
        end_date="2025-12-31",
        asset_class_configs={
            ("equity", "spot"): AssetClassConfig(
                pricer=equity_pricer,
                risk_measures=[],
                record_pricing_inputs=False,
            )
        },
        calendar_provider=calendar_provider,
        simulation_calendar_codes=["US", "HK", "DE"],
        data_feed=data_feed,
    )

    # 6. Run backtest
    bt = Backtester(config)
    result = bt.run()
    trade_history = list(result.trade_history)
    print(f"Backtest complete. {len(trade_history)} trade(s) executed.")

    if not trade_history:
        print("No trades were generated. Exiting.")
        return

    cost_model = CostModel(
        calculators={("equity", "spot"): EquityCostCalculator(bps=2.0)}
    )

    spec = {
        "reports": {
            "equity_curve": True,
            "trade_summary": True,
            "metrics": True,
            "hit_ratio": True,
            "drawdown_table": True,
            "periodic_metrics": True,
            "by_underlying": {"currency": "both"},
            "filtered_sma_group": {
                "filter": _make_sma_filter(threshold=1.0),
                "reports": {
                    "equity_curve": True,
                    "trade_summary": True,
                    "metrics": True,
                    "hit_ratio": True,
                },
            },
        },
        "output": {"format": "excel", "path": str(RESULTS_PATH)},
    }

    capital = len(tickers) * notional

    summary = Summary(spec)
    fx_provider = FxRateProvider(data_feed)
    results = summary.generate(
        trade_history, cost_model,
        trading_days=list(result.trading_days),
        base_currency="USD",
        fx_provider=fx_provider,
        capital=capital,
        execution_log=result.execution_log,
        order_mapping=result.order_mapping,
    )

    if results is not None:
        # Compute total cost from trade_summary
        if "trade_summary" in results:
            total_cost = results["trade_summary"]["cost"].sum()
            print(f"Total transaction cost: ${total_cost:,.2f}")

        # Print metrics
        if "metrics" in results:
            print("\n--- Metrics ---")
            print(results["metrics"].to_string(index=False))

        # Print equity curve head and tail
        if "equity_curve" in results:
            ec = results["equity_curve"]
            print("\n--- Equity Curve (first 5 rows) ---")
            print(ec.head(5).to_string())
            print("\n--- Equity Curve (last 5 rows) ---")
            print(ec.tail(5).to_string())

        # Print trade summary
        if "trade_summary" in results:
            ts = results["trade_summary"]
            print(f"\n--- Trade Summary (first 10 of {len(ts)} rows) ---")
            print(ts.head(10).to_string(index=False))

        print(f"\nWrote {RESULTS_PATH.relative_to(ROOT).as_posix()}.")


if __name__ == "__main__":
    main()
