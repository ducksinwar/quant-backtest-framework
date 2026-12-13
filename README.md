# Quant Backtest Framework

A rigorous, production‑grade backtesting and validation engine for systematic trading strategies.

![Python](https://img.shields.io/badge/python-3.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Phase](https://img.shields.io/badge/phase-2%20%2B%20Task%206-blue)

## Motivation

I built this framework because I believe systematic trading deserves honest research.  
With five years as a head of quant at a hedge fund, I know what separates a backtest that looks good on paper from one that survives live trading. This project is built to that production‑grade standard: every strategy must survive **purged walk‑forward cross‑validation** and a **deflated Sharpe ratio reality check** before it ever touches live capital.

## Key Features

- **Event‑driven daily loop** with one‑day‑lagged signal execution – no look‑ahead bias.  
- **Stateless signals** – signals derive positional awareness from immutable portfolio snapshots, making them fully reproducible and trivially extendable.  
- **Swappable data backends** – a `DataFeed` fronts a pluggable backend (CSV today); adding SQL or multi‑source data later requires no strategy‑code changes.  
- **Abstract pricer layer** – equities today, with clean interfaces ready for options / futures / FX.  
- **Transaction cost separation** – costs are computed post‑simulation from the execution log plus `OrderMapping`; change cost assumptions without re‑running the backtest.  
- **Standard performance reports** – equity curve, trade summary, scalar metrics, periodic metrics, hit ratio, drawdown table, and per‑underlying breakdowns, with optional capital‑based percentage figures.  
- **Modular, well‑documented code** with 905 unit tests – easy to extend with new instruments or signals.

## Architecture

The framework is built around a daily event loop:

**Data → Pricer → Signal → ActionGroup → Synthesis → OrderGroup → Execution seam → Backtester/Book → Summary & Cost Model**

- **DataFeed** abstracts all data access (CSV today, SQL tomorrow).  
- **Pricers** value instruments via an immutable `Contract` and supply greeks for P&L decomposition.  
- **Signals** are stateless, emit `ActionGroup` objects (not orders), read market data only through a T-1-clamped `DataView`, and suppress emission on a closed market (`is_tradable`); the loop then runs the synthesis stage and the execution seam. Anything assigned to `BacktestConfig.signal` must expose `synthesis_rules` (`BaseSignal` supplies the empty default, so a bare callable signal is no longer sufficient).  
- **Backtester** computes daily P&L, executes orders, and records all lifecycle events.  
- **CostModel** turns the execution log into a per‑structure cost series; the **Summary** is a thin data coordinator that dispatches report generation through a pluggable `BaseReport` registry, with individual metrics computed by reusable `BaseMetricCalculator` classes.  
- **FX conversion** – a post‑processing step inside `Summary` (`FxRateProvider` wraps the `DataFeed`), consolidating multi‑currency legs into a configurable base currency via cumulative‑spot conversion; portfolio reports, equity‑curve `fx_<pair>` columns, and per‑underlying local/base/dual output are all supported.  

Everything is fully decoupled – you can swap a pricer, change the cost model, or add a new report without touching the backtester loop.

A complete class‑level specification is maintained in [ARCHITECTURE.md](ARCHITECTURE.md). Settled decisions, with the alternatives that lost, are recorded in [DECISIONS.md](DECISIONS.md).

## Project Structure

`backtester/` is six layers, listed bottom‑up. A module may import downward or
sideways within its own layer, never upward, with one documented exception
(`market/pricers/base_pricer.py` → `pipeline/actions.py`, the leg‑key
vocabulary). `tests/test_architecture.py` enforces the order on the import graph.

- **`market/`** (rank 1) – instrument identity, calendars, the data feed and its
  backends and typed providers, and the pricers.
- **`book/`** (rank 2) – position state: legs, structures, trades, and the T‑1
  read model.
- **`pipeline/`** (rank 3) – the action schema and its logs, synthesis, order
  conversion, and the execution seam.
- **`signals/`** (rank 4) – the signal interface and the SMA crossover example.
- **`engine/`** (rank 5) – configuration, daily P&L, risk, commit, and the loop
  with its result object.
- **`analysis/`** (rank 6) – the structure dataset, base‑currency conversion,
  the cost model, the summary, and the report registry.

`examples/` holds an end‑to‑end script; `market_data/` holds local CSVs and is
gitignored apart from the committed fixtures.

## Installation

1. Clone the repository:
```bash
git clone git@github.com:ducksinwar/quant-backtest-framework.git
cd quant-backtest-framework
```
2. Create and activate the conda environment:
```bash
conda create -n backtest python=3.12 pandas numpy matplotlib pyyaml pytest -y
conda activate backtest
```
3. Run the tests to verify everything works:
```bash
pytest
```
## Quick Start
```bash
conda activate backtest
python examples/sma_crossover_example.py
```
The script backtests a 20/50‑day SMA crossover on four tickers across three markets – SPY and QQQ (US), 2800.HK (Hong Kong) and SXRT.DE (Germany) – each notional‑sized and FX‑converted to USD, and prints the equity curve, metrics, and trade summary.  
The simulation calendar is the **union** of the US, HK and DE calendars (holiday calendars are served through the `DataFeed`'s `CsvBackend`, which reads `market_data/holidays/{CODE}.csv`; the `CalendarProvider` computes the union), so a day that is a holiday in only one market is still simulated. The signal gates emission per instrument with `BaseSignal.is_tradable`, so nothing is emitted for a ticker whose market is closed that day (no reject record, no warning); a held leg simply carries no price that day, so its P&L is `NaN` while `current_price` is held at the last valid mark.  
*Replace or add CSVs in `market_data/` (named `<TICKER>_eod.csv`, columns `date`, `close`) to test on different data.*

If you don’t have a `market_data/` folder yet, create one and place your CSV inside – the folder is gitignored so your data stays local.

## Usage

1. Place a CSV of daily adjusted prices (columns: `date`, `close`) in `market_data/`.  
2. Create a signal class that inherits from `BaseSignal` and implements `generate_action_groups()`.  A run has one signal, so identity is the instance.  
3. Instantiate the components:
   - `DataFeed` with a `CsvBackend`
   - `EquityPriceProvider` wrapping the feed
   - `EquityPricer`
   - `CalendarProvider` (over the same feed)
   - Your `Signal`
   - `Backtester` config with the signal, `asset_class_configs` keyed by `(asset_class, instrument)`, and the calendar provider; `data_feed` supplies both the daily T-1 `DataView` and the instrument reference lookup. Synthesis rules are declared by the signal (`signal.synthesis_rules`, empty by default — the engine reads the attribute directly); the only optional pipeline seam is `execution_backend` (`None` → `SimulatedExecution`)
   - `CostModel(calculators={("equity", "spot"): EquityCostCalculator(bps=2.0)})`
4. Run `backtester.run()` and pass the resulting `trade_history` to `Summary` for reports.

See `examples/sma_crossover_example.py` for a complete, working template.

## What Sets This Apart

- **Honest validation by design** – the architecture is built around out‑of‑sample testing; purged, embargoed walk‑forward folds and a deflated Sharpe ratio reality check are the next milestones (see Roadmap).  
- **Stateless, reviewable signals** – every signal call receives a frozen snapshot of the portfolio; no hidden state means you can resume a backtest at any point and always get the same result.  
- **Production‑ready separation** – costs and risk attribution are post‑processing steps, so you can change assumptions instantly without re‑running the backtester (FX conversion follows the same pattern in Phase 2).  
- **Data independence** – swapping CSV for a full SQL database with point‑in‑time data requires changing a single backend object; the rest of the code never knows the difference.

## Roadmap

| Phase | Description | Status |
|-------|-------------|--------|
| 1 | Core skeleton – daily loop, equities, SMA example, summary reports, cost model | ✅ Complete |
| 2 | Purged walk‑forward cross‑validation with nested parameter selection | 🟡 In progress – Phase 2A (Tasks 1–4) + Task 5 (order pipeline) implemented |
| 3 | Deflated Sharpe Ratio, Strategy Graveyard, multiple testing correction | ⬜ Planned |
| 4 | Multi‑leg trades, options, partial unwinds, advanced pricers | ⬜ Planned |

## Design Notes

The full design specification – every class, its methods, and the validation methodology – is in [ARCHITECTURE.md](ARCHITECTURE.md). Settled decisions, with the alternatives that were rejected, are in [DECISIONS.md](DECISIONS.md).  
If you’re evaluating this project as a hiring manager, that file will give you a detailed view of the system’s depth and my approach to rigorous quant research.

## Testing
```bash
pytest
```
905 unit tests cover `Contract`/`LegState`, `DataFeed`, `Pricers`, `Trade`, `StrategyStructure`, `CostModel`, `Backtester`, `CalendarProvider`, `Summary`, `Signals`, the action/synthesis pipeline, and the execution seam.

## Contributing

This is primarily a personal research tool, but pull requests are welcome. Please open an issue first to discuss what you’d like to change.

## License

MIT.

## Author

Terry Chan – systematic quant, infrastructure builder.  
GitHub: [@ducksinwar](https://github.com/ducksinwar)