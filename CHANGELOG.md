# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Backtest continuation: `Backtester.run(initial_state=...)` resumes a run from a previous `BacktestResult` over a contiguous later window and returns one cumulative result; restore constructors `ActionGroupLog.from_records`, `ExecutionGroupLog.from_records`, and `OrderMappingBuilder.from_mapping` rebuild log and mapping state.
- A runnable continuation example (`examples/continuation_example.py`) that splits the SMA crossover run into two windows and continues from the previous result.
- A `strategy_validation` package beside `backtester`, the home for strategy validation; it imports only the `backtester` facade, a rule enforced by a test.

### Changed

- The test suite mirrors the package layout under `tests/backtester/`; pytest runs with `--import-mode=importlib` and `pythonpath = ["tests"]`.

## [1.0.0] - 2026-12-21

First public release.

### Added

- Backtest loop: an event-driven, single-signal loop with four ordered daily steps (mark the book and write P&L, emit and execute, measure risk, advance to the next day) and a T-1 decision-data boundary enforced through the data view.
- Instruments and market data: typed instrument identity (`ClassTicker`, `Ticker`, `Contract`), a CSV-backed `DataFeed`, holiday `CalendarProvider`, and spot-equity `EquityPricer`. Missing reference data raises; missing market data degrades.
- Actions and execution: declarative action groups and specs, an add-only synthesis hook (`Synthesis`, `SynthesisRule`; no concrete rules ship), order conversion and `OrderMapping`, all-or-nothing execution through `SimulatedExecution`, commit to the position book, and the action-group and execution logs.
- Position book: a frozen T-1 `PositionBook` read model and per-leg P&L and risk series.
- Post-run analysis: structure data, `allow_partial` and `all_or_nothing` missing-data modes, base-currency conversion, a cost model derived from the execution log, the report registry and reports (`equity_curve`, `by_underlying`, `trade_summary`, `hit_ratio`, `drawdown_table`, `metrics`, `periodic_metrics`), the metric registry, spec validation, and an Excel, CSV and Parquet report writer.
- Example: a 20/50-day SMA crossover signal and its runnable example runner.
- Documentation and tests: `README.md`, `ARCHITECTURE.md`, `DECISIONS.md`, `AGENT.md`, and the pytest suite.
