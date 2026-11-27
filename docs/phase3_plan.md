# Phase 3 Plan – Validation Pipeline

*Supersedes the former Phase 2B validation pipeline.*

**Status:** Planned
**Target:** Build the purged walk-forward cross-validation framework and statistical rigor tools.

---

## Core Validation Pipeline
- **Task 1: FoldGenerator** – Produce purged, embargoed walk-forward fold tuples using the `CalendarProvider`.
- **Task 2: Walk-Forward Runner & Nested Parameter Selection** – Grid search on training windows; aggregated OOS `BacktestResult`.
  - **Continuation / burn-in:** resuming needs a `BacktestResult` as initial state — seed both logs (`action_group_log`, `execution_log`) and the `OrderMapping`, rebuild the book from its trades, and skip the unconditional reset in `run()`. Not implemented; depends on `BacktestResult.action_group_log`, which has landed here.
- **Task 3: Aggregated OOS Summary** – Verify `Summary` handles concatenated trade histories from multiple folds.

> **Note (annualization under union calendars):** the metrics `annualization` default of **252** assumes a single-market trading year. The simulation calendar is the *union* of the configured markets, which yields slightly **more** than 252 days per year (e.g. US + HK + DE), so annualised figures are marginally deflated relative to a true 252-day year. Revisit whether `annualization` should stay 252, become a per-run computed value, or be exposed explicitly in `SummarySpec` when the aggregated OOS summary lands (Task 3).

## Statistical Rigor
- **Task 4: Deflated Sharpe Ratio (DSR)** – Correct for multiple testing bias across the Strategy Graveyard.
- **Task 5: Strategy Graveyard** – Maintain a durable log of tested strategies, their OOS performance, and reproducibility configs.
- **Task 6: Randomisation Tests** – Trade-date randomisation and cross-sectional bootstrap tests for skill.

## Phase 4 (Future) – Risk Bridge
- Define the `RiskPosition` dataclass to serve as the single interface between the backtester, live system, and risk engine.
- Ensure the backtester produces a daily time series of `RiskPosition` objects by netting all `LegState` objects per ticker/contract.
