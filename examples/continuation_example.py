"""End-to-end 20/50-day SMA crossover example split into two windows.

Runs the same strategy, universe and reports as ``sma_crossover_example.py``,
but stops the first run at ``SPLIT_DATE`` and continues from the previous
``BacktestResult`` with ``Backtester(config_2).run(initial_state=first)``.
The continuation returns one cumulative result across both windows and
writes ``results/backtest_results_continuation.xlsx``.  Run it from the repository root
with::

    python examples/continuation_example.py

The script puts the repository root on ``sys.path`` before importing
``backtester``, so it also runs from any directory and works from a fresh
clone before ``pip install -e .``.
"""

import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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
from sma_crossover_signal import SMACrossoverSignal

DATA_DIR = ROOT / "market_data"
RESULTS_PATH = ROOT / "results" / "backtest_results_continuation.xlsx"

SPLIT_DATE = "2012-12-31"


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

    # 2. Typed provider + pricer.
    provider = EquityPriceProvider(data_feed)
    equity_pricer = EquityPricer(provider)

    # 3. Calendar: union of US, HK and DE, as in the cold example.
    calendar_provider = CalendarProvider(data_feed)

    # 4. Universe and sizing
    tickers = ["SPY", "QQQ", "2800.HK", "SXRT.DE"]
    notional = 100_000
    capital = len(tickers) * notional

    # 5. First window: 2000-01-01 .. SPLIT_DATE
    signal_1 = SMACrossoverSignal(
        short_window=20,
        long_window=50,
        tickers=tickers,
        notional=notional,
        calendar_provider=calendar_provider,
    )
    config_1 = BacktestConfig(
        signal=signal_1,
        start_date="2000-01-01",
        end_date=SPLIT_DATE,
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
    first = Backtester(config_1).run()
    assert first.trading_days, "first window must contain trading days"

    # 6. Second window: the day after the last processed date .. 2025-12-31,
    #    resumed from the first result with a fresh signal instance.
    start_2 = (
        date.fromisoformat(first.last_processed_date) + timedelta(days=1)
    ).isoformat()
    signal_2 = SMACrossoverSignal(
        short_window=20,
        long_window=50,
        tickers=tickers,
        notional=notional,
        calendar_provider=calendar_provider,
    )
    config_2 = BacktestConfig(
        signal=signal_2,
        start_date=start_2,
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
    continued = Backtester(config_2).run(initial_state=first)
    assert len(continued.trading_days) > len(first.trading_days), (
        "continuation must add trading days to the first window"
    )

    trade_history = list(continued.trade_history)
    print(f"First window ended on {first.last_processed_date}.")
    print(
        f"Second window {start_2} .. 2025-12-31 added "
        f"{len(continued.trading_days) - len(first.trading_days)} trading day(s)."
    )
    print(
        f"Backtest complete. {len(trade_history)} trade(s) executed "
        f"(last processed {continued.last_processed_date})."
    )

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

    summary = Summary(spec)
    results = summary.generate(
        trade_history=list(continued.trade_history),
        cost_model=cost_model,
        trading_days=list(continued.trading_days),
        base_currency="USD",
        fx_provider=FxRateProvider(data_feed),
        capital=capital,
        execution_log=continued.execution_log,
        order_mapping=continued.order_mapping,
    )

    if results is not None:
        if "trade_summary" in results:
            total_cost = results["trade_summary"]["cost"].sum()
            print(f"Total transaction cost: ${total_cost:,.2f}")

        if "metrics" in results:
            print("\n--- Metrics ---")
            print(results["metrics"].to_string(index=False))

        if "equity_curve" in results:
            ec = results["equity_curve"]
            print("\n--- Equity Curve (first 5 rows) ---")
            print(ec.head(5).to_string())
            print("\n--- Equity Curve (last 5 rows) ---")
            print(ec.tail(5).to_string())

        if "trade_summary" in results:
            ts = results["trade_summary"]
            print(f"\n--- Trade Summary (first 10 of {len(ts)} rows) ---")
            print(ts.head(10).to_string(index=False))

        print(f"\nWrote {RESULTS_PATH.relative_to(ROOT).as_posix()}.")


if __name__ == "__main__":
    main()
