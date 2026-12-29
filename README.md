# Quant Backtest Framework

An event-driven engine for systematic strategy research. One code path runs the loop: a strategy states what it wants, that intent becomes orders, one seam decides whether they trade, and the position record is updated from the fill. A live adapter would replace only that execution backend.

One loop day is four steps: mark the book and write P&L, emit and then execute, measure risk, move to the next day.

![Python](https://img.shields.io/badge/python-3.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)

## Status

- Equity spot is the only instrument priced end to end. The contract and pricer shapes already carry futures, options, FX forwards and swaps; none of them is priced.
- P&L decomposition is not built. The risk step collects measures and no calculator consumes them.
- Purged walk-forward validation and the deflated Sharpe ratio (DSR) check are not built.
- A live broker adapter is not built: the seam exists, and only `SimulatedExecution` implements it.
- A SQL backend and point-in-time data are not built.

## Design decisions

- **One decision point at the execution seam.** Everything before the seam states what a strategy wants; everything after records what happened. A group of orders fills whole or blocks whole, and there is no check stage on the strategy side, so a missing price is a data outcome with one log record, not a rejected order. See [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer).
- **A vintage boundary.** The decision side reads at or before T-1 and execution alone owns T; a strategy reads prices through a window that refuses a later date. See [D-014](DECISIONS.md#d-014-vintage-boundary).
- **Stateless strategies.** A strategy holds no position in memory; each call re-derives what it owns from the position record. A new date range or a walk-forward fold therefore starts with no strategy state to save or restore. See [BaseSignal](ARCHITECTURE.md#basesignal).
- **Events are stored, totals are derived.** Cost and base-currency conversion are computed after the run from the execution log and the ownership mapping, so a different cost model or base currency re-derives the reports without re-running the simulation. See [D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log), [D-006](DECISIONS.md#d-006-currency-conversion-is-post-processing).
- **Extension rides on interfaces.** A new report or metric is a registered class, a new data vendor or execution venue is a swapped backend class, and a new instrument is reference rows and a price file, plus a pricing module only for an instrument type the package does not price yet. The package is six layers that may only import downward; the layer table is in [Layers](ARCHITECTURE.md#layers), and a test fails on any upward edge. See [D-020](DECISIONS.md#d-020-no-module-imports-upward-at-runtime).
- **Nothing fails quietly.** Missing reference data stops the run at the read; a missing price appends a gap and holds the last mark, so the move is carried to the next valid day; an order that cannot be costed is refused rather than charged at zero. See [D-025](DECISIONS.md#d-025-missing-reference-data-raises-missing-market-data-degrades), [D-003](DECISIONS.md#d-003-a-missing-price-appends-nan-and-holds-the-mark).

## Quick start

```bash
git clone https://github.com/ducksinwar/quant-backtest-framework.git
cd quant-backtest-framework
conda create -n backtest python=3.12 pandas numpy pytest openpyxl -y
conda activate backtest
pip install -e .
pytest
python examples/sma_crossover_example.py
```

The example runs a 20/50-day SMA crossover on SPY, QQQ, 2800.HK and SXRT.DE from 2000 to 2025 over the union of the US, HK and DE calendars, converts the P&L to USD, prints the metrics, equity curve and trade summary, and writes `results/backtest_results.xlsx`. Its first two lines are:

```
Backtest complete. 230 trade(s) executed.
Total transaction cost: $7,907.73
```

To split a run into two windows and continue from the previous `BacktestResult`, see `examples/continuation_example.py` (`Backtester(config).run(initial_state=first)`; writes `results/backtest_results_continuation.xlsx`).

## Using your own strategy

`examples/` and `market_data/` are tracked read-only demo and integration fixtures: the tests depend on both directories.

Write your strategy in your own module or project. Subclass `BaseSignal` and import public names from `backtester`. Do not add strategies under `backtester/signals/`; that directory holds the signal layer of the framework package.

Your own data directory uses the same layout as `market_data/`: one `<TICKER>_eod.csv` file per ticker, `series_meta.csv`, `instruments.csv`, and `holidays/<CODE>.csv`. Point `CsvBackend(base_dir=...)` at that directory; `market_data/` is the reference layout. `CsvBackend` is the only built backend, and a different data source requires a backend class supplied by the caller.

Configure output in the `Summary` spec:

```python
spec = {
    "reports": {"metrics": True},
    "output": {"format": "excel", "path": "path/to/results.xlsx"},
}
```

`Summary.generate` takes no output or path argument. If the `output` block omits `path`, `validate_output_spec` defaults it to `"summary_output"`. The framework has no default `results/` directory, so set `path` explicitly.

`market_data/` is frozen: do not update it daily in git, and keep operational data outside the tracked fixtures. The `results/` directory in this repository is only the output path chosen by the example runner; an external project uses its own results directory and its own ignore rules.

## Testing

937 tests pass (`pytest -q`, about 20 seconds). The suite holds the rules the design states: one test parses every import in the package and fails on an upward edge; the data view tests assert that a read past the cutoff raises; `TestLegInputShape` pins `LegInput` and `Contract` to the same set of fields; and the integration-marked classes in `tests/backtester/test_backtester.py`, `tests/backtester/test_data_view.py`, and `tests/backtester/test_data_feed.py` read the committed fixtures under `market_data/`.

## Roadmap

**Next**
- Futures, index futures first: contract resolution to the near contract, roll orders as a synthesis rule, and the `ClassTicker`/`Ticker` split used end to end.

**Later**
- Deflated Sharpe ratio and multiple-testing correction: it needs the number of trials a search actually ran, so it comes with the research graveyard.
- Data module: live ingestion and a SQL backend.
- A portfolio layer above single-strategy runs.
- More instruments: FX futures first, which brings component P&L (carry against mark-to-market).
- Execution, then risk, margin and cash.

## Documentation

[ARCHITECTURE.md](ARCHITECTURE.md) is the specification of the `backtester` package; [DECISIONS.md](DECISIONS.md) records the settled decisions with the alternatives that were rejected; [CHANGELOG.md](CHANGELOG.md) records the release history.

## License

MIT. See [LICENSE](LICENSE).

## Author

Terry Chan, [@ducksinwar](https://github.com/ducksinwar)
