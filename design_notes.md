# Quantitative Backtest Framework – Design Notes

## Table of Contents

- [1. Overview](#1-overview)
- [2. Project structure (planned)](#2-project-structure-planned)
- [3. Core classes and their responsibilities](#3-core-classes-and-their-responsibilities)
  - [3.1 Contract and LegState](#31-contract-and-legstate)
  - [3.2 Strategy Structure](#32-strategy-structure-atomic-leg-grouping)
  - [3.3 Trade](#33-trade)
  - [3.4 MarketData & Data Providers](#34-marketdata--data-providers-phase-1--csv-phase-2--sql--multisource)
  - [3.5 CalendarProvider](#35-calendarprovider)
  - [3.6 Pricer](#36-pricer-basepricer--concrete-implementations)
  - [3.7 Signal](#37-signal-abstract-and-example)
  - [3.8 Order pipeline: synthesis and conversion](#38-order-pipeline-synthesis-and-conversion)
  - [3.9 Backtester](#39-backtester)
  - [3.10 Summary](#310-summary)
  - [3.11 Data Extractor](#311-data-extractor)
  - [3.12 PnL Attribution](#312-pnl-attribution-extensible-breakdown)
  - [3.13 Cost Model](#313-cost-model-transaction-cost-handling)
  - [3.14 Persistence of Backtest Results](#314-persistence-of-backtest-results)
  - [3.15 Architecture summary (informal)](#315-architecture-summary-informal)
- [4. Validation framework](#4-validation-framework-to-be-built-after-core-backtester)
  - [4.1 Walk‑forward cross‑validation](#41-walkforward-crossvalidation)
  - [4.2 Nested parameter selection](#42-nested-parameter-selection-within-each-training-window)
  - [4.3 Multiple testing correction across strategies](#43-multiple-testing-correction-across-strategies)
  - [4.4 Randomisation tests for skill](#44-randomisation-tests-for-skill-future-extension)
  - [4.5 Deployment](#45-deployment)
- [5. Implementation plan (Phases)](#5-implementation-plan-phases)
- [6. Technology stack](#6-technology-stack)
- [7. Important conventions](#7-important-conventions)
- [8. Data Infrastructure Evolution](#8-data-infrastructure-evolution)
  - [8.1 The DataFeed Abstraction (current state and future)](#81-the-datafeed-abstraction-current-state-and-future)
  - [8.2 Typed Market Data Providers, Signals, and Multi‑Source Data](#82-typed-market-data-providers-signals-and-multisource-data)
  - [8.3 Scope of the DataFeed (market data only)](#83-scope-of-the-datafeed-market-data-only)
  - [8.4 Migration Path (Phases)](#84-migration-path-phases)
  - [8.5 Long‑term vision: standalone data platform](#85-longterm-vision-standalone-data-platform)
- [9. Overall System Architecture](#9-overall-system-architecture)

## 1. Overview
This project is a rigorous, production‑grade backtesting and validation framework for systematic trading strategies.  
It is designed to:
- Simulate multi‑asset, multi‑leg strategies with proper transaction cost accounting.
- Enforce out‑of‑sample testing through purged walk‑forward cross‑validation.
- Correct for multiple testing bias using Deflated Sharpe Ratio (DSR).
- Serve as both a personal trading research tool and a portfolio piece demonstrating industry best practices.

## 2. Project structure (planned)

The full framework will eventually contain the following modules.  
The files marked `(* Phase 1 *)` are implemented and tested as of the completed Phase 1; the rest are stubbed or not yet created.


```markdown
backtester/
    data/
        data_feed.py                    # (* Phase 1 *) DataFeed class with swappable backends
        csv_backend.py                  # (* Phase 1 *) CSV backend implementation
        typed_providers/
            equity_price_provider.py    # (* Phase 1 *) Thin wrapper around DataFeed for equity prices
            fx_rate_provider.py         # (* Phase 2 *) Daily FX spot conversion factors
            rate_curve_provider.py
            vol_surface_provider.py
            forward_curve_provider.py
            corporate_action_provider.py
    identifiers.py                      # (* Phase 2 *) ClassTicker / Ticker typed identifiers
    instruments.py                      # (* Phase 2 *) Contract and LegState
    strategy_structure.py               # (* Phase 1 *) StrategyStructure (atomic leg grouping)
    pricers/
        base_pricer.py                  # (* Phase 1 *) Abstract BasePricer
        equity_pricer.py                # (* Phase 1 *) EquityPricer
        fx_forward_pricer.py
        equity_option_pricer.py
        ...
    signals/
        base_signal.py                  # (* Phase 1 *) BaseSignal abstract class
        sma_crossover.py                # (* Phase 1 *) SMA crossover example
    trade.py                            # (* Phase 2 *) Trade class
    backtest_engine.py                  # (* Phase 1 *) Backtester daily loop
    calendar_provider.py                # (* Phase 2 *) CalendarProvider (holiday calendars)
    actions.py                          # (* 5a *) Action schema, ActionGroupRecord, AggregationContext
    orders.py                           # (* Phase B *) Order schema: Order, OrderLeg, OrderSide, OrderGroup, OrderOutcome
    action_group_log.py                 # (* 5a *) Append-only action-group log
    data_view.py                        # (* 5a *) T-1-clamped view handed to signals
    position_book.py                    # (* 5a *) T-1 read model: the position book and its snapshot nodes
    order_conversion.py                 # (* 5a *) Order conversion: one OrderGroup per record, in order
    synthesis.py                        # (* 5c *) Synthesis stage: additive rules over the day's records
    execution.py                        # (* 5b-1 *) Execution seam: ExecutionBackend, SimulatedExecution, ExecutionGroupRecord
    execution_log.py                    # (* 5b-1 *) Append-only execution log (stores the record it is handed)
    summary.py                          # (* Phase 1 *) Summary (thin data coordinator)
    cost_model.py                       # (* Phase 1 *) CostModel (includes EquityCostCalculator)
    metrics_registry.py                 # (* Phase 2 *) Pluggable BaseMetricCalculator registry
    data_extractor.py                   # DataExtractor (raw data extraction)
    pnl_calculator.py                   # AssetPnlCalculator (PnL decomposition)
    reports/
        __init__.py                     # (* Phase 2 *) REPORTS dict + re‑exports
        _base.py                        # (* Phase 2 *) BaseReport ABC
        equity_curve.py                 # (* Phase 2 *) EquityCurveReport
        trade_summary.py                # (* Phase 2 *) TradeSummaryReport
        metrics.py                      # (* Phase 2 *) MetricsReport
        periodic_metrics.py             # (* Phase 2 *) PeriodicMetricsReport
        hit_ratio.py                    # (* Phase 2 *) HitRatioReport
        drawdown_table.py               # (* Phase 2 *) DrawdownTableReport
        by_underlying.py                # (* Phase 2 *) ByUnderlyingReport
examples/
    sma_crossover_example.py            # (* Phase 1 *) End‑to‑end example
market_data/
    {TICKER}_eod.csv                    # Daily adjusted closes (date, close)
    holidays/{CODE}.csv                 # (* Phase 2 *) Holiday calendars: header `date`, YYYY-MM-DD rows
tests/
    test_trade.py                       # (* Phase 1 *) Unit tests
    test_calendar_provider.py           # (* Phase 2 *) CalendarProvider unit tests
    test_data/holidays/{CODE}.csv       # Committed holiday fixtures for tests
design_notes.md                         # This file
```
**Notes:**
- `StrategyStructure` is a real, standalone class from Phase 1. Although Phase 1 only uses single‑leg structures, building the class now avoids refactoring `Trade` and the backtester later when multi‑leg support is added.
- The `DataFeed` class is built as a concrete class from Phase 1, with a `CsvBackend` for CSV data. Switching to SQL later only requires writing an `SqlBackend` that implements the same backend protocol and passing it to the `DataFeed` constructor. No consumer code changes.
- `summary.py` and `data_extractor.py` are separate modules because they serve different purposes (opinionated reports vs. raw data).

## 3. Core classes and their responsibilities

### 3.1 Contract and LegState

The former `Instrument` class has been split into two types:

**Identifier model (`identifiers.py`).**  Two names, two scopes, two types.
`ClassTicker` is the **reference-data key** — the tradable product code (`ES`,
`SPY`, an option root).  `Ticker` is **one instrument's symbol** (`ESZ26`,
`SPY`).  Both are frozen, orderable dataclasses around a single `value: str`,
and both define `__str__` to return it; neither is a `str` subclass and neither
is a `NewType`, so equality with a plain string is deliberately false and one
cannot be passed where the other is expected.  `instruments.csv` is a **class**
table — one row per tradable product — which is why the split costs nothing for
equity spot, where class and instrument coincide: for a future the class key
stays `ES` while `ticker` carries the contract, with no duplicated multiplier or
calendar row per expiry.  Until futures resolution lands, a contract code may
act as its own class key.

**`Contract`** – an immutable (frozen, keyword-only) dataclass capturing the
**resolved identity** of a financial instrument: `class_ticker` (the
reference-data key, a `ClassTicker`), `ticker` (the instrument, a `Ticker`),
`asset_class` (broad: `equity`, `fx`, `rates`), `underlying`, `instrument`
(specific: `spot`, `future`, `option`, `forward`, `swap`), `multiplier`,
`currency`, and `params` (resolved terms such as `maturity`).  **Reference data
is authoritative for `asset_class`, `instrument`, `underlying`, `currency` and
`multiplier`:** the converter stamps `Contract` identity from the instrument
reference row (`instruments.csv`, §8.1) at resolve time, and `underlying`
self-heals to `ticker.value` in `__post_init__` when the row supplies none.
Calendar codes are **not** `Contract` fields: the order-side validation that
once consumed them was removed in Phase C, and calendars are reference data
rather than per-run configuration (§3.5).

Resolved T-live terms (e.g. a future FX/OTC option's `strike`) will be written
into `Contract.params` by `pricer.complete_contract`; they are not separate
base fields, so they remain inside the pricer cache key.

**Intent vs resolved identity.**  `ContractSpec` (§3.8) is a **distinct type**
that carries human intent — `tenor`, `delta`, `option_type`, ticker, and the
advisory identity hints `underlying` / `asset_class` / `instrument` /
`multiplier` / `currency`.  `Contract` carries **resolved identity only** and
never carries `tenor`/`delta`/`option_type`.  The spec's identity hints are
kept on the schema to record caller intent; the framework **ignores** them and
uses reference data, so a hint that disagrees with the reference row does not
change the resolved contract.  Intent is retrievable from the action log; the
contract is a clean identity (conceptually hashable — `params` is still a plain
`dict`, so `Contract` is not literally hashable today; converting `params` to an
immutable mapping is a follow-up if hashing is needed).

**Ticker selection is upstream.**  `ticker` is the exchange symbol; selection /
root resolution happens upstream (in synthesis or in the signal), while
conversion resolves a **named** ticker into a `Contract`.  If root resolution is
ever moved to conversion, it must be accompanied by an explicit `as_of` vintage.

**Two states, one type.**  A `Contract` is either **partially resolved** —
produced at conversion from a `ContractSpec`, every T-1-resolvable field set
(ticker, asset_class, multiplier, currency, `maturity` via the calendar) and
T-live fields `None` — or **completed** — produced at execution by
`complete_contract`, which returns a new frozen instance
(`dataclasses.replace`) for pricers that declare T-live fields.  The partial is
superseded, never mutated.  Instruments with no T-live fields (equity, futures,
FX forwards) are complete after conversion and completion is a no-op.  Which
terms are T-live is a per-pricer policy; a T-live resolved term (e.g. `strike`)
is written into `Contract.params`, never into a separate base field.

Pricers accept a `Contract`, never mutable position state.  The freeze is
shallow; callers must not mutate `params`.  The set of infrastructure keys
excluded from `params` (`_INFRA_KEYS`) lives in `BasePricer._build_contract()`;
it holds only plumbing keys (`class_ticker`, `ticker`, `size`, `multiplier`,
`currency`, `asset_class`, `underlying`, `instrument`, `structure_id`,
`leg_id`) after the cost/execution restructure, the identity split and the
calendar-field removal.

**Reference lookup is a class lookup.**  `instruments.csv` is keyed by
`class_ticker`, so an instrument with no listed symbol is looked up like any
other product — the class row carries the multiplier, currency and tradable
calendar regardless.  What remains deferred is **instance identity for
tickerless contracts**: two OTC contracts in one class are indistinguishable
by any field the framework holds today, and the five commit guards pass
without verifying them.  Add instance identity when the first OTC instrument
lands.

**`LegState`** – a mutable dataclass holding all position-level data for
a single leg (`contract`, `leg_id`, `current_price`, `current_size`,
`entry_price`, `daily_total_pnl`, `risk_measures`, `pricing_inputs`,
`tags`).  The backtester constructs and mutates `LegState` directly.  There is
no `cost_leg` flag: costs are derived from the execution log (§3.13), not from
a per-leg marker.

The fields below describe the position-level data now held by `LegState`:
  - `contract: Contract` – reference to the immutable instrument identity.
  - `leg_id: str` – a globally unique identifier for this leg instance, assigned
    by the backtester at creation. Used to match cost series and risk data across
    different parts of the system (e.g., `CostModel` output to `Summary`).
  - `current_price: float` – the leg’s last mark.  Written by the daily P&L
    step; a new leg is initialised to its fill price at creation, together with
    a 0.0 entry-day P&L, because commit never re-prices.  It is never rewritten
    when deltas are applied to an existing leg.
  - `current_size: float` – the number of units currently open.
  - `entry_price: float` – the weighted‑average entry price of the open position.
  - `daily_total_pnl: list[float]` – daily total P&L changes, appended by the
    backtester.
  - `risk_measures: dict[str, list[float]]` – per‑measure time series of
    position‑level exposure in the leg’s local currency, per unit of each
    measure’s own driver (delta per unit of spot, vega per vol point);
    additive across a structure’s legs.
  - `pricing_inputs: dict[str, list[float]]` – per‑key time series of raw
    market data used to value this leg (populated when `record_pricing_inputs`
    is enabled).
  - `tags: list[str] | None` — optional operational labels assigned by the
    strategy (e.g. strategy name, asset sub‑class).  Tags are not part of
    instrument identity; they belong on the mutable `LegState`, not on the
    immutable `Contract`.  Used by the summary/reporting layer for
    filtering and grouping.

- **`params` content by asset class (examples):**
  - Equity: `{}` (empty – ticker is sufficient).
  - Equity option: `{'strike': 19000, 'expiry': '2025-12-05', 'option_type': 'call'}`.
  - FX forward: `{'maturity': '2025-06-15', 'notional_currency': 'JPY', 'base_currency': 'USD'}`.
  - IRS / swap: `{'maturity': '2030-01-15', 'fixed_rate': 0.02, 'payment_frequency': '6M', 'day_count': '30/360'}`.
- The `params` dictionary is populated from the `TargetTrade` leg dictionary.  
  The following keys are treated as **common/infrastructure** and are **never** placed in `params`:
  - `ticker`, `size`, `multiplier`, `currency`, `asset_class`, `tags` – standard instrument‑level fields.
  - `structure_id`, `leg_id`, `cost_leg` – internal identifiers and flags used by the backtester; they are consumed during trade construction and filtered by `BasePricer._build_contract()`.
  All other keys from the leg dict are automatically stored in `params`.
- The LegState is a **pure data holder** for leg‑level P&L and risk. All P&L calculations are performed by the backtester (see Section 3.9). The pricer reads `params` to know what it is pricing.

- **Internal P&L tracking (populated by the backtester):**
  - `daily_total_pnl: list[float]` – a time series of the daily total P&L changes for this leg, recorded each day the leg is alive.  
    The backtester computes this value and appends it. On days when the pricer returns `None` (data missing), `NaN` is appended.
  - `current_price: float` – the most recent valid mark‑to‑market price. This is updated **only** when the pricer returns a valid price; on missing days, it remains unchanged. This ensures the next valid day’s P&L captures the full return over the gap.
  - `current_size: float` – the number of units currently open.  
    The backtester uses this to scale the per‑unit price change when computing P&L.  
    The meaning of “unit” depends on the asset class:
    - Equities/futures: shares or contracts.
    - FX forwards/swaps: notional, expressed in the notional currency of the contract (e.g., ¥100 M for a USD‑JPY forward).  
      **The pricer’s `price()` method returns a value such that `(price(t) – price(t‑1)) × current_size × multiplier` directly yields the daily P&L in the instrument’s reporting currency (for FX forwards, always USD).**  
      The pricer internally accounts for the notional currency and applies the appropriate pricing formula; the backtester never needs to know whether the notional is in JPY, USD, or another currency.
  - `entry_price: float` – the weighted‑average entry price (or rate) of the open position. Updated by the backtester on partial adds (via weighted average); unaffected by partial unwinds.

  No cumulative realized/unrealized P&L is stored on the LegState. All derived P&L metrics (total gross, realized, unrealized) are computed on‑the‑fly by consumers (Summary, PositionBook snapshot builder, DataExtractor) directly from the raw daily P&L series, `current_price`, `current_size`, and `entry_price`.

- **Risk‑measure storage (for P&L decomposition and risk attribution, populated by the backtester):**
  - For asset classes that declare `risk_measures`, the backtester stores every requested measure as a per‑measure time series on the LegState. Only **additive** quantities belong here (e.g. `delta`, `gamma`, `vega`); the non‑additive building blocks a decomposition also needs — raw observations and counterfactual valuations — are recorded separately on `pricing_inputs` (§3.6).
  - Each measure’s time series is the entry for that key in `leg_state.risk_measures` (e.g. `leg_state.risk_measures["delta"]`).
  - On a valid trading day, the backtester appends the value returned by `pricer.risk_measures(...)`, scaled by multiplier and size, to each list.
  - On a day when the pricer returns `None` (data gap), **`NaN` is appended** to each list to keep them aligned with `daily_total_pnl`.
  - When component PnL is computed on the next valid day, the backtester retrieves the most recent **non‑NaN** entry from each relevant list (by scanning backwards). This provides the “T‑1” value for the P&L decomposition, which will be the last valid data before the gap.

- **Component PnL lists (populated by the backtester when decomposition is enabled):**  
  The backtester computes and stores the resulting component P&L time series alongside `daily_total_pnl`. Examples:
  - `mtm_pnl: list[float]` – the mark‑to‑market component.
  - `carry_pnl: list[float]` – the carry component.
  - `delta_pnl: list[float]`, `gamma_pnl: list[float]`, `vega_pnl: list[float]` – greeks‑based P&L decomposition.
  These lists are appended to on valid days; on missing days, `NaN` is appended.

- **Pricing inputs (optional):**  
  `pricing_inputs: dict[str, list[float]]` – a dictionary mapping variable names to a daily time series of the actual market data used to value this instrument.  
  This is populated only when `record_pricing_inputs = True` in the asset class configuration.  
  Example keys: `'implied_vol'`, `'forward_price'`, `'rate'`, `'days_to_maturity'`, `'dividend_yield'`.  
  The data is ignored by the backtester and standard summary; it is retained for post‑mortem analysis, allowing users to drill into the specific market moves that drove P&L.  
  *(Note: there may be overlap between pricing inputs and risk measures. This is intentional – risk measures feed the PnL calculator, while pricing inputs provide a complete, human‑readable audit trail. No deduplication is performed.)*

- **Terminology:**
  - **Pricing inputs** = raw market quotes fed into the pricer (e.g., implied vol, forward price), plus any counterfactual valuations a decomposition needs (§3.6). Stored only when `record_pricing_inputs = True`.
  - **Risk measures** = the pricer’s additive outputs, one per requested measure (e.g., delta, gamma, vega), which the engine scales to position risk. Stored whenever `risk_measures` is configured.

### 3.2 Strategy Structure (atomic leg grouping)

A `StrategyStructure` groups a set of `LegState` legs that must always be opened, scaled, and unwound together as a single unit.  
It is the natural entity for cost quotation and execution.

- **Atomic design:**  
  - `legs` – a fixed list of `LegState` instances.  
  - Leg sizes move in lockstep: `apply_deltas` is the only size-changing operation, and it applies one executed signed delta per leg. Conversion derives those deltas proportionally from the anchor, so the relative sizes of the legs are constant throughout the structure’s life.
  - No separate active/history leg lists – the whole structure is always opened or closed together.
  - Partial unwind is intended solely for risk‑management adjustments (e.g., delta hedging, dynamic hedge rebalancing). Strategy‑driven scaling‑out is always performed by closing whole structures.
  - **Contract homogeneity:** every leg of a structure shares `underlying`, `asset_class`, `instrument` and `currency`; `multiplier` is deliberately not compared. Enforced at conversion, so a structure is one quotable, one‑currency unit. A covered call or a collar mixes `instrument` (spot + option) and is therefore **two structures**, quoted and costed separately (§3.7.1).

- **Entry date and roll (planned):**  
  - Each structure records an `entry_date` — the date it first opened, i.e. the start of its `daily_total_pnl`.  
  - Roll is not a lifecycle method; when it lands (planned), it is a synthesis rule emitting `[UNWIND(old), NEW-extend(new)]` with `intent='roll'` in one ActionGroup — see §3.8.

- **No structure event log (as-built).**  `StrategyStructure` no longer keeps a
  per-structure `event_log`, a `leg_size_changes` map, or `cost_exposures`.
  Every lifecycle fact is now recorded once on the **execution log** (§3.13):
  the executed `Order`, its per-order fills (each carrying the completed
  `Contract`, the signed size and the price) and the structure it belongs to
  (via `OrderMapping`).  Cost is computed from that log, so the structure is a
  pure position holder: sizes, entry prices and `entry_date` only.

- **Lifecycle methods:**
  - `open(date)` – sets `entry_date` on first open.
  - `apply_deltas(leg_deltas)` – applies one `(signed_delta, price)` pair
    per leg, in leg order.  The price is used only to re-weight the entry price
    on a leg that grows and is ignored on a reduction; a delta that would flip
    a leg’s sign is rejected.  The structure never reads or writes
    `current_price` — that is the leg’s mark, written by the daily P&L
    step and at creation.  The anchor and the proportional rule live in
    conversion (§3.8), so the structure never reconstructs a position from
    an action.

- **Cost and tags:**  `StrategyStructure` performs no cost arithmetic and holds
  no cost marker.  Structure tags are carried on the structure and are the tag
  the summary dataset uses; leg-level tags (`LegSpec.tags` / `LegState.tags`)
  are no longer read by the dataset or the order (`OrderLeg` carries no tags).
  Whether to keep, move, or drop them is deferred to Phase 4.

- **Analytical grouping (optional):**  
  - Underlying / instrument‑based grouping is native: the summary module can inspect the legs to determine the underlying ticker, currency pair, or asset class. No tags are needed for that.  
  - User‑defined tags: Structures can carry an optional list of string tags. Tags are copied from the `TargetStructure` when the structure is created. Tags are completely ignored by the backtester and cost model; they exist solely for the summary module.

- **Phase 1 default and limitations:**  
  In Phase 1, every `StrategyStructure` contains exactly one `LegState` (an equity leg). This abstraction adds zero overhead but provides the natural upgrade path for multi‑leg, multi‑currency strategies. `open` and `apply_deltas` are fully implemented. Roll is not a lifecycle method — see §3.8.

### 3.3 Trade

A `Trade` represents a strategy‑level position that may consist of one or more **strategy structures** (each an atomic grouping of instruments).  
It mirrors the backtester’s two‑list pattern: `active_structures` for currently live structures, and `structure_history` for the immutable record.

- **Internal state:**
  - `active_structures` – list of currently open `StrategyStructure` objects.
  - `structure_history` – list of **all** `StrategyStructure` objects ever added to this trade (never removed).
  - `tags` – an optional list of user‑defined string tags (e.g., `['EM_Asia', 'carry', 'live']`).  
    Tags are assigned when the trade is created (copied from the `TargetTrade`). They serve two purposes:
    - **Post‑backtest analysis:** The summary module can filter, group, and recombine trades by tag without re‑running the backtest.
    - **Signal/hedging logic:** Tags are included in the `PositionBook` snapshot (see Section 3.7), so signals can read them to make state‑dependent decisions (e.g., identifying which structures are hedges vs. alpha legs).
    Tags have no effect on the core backtester loop or the cost model.
  - `entry_date: str` – the date the trade was first opened (its first structure was added).  
    Set once when the trade is created; never changes.
  - `exit_date: str | None` – the date the trade was fully closed (all structures unwound).  
    Set when the trade is removed from `active_trades`; `None` while any structure remains alive.

- **Lifecycle methods:**
  - `add_structure(structure, date)` – adds a new `StrategyStructure` to the trade. Used both when a trade is first created and later when a signal scales into a position. The structure is appended to `active_structures` and `structure_history`, and `structure.open(date)` is called.
  - `apply_deltas(structure, date, leg_deltas)` – passes one executed `(signed_delta, price)` pair per leg to `structure.apply_deltas(leg_deltas)`, so each growing leg re-weights its own entry price and the mark is never written.  When every leg reaches zero the structure is removed from `active_structures` (it stays in `structure_history`) and, if it was the trade’s last, `exit_date` is set.  A structure left with one flat leg and one live leg stays active.  Roll is not a `Trade` lifecycle method either; when it lands (planned), it is a synthesis rule emitting `[UNWIND(old), NEW-extend(new)]` with `intent='roll'` in one ActionGroup — see §3.8.

- **Scaling in and out:**
  - **Scaling in** is achieved by calling `add_structure(...)` multiple times on the same trade, each time adding a new structure. (A partial add to an existing structure — `apply_deltas` with growing deltas — is reserved for hedge adjustments.)
  - **Scaling out** is achieved by applying negative deltas to one or more structures. Closing a whole structure in one action is a full-structure UNWIND; a residual is a partial unwind on the last structure.

- **P&L and risk aggregation:**  
  The authoritative P&L and risk data lives at the leg level. The `Trade` object does not store or compute aggregated values; it only holds the structures. The `Summary` and `PositionBook` consumers work from structure‑level (leg‑summed) data.

- **No cost deduction inside Trade.**  
  Cost calculation is entirely deferred to the `CostModel`, which reads the execution log and the `OrderMapping` (see §3.13).  `Trade` carries no execution linkage (`order_id` / `fill_id` / `execution_marker` were removed).

**Phase 1 simplification:**  
In Phase 1, every trade contains exactly one `StrategyStructure` with a single equity instrument leg. All structure‑management methods work identically, making the upgrade to multi‑structure, multi‑leg trades purely additive.

### 3.4 MarketData & Data Providers (Phase 1 – CSV, Phase 2+ – SQL & multi‑source)

The framework uses a **DataFeed** class from Phase 1 – a single, concrete class that serves all market data to the research engine. Internally, it delegates to a swappable **backend** object; the Phase 1 backend is a `CsvBackend` that reads daily adjusted close prices from CSV files. The class definition and the rationale for the backend abstraction (single storage‑change point, separation of concerns, multi‑source robustness) are given once in §8.1 and not repeated here. This section covers the Phase 1 consumer‑facing behaviour: single‑instance caching, missing‑data handling, holiday masking, and the initialization sequence.

**Single‑instance & caching:**
- The `DataFeed` and all typed providers are designed to be **instantiated once** and shared across the entire backtesting session – including all instruments, pricers, and validation folds.
- Providers maintain internal caches to avoid redundant computation:
  - For simple price lookups (O(1) from in‑memory data), no additional caching is required.
  - For term‑structure providers (`VolSurfaceProvider`, `RateCurveProvider`, `ForwardCurveProvider`), the cache key is the combination of (underlying identifier, date, **tenor/expiry**, and any other necessary parameters such as strike or delta). For example, a vol surface provider would cache the computed volatility for (HSI, 2025‑12‑05, strike=19000), or (HSI, 2025‑12‑05, delta=25, expiry=2025‑12‑05).
  - These caches are shared across all folds during walk‑forward validation, so that expensive operations like surface construction and interpolation are performed only once per unique key.

**Missing data handling:**
- **Missing data.** `DataFeed` is calendar-clean and the backend is raw: `get_value` returns `None` on a calendar-invalid day (even if raw has a row); `get_series` reindexes to all calendar-valid days in range, `NaN` where no observation. **Every ticker read must have a `series_meta.csv` row;** unmapped tickers raise `FileNotFoundError`. Placeholders: `"all"` (in-code, 24/7 — every calendar day); `WEEKDAY` (file-backed, Mon-Fri, no holidays). Forward-bridging a genuine data gap lives only in `DataView.reference_price` (see §3.7) — the one place a stale observation is legitimate.
- The pricer then returns `None` for any instrument that depends on a missing input, and the backtester records `NaN` in the leg’s P&L for that day (without updating `current_price`).

**Data‑source selection (external to backtester):**
- The choice of data source (Bloomberg vs Refinitiv, CSV vs SQL) is made when the typed data providers are instantiated and passed to the pricer. The backtester has no knowledge of which source is being used; it only interacts with the pricer interface.
- To run a robustness check with alternative data, you simply create new provider instances (e.g., a `VolSurfaceProvider` pointed at Refinitiv instead of Bloomberg), build a new pricer map, and re‑run the backtester with that configuration. No backtester code or configuration fields need to change.

**Holiday masking:**  
- **Backend is raw; `DataFeed` is calendar-clean.** The backend (`get_raw_series`) returns every stored row verbatim; `DataFeed` masks each series against its **data calendar** (`series_meta.csv`): a date the calendar calls invalid is treated as having no data, even if the raw CSV holds a row. Pricing and P&L are therefore computed only on calendar-valid days.
- Masking is structural in the `DataFeed`, not an optional per-feed mode: its `get_value` returns `None` on a calendar-invalid day and its `get_series` excludes such rows. Keeping this orchestration in the feed means a future `SqlBackend` supplies raw rows only and cannot fork the calendar semantics (§8.1). `DataView` performs no calendar math; it reads the feed's already-masked series and enforces only the T-1 cutoff.
- A calendar-valid day with no observation is **not** forward-filled by the feed; `get_series` carries it as `NaN` in a dense index. Only `DataView.reference_price` (§3.7) bridges a genuine gap for sizing.

**Initialization sequence (summary):**
1. Create the `DataFeed` with a `CsvBackend` (later, an `SqlBackend`).
2. Create typed data providers (`EquityPriceProvider`, `VolSurfaceProvider`, `RateCurveProvider`, etc.), passing them the `DataFeed`.
3. Create pricers (`EquityPricer`, `EquityOptionPricer`, etc.), passing each only the typed providers it requires.  Pricers perform no calendar work and take no calendar argument.
4. Create the signal (Task 5a).  A signal carries no `strategy_id` — a run has one signal, so identity is the instance; strategy tagging lives at the §10 ingestion boundary (see the §10 reconciliation note).  The signal no longer receives the `DataFeed`; it reads market data only through the T-1-clamped `DataView` the loop builds.
5. Create the `CalendarProvider`, passing it the `DataFeed` — holidays are served through the backend contract exactly like prices, so the provider is constructed like every other typed provider (§3.5).
6. Assemble the `asset_class_configs` dictionary, where each entry’s `AssetClassConfig` bundles the `pricer`, `risk_measures`, `pnl_calculator`, and `record_pricing_inputs`.
7. Create the `Backtester` with the config — the signal, `asset_class_configs` (keyed by `(asset_class, instrument)`), the required `calendar_provider` (no default, so omitting it raises `TypeError`), `simulation_calendar_codes`, and the optional `data_feed` the `DataView` and the order-side reference lookup read from.
8. After the backtest, create a `Summary` instance with the desired `SummarySpec` and call `summary.generate(trade_history, cost_model, ...)` to produce the requested reports.
All objects are created once and reused across the entire backtest and any validation folds.

**Decision: one feed serves market data and holiday calendars (2026‑09‑22).** Recorded here so later tasks reference it rather than re‑litigating it.

- **Decision.** A single `DataFeed`/backend contract serves both market data and holiday calendars. `get_holiday_dates` is the **third contract method**, alongside `get_value` and `get_series` (§8.1); `CalendarProvider` remains **I/O‑free** and owns only calendar math — the business‑day base, union/intersection arithmetic and `"all"` handling (§3.5). Storage of holiday dates is a data‑layer concern; calendar *semantics* are not.
- **Rationale.** (i) A single storage swap point keeps §8.1's "**only** piece of code that knows whether data lives in a CSV, a SQLite database, …" singular, and moves prices and calendars together in the SQL migration — one backend replaced, so the two datasets cannot skew versions. (ii) One configuration surface (`base_dir` today; `connection` / `source` / `observation_time` / the future `as_of`) keeps point‑in‑time coherence structural rather than a per‑feed discipline. (iii) One feed minimizes wiring at consumers, configs and test fixtures. (iv) This matches §8.4's documented endgame, in which the `CalendarProvider` arrives with holiday lists **served through the `DataFeed` contract** from the CSV phase onward.
- **Alternatives considered and rejected.** (a) **A separate calendar store/feed** — two storage abstractions and two swap points, doubled configuration and wiring, and divergence from §8.4. Its extreme form, the provider reading the holiday CSVs itself, was Task 4's original shape; it was removed for having no SQL story and for adding a parallel read path outside the backend. (b) **Moving the asymmetry into a different module** — rejected as a relocation rather than a removal: the graceful‑`None` (a missing market observation) versus loud‑raise (a mistyped configuration identifier) difference is domain‑driven, not module‑driven, so separating the storage would not make the contract uniform; and the ticker/code cache‑key collision is already mitigated structurally by the backend's separate cache namespaces. (The narrower method‑shape question — a dedicated `get_holiday_dates` versus an overloaded `get_series(dataset="holidays", …)` — was settled in §8.1 and is not re‑opened here.)
- **Sanctioned future split and its triggers (approved; not to be re‑litigated per task).** If a calendar source arrives with its own client/auth that cannot live inside `CsvBackend`, or `SqlBackend` grows until the price and calendar implementations naturally separate, refactor to **one `DataFeed` facade composing two backends** — a price backend and a calendar backend, two protocols, separate caches. Consumer signatures and the single configuration surface stay unchanged.
- **Accepted costs.** The backend contract is heterogeneous (the asymmetry §8.1 documents as deliberate); god‑object drift in the backend is to be monitored; data with different lifecycles now lives inside one class; and test fixtures are coupled — the `simple_csv` fixture carries a `holidays/` subdir because one `base_dir` owns both path conventions.

See Section 8 for the full evolution plan, including SQL migration, typed providers, point‑in‑time data, and the long‑term vision.

### 3.5 CalendarProvider

The CalendarProvider is a shared service that provides trading‑day calendars to the backtester and signals (§3.7), and pricers. It is **I/O‑free**: it holds no directory, no file handles and no cache. Holiday *data* is served by the data layer through the `DataFeed` contract (`get_holiday_dates`, §3.4); calendar *semantics* — the business‑day base, union/intersection arithmetic, `"all"` handling — live here. That split is what reconciles the earlier statement that calendars are a cross‑cutting concern rather than market data: the concern is cross‑cutting, the raw dates are still data and are fetched like any other dataset. Storage of holiday dates lives in the backend per the §3.4 decision, which records why the storage half is unified, the alternatives rejected and the sanctioned future split.

**Holiday calendar model:**
- Calendars are defined by holiday codes (e.g. Bloomberg‑style `"US"`, `"HK"`).
- Each instrument may depend on multiple codes: trading calendar, settlement calendar, fixing calendar.
- A code maps to a `frozenset` of full non‑trading dates served by the backend (`{base_dir}/holidays/{CODE}.csv` in the CSV phase). The provider never reads storage itself.

**Data calendar vs tradable calendar (both are reference data).**  Every price
series has a **data calendar** and every instrument has a **tradable calendar**;
both live in reference CSVs, not per‑run configuration.  `series_meta.csv`
(`ticker,calendar`) supplies the data calendar the **`DataFeed`** uses to mask
and reindex each series (via `DataFeed.get_series_calendar(ticker)`); `DataView`
consumes the already-masked result and performs no calendar lookups itself.
`instruments.csv`
(`class_ticker,...,tradable_calendar`) is keyed by the **tradable product**, not
by the instrument: its rows supply the tradable calendar consumed by
`CalendarProvider.is_instrument_tradable(class_ticker, date)` through
`DataFeed.get_instrument_metadata(class_ticker)`.  The key is a `ClassTicker` —
a product root (`ES`), a spot symbol (`SPY`) or an option root; a contract code
may currently act as its own class key until futures resolution lands.  The
two may differ: a data‑only series (e.g. VIX) has a data calendar but no
instrument row, so it is readable but not tradable.

**Default calendar:**
- If no holiday codes are specified (`None` or `[]`), `trading_days` returns all business days (Monday–Friday). This is an explicit *call‑time declaration* that the run has no holiday calendars — not a fallback mode and not a misconfiguration, so no warning is emitted.
- A special code `"all"` returns every calendar day.

**Placeholder calendars and the shared primitive.**  `is_valid_calendar_day(date, holidays)` (module‑level in `calendar_provider.py`) is the stateless Mon‑Fri‑minus‑holidays primitive. Both `CalendarProvider.is_valid_day` and `DataFeed.get_value` / `DataFeed.get_series` call it; both short‑circuit `"all"` **before** the helper, so it never sees `"all"`. The calendar kinds are:

| Code | Kind | Semantics | File | Tracked? |
|---|---|---|---|---|
| `"all"` (`ALL_CODE`) | In‑code | Every calendar day (24/7) | None; short‑circuit | n/a |
| `WEEKDAY` | Framework placeholder | Mon‑Fri, no holidays | `market_data/holidays/WEEKDAY.csv` (header only) | **Tracked/committed** — framework placeholder, not collected data |
| `US`, `HK`, `DE`, … | Collected data | Mon‑Fri minus market holidays | `{CODE}.csv` | Untracked (as today) |

`WEEKDAY` exists so an instrument with no real market calendar (e.g. an FX pair) has an explicit, file‑backed business‑day calendar instead of borrowing a market's holiday list; it is a committed framework placeholder, unlike the untracked collected holiday files. **The backend is raw; `DataFeed` is calendar‑clean** — the backend returns stored rows verbatim and the feed masks and reindexes them against `series_meta.csv`. That retires the earlier "backend is calendar‑aware" reading of §8.1; calendar orchestration lives in one place independent of the storage backend.

**Multi‑asset handling:**
- Supports **union** (for the simulation loop) and per‑instrument open/closed checks (for signal gating).
- A signal gates emission per ticker with `BaseSignal.is_tradable` (§3.7): it emits nothing on a day its instrument's market is closed.  A structure is the atomic unit of modification, so no separate order‑side intersection API is needed.
- A ticker with no instrument reference row fails closed when a provider is configured (`FileNotFoundError`), so a closed‑market emission can never reach execution and produce a data warning.
- The union calendar used for simulation may therefore introduce days on which a given leg's market is closed. Those days are **not** masked out of the DataFeed; the leg simply has no price, the pricer returns `None`, and the existing missing‑data mechanics append `NaN` while holding `current_price` at its last valid mark (§3.9).

**Core methods:**
- `trading_days(holiday_codes, start, end) -> list[str]` — the **union** calendar for simulation, inclusive of both `start` and `end`.
- `is_valid_day(holiday_code, date) -> bool` — single‑code check; used for order‑execution checks.
- `next_valid_day(holiday_code, date) -> str` — first valid day strictly after `date`; used by pricers (settlement, fixing) and the backtester (futures rolls).
- `prev_valid_day(holiday_code, date) -> str` — last valid day strictly before `date`: the mirror image of `next_valid_day` (available for consumers that need an explicit calendar walk; `DataView` no longer uses it).
- `is_instrument_tradable(class_ticker, date) -> bool` — resolves the product's `tradable_calendar` code from `DataFeed.get_instrument_metadata` and delegates to `is_valid_day`.  Used by `BaseSignal.is_tradable` (§3.7).  The provider stays I/O‑free; the feed does the storage.

**Naming split (deliberate):** `trading_days` keeps its name because it produces the *simulation* calendar and matches the pipeline‑wide vocabulary (`BacktestResult.trading_days`, `Summary.generate(trading_days=...)`). The two per‑code primitives are named `is_valid_day` / `next_valid_day` — not `is_trading_day` / `next_trading_day` — because they are calendar‑kind‑agnostic: the same methods will later serve trading, settlement, and fixing calendars unchanged.

**Implemented behaviour (Phase 2):**
- **Constructor:** `CalendarProvider(data_feed)`. There is no directory parameter and no `None`‑mode: all holiday access goes through the feed, so the provider cannot observe storage and holds no cache. It is a pure function of its arguments plus the feed.
- **Semantics are call‑time only.** Nothing about the calendar is decided at construction; the codes passed to each call are the single knob. (One declaration point per consumer is preserved: `BacktestConfig.simulation_calendar_codes` for simulation; the reference‑data tradable calendars for the signal's `is_tradable` gate, §3.7.)
- **Calendars are facts, not per‑run config.** An instrument's market calendar is reference data that belongs to the instrument, not to a backtest run.  It is served by `series_meta.csv` (data calendar) and `instruments.csv` (tradable calendar) and is not stamped onto `Contract`; there is no per‑run ticker→code map.
- **CSV schema (holidays):** one file per calendar code at `{backend base_dir}/holidays/{CODE}.csv` — a header row `date` and one `YYYY-MM-DD` holiday per row; each row is a full non‑trading day. This convention is owned by `CsvBackend`, mirroring how it owns `<TICKER>_eod.csv`. The `date` column is read **by name**, never by position; dates are normalized with `pd.to_datetime(...)`/`strftime('%Y-%m-%d')` and de‑duplicated into an immutable `frozenset`. Empty date cells are rejected with a `ValueError` rather than becoming inert `NaN` members. Additional columns are warned about once per file per backend instance (attributed to the provider frame, so a consumer sees their own call site) and otherwise ignored (reserved for future half‑day/hours support). Half‑days and point‑in‑time vintages are out of scope for Phase 2.
- **Caching:** per code, in the backend, consistent with price‑series caching — and in a **separate cache namespace** from prices. A ticker and a calendar code may share a name (the NYSE ticker `DE` vs the German calendar code), so sharing one dictionary would let one dataset return the other's object; the separation is structural, not conventional.
- **Unknown or empty codes fail loudly.** A code whose file does not exist raises `FileNotFoundError` naming the code and the expected path, from every entry point. The old business‑days fallback for unknown codes is **removed**: a calendar code is a configuration identifier, and a typo must fail loudly everywhere — otherwise a typo would silently read as "market closed" and suppress emissions.
- **Ordering semantics (fail‑loud):** `"all"` short‑circuits **before any backend call**; otherwise the code's holiday set is resolved *before* any weekend or membership test. Consequently an unknown or empty code raises on **any** weekday, including Saturday and Sunday — where a weekend short‑circuit would otherwise return `False` and hide the typo. Weekday evaluation and holiday‑set membership come after resolution.
- **Normalization convention:** both per‑code methods parse the input exactly once through one shared helper, which derives the calendar‑day string and truncates any time component explicitly. `"2024-01-04 23:00:00"` therefore behaves exactly as `"2024-01-04"` in both methods, and the time part never leaks into `next_valid_day`'s offset arithmetic or returned value.
- **Union semantics:** the union of per‑code trading days equals business days minus the **intersection** of all codes' holiday sets — a day is dropped only if it is a holiday in *every* listed code. A holiday that falls on a weekend is naturally ignored because it is not in the business‑day base. `"all"` short‑circuits **before** any holiday loading, so `all.csv` is never requested and `"all"` is never modelled as an empty holiday set (which would wrongly drop weekends).
- **Iteration guard:** `next_valid_day` raises `RuntimeError` if no valid day is found within 1000 days, so a malformed or empty calendar cannot loop forever.

**Signal data scoping:**
The per-loop-day `DataView` (§3.7) is the signal's only data handle. Its series
reads are already calendar-clean because the `DataFeed` masks and reindexes
against each series' data calendar; `DataView` itself does no calendar work — it
enforces the T-1 cutoff and resolves dates, reading the feed's clean series.
(The 5a rewrite moved the view from the old OrderGenerator into its current form.)

**Future extensions:**
- **(a) Calendar kinds.** Trading / settlement / fixing calendars for the same market arrive as additional opaque code strings (e.g. `"US_SETTLE"`). No API change is required.
- **(b) Half‑days and intraday.** These arrive as additive CSV columns plus new methods; a half‑day must never be treated as a full holiday at day granularity.
- **(c) Point‑in‑time holidays.** An optional additive `as_of` parameter — `get_holiday_dates(code, as_of=...)` on the backend contract, threaded through `DataFeed` and the provider methods — backed by versioned storage **behind the backend contract**, will let a caller ask what the calendar was believed to be on a given date. The change stays additive: no consumer signature other than the provider's own changes shape. Note that in that world the *simulation calendar itself* becomes vintage‑dependent — a run over the same window could legitimately produce different trading days depending on `as_of`. That is an open semantics question, not a settled design.
- **(d) Non‑Mon–Fri weeks.** The Mon–Fri base week is a Phase 2 simplification; markets with different weekends (e.g. Gulf markets) will need per‑code week definitions later.

**Status:** Implemented (`backtester/calendar_provider.py`). Replaces the Phase 1 `BacktestConfig.calendar_ticker` surrogate with a required `BacktestConfig.calendar_provider` plus `simulation_calendar_codes`. The provider is constructed with the shared `DataFeed`; holiday files are served by the backend (`CsvBackend.get_holiday_dates`).


### 3.6 Pricer (BasePricer + concrete implementations)

- **BasePricer** is an abstract class that defines the core interface:
  - `price(contract, date) -> float | None` – the mark‑to‑market price of the contract on that date. Returns `None` if a required market data input is missing (no observation on that calendar-valid day).
  - `risk_measures(contract, date, measures: list[str]) -> dict[str, float] | None` – returns one value per requested measure for that contract and date: the **additive** risk exposures the engine records (e.g., `'delta'`, `'gamma'`, `'vega'`).  
    Only quantities that can be summed across the legs of a structure belong here; anything non‑additive — curve points, forwards, vols, rates — is a pricing input (`pricing_inputs`).  
    Values are per unit, like `price()`. The engine stores `value × multiplier × current_size`, so a structure-level sum is a position-level sum.  
    When no decomposition is needed, the method returns an empty dict. If the price is `None`, this method also returns `None`.
  - `resolve_instrument(leg_dict: dict, trade_date: str) -> Contract | None` – the **conversion side**, anchored to the **trade date (T)**: a relative tenor (`'1M'`) rolls from `trade_date`, so a 1M forward matures one month after the trade date, not after the T‑1 book mark. `trade_date` is a **calendar anchor, not a decision vintage** — conversion may use T for settlement arithmetic but may not read T‑live market data (§7); a pricer that needs T‑1 reference data takes an explicit `as_of` instead. Takes the leg dictionary built from a `ContractSpec` (§3.8: `ticker`, `asset_class`, `multiplier`, `currency`, then the spec's `params` in order) and returns a `Contract` with every resolvable field set. The pricer filters infrastructure keys (e.g., `size`, `structure_id`, `leg_id` — see §3.1) and preserves instrument‑specific parameters in `Contract.params`. The entry price is **not** part of this method; it is obtained separately via `price()`. Returns `None` if the required reference data is unavailable — the converter then fails loudly (a `None` here is a conversion error, not a block).
    - For an equity, `leg_dict` might be `{'ticker': '0700.HK', 'size': 1000}`; the pricer returns a `Contract` with no extra `params` (the ticker is sufficient).
    - For an exchange‑traded option, `leg_dict` already contains `'strike'`, and the pricer validates it and passes it into the `Contract`'s `params`.
    - For an OTC option, `leg_dict` contains `'delta'` and `'tenor'`; the T‑live strike cannot be known at conversion, so the returned `Contract` is **partial** (`strike is None`, `maturity` resolved from the tenor) and the strike is filled at execution by `complete_contract`.
    - For an FX forward, no T-live field is declared: conversion resolves `'maturity'` from the tenor and execution `price()` values the struck-at-market forward. `complete_contract` is the no-op default.
    - **General tenor resolution:** For any instrument where a relative tenor is given (e.g., `'1M'`, `'3M'`), the pricer converts it to an absolute maturity date using the appropriate calendar and date‑rolling conventions. This includes options, forwards, swaps, and any other contract that can be specified by tenor. The resolved date is stored as `'maturity'` in the `Contract`'s `params`.

     **Intent stays out of `Contract`.**  Original intent (`tenor`, `delta`, `option_type`) lives on the `ContractSpec` in the action log, never on the resolved `Contract` (§3.1).  `resolve_instrument` therefore adds only absolute, resolved terms (`maturity`, and at execution `strike`) to `Contract.params`; it does not copy intent keys forward.

     **`LegState.original_intent` is not the fix — the log is not persisted.**
     An earlier requirement asked for `LegState.original_intent` so original
     intent could leave `Contract.params`.  That requirement is **superseded**:
     intent already lives on the `ContractSpec` carried by the `Action` and kept
     in the append-only `ActionGroupLog`, and `OrderMapping` links every order
     back to its action (§3.8).  The real gap is **reachability after the run**:
     the log is run-scoped (`Backtester.action_group_log`, reset on every
     `run()`) and is **not** part of `BacktestResult`, which carries only
     `trade_history`, `trading_days`, `active_trades`, `last_processed_date`,
     `execution_log` and `order_mapping`.  A post-run consumer — `Summary`,
     reporting, the Phase 4 risk bridge — therefore cannot resolve intent from a
     saved result.  Close it by persisting the log (or an intent projection keyed
     by `structure_id`) in `BacktestResult`; a duplicate field on `LegState`
     would reintroduce the very duplication the spec layer removed.
     One caveat: `BasePricer._build_contract` copies **every** non-infra key into
     `Contract.params`, so "intent stays out of `Contract`" is a **per-pricer
     obligation** (declare resolved terms only), not something the base class
     enforces — an option pricer that passes `tenor` / `delta` straight through
     leaks intent into the hashable identity.

     This single method isolates all instrument‑specific parameter resolution inside the pricer, keeping the backtester completely generic.

  - `complete_contract(contract, date) -> Contract` – the **execution side** (T-live data). Default on `BasePricer` returns `contract` unchanged. A pricer that declares T-live fields overrides it, detects incompleteness itself (e.g. `if "strike" in contract.params: return contract`), and returns a new frozen `Contract` via `dataclasses.replace`.  The framework never introspects; the pricer owns the predicate.  Equity / futures / FX-forward pricers keep the no-op default.
   - `pricing_inputs(contract, date) -> dict[str, float] | None` – non-additive pricing quantities for that date: raw observations (implied vol, forwards, rates) **and counterfactual valuations** — a price computed at one vintage from another vintage's curve. Example: `'T_price_curve_T-1'`, the price at the series index evaluated on the curve one observation back — and `'T_price_curve_T-5'` the same index priced five observations back; the key's first time axis is the index, the suffix is the curve's date. Per unit, never summed. `price(d, curve d)` is what `price()` already returns and must not be duplicated here. Called only when `record_pricing_inputs = True`; the result is stored in `LegState.pricing_inputs`. Required whenever a `pnl_calculator` is configured; enforced when §3.12 lands. Returns `None` if the price could not be computed (data missing). This method is optional for pricers that do not support diagnostic recording (e.g., a simple `EquityPricer` may return an empty dict). This is entirely separate from `risk_measures`.
   - `compute_cost_exposure(contract, date: str) -> dict[str, float] | None` – a **pricer capability** returning per‑unit cost metrics (e.g. `"notional_per_unit"`, `"vega_per_contract"`, `"dv01_per_unit"`).  
     **The framework no longer calls it and never stores its result** on a log record (the cost/execution restructure removed `write_cost_exposures`).  A cost calculator may call it internally; its use is the cost model's concern, not the framework's.  
     Returns `None` when the required market data is unavailable.  
     Examples:
     - `EquityPricer`: `{"notional_per_unit": price}`
     - `EquityOptionPricer`: `{"vega_per_contract": total_vega / size}`
- Concrete pricers (`EquityPricer`, `FXForwardPricer`, `EquityOptionPricer`, etc.) implement these methods using the appropriate typed data providers.
- A pricer is constructed with the typed providers it requires and performs no calendar math — the `CalendarProvider` (§3.5) owns the semantics.

**Single‑instance & caching:**
- Pricers are designed to be **instantiated once** and shared across all instruments, trades, and backtest runs. A single `EquityOptionPricer`, for example, will price every option in the portfolio.
- Each pricer maintains an internal cache to avoid redundant computation. The cache key is **`(ticker, asset_class, params)`** — the full instrument identity — combined with the date.  `instrument` is **dispatch identity** (it selects the config entry and the cost calculator, §3.9/§3.13) and is omitted from the cache key **only because `ticker` uniquely determines it through reference data**; if that ceases to hold, `instrument` enters the key.
  T-live resolved terms written into `params` are automatically part of the
  cache key by virtue of being in `params`; this is why such terms must not be
  separate `Contract` fields.
  - For a simple equity, the key is essentially `(ticker, date)`.
  - For a specific option (e.g., a 23‑delta HSI call expiring on 2025‑12‑05), the key includes the instrument’s ticker, strike, expiry, and option type from `params`, ensuring that two options with the same ticker but different strikes receive distinct cached entries.
  - **Instrument identity is the key.**  The key is `ticker`, `asset_class`, and the contents of `params` (plus the date); `instrument` is excluded for the reason above.  Calendars are not `Contract` fields, so they are never part of the key.  (The `EquityPricer` has no cache today; this rule binds the caching pricers when they arrive.)
- On the first call for a given key, the pricer performs all expensive data fetching and model calculations. **Which values are computed and cached depends on the backtest configuration and which methods are called:**  
  - The pricer always computes and caches the base `price`.  
  - Risk measures (greeks) are **only** computed and cached if the asset class's `risk_measures` list in `asset_class_configs` is non‑empty. If no risk decomposition is requested, no greeks are calculated or stored.  
   - `compute_cost_exposure` reuses the same shared cache. If a greek (e.g., vega) was already computed by `risk_measures` on the same `(contract, date)`, the cost‑exposure call retrieves it instantly at zero extra cost, and vice versa.  
  - This ensures that the cache does not waste memory or CPU on computations that will never be used.
- If later calls (within the same backtest or validation fold) request additional measures that were not previously cached, the pricer uses the already‑available underlying data (from the instrument and data providers) to compute only the new values and updates the cache.
- This design is essential for performance during walk‑forward validation: the same pricer instances are reused across all folds, so that heavy pricing operations are performed only once per instrument per date, and only for the measures actually needed.

- The backtester never needs to know *how* the pricer obtains the building blocks; it only calls the methods and uses the returned numbers.

### 3.7 Signal (abstract and example)

A signal **emits action groups**, not orders: the mechanical translation from an
`ActionGroup` to an `OrderGroup` of `Order` objects is synthesis's job (§3.8).

The object a signal emits is an `ActionGroup`; the pipeline stage that turns it
into orders is **action group synthesis**, recorded in the `ActionGroupLog`.

- **`BaseSignal`** is an abstract class with one method:
  `generate_action_groups(data_view: DataView, action_group_log: ActionGroupLog, position_book: PositionBook) -> list[ActionGroup]`.
  It carries no `strategy_id`: a run has one signal, so identity is the
  instance itself.  Strategy tagging is re-added at the §10 ingestion boundary
  (`StrategyRun(strategy_id, result)`), where it has a real consumer.
  It returns :class:`ActionGroup` objects (one per action scope).  There is no
  `requires_portfolio_state` / `requires_trade_history` flag and no
  `generate_signals()`: the loop always builds the T-1 position book and never
  a trade history, so the flags that used to gate the snapshot are gone.

- **`DataView` (T-1 clamped).**  The loop builds one `DataView` per loop day and
  it is the **only** market-data handle the signal receives — the signal holds
  no feed of its own.  `get_price` raises when asked for an `as_of` after the
  cutoff (`T - 1`) and `get_series` end-clamps to it, so the loop day's own
  close is structurally unobservable.  Series reads are **calendar-authoritative
  at the `DataFeed`**: `get_series` is dense on calendar-valid days (`NaN` where
  no observation) and excludes calendar-invalid rows.  `DataView` performs no
  calendar math — it reads the feed's already-masked series.
  `get_price(as_of=None)` resolves to the most recent **actual observation** at
  or before the cutoff via `DataFeed.get_latest_observation` (a backward walk
  over the raw rows; a trailing `NaN` is skipped) — no dense series is built;
  strict lookups require an explicit `as_of`.  The sizing read is
  `DataView.reference_price`: the most recent
  **actual observation** at or before the cutoff, with `reference_price_date`
  returning the observation's date.  The loop day's own close is unreachable by
  construction, and there is no staleness bound — absence of any observation at
  or before the cutoff is the only `None` case.  Signals size from
  `reference_price` and record the observation date on the structure's
  `StructureSpec.reference_price_date`.

  **B2 reversal (superseded).**  An earlier Task 5d‑1b added a
  `max_staleness_days` bound to `reference_price`: a gap longer than the bound
  resolved to `None` and the entry was silently skipped.  That bound is
  **removed**.  A market closed for a week should not block sizing on the first
  re-open day — the correct reference is the last real observation — and the
  silent skip is replaced by post‑hoc visibility through
  `StructureSpec.reference_price_date`.  Because the date rides each structure,
  a basket whose legs (e.g. SPY and HSI) are sized on different days due to
  different market holidays records each structure's own observation.  The
  `_last_data_day_at_or_before_cutoff` walk is likewise gone; `reference_price`
  and `reference_price_date` share `_latest_observation`, i.e.
  `DataFeed.get_latest_observation` — a backward raw-row walk under the same
  calendar masking, so a sizing read no longer generates a dense
  `pd.date_range` / `reindex` for the whole history.  `get_price(as_of=None)`
  reads the same helper directly rather than delegating to a sizing method;
  `DataView.get_series` (the alpha lookback) keeps the dense contract.

- **`BaseSignal.is_tradable(date, tickers) -> bool`.**  True iff every ticker's
  tradable calendar is open on `date`.  It reads the provider, which resolves
  each ticker's tradable calendar from **reference data** via
  `CalendarProvider.is_instrument_tradable` (§3.5).  A ticker with no instrument
  reference row is **fail-closed** (a configured provider raises
  `FileNotFoundError`); a signal constructed with no provider is
  **calendar-blind** and returns `True` for every date.  Signals call it before
  emitting, so the engine needs no check stage and a closed day is silent.

- **`PositionBook`** is the read-only T-1 read model: one type holding the loop
  day that built it (`date`) and the active trades, with exactly two lookups.
  `holdings(ticker)` walks trades -> structures -> legs and returns **every**
  matching leg as a `(Holding, ...)` tuple in that order — a ticker can be
  held twice, by two structures or by two legs of one — and choosing among
  the legs is the caller's policy.  `resolve_structure(structure_id)` returns
  `(owner_trade_id, snapshot)` for the first match in book order, or `None`;
  a duplicate id across two trades resolves to the earlier trade instead of
  raising, because the engine mints each id once and the book is a read
  model, not a validator.  `date` is the loop day the snapshots were built
  from, which the signal reading them the next morning sees as T-1.  The
  example signal dereferences `holdings(ticker)[0]` only in its exit branch,
  behind a `RuntimeError` when the count is not one: an invariant tripwire is
  not a rejection path — it reports that the signal's own one-holding premise
  is false, and makes no decision about whether to trade.

- **`ActionGroupLog`** is the run's append-only emission log.  A signal
  receives the log directly and can inspect its emission history; positions
  come from the `PositionBook`.  There is no strategy-scoped view: the
  append-only behaviour is a convention, not a structural guarantee, so **a
  signal can now call `log.append()`**.  That trade-off is deliberate in a
  one-signal layer; a read-only view returns only with a real multi-strategy
  need (recorded in the internal worklog).

- **One projection and one log.**  Each loop day builds one read-only view of
  the book: the **live tree** (`PositionBook` → `TradeSnapshot` →
  `StructureSnapshot` → `LegSnapshot`, rebuilt from `active_trades`).  The tree
  answers *what do I hold right now* — sizes, marks, risk measures and tags as
  of T-1 — so a structure that has closed is absent by construction.  Its tags
  are normalised, never deduped: a snapshot's tags are exactly the tags the
  live object holds.  History is the **action log**: `ActionGroupLog` holds
  every emitted group, and `ActionGroupRecord.per_action_fill_status` carries
  the ids each commit produced at the book's own depth,
  `{action_id: {trade_id: {structure_id: fills}}}` — action → trade →
  structure, the innermost level a dict of structures because a whole-book
  `UNWIND` closes every structure of every trade.  A per-trade view (*when did
  this trade open and close; is it still open; which group created it*) is
  **reconstructible by replay** over that log, not a stored lookup:
  `entry_date` is the emission date of the creating group (a `NEW` carrying a
  `TradeSpec`), `exit_date` / `is_open` come from replaying the commits that
  emptied the trade, and create-versus-address is read off each action's own
  spec (`TradeSpec` creates; `trade_id` / `structure_id` address).
  `BacktestResult.trade_history` remains the post-run record of the live
  `Trade` objects — after this change the only `trade_history` in the
  codebase — and `Summary` keeps consuming it.  Absent lifecycle dates are
  `None` throughout — a trade with no entry projects `entry_date=None`, never
  `""`, which sorts before every real date and would turn a missing date into a
  wrong answer instead of an error.  No snapshot carries `exit_date`: the tree
  is built from `active_trades` after `_settle_exits`, so the field would be
  `None` for every element.

#### 3.7.1 Action schema

The schema is **spec objects + actions + a group**:

- **`LegSpec`** — one leg: `contract_spec` (a `ContractSpec` holding the
  immutable contract fields), `side` (a `Side`), `size`, and leg-level `tags`.
  The signed size is `size` for `LONG` and `-size` for `SHORT` (`signed_size`).
- **`StructureSpec`** — a structure's **content**: `legs`, structure-level
  `tags`, and `reference_price_date` (the observation date of the reference
  price used to size these legs; `None` if sized by other means).  **`legs[0]`
  is the anchor leg** (see below).  Legal multi-leg shapes are
  **intra-instrument**: call spread, vertical spread, calendar spread,
  straddle.  A covered call or a collar mixes `instrument` (spot + option), so
  it is **two structures**, quoted and costed separately.
- **`TradeSpec`** — a new trade's content: `structures` and the trade-level
  `tags` (applied when the commit phase creates the trade).  A trade may
  contain **multiple structures**, which is how scaling-in and grouping are
  expressed; multiple structures per trade never model a multi-leg instrument.
- **`Action`** — `type` (`NEW` / `UNWIND`), at most **one** `spec`
  (`TradeSpec | StructureSpec | None`), `trade_id`, `structure_id`, `size`
  (the modification amount, a positive magnitude on the anchor leg), and
  `action_id` (assigned at emission by the log; last, so positional
  construction keeps its meaning).
- **`ActionGroup`** — a required `actions` tuple (≥1), and the fields the log
  owns: `action_group_id` / `emission_date`, one `action_id` per action, and
  `provenance` (assigned at emission; a group that carries one is rejected at
  construction).  The emitter states `provenance` at the append call —
  `"signal"` for alpha — and the log stamps it.  There is deliberately **no**
  group-level `tags` (trade-level tags
  ride `TradeSpec`) and no replacement-lineage field (replacement belongs to
  the deferred scaling rule; see below).

**Anchor leg.**  `StructureSpec.legs[0]` is the **anchor** leg.  A modification
quantity is expressed on the anchor; the other legs scale proportionally.  A
single convention lets the signed-quantity formula below be stated on one
number.

**Signed quantity.**  `anchor_current` is the anchor leg's **signed** book size.
The action quantity is a positive magnitude:

```
|anchor_new| = |anchor_current| + (NEW ? +quantity : -quantity)
anchor_new   = sign(anchor_current) x |anchor_new|
```

The action is a **positive magnitude** `q` on the anchor leg; on a
**modification** it is the action type against each leg's current signed size
that sets direction — `NEW` grows, `UNWIND` shrinks — so an unwind buys on a
short and sells on a long.  On **creation** direction comes from
`LegSpec.side`.

**Action-shape matrix (construction-time).**  Any shape not listed is rejected
fail-loud by `Action.__post_init__`:

| type | spec | trade_id | structure_id | quantity |
|---|---|---|---|---|
| `NEW` | `TradeSpec` | – | – | – |
| `NEW` | `StructureSpec` | ✓ | – | – |
| `NEW` | – | ✓ | ✓ | ✓ (>0) |
| `UNWIND` | – | ✓ | ✓ | ✓ (0<q<\|anchor\|) |
| `UNWIND` | – | ✓ | ✓ | – |
| `UNWIND` | – | ✓ | – | – |
| `UNWIND` | – | – | – | – |

`trade_id` is required on the two structure-scoped `UNWIND` rows, exactly as it
is on a partial add: the converter validates it against the book.

**Validation split.**

- **Construction-time** (`Action.__post_init__`, data only): the matrix above,
  `quantity > 0` when present, type checks, one spec per action, and spec type
  matches shape (`TradeSpec` only on create, `StructureSpec` only on extend,
  `None` otherwise).
- **Conversion-time** (book-dependent): the partial-unwind bound
  `0 < quantity < |anchor_current|`, structure↔trade consistency, and the
  four-field contract rule for a created structure.

**Granularity.**  One `NEW` per trade creation or trade extension;
one `UNWIND` per scope addressed (a structure, a whole trade, or the whole
book).  A group may carry several `Action`s (see §3.8).  There is no gate: a
structure-scoped modification is a **positive magnitude `q`** on the anchor,
converted per leg, so multi-leg and short-structure modifications are both
ordinary paths.  A full-structure unwind is the atomic close.

**(deferred) Package-composition pricing.**  Quoting a covered call or a collar
as one unit would need the cost calculator selected by *structure composition*
instead of by the first leg's `(asset_class, instrument)`.  Deferred until
options are in scope.  Consequence of quoting them as two structures: separate
quoting never receives a package-price discount, so the size of the difference
depends on the calculator and the execution model — and it never produces a
wrong position.

**Replacement lineage (deferred).**  There is no replacement-lineage field on
`ActionGroup` today.  Replacement is a *scaling* concern: the scaling rule
supersedes a signal's action with derived actions and will register the
predecessor→derived link when it lands.  Until then the field would be
write-only surface with no reader, so it is deliberately absent; the readd is
deferred together with the scaling rule.
Synthesis attribution is carried by `provenance` alone (`roll_rule` is a
conscious reserved constant; `netting_rule` is deliberately **not** a
provenance — netting is not an action-group source).

**(planned) Intent vs. tag vs. provenance.** `provenance` answers *who emitted
this group* (e.g. `"signal"`, `"roll_rule"`). `intent` answers *what this
action-event is economically*, when the framework or a cost model must process
it differently (only `"roll"` will carry framework semantics). `tags` answer
*what this position is* for reporting (e.g. hedge, momentum); they live on the
position, persist after the group, and are read by reports. Roll needs
`intent`; hedge belongs in `tags`; flip and scale-in/out are standard
processing and need no `intent` — a strategy may pass a free-form intent
through, and the framework will not act on it.

**Fractional policy (interim).**  An action keeps exact fractional values.
Conversion carries them into `OrderLeg.quantity` unchanged: equity uses
adjusted data and fractional shares are fine, so nothing rounds.  Lot rounding
is deferred; no lot-sizing config exists.  A future risk/liquidity reduction
that would zero the size is refused at action construction (`size > 0`), not expressed as a zero-sized modification.

**Netting lineage reservation.**  The full lineage `order ↔ action ↔ trade ↔
group` is reserved end-to-end by `OrderMapping`: `order_id` →
`(action_id, trade_id, structure_id)` plus the `action_group_id ↔
order_group_id` pair.  This is the hook a future netting module hangs off.

**Netting is execution/order-layer.**  The action layer is netting-agnostic:
position accounting reflects the economic effect whatever the order-level
origin.  Netting is realized as an internal transfer in the execution log,
never as an action-layer fate.

- **The signal is stateless** and calendar-unaware: it derives "am I in this
  position?" from the `PositionBook`, not from serialized state, so a
  continuation run is reproducible.

- **SMACrossoverSignal** (example): parameters `short_window`, `long_window`,
  `tickers` and `notional`.  It
  evaluates each ticker independently and converts the target notional into
  fractional shares via `notional / price` using `DataView.reference_price`
  (the most recent actual observation at or before the T-1 cutoff), stamping
  the new structure with
  `reference_price_date = DataView.reference_price_date(ticker)`.
  It emits a
  `NEW` action group (a `TradeSpec` carrying the trade tags) when the short SMA
  is above the long SMA and it holds nothing, and a structure-scoped `UNWIND`
  action group carrying the holding's `trade_id` and `structure_id` when it
  crosses back below.  It is fully stateless.

- **Sizing (fractional, T-1).**  Notional → shares happens in the signal, at the
  T-1 reference observation (the last real observation at or before the cutoff,
  no staleness bound), with no rounding.  Lot rounding and multiplier math will
  eventually be extracted into a shared helper in `BaseSignal`; keeping the
  calculation in the signal layer avoids introducing target-vs-actual
  reconciliation mismatches that would occur if conversion rounded lots.  The
  observation date is persisted on the structure (`StructureSpec.reference_price_date`),
  so a later reviewer can see exactly which day's price sized each trade.

- **Separation of alpha and execution (as built).**  The alpha signal emits
  `ActionGroup`s.  A synthesis stage (§3.8) runs the rules the signal declares,
  then conversion turns each record into an `OrderGroup` of `Order` objects,
  which pass straight to the execution seam (`backtester/execution.py`, §3.9).
  There is no strategy-layer check stage and no rejection path.  The signal
  never builds an order.

#### 3.7.2 Trade and structure semantics

A **structure** is the atomic unit of *modification*.  A **trade** is a
user-defined grouping of structures with **no single direction**; its **entry
date is fixed** from open to close (set once when the first structure is added),
and it exits when its **last** structure closes.

**Empty-trade removal and `exit_date` settle at the end of the commit.**  After
every action in a group is applied, `_settle_exits(date)` clears a stale
`exit_date` on any trade that is non-empty again (a trade emptied by an UNWIND
and re-populated by a later action in the same group is alive), then prunes
trades with no active structures.  A trade legitimately exited in the commit
has no active structures and keeps its `exit_date`.  Consequence: an
empty-but-unremoved trade is **same-day re-openable**, and that path is now
implemented.


### 3.8 Order pipeline: synthesis and conversion

The order pipeline is **two** stateless stages sitting between the signal and
the execution seam.  It was once a single planned `OrderGenerator` (§3.7's
legacy note):

1. **Synthesis** (`backtester/pipeline/synthesis.py`) — the rules that mechanically
   extend a day's decisions, run after the signal has emitted and before any
   order exists.  A rule is `SynthesisRule(name, fn)`: `fn(records, ctx) ->
   list[ActionGroup]` returns **only newly created groups**, with
   `action_group_id` / `emission_date` unset.  `Synthesis.run` appends the
   rule's whole batch to the action-group log in one call, which stamps it
   with the declared name, and extends the working set.  Synthesis
   may therefore only **add** — removal and replacement are inexpressible
   rather than checked.  There is no `rules` accessor; the engine builds
   `Synthesis(signal.synthesis_rules)` once per run, before the conversion step.

   A rule is **stateless**: a function of its arguments plus immutable
   configuration, with any scratch local to one invocation (`Synthesis.run`
   owns only its working tuple).  `records` is **day-scoped** — the groups
   emitted or synthesised for the loop day, including a day on which the signal
   emitted nothing, which is exactly the auto-unwind / roll / hedge case.
   `ctx.action_group_log` is **run-cumulative** and already holds the earlier
   days' records, so a rule that needs history filters by `emission_date`,
   while a rule that wants today's decisions uses `records`.

   Rules run in the order the signal declares them; that order is the only
   ordering contract — there is no registry and no canonical tuple to keep in
   sync.  No rule is wired in by default, so an unconfigured signal runs no
   synthesis at all.  The intended sequence for the future mechanical rules is
   roll -> auto-unwind -> hedge-rebalance -> scaling.  Netting is deliberately
   **absent**: it is an order-level module, not a synthesis rule.

2. **Conversion** (`backtester/order_conversion.py`) — pure one-to-one.
   `build_order_groups(records, ctx, mapping_builder=None)`
   converts each record's `ActionGroup` into one `OrderGroup` via
   `action_group_to_order_group`, in the order received.  Conversion is a
   module-level function holding nothing; `Synthesis` stays a class only
   because it holds the signal's rule tuple.  The engine asserts
   `len(order_groups) == len(records)` immediately after conversion, before the
   duplicate-structure check.

   `build_order_groups` returns a `tuple[OrderGroup, ...]` — **exactly one OrderGroup
   per record, positionally aligned** with the records it received.  The
   records are the complete set for the loop day, produced by `Synthesis`.

   **Three separations at conversion.**  ``ContractSpec`` (intent) is resolved
   into a **possibly-partial `Contract`** by
   `pricer.resolve_instrument(spec_dict, trade_date=T)` for NEW legs; TARGET
   legs copy `LegSnapshot.contract`.  Conversion passes the **trade date** (T):
   it is a calendar anchor for tenor roll, not a licence to read T‑live market
   data (§7).  `OrderLeg` therefore carries `(side, quantity, contract)` and
   `Order` carries `(order_id, legs)` — no lineage, no book target.
   Ownership is recorded on the frozen **`OrderMapping`** sidecar
   (`backtester/order_mapping.py`): an edge `order_id → (action_id, trade_id,
   structure_id)` and the group pair `action_group_id ↔ order_group_id`.
   Conversion mints `trade_id` / `structure_id` for created content, appends
   each edge once (never overwrites), and asserts positional invariants.

   ``OrderMapping`` records the ownership edge at conversion, before execution
   decides.  A BLOCKED order leaves its ``order_id → action_id, trade_id,
   structure_id`` edge in the mapping; consumers needing "executed only" join
   with the ``ExecutionGroupLog``.  Ownership decided at conversion; outcome
   decided at execution.

   **The `spec_dict`** is built from `ContractSpec` alone: `ticker`,
   `asset_class`, `multiplier`, `currency`, then the spec's `params` in order.
   It carries no `size`, `tags`, `structure_id`, `leg_id`, or `cost_leg`.
   Missing `asset_class` and a `None` resolution both fail loudly at
   conversion.  A structure-scoped modification carries a positive magnitude
   `q` on the anchor leg; every leg's magnitude scales by
   `|leg.size| x q / |anchor|` and its direction is the action crossed with
   that leg's own sign, so an unwind buys on a short and sells on a long.  A
   created structure's legs must share `underlying`, `asset_class`,
   `instrument` and `currency` (`multiplier` is not compared); a mixed shape
   fails loudly at conversion.  A whole-book or whole-trade UNWIND fans out one
   full-close `Order` per addressed structure, each with its own mapping edge.

   `OrderGroup` carries an `order_group_id`, minted unconditionally at
   construction, and is non-empty by construction.  It carries **no**
   `action_group_id`: the group pair lives on `OrderMapping`.

   **Accumulation.**  `OrderMapping` is frozen, but a run converts one batch per
   day.  `Backtester` holds a private `OrderMappingBuilder`, writes edges
   write-once during conversion, and freezes a single immutable `OrderMapping`
   at the end of `run()`; that object is placed on `BacktestResult`.

   **Multi-action groups.**  A single `ActionGroup` may carry several `Action`s.
   Conversion produces one `OrderGroup` (one `Order` per action, in emission
   order) and the group commits atomically.  Commit is **fail-loud, not
   transactional**: every check sits where the fact it protects is used —
   `_commit_apply` for the trade/structure lookup, `_assert_fills_match` for
   the fill-to-leg alignment, `StrategyStructure.apply_deltas` for the size
   arithmetic — and a mid-commit abort still has no rollback; multi-action
   groups do not change that contract.

**No order-side validation at the strategy layer.**  The engine has no
rejection path: a signal emits only what it is willing to dispatch, and
calendar gating lives in `BaseSignal.is_tradable` (§3.7).  A
closed market is handled by *not emitting*, not by rejecting downstream — which
is what keeps `stderr == 0`.  Eligibility / risk / margin / portfolio limits
are portfolio-layer concerns (§10), not strategy-layer rules.

**No disposition.**  An emitted `ActionGroup` has no action-layer fate, but its
record does carry the group's execution facts, written once by
`ActionGroupRecord.finalize(outcome, per_action_fill_status)`:
`outcome` is an `ExecutionOutcome`, and `per_action_fill_status` is
`{action_id: {structure_id: LegFill tuple}}` for a `FILLED` group or `{}` for a
`BLOCKED` one.  Write-once is a private `_finalized: bool` sentinel (never a
data field), set only after validation succeeds.  An execution block is a
group `outcome` plus an execution-log record with `blocked_code="DATA_MISSING"`
— not a separate disposition.  Groups execute atomically: one failed probe
blocks every order in the group, and per-order `probe_status` preserves what
each order's own probe decided.

**Reserved synthesis paths.**
- **Synthesis only adds.**  A rule returns newly created groups — never a
  transformation of the input — so removal and replacement are inexpressible
  rather than checked, and the log's stamping is the only way a rule-emitted
  group reaches conversion.  Synthesis auto-generates mechanical actions (roll,
  auto-unwind, hedge-rebalance) on their own schedule; scaling in/out would
  *replace* a signal action with derived actions, which is why it is deferred
  (below).  An empty `OrderGroup` is impossible by construction.
- **`AggregationContext.execution_log` / `.calendar`** are **reserved for
  synthesis plugins** (Roll / Scaling will read prior fills and the provider when
  they land).  They have no production reader today and are deliberately kept;
  contrast the **removed** `ExecutionContext.calendar`, whose consumer moved to
  the signal's tradability gate.  Do not remove them as "unused".  `.config` is
  **not** reserved: conversion reads it for `data_feed` and
  `asset_class_configs` (`order_conversion`, `_new_order_leg`), and a future rule
  may read it too.  The context is **frozen** — a mutable context handed to every
  rule would be a cross-rule contamination hazard.
  The `action_group_id ↔ order_group_id` pair has no production caller today —
  the dispatch loop holds the record directly.  Reserved for the future netting
  module, same posture as `AggregationContext.execution_log` / `.calendar`; do
  not remove as unused.

**TradingSchedule (future):** adjusts a fixed-frequency schedule (e.g., "every
Monday") by recomputing the first fully open day of the week using the
CalendarProvider, remaining stateless.  Scaling / hedge / roll rules arrive as
**synthesis rules**, which add groups rather than transform the day's set;
scaling in and out additionally needs to retire the group it derives from,
which is deferred (§3.8).

**(planned)** The scaling rule, when it lands, must not hold internal state — it
reads prior `intent="scale_in"` / `"scale_out"` groups from the action log to
decide whether further scale-in/out is allowed today. Stateless synthesis is a
design invariant.

**(deferred) Scaling and replacement.**  A scale-out that retires a group, and
a scale-in that derives from it, are out of scope while synthesis is
additive-only.  Three pieces are missing.  A retired group would stay in the log
unfinalized, so `ActionGroupRecord` needs a superseded-before-execution fact
(`finalize` is write-once and cannot express "never dispatched").  The derived
group needs lineage back to the original.  And the next scale-in must be
reconstructed from the log, not from internal state.  Note also that
`AggregationContext` offers no sanctioned T-1-clamped market-data interface:
`config.data_feed` is reachable from a rule, but reading it directly bypasses
the vintage contract (§7).  Until those pieces exist, scaling cannot be
expressed as an additive rule.

**Future extension points (documented, not implemented).**  **flip**,
**delta-hedge** and **scaling** rules are future engine-program surface, and
**netting** remains a future order-layer module.  The schema accepts their
shapes; the pipeline rejects them until the engine program lands.
Multi-leg and short-structure partial modifications are **not** on this list:
both are ordinary paths since conversion became magnitude-based and commit
applies per-leg fills (§3.7.1).

**(planned) Roll — synthesis rule + commit special case (not an action type).** Roll will be expressed as one ActionGroup carrying `[UNWIND(old_structure), NEW-extend(same trade, new_structure)]` with `intent="roll"`. Atomicity comes free from the multi-action group. `intent` is a free-form label on `ActionGroup` (only `"roll"` will carry framework semantics), propagated to `ActionGroupRecord` and `ExecutionGroupRecord`.

When commit applies an `intent="roll"` group, it will perform three roll-specific writes:
1. `new_structure.entry_date = old_structure.entry_date` — inherits the position's economic age.
2. The new structure's per-leg `daily_total_pnl` will be set to the **concatenation** of the old structure's per-leg `daily_total_pnl` (ending at the roll date) plus the new structure's own per-leg daily P&L (starting the roll date). The new structure therefore carries one continuous P&L series from the inherited `entry_date`.
3. `new_structure.replaces_structure_id = old_structure.structure_id` (or a `lot_id` scheme, chosen when the feature lands).

**Double-count must be prevented in `_extract_structure_data`, not just in aggregation.** `_extract_structure_data` iterates `trade.structure_history` directly and asserts per-structure P&L length matches `[structure.entry_date, trade.exit_date]`. The rolled-out old structure's `daily_total_pnl` ends at the roll date, so the assertion would fire on the old structure unless `_extract_structure_data` explicitly excludes structures whose P&L was folded into a successor. The roll implementer must decide the mechanism (e.g. zero the old structure's `daily_total_pnl` at roll commit so the length aligns; or mark the old structure `rolled_into=<new_structure_id>` and have `_extract_structure_data` skip it). Decide at roll-implementation time.

Downstream consumers (FIFO ordering, `trade_breakdown` lot grouping, cost-model roll pricing) will read the explicit field or `intent` — no inference. `Trade.entry_date` and `StrategyStructure.entry_date` remain their own fields; the roll case is an explicit inheritance performed by commit.

The `roll()` / `roll_structure()` stubs are removed; the ROLL-action type is not used.

**Layer table (netting as a future slot).**

| Layer | Input | Output |
|---|---|---|
| signal, synthesis rules | market/portfolio state | `ActionGroup` |
| order conversion | `ActionGroup` | `OrderGroup` (`orders`, 1:1 with Actions) |
| **netting — FUTURE SLOT** | orders-in | orders-out (documented only) |
| execution | an `Order` | fills |
| book application | fills | trade / structure / leg updates |
| cost | events | cost events |

**Netting one-liners (future).**  Detect rolls *before* net.  Netting input is
the day's orders **organized by originating group plus lineage**.  The netting
module is an order-in / order-out stage between conversion and execution;
`AggregationContext.execution_log` / `.calendar` / `.config` are reserved for
its (and the other plugins') reads.

**Atomicity, partial fills and synthesis model.**

- *Group atomicity is enforced at execution (`SimulatedExecution` fill-or-block). Live execution cannot
  enforce execution-stage atomicity; in the rare case where both orders reach
  the broker and one fills while the other blocks, the live adapter records the
  group as flat (`(BLOCKED, BLOCKED, ...)`), sets `group_note`, and the trader
  unwinds manually. The cost underestimate (one unwind per occurrence) is
  bounded by the frequency of both-submitted partial fills, which is low.*
- *Partial fills are out of scope. Each order fills fully or blocks. The future
  composition mapping records quantity contributions per pre-net order, not
  per-fill allocations.*
- *Synthesis auto-generates mechanical actions (roll, auto-unwind,
  hedge-rebalance) on their own schedule; scaling in/out will replace a
  signal's action with derived actions to distribute execution over time.
  Synthesis only adds: a rule returns new groups and the log stamps them, so
  removal is inexpressible and needs no gate.*
- *`ExecutionGroupRecord` **embeds** the `OrderGroup` it is about, so the
  durable `order_group_id` is read as `record.order_group.order_group_id` and
  the group's `orders` and per-order `fills` travel together, plus
  `probe_status` / `blocked_code` for group atomicity — `blocked_code` names
  the category, and *which* orders blocked is `probe_status`, keyed by
  `order_id`.  The record is complete at construction (the two mappings are
  shallow copies taken there), so `ExecutionGroupLog.append` adds no fact of
  its own and stores the object it was handed.  The
  `action_group_id ↔ order_group_id` pair lives on `OrderMapping`, not on the
  record.*

**Referenceability.**  The id chain is `action_group_id` → `action.action_id`
(carried by the action itself, not by a parallel array) → `order_group_id` →
`order_id` → the order's `LegFill` tuple.  `OrderMapping` owns
`action_group_id ↔ order_group_id` and
`order_id → (action_id, trade_id, structure_id)`.  `ActionGroupRecord` carries
`outcome` and `per_action_fill_status`; `Order` carries only its own
`order_id`.

### 3.9 Backtester

- The backtester is initialised with a single configuration object (`BacktestConfig`) that bundles all settings:
  - `signal` – the `BaseSignal` instance that generates action groups.
  - `start_date`, `end_date` – the simulation period.
  - `calendar_provider` (required, no default) and `simulation_calendar_codes` – the union simulation calendar (§3.5).
  - `data_feed` – the feed the daily T-1 `DataView` draws from and the source of the instrument reference row the order-side conversion reads (`get_instrument_metadata`, `get_series_calendar`; §3.5, §8.1).
  - `execution_backend` (default `None` → `SimulatedExecution`) – the backtest/live parity boundary (`backtester/execution.py`).  There is no converter object on the config: the pipeline is built from the signal's `synthesis_rules` on every run.
  - `asset_class_configs` – a dictionary mapping each **`(asset_class, instrument)`** tuple to an `AssetClassConfig` dataclass.  The key is built from the resolved `Contract`'s identity fields, which reference data stamped at conversion; a config entry is selected by both the broad class (`equity`, `fx`, `rates`) and the specific instrument (`spot`, `future`, `option`, ...).  
    An `AssetClassConfig` contains:
    - `pricer` – the `BasePricer` instance responsible for pricing all instruments of this asset class.
    - `risk_measures` – a list of PnL decomposition/risk measures to compute for all instruments of this type (e.g., `['mtm','carry']` for FX forwards, `['delta','gamma','vega']` for options). An empty list means no decomposition.
    - `pnl_calculator` – an **optional** instance of `AssetPnlCalculator` (see Section 3.12).  `risk_measures` alone is enough to store risk data: the daily risk step writes `pricer.risk_measures(...)` into `LegState.risk_measures`, and the snapshot carries the latest value whether or not a calculator exists.  Only P&L decomposition needs a `pnl_calculator`, and that path is not built (§3.12); if `None` or absent, no decomposition is performed.
    - `record_pricing_inputs` – an optional boolean (default `False`). If `True`, the pricer is instructed to return the raw pricing inputs (e.g., implied vol, forward price) that were used on each date. These are stored on `LegState.pricing_inputs`.

    `pnl_calculator` must be `None` until the P&L-decomposition path (§3.12) lands. `Backtester` raises `NotImplementedError` if any `AssetClassConfig` sets it non-`None`; the field is kept so the forward shape stays stable.

- **No pre‑defined instrument universe.** The backtester does not hold a list of instruments ahead of time.  
  Instruments are created dynamically from the orders a signal's **`ActionGroup`s** become: the signal emits action groups, synthesis (§3.8) converts them into `Order` objects, and each `Order` specifies the `Contract` (ticker, asset class, multiplier, etc.) that the backtester uses to open a new `Trade`.  
  If a signal generates an instrument whose `(asset_class, instrument)` key is not present in `asset_class_configs`, the backtester raises an error immediately.

- **Internal state:**
  - `active_trades` – list of currently open `Trade` objects. These are the *only* positions that are marked to market each day.  
    Each `Trade` object holds the relevant `StrategyStructure`(s) and their `LegState` legs, and accumulates P&L, risk, and event history.
  - `trade_history` – list of **all** trades ever opened. A trade is added to `trade_history` when it is first created and **never removed**.  
    After a trade is closed, it remains in `trade_history` in its final state; it is simply removed from `active_trades`.  
    `trade_history` provides the immutable, complete audit trail for post‑backtest analysis.
  - `action_group_log` – the run's append-only **action-group log** (reset at the start of each run): every emitted group plus the facts written once by `ActionGroupRecord.finalize`: `outcome` and `per_action_fill_status` (per-action, per-structure `LegFill` tuples).  The log also stamps one `action_id` onto each action, so the id chain is `action_group_id → action.action_id`, paired to `order_group_id` on `OrderMapping`.
  - `execution_log` – the run's append-only **execution-group log** (reset each run): one record per order group, **embedding** the `OrderGroup` it is about and carrying `date`, `outcome`, per-order `fills` and `probe_status`.  The record is complete at construction, so `append` stores the object it was handed (`append(record) is record`) and the mappings inside are shared, not copied.  Data-availability blocks live here (`blocked_code`).
  - `order_mapping` – the frozen conversion sidecar (frozen from a private builder at the end of `run()`), placed on `BacktestResult`.

- **Daily loop order:**  
  For each trading day T (as determined by the `CalendarProvider`'s union simulation calendar — `BacktestConfig.calendar_provider.trading_days(simulation_calendar_codes, start_date, end_date)`):

  1. **Compute PnL (T‑1 → T):**  
     For every leg in every active structure of every active trade:
       - Ask the pricer for `price_today` by calling `pricer.price(contract, date=T)`.
       - **If the price is `None`** (no observation on that calendar-valid day):
           - Append `NaN` to the leg’s `daily_total_pnl` list.
           - Do **not** change the leg’s `current_price` (the last valid mark is retained).
           - Skip any risk decomposition or component‑PnL computation for this leg today.
       - **If the price is valid:**
           - Compute the daily gross P&L:  
             `daily_pnl = (price_today - leg.current_price) * multiplier * leg.current_size`.
           - Append `daily_pnl` to the leg’s `daily_total_pnl` list.
           - Update `leg.current_price = price_today`.
           - **PnL decomposition is not built (planned, §3.12).**  No `AssetPnlCalculator` exists and `LegState` carries no component-P&L series; `Backtester.__init__` raises `NotImplementedError` when any `AssetClassConfig` sets `pnl_calculator`, which is what makes the absence loud at construction instead of silent in the output.  The risk measures the block below consumes *are* collected today — by the risk step (§3.9 item 3), from `risk_measures` alone.  What follows is the intended shape, not current behaviour:
           - **If decomposition is configured** (as designed: the asset class’s `AssetClassConfig` includes both `risk_measures` and a `pnl_calculator`):
               - Call `pricer.risk_measures(leg_state.contract, date=T, risk_measures)` to get today’s per‑unit risk measures.
               - From the leg’s `risk_measures` time series, retrieve the most recent **non‑NaN** entry for each required measure (this gives the T‑1 values).
               - Pass the T‑1 and T data to the calculator:  
                 `component_pnls = pnl_calculator.compute_component_pnl(leg_state, prev_risk_measures, current_pricing_inputs, risk_measures)`.
               - Append each returned value to the corresponding component‑PnL list on the `LegState` (e.g., `leg_state.delta_pnl.append(...)`).
           - **If `record_pricing_inputs` is enabled** (unconditional block after the
             price‑available/missing branch): call `pricer.pricing_inputs(contract, date=T)`
             every day.  Append each returned key’s value to the leg’s `pricing_inputs`
             time series; for any already‑known key absent from today’s snapshot, append
             `NaN` to keep all lists aligned.  If a key appears for the first time
             mid‑backtest, backfill `NaN` for all prior days before appending today’s
             value.
           - **Opening‑day alignment:** At trade creation, the backtester records a 0.0 P&L on the entry date and (when `record_pricing_inputs` is enabled) the entry‑day pricing inputs, so all per‑leg time series are aligned from day 1.

  2. **Request and execute today’s orders (the action-group pipeline, as built):**  
      The Phase 1 `signal.generate_signals()` call is gone. Each day the loop:
      1. builds the T-1 `DataView`, the `PositionBook` and the `AggregationContext`;
      2. calls `signal.generate_action_groups(data_view, action_group_log, position_book)` — the live log and book directly;
      3. appends the returned groups to the **action-group log** (`action_group_id`, `emission_date` and one `action_id` per action are stamped at emission, group and actions in a single `replace`; the loop asserts the emission date is `T`);
      4. runs the **synthesis stage** over those records (`Synthesis(signal.synthesis_rules).run(records, ctx)`; §3.8) — a rule may only add groups, and the stage runs even on a day the signal emitted nothing;
      5. runs **order conversion** (§3.8), producing a `tuple[OrderGroup, ...]` — one OrderGroup per record, positionally aligned, with the count asserted immediately — each holding `Order` objects with their own `order_id`; conversion also writes ownership edges and the group pair into the run's `OrderMapping` builder;
      6. for each record/OrderGroup pair **in order**, dispatches the group to the **execution seam** (`backtester/execution.py`) — the execute → append → finalize → commit ordering lives in one function, `_dispatch_order_group`.

      - **No rejection path.**  A group either fills (and commits) or blocks at execution.  The group's `outcome` and `per_action_fill_status` are written once by `finalize`.  A missing price (no observation on that calendar-valid day) is a group outcome: the execution backend decides it, the engine writes one execution-group record `blocked(code="DATA_MISSING")` (plus the single warning) and does **not** commit to the book.  An order built but blocked is discarded before persistence — never added then removed.  The signal is responsible for not emitting on a closed market (§3.7).
      - *Implementation note:* the position book and trade-history snapshot are now built **every** day (the 5a rewrite removed the `requires_*` gates), an O(#trades) cost that is negligible at strategy trade counts.

      - *Snapshot risk (finding 2.4, resolved):* `_build_portfolio_state` copies
        each measure's latest `LegState.risk_measures` value into
        `LegSnapshot.risk_measures` through `_snapshot_risk_measures` (a fresh
        dict each call; an empty series, or a `NaN` latest value, is omitted
        rather than handed to the signal).  `_compute_risk_for_date(T)` runs
        immediately before the snapshot, so the value carried is that date's.
        The book is the signal's only view of risk (§3.7), which is why the copy
        matters: without it a hedge signal cannot see the delta it is hedging.
        `component_pnls` is still hardcoded empty and follows `pnl_calculator`
        (§3.12).

     - **Conversion-side instrument resolution (all `NEW` orders, trade-date anchor):**  
       Conversion (not commit) resolves every NEW leg: `pricer.resolve_instrument(spec_dict, trade_date=T)`, where `spec_dict` is built from the `ContractSpec` (§3.8).  
        - The returned `Contract` may be **partial** (T-live terms such as `strike` not yet written into `params`); it is stored on the `OrderLeg` and superseded by the completed copy at execution.  
        - **Anchor:** `trade_date` is `ctx.date` (the loop day T) unconditionally — there is no T-1 fallback. Tenor arithmetic anchors to the trade date; conversion still may not read T-live market data (§7).  
        - **Infrastructure keys discarded:** the common-keys filter (see §3.1) strips `"structure_id"` and `"leg_id"` so they never appear in `Contract.params`.  `tags` / `cost_leg` are no longer infrastructure keys because the spec emits neither.  
        - A missing `asset_class` or a `None` resolution is a **conversion-time** `ValueError` (fail loud); execution blocks only on `price()` returning `None`.  
        This step completely isolates all instrument-specific parameter resolution inside the pricer. The backtester has no knowledge of how any missing fields were filled in.

      - **LegState construction, `leg_id`, and completion (execution, T data):**  
        At execution the backend completes each leg's contract (`pricer.complete_contract(contract, T)`; a no-op for instruments with no T-live fields), prices it, and builds a `LegFill(contract, signed_size, price)`.  Commit then constructs each `LegState` from that fill:
        1. Generates a globally unique `leg_id` (e.g., a UUID); it remains unchanged for the leg's lifetime.  
        2. Uses `fill.contract` as the leg's contract and `fill.price` as both `entry_price` and the initial `current_price`.  There is no re-resolve and no fresh `price()` call at commit.

     - **Book commit reads the action-log record.**  After `execute_group`,
       `execution_log.append(execution_record)` and
       `action_record.finalize(outcome, per_action_fill_status)`, the execution
       record is not consulted again: commit reads the action record's **fills
       only**.  Sizes are each fill's `signed_size`, one per leg, and
       trade/structure come from the mapping.  There is no spec quantity, no
       summed fill and no fraction — the book applies what was executed.

     - **`NEW` orders (Action = `'NEW'`):**  
       - **New trade (`trade_id` is `None`, spec is a `TradeSpec`):** create a `StrategyStructure` per created order from its fills, add them to a new `Trade` whose id came from the mapping, and append the trade to `active_trades` and `trade_history`; `entry_date` is the loop day.  Trade tags come from `TradeSpec.tags`.
       - **Add structures to an existing trade (spec is a `StructureSpec`):** create one `StrategyStructure` from the order's fills and call `trade.add_structure(...)` on the mapped trade.
       - **Partial-add to a structure (`structure_id` set, no spec):** the order's fills are applied through `trade.apply_deltas(...)`, one signed delta per leg; each growing leg re-weights its own entry price.

     - **`UNWIND` orders (Action = `'UNWIND'`):**  
       Each order is resolved through `OrderMapping` to its own trade/structure, so structure-scoped, whole-trade, and whole-book forms share one loop:
       - **Structure-scoped:** one order; each fill contributes a `(signed size, price)` pair and `trade.apply_deltas(...)` applies the pairs, so the structure re-weights its own entry price and nothing is written to the mark.  A structure left flat is removed and, when it was the last, sets the trade's `exit_date`.
       - **Whole-trade / whole-book:** one full-close order per addressed structure, each leg's delta exactly `-size_i`; each order is applied by its own fills.
        - There is no fraction: a full close is exact by construction, and a partial is whatever its fills say, per leg.
        - **Same-day settle:** after all actions in a group commit,
          `_settle_exits(date)` clears a same-commit stale `exit_date` on any
          trade that is non-empty again, then prunes emptied trades.  A trade
          emptied and re-populated within one group stays open with
          `exit_date is None`; a genuinely closed trade keeps its `exit_date`.
          Across two same-day groups the first group prunes the emptied trade
          before the second runs, so a cross-group re-open fails loudly at
          `_commit_extend` — two groups are two atomic decisions.

     - **`ROLL` orders:** not an action type. When roll lands (planned) it is a synthesis rule emitting `[UNWIND(old), NEW-extend(new)]` with `intent='roll'` in one ActionGroup — see §3.8.

      - Tags are applied only when a new trade is created. For existing trades, tags remain unchanged.

      - **Cost is not computed at commit.**  The commit phase writes no cost exposure and no event log; cost is derived after the run from the execution log (§3.13).  `pricer.compute_cost_exposure` remains available to a cost calculator but is never called by the framework.

  3. **Compute risk at T (forward‑looking):**  
     After all trades have been updated, for each remaining structure in `active_trades`, call `pricer.risk_measures(...)` for each leg to obtain current Greeks and other risk metrics (skip if the pricer returns `None`). Store these values on the `LegState`, scaled by the contract's multiplier and the leg's `current_size`, so each series is position-level and a structure-level sum is a position-level sum. They will be used for tomorrow’s PnL decomposition and, in future phases, for delta hedging decisions.

     The step runs after commit, so `current_size` is the end-of-day position; a structure flattened today is padded with `0.0` by `_commit_apply`, the second writer of the series.

     *Implementation note:* This risk computation uses the **post‑trade** portfolio — after all `NEW` and `UNWIND` orders for day T have been executed. Positions opened or modified today are included, ensuring that the stored greeks accurately represent the portfolio’s risk at the close of day T. This is essential for correct PnL decomposition on day T+1 and for any future delta‑hedging logic.

  4. **Move to next day.**

- After the backtest loop, `run()` returns a **`BacktestResult`** — a frozen dataclass containing:
  - `trade_history: tuple[Trade, ...]` — every trade ever opened (immutable).
  - `trading_days: tuple[str, ...]` — the full simulation calendar (date strings).
  - `active_trades: tuple[Trade, ...]` — any trades still open at simulation end.
  - `last_processed_date: str` — the final date processed (empty string if no trading days).
  - `execution_log: tuple[ExecutionGroupRecord, ...]` — the run's execution records, each complete at construction.
  - `action_group_log: tuple[ActionGroupRecord, ...]` — the run's emitted action groups, one record each, finalized in place.
  - `order_mapping: OrderMapping` — the frozen conversion sidecar; an empty run returns an empty mapping.
  This single object is the durable output: it carries every trade and its positions, both logs' records (`action_group_log`, `execution_log`) and the `OrderMapping`. The caller passes `result.trade_history`, `result.execution_log` and `result.order_mapping` to `Summary.generate(...)`. Resuming a run from it is **not implemented**: `run()` resets its logs and book unconditionally, and a continuation needs the action log seeded into a fresh run so a signal's `ctx.action_group_log` sees the prior history (Phase 3 Task 2). The backtester itself has no dependency on the `Summary` or `CostModel`.

- **No cost or summary logic inside the backtester.** Execution facts are recorded on the execution log but not costed; the `Summary` and `CostModel` are entirely external. This allows changing cost assumptions, FX rates, metric specs, or filtering rules without re‑running the simulation.

- This design:
  - Follows the correct temporal order: PnL (backward) → Signal (now) → Risk (forward).
  - Handles missing data gracefully: forward‑fills short gaps, skips long gaps, preserves cumulative P&L via `current_price`.
  - Uses T‑1 greeks for PnL attribution, eliminating look‑ahead bias.
  - Leaves a natural hook for future delta hedging (after risk computation).
  - Decouples instrument universe from the backtester – signals decide what to trade.
  - Groups configuration by asset class, with consistent risk‑measure and data‑source settings.
  - Fully separates cost calculation (deferred to the summary phase, via the execution log + `OrderMapping`), so cost assumptions can be changed without re‑running the backtest.
  - Maintains leg‑level daily P&L series and cumulative realised/unrealised P&L, enabling straightforward post‑backtest analysis and P&L attribution.
  - Supports scaling‑in, scaling‑out, partial adds/unwinds through a uniform action-group interface.
  - Is fully backward‑compatible with Phase 1: a single `('equity', 'spot')` config entry, one pricer, no risk measures, no overrides, and every trade contains one structure with one leg.  With no provider passed to the signal, the signal is calendar-blind, so gating changes nothing for a calendar-blind config.

- **Future extension – order retry on missing data:**  
  In later phases, a `'on_missing'` field could be added to `TargetTrade` dictionaries (values `'reject'` or `'retry'`). Retried orders would be held in a pending queue and executed on the first subsequent day with valid data, mimicking real‑world execution disruptions. This is not needed for Phase 1 daily‑frequency equities.

- **Future extension – incremental backtesting (burn‑in, live OOS, slippage comparison):**  
  The backtester’s complete state (active trades, trade history, leg time series) can be serialised at any point via `BacktestResult`. In future phases, the backtester will accept an optional `BacktestResult` as initial state, copying its tuples back into mutable internal lists and then running the daily loop normally from `last_processed_date` to a new `end_date`. The resulting `BacktestResult` is independent of the initial one. This enables three important workflows:
  - **Burn‑in periods in walk‑forward validation** – after training, carry open positions into the validation window, run a burn‑in phase, then continue into the evaluation phase without resetting state.
  - **Daily live out‑of‑sample comparison** – after deploying a strategy, run the backtester forward by one day (or any number of days since the last run) to produce the theoretical P&L, which can be compared against actual broker‑filled trades to monitor slippage. The resulting theoretical equity curve provides a pure, AUM‑independent view of strategy performance, serving as the benchmark against which actual realised P&L is compared.
  - **General continuation** – a `run_continuation(new_end_date)` method will accept a previously saved `BacktestResult`, copy its state into the backtester, and run the daily loop to `new_end_date`. The signal is re‑instantiated from its type and parameters; any positional state is recovered from the initial `PositionBook` only. The signal does not need to be serialized.  
  **The `Summary` does not need to change** — it simply consumes `trade_history` and `trading_days` from any `BacktestResult`, whether from a fresh run or a continuation.

- **Immutability:** `BacktestResult` uses tuples to prevent accidental addition/removal of items after a run. The individual `Trade`, `StrategyStructure`, and `LegState` objects are not yet recursively frozen. In Phase 2, a full freeze/re‑initialisation protocol will make these objects recursively immutable after the run (e.g., replacing mutable lists with tuples). When the deep‑freeze is added, the `Summary` will not require any changes because it only reads data.

### 3.10 Summary

The `Summary` class provides standard reports – predefined templates for common analyses. For raw data extraction, see Section 3.11 (Data Extractor).

**Summary specification (`SummarySpec`):**

The `Summary` constructor takes a single dictionary with the following keys:

- `reports`: a dictionary that defines the reports to generate.  
  - The dictionary may optionally contain a top‑level `'filter'` key – a callable that applies to every report in this dictionary.
  - Every other key is either a **report name** or a **group name**.
    - If the key maps to a dictionary that itself contains a `'reports'` key, it is treated as a **report group**. A group must have a `'filter'` key, which applies to all reports inside it.
    - Otherwise, the key is a **report name**, and its value is the report config (which may be `True` or a sub‑dictionary with options like `'include'`, `'annualization'`, etc.). Reports do **not** accept a `'filter'` key; filtering is handled entirely by the root filter and group filters.
      A report is left out by omitting its key; `None` is not a second way to disable one, and every key in its config must be one the report declares. `include` is either absent — meaning all — or names at least one entry.
  
  Groups can be nested arbitrarily. A report’s effective filter is the logical AND of the root `'filter'` and the filters of all enclosing groups.

 - `missing_data_mode`: string, `'allow_partial'` (default), `'all_or_nothing'`, or `'unaggregated'`. Applies to **all** reports in this run. To compare different missing‑data modes, call `generate()` again with a different value.

   - `'allow_partial'` (default): Structure NaNs in P&L series are treated as zero; the true economic P&L is preserved. Risk series (`*_ts`) are zero‑filled at aggregation (`fillna(0.0)`), so a missing risk day reads as a measured zero — the registered defect described under step 2 below. It now fires for **genuine local** gaps only: an FX gap is bridged by the carried rate (step 4) and never reaches aggregation as `NaN`.
   - `'all_or_nothing'`: For every trade, if any structure has genuine missing data on a day, the P&L of all structures in that trade is zeroed and deferred to the next valid trading day. This prevents one‑sided P&L moves from creating artificial drawdowns. Risk series (`*_ts`) are forward‑filled within the trade with the last known value on those days. Structures from different trades are not affected by each other. An **FX gap is not missing data**: the rate is carried before conversion (step 4), so the day reports a bridged value instead of being zeroed and deferred.
   - `'unaggregated'`: Unaggregated per‑structure series are used directly. Both P&L and risk series are left raw.

**Alignment implementation.**  The `'all_or_nothing'` mode is
`Summary._missing_masks` + `Summary._apply_missing_masks` over
`_group_structures_by_trade`: per trade, union the structures' genuine `NaN`
masks on the trading-day index (`_missing_masks`), then re-derive each P&L
series from the masked cumulative sum so the deferred day lands on the next
valid day, and forward-fill `*_ts` series before reindexing them
(`fill_value=0.0`) — `_apply_missing_masks`.  **The masks are computed once**,
from the local-currency rows before any mutation, and the same dict is applied
again to the converted rows: a local gap on a live, moving-rate day still
produces a base-currency revaluation that has to be suppressed.  Applying a
mask twice is a no-op: `*_ts` series are idempotent by nature (forward-fill of
a filled series, reindex of an aligned one), and the P&L branch short-circuits
once no masked day carries a value — pinned by the idempotency tests.  *Future
(finding 2.5):* extract a
`MissingDataAligner` if `Summary` keeps growing — this is a dataset transform,
not a report concern, and `'allow_partial'` / `'unaggregated'` never enter it.

**Dataset unit: the structure.**  After the cost/execution restructure the
`Summary` dataset is one row per **structure**, not per leg.  Each row carries
`trade`, `trade_id`, `structure`, `structure_id`, `ticker` /
`currency` (from the structure's first leg's `Contract`), `tags`
(structure tags), `gross` (the signed sum of the structure's leg daily P&L
series), `cost` (the structure's log-derived cost series, zero-filled), `net`
(`gross − cost`), and `*_ts` (the per-leg sum of each risk measure).
The per‑leg keys `leg`, `leg_id`, `multiplier`, `params`, and `pricing_inputs`
are no longer emitted.  Leg P&L series in one structure must share a length and
index; a mismatch raises with the structure id.

**`generate()` cost sources.**  `generate(trade_history, cost_model,
trading_days, ..., execution_log=None, order_mapping=None)` derives the cost
map from `cost_model.compute_costs(execution_log, order_mapping)`.  If a
`cost_model` is supplied without both sources, `generate` **fails loud**.
`generate` builds the structure rows once, converts them to the base currency
when an `fx_provider` is supplied, and passes both lists to the report tree;
nothing is retained on `Summary`.  Per-structure inspection is the §3.11
surface's job.

**Cost gaps are refusals, not silences.**  `CostModel.compute_costs` refuses
an order it cannot cost, in four places: no calculator for the
`(asset_class, instrument)` pair; an order with no legs; a `FILLED` record
that carries no fills for the order; an ownership edge with an explicit `None`
structure id.  Each raises `ValueError` naming what it refused — the
`order_id`, or the pair.  A `BLOCKED` group is still skipped: it has no costs
by definition.  `compute_cost` still returns a plain `float`, but an
understated series is now unreachable: either every filled order is costed or
the run stops.  The `cost_data_gaps` series (finding 1.5) is retired with the
skips — there is no silent gap left to report.

- `output`: optional output configuration.  
  - `'format'`: `'excel'`, `'csv'`, or `'parquet'`.  
  - `'path'`: the file path to write to.  
  For Excel, each report becomes a separate sheet within a single workbook. The path must include the `.xlsx` file extension (e.g., `'results/backtest.xlsx'`).  
  For CSV/Parquet, `path` is a directory (e.g., `'results/'`) — each report becomes a separate file within that folder. No file extension is needed.  
  An output name is the underscore‑joined path of all enclosing group names, the report name, and for `'by_underlying'` the underlying ticker. The string `by_underlying` does **not** appear in the output name; it is a report template, not a naming component.  
  Reports are returned as a dictionary of DataFrames, keyed by their output names.

Parameters that affect computation (annualization, cost inclusion) are specified per report, not globally, so that only the reports that need them carry the extra configuration.

**Standard reports:**

Standard reports are predefined templates that compute specific, well‑known outputs. They can optionally be restricted to a subset of columns and configured with report‑specific parameters.

| Report name       | Description | Options | Available `'include'` groups |
|-------------------|-------------|---------|------------------------------|
| `'equity_curve'` | Daily portfolio‑level equity series. | `include` | `'gross'` (cumulative gross P&L), `'cost'` (cumulative cost), `'net'` (cumulative net P&L), `'decomposition'` (daily P&L decomposition, if configured). On the per-underlying base-currency sheets only, the curve also carries the spot FX rate that underlying's rows were converted with (e.g., `fx_USDJPY`); the portfolio-level curve never carries FX columns. **When `capital` is provided:** `'gross_pct'`, `'cost_pct'`, `'net_pct'` — cumulative P&L expressed as a percentage of capital. If `'include'` is omitted, all groups are produced. |

**Phase 2 – portfolio‑level risk and component P&L**  
Once risk measures and component P&L are implemented, the equity curve can include daily portfolio‑level series for any aggregated measure that appears at the trade level in `trade_breakdown`. This includes net and gross risk, and net component P&L.  
**Gross measures at the portfolio level are not computed by summing the gross values of individual trades.** Instead, the correct method is: (1) for each underlying across all trades, compute the net risk time series (signed sum of all legs for that underlying); (2) for each date, take the absolute value of each underlying's net risk; (3) sum those absolute values across all underlyings. This avoids double‑counting that would occur if absolute values were taken at the trade level before underlying‑level netting.  
These series are controlled by the standard `include` mechanism.

| `'by_underlying'` | One sheet per underlying instrument. | `include` | `'include'` is a **dictionary** mapping metric groups to their sub‑report configs. The keys are **every registered report except `'by_underlying'` itself**, and that membership is derived from the report registry at build time — registering a report is the only act needed for it to appear in each underlying's block, because there is no second list to keep in step. The consequence is that every registered report must be scopable to a single underlying; a report defined over the whole book would need an explicit exclusion. `'risk'` is listed below ahead of the report itself, as a specification. Current sub‑configs:<br>• `'equity_curve'`: `{'include': ['gross','cost','net','decomposition']}`<br>• `'trade_summary'`: `{'include': ['tags','gross_pnl','cost','net_pnl','underlying','holding_days']}`<br>• `'risk'`: `{'include': ['greeks']}`<br>• `'drawdown_table'`: `{'include': ['gross','net'], 'top_n': <int>}`<br>• `'hit_ratio'`: `{'include': ['gross','net'], 'timeframe': 'yearly'\|'monthly'}`<br>• `'metrics'`: `{'include': ['sharpe_gross', …], 'annualization': <int>}`<br>• `'periodic_metrics'`: `{'include': ['sharpe_gross', …], 'timeframe': 'yearly'\|'monthly', 'annualization': <int>}`<br>`'by_underlying'` does **not** accept a `'filter'` key directly. Wrap it in a report group to filter. |

| `'trade_summary'` | One row per trade with key attributes and P&L. | `include` | `'tags'`, `'gross_pnl'`, `'cost'`, `'net_pnl'`, `'underlying'` (comma‑separated tickers), `'holding_days'` (trading days alive, business days only). **When `capital` is provided:** `'gross_pnl_pct'`, `'cost_pct'`, `'net_pnl_pct'` — trade‑level P&L expressed as a percentage of capital. Trade ID, entry date, and exit date are always included regardless of `include`. If `include` is omitted, all groups are shown. |

**`trade_breakdown` (Phase 2+)**  

> **Phase status:** Specified, not built. One of the two deferred inspection surfaces, with `DataExtractor` (§3.11). Until one lands, leg- and structure-level drill-down is a manual walk over `BacktestResult.trade_history`; `missing_data_mode='unaggregated'` is the only structure-level daily matrix and is not a substitute.

A hierarchical report that provides a multi‑level view of a trade's performance, risk, and instrument details. It is controlled by a `detail` parameter that is a **list of level names** to include. The available levels are:
- `"leg"` – individual instruments with full detail.
- `"structure"` – atomic groupings of legs.
- `"lot"` – structures grouped by a shared `lot_id` (for rolled positions).
- `"underlying"` – sub‑totals by ticker.
- `"trade"` – the top‑level strategy position total.

Rows are output in a single table in the fixed nesting order `leg → structure → lot → underlying → trade`, but only the levels listed in `detail` appear. For example, `detail=["leg", "trade"]` shows only leg rows and the trade total; `detail=["leg"]` shows only leg rows with no aggregations.

**Level details**
- **Leg** – finest detail. Contains full P&L (in local currency and, after FX conversion, base currency), cost, component P&L (e.g., `delta_pnl`, `gamma_pnl`), risk exposures (initial/current/exit for each greek, with `_local`/`_base` variants after FX conversion), and all keys from `Contract.params` as individual columns.
- **Structure** – aggregates all legs belonging to the same structure. Shows combined P&L, cost, and risk measures; leg‑specific parameter columns are omitted. Since all legs within a structure share the same underlying by definition, risk measures are shown as net (signed sum) only.
- **Lot** – aggregates all structures that share the same `lot_id`. This groups the original position and its subsequent rolls into a single continuous alpha‑intent record. All rolled structures operate on the same underlying, so risk measures are shown as net only.
- **Underlying** – aggregates across all structures/lots with the same underlying. Risk measures are shown as net only, providing the total directional exposure to that market. P&L up to this level can still be displayed in the local currency when every structure under that underlying is in one currency; an underlying that spans currencies across structures is reported in base only (§3.10).
- **Trade** – top‑level total for the whole strategy position. P&L and cost are always summed in the base currency (e.g., USD) when FX conversion is active, even if the trade involves only one local currency, so that trade totals can be meaningfully added across the portfolio. Local‑currency P&L is not shown at this level.
  Risk measures are grouped by asset class (e.g., `delta_equity_net`). **Net risk** is always shown. **Gross risk** (absolute sum) is shown only when the trade contains more than one underlying, and it is computed by first aggregating to the underlying level (net risk per underlying), then summing the absolute values of those per‑underlying net risks. This avoids double‑counting that would occur if absolute values were taken at the leg level. If the trade has only a single underlying, gross risk is omitted.
  Component P&L (e.g., `delta_pnl`, `gamma_pnl`) is always shown as **net**; there is no gross component P&L.
  Both risk measures and component P&L are included only when requested via `include`.

**Currency handling**
- In Phase 1 the base currency is assumed to be USD.
- In Phase 2, the base currency will become configurable, and column suffixes will change from `_usd` to `_base` to reflect the configured base currency.

**Additional display options**
- `include` controls which metric groups (P&L, greeks, component P&L) appear at each level.
- After FX conversion, all monetary values and risk measures automatically receive `_local` / `_base` variants. Drawdown, max adverse, and max favourable metrics also get base‑currency variants.
- Instrument‑specific parameters (`Contract.params`) are automatically expanded into individual columns at the leg level, keeping the `Summary` completely asset‑agnostic.

| `'hit_ratio'`     | Hit ratio over a configurable timeframe, computed per trade (by entry date), not per day. | `timeframe` (default `'yearly'`), `include` | When `include` is specified, it controls which columns are produced. Supported values: `'gross'`, `'net'`, `'total_trades'`. If omitted, all three are produced. `total_trades` shows the number of trades started in each period and the overall total. The output DataFrame is indexed by the time group (e.g., year) with an additional `"total"` row at the bottom that is the hit ratio computed across **all** trades (not the average of the group ratios). |
| `'drawdown_table'`| Top N drawdowns with dates and underwater days. | `top_n` (default 10, integer ≥ 1), `include` | Same `include` logic as `'hit_ratio'`: controls gross vs. net drawdowns. |
| `'metrics'`       | Standard scalar metrics (Sharpe, Calmar, annualized return, max drawdown, return, hit ratio). | `include`, `annualization` (default 252, integer 1–365) | `include` specifies which metrics to compute (e.g., `['sharpe','max_drawdown']`). Each metric can be requested in `'gross'` or `'net'` form by adding a suffix (e.g., `'sharpe_gross'`, `'sharpe_net'`). If `include` is omitted, all available metrics are produced in both gross and net versions.<br><br>**Always available:** `return_gross`, `return_net` — total gross/net P&L over the whole simulation period (absolute dollar value).<br>**When `capital` is provided:** `annualized_return_gross`, `annualized_return_net` — annualised return expressed as a percentage of capital; `return_pct_gross`, `return_pct_net` — total return as a percentage of capital; `max_drawdown_pct_gross`, `max_drawdown_pct_net` — max drawdown as a percentage of capital; `capital` — the capital value used for percentage computations. |
| `'periodic_metrics'` | Periodic breakdown of the same scalar metrics as `'metrics'`, computed over configurable time periods. | `timeframe` (default `'yearly'`), `include`, `annualization` (default 252, integer 1–365) | Same `include` groups as `'metrics'` (return, Sharpe, max drawdown, Calmar, and when `capital` is provided, annualized return, return_pct, max_drawdown_pct). Hit ratio is **not** included (see `'hit_ratio'` for that). The output DataFrame is indexed by the time period (e.g., year) with an additional `"total"` row at the bottom computed from the full simulation series. |

**Output format for `'by_underlying'`:**

When `'by_underlying'` is requested, the `Summary` returns a dictionary keyed by `contract.underlying` (not by ticker, so two tickers on one underlying share a group). Each value is itself a dictionary containing one DataFrame per requested metric group (e.g., `'equity_curve'`, `'drawdown_table'`, `'hit_ratio'`, `'metrics'`). The groups present depend on the `'include'` parameter. Within one underlying's block, sheets are emitted in report‑registry order — the order the reports are declared in `_registry.py` — not alphabetically and not in the order of the `'include'` mapping.

In file/sheet naming, the underlying is used directly as the sheet name (e.g., `HSI`, `SPX`). If the `by_underlying` report is inside a group, the group name is prefixed as usual (e.g., `momentum_HSI_equity_curve`). This keeps names short and matches the familiar convention of using the underlying as the identifier.

All standard reports return their results as separate DataFrames (or sheets, if Excel output is specified). If you want a single combined table — for example, an overall metrics row alongside per‑underlying metrics — concatenate the relevant DataFrames yourself. This keeps the `Summary` focused on data production, not presentation.

**Examples with `'include'`:**
```python
# Equity curve with only gross and net (no cost, no decomposition)
'equity_curve': {
    'include': ['gross', 'net']
}

# Trade summary with only identifiers and gross P&L
'trade_summary': {
    'include': ['identifiers', 'gross_pnl']
}

# Metrics with only Sharpe and max drawdown, gross only
'metrics': {
    'include': ['sharpe_gross', 'max_drawdown_gross'],
    'annualization': 252
}

# Hit ratio gross only, over monthly timeframe
'hit_ratio': {
    'timeframe': 'monthly',
    'include': ['gross']
}
```
A report group exists to scope a filter: `filter` is **required** and must be callable, and every report inside the group sees the trades it admits, conjoined with any filter above it. A group without a filter is refused at construction — it would emit a duplicate of its parent's reports under a new name, which is never what was meant.

**Examples with report groups:**
```python
spec = {
    'reports': {
        # Flat report – overall equity curve, no filter
        'equity_curve': {'include': ['gross', 'net']},

        # Group for momentum‑tagged trades
        'momentum': {
            'filter': lambda t: 'momentum' in t.tags,
            'reports': {
                'equity_curve': {'include': ['gross']},
                'metrics': {'include': ['sharpe_gross']},
                'drawdown_table': {'top_n': 5}
            }
        },

        # Group for carry‑tagged trades
        'carry': {
            'filter': lambda t: 'carry' in t.tags,
            'reports': {
                'equity_curve': True,
                'trade_summary': True
            }
        },

        # Per‑underlying breakdown – can be wrapped in a group if filtering is needed
        'by_underlying': {
            'include': {
                'equity_curve': {'include': ['gross']},
                'metrics': {'include': ['sharpe_gross']}
            }
        }
    },
    'output': {'format': 'excel', 'path': '/results/backtest.xlsx'}
}

# With the spec above, Excel sheet names would include:
#   equity_curve
#   momentum_equity_curve
#   momentum_metrics
#   momentum_drawdown_table
#   carry_equity_curve
#   carry_trade_summary
#   HSI_equity_curve
#   HSI_metrics
#   SPX_equity_curve
#   … etc.
```

**Example – filtered per‑underlying breakdown:**
```python
# Momentum‑only per‑underlying breakdown
'momentum_by_underlying': {
    'filter': lambda t: 'momentum' in t.tags,
    'reports': {
        'by_underlying': {
            'include': {
                'equity_curve': {'include': ['gross']},
                'metrics': {'include': ['sharpe_gross', 'max_drawdown_net']}
            }
        }
    }
}
```
**Initialisation example (standard workflow):**
```python
spec = {
    'reports': {
        'equity_curve': True,
        'by_underlying': True,
        'trade_summary': True,
        'hit_ratio': {'timeframe': 'yearly'},
        'drawdown_table': {'top_n': 10},
        'metrics': True
    },
    'output': {'format': 'excel', 'path': '/results/backtest.xlsx'}
}
summary = Summary(spec)
```
**Primary method:**

- `generate(trade_history: list[Trade], cost_model: CostModel, trading_days: list[str], base_currency: str = "USD", fx_provider: FxRateProvider | None = None, capital: float | None = None) -> dict | None`
  Applies the cost model (for standard reports that need it), handles missing data, and produces the requested reports.  
  `base_currency` is the currency in which portfolio-level reports are consolidated (default `'USD'`).  
  `fx_provider` is an optional `FxRateProvider` wrapping the `DataFeed`; when provided, every leg whose `currency` differs from `base_currency` is converted (cumulative-spot method for P&L/cost/component PnL, direct spot multiplication for risk measures).  
  `capital` is an optional parameter that enables percentage versions of return, drawdown, and annualised return. When provided and positive, `annualized_return` is expressed as a percentage of capital, and `return_pct`, `max_drawdown_pct`, and `drawdown_pct` (in drawdown tables) are added. When omitted, `annualized_return` and all `_pct` columns are not produced; `return` (total absolute P&L) is always available.  
  - **If `fx_provider` is provided**, local‑currency P&L is converted to the base currency and portfolio‑level metrics are computed.
  - **If `fx_provider` is omitted**, no cross‑currency aggregation is performed. Reports that require a single‑currency portfolio are either omitted or broken down by underlying/currency.
  `capital` is always assumed to be denominated in `base_currency`.

**Processing steps (inside `generate`):**

   1. **Local‑currency gross P&L (per leg):** Read `daily_total_pnl` from every leg. `NaN` values are preserved. The opening‑day 0.0 P&L (and any pricing inputs) are recorded by the backtester at trade creation, so the Summary no longer prepends a zero on the entry date.

   2. **Aggregation and missing‑data handling:** Apply the `missing_data_mode` semantics defined earlier in this section (`'allow_partial'`, `'all_or_nothing'`, `'unaggregated'`). In `'all_or_nothing'` mode, a day on which any structure of a trade has genuine missing data reports zero for that trade; each structure's P&L for that day is carried into the next valid day by the cumsum‑drop‑diff, so the trade's total is re‑timed, not reduced. In this mode risk series (`*_ts`) are forward‑filled by `_apply_missing_masks`; under `allow_partial` they are zero‑filled by `get_daily_series`, a separate registered defect. That defect now fires only for **genuine local** gaps: an FX gap is bridged by the carried rate (step 4) and never reaches aggregation as `NaN`.

  3. **Cost application:** `CostModel.compute_costs()` returns a dictionary mapping `structure_id` to a per‑structure daily cost series, each in the structure's local currency. For each structure in the trade history, the `Summary` looks up that structure's cost series and computes its local net P&L as `net_local = gross_local - cost_local`. A structure with no entry costs zero; after §3.13 that happens only when no `CostModel` is configured at all, because a configured model either costs every filled order or raises.

  4. **Base‑currency conversion (if `fx_provider` provided):**  
     If `fx_provider` is not `None`, for each leg whose `currency` differs from `base_currency` (default USD):
       - The cumulative local P&L series (gross and net) and the local cost series are converted by the **cumulative‑spot method**: `cum_base = cum_local × factor_used`, then daily values are recovered by differencing. This makes the conversion path‑independent and preserves the true economic P&L: the second term `cum_local(d‑1) × (f(d) ‑ f(d‑1))` is the FX P&L on the running position.
       - Any **component PnL** series (e.g., `delta_pnl`, `gamma_pnl`) are converted with the same cumulative method.
       - **Risk measures** (e.g., `delta_ts`, `gamma_ts`) are converted by multiplying each day’s value by the day’s spot factor, producing base‑currency greeks that are directly comparable across all legs.
       - A missing observation in the FX factor series is bridged with the **last known rate** (`factor_used = factor_aligned.ffill()`) *before* conversion: the rate is carried, the converted P&L is not, so a gap day still reports the FX P&L on the running position and the cumulative‑then‑difference method is unchanged. The raw factor (gap intact) is what stays cached in `self._aligned_fx_factors` and what the `fx_<pair>` column reports, so that column is **diagnostic**: on a gap day the total uses the carried rate, and `local × fx_` will not reconcile with that day's converted value. There is no staleness bound, consistent with `reference_price`. An all‑`NaN` factor is treated like a missing pair: warn, leave the structure unconverted. A missing pair file (provider returns `None`) leaves the structure in its local currency with a warning rather than producing an all‑zeros series.
       - Conversion runs **after** missing‑data handling and cost application have been applied to the local‑currency structure data (steps 2 and 3). The `'all_or_nothing'` masks are computed **once**, from the local rows before any mutation (`_missing_masks`), and applied twice (`_apply_missing_masks`): locally, then to the converted rows with the same dict. The second apply is still needed — a local P&L gap on a live, moving‑rate day produces a base‑currency revaluation of the running position, which must be suppressed on that day rather than reported. Base‑currency rows are shallow copies that share their Series with the local rows, so for them the second apply is a no‑op: a masked day already holds `0.0` and there is nothing left to defer. In `'allow_partial'` mode NaN is handled implicitly by aggregation (`fillna(0.0)`); in `'unaggregated'` mode it is preserved by design.
     The base‑currency series from all structures are then aggregated to form the single portfolio‑level equity curve, attribution tables, and risk summaries. Portfolio‑level reports (`equity_curve`, `metrics`, `drawdown_table`, `hit_ratio`, `periodic_metrics`, `trade_summary`) always consume the base‑currency dataset.
     The FX spot factor used for each conversion is included in the by‑underlying base‑currency sub‑reports (as an additional column, e.g., `fx_EURUSD`), so that the user can distinguish FX‑driven P&L from underlying‑driven P&L.  The overall portfolio equity curve does not carry FX columns. The factor rides the sub-report's `StructureDataset` (`dataset.fx`), not the `build()` call: only the report that knows which view it is building sets it, and every other report reads `None`.
     `by_underlying` accepts a `currency` key (`"base"` default, `"local"`, or `"both"`) to emit base‑currency, local‑currency, or dual (suffixed `_local`) per‑underlying sheets.

     An underlying that **spans currencies** is base‑only: the base dataset is already converted per structure, so no single `fx_` column applies and no local report is produced.  Under `currency="local"` such a group raises (`ValueError`); under `"both"` the secondary local pass skips it.  Grouping the two conditions in one place is what keeps a multi‑currency underlying from silently producing a mixed‑currency sheet.

     If `fx_provider` is `None`, no cross‑currency aggregation is performed. Local‑currency series are kept separate, and any report that inherently requires a single‑currency portfolio (e.g., `'equity_curve'`, `'metrics'`, `'drawdown_table'`) will either be omitted or produced in a per‑underlying/currency breakdown.

     **Hedged‑notional assumption:** the initial notional is assumed to be hedged, so FX movements affect only the profit and loss of the position, not the principal. The `capital` parameter is always in the base currency.

  5. **Report generation:**  
     - Standard reports are built using predefined logic. Filters from the root `reports` dict and from any containing groups are applied. Reports do not have their own `'filter'`; all filtering is handled by the root and group levels. The data is then aggregated according to the report’s `include` spec.

 - All of this runs on the **already‑saved `trade_history`** — no backtest re‑run is needed. You can change any part of the spec and call `generate()` again immediately.

**Extensibility for future series types**  
The adjustment logic in `'all_or_nothing'` mode automatically handles any new time‑series fields stored on a leg, based on their naming convention:
- Series ending in `_pnl` (component P&L) follow the same cumsum‑drop‑diff deferral as gross/cost/net.
- Series ending in `_ts` (the risk-measure time series) receive a forward‑fill on masked days.
In `'allow_partial'` mode this pre-pass does not run.
No changes to the `Summary` code are required when new decomposition or risk measures are added; only the pricer and backtester need to populate the new fields.
A `cost_data_gaps` report was planned to surface days where cost data was unavailable; it is retired — a cost gap is now a refusal in `compute_costs` (§3.10), so there is no silent gap left to surface.

**Extending the Summary module:**

- Add new standard reports by writing a new method on the `Summary` class. For raw data extraction, extend the `DataExtractor` class instead (Section 3.11).
- The `Summary` class is a plain Python object; you can subclass it or compose it with your own analysis functions.

**Internal architecture:**

- A `BaseMetricCalculator` ABC and registry (`backtester/analysis/metrics_registry.py`) provide pluggable metric calculators for sharpe, max_drawdown, return, return_pct, annualized_return, calmar, and hit_ratio. The shared helper `compute_metrics_row` is used by `MetricsReport` and `PeriodicMetricsReport`; it imposes no ordering of its own — the caller passes the column order — and an unknown metric name raises `ValueError` before anything computes. The registry's default order is `default_metric_names()` (every metric, the `_pct` family last). Capital‑dependent metrics (annualized_return, return_pct, max_drawdown_pct) are automatically excluded when no capital is set.
- A `BaseReport` ABC and registry (`backtester/analysis/reports/`) provide pluggable report classes for each standard report: equity_curve, trade_summary, metrics, periodic_metrics, hit_ratio, drawdown_table, and by_underlying. The `REPORTS` dict lives in `_registry.py`, which `__init__.py` re-exports, and maps string names to concrete report classes. Each report declares `config_schema`, one validator per key, and `spec_validation` reads it from the class, so adding a report needs no edit there.
- The `Summary` class owns only the shared state (structure data, trading days, capital, missing‑data mode) and exposes public caching helpers (`get_daily_series`, `get_cumulative_series`, `get_trade_totals`) to all registered reports. It dispatches report generation through the `REPORTS` registry with no hard‑coded `_build_*` methods.
- Adding a new metric or report requires only a new class and a registry entry; the `Summary`'s dispatch code never changes.

### 3.11 Data Extractor

The `DataExtractor` class provides a flexible, lightweight pipeline for extracting raw data from the `trade_history`. It performs **no** aggregation, grouping, metric computation, or cost application. It simply returns the exact attributes you request, leaving all further processing to you.

> **Phase status:** The `DataExtractor` is specified for Phase 2+ and is not part of the completed Phase 1 build (`data_extractor.py` is not yet created). The API and examples below define the intended design. One of the two deferred inspection surfaces, with `trade_breakdown` (§3.10): until one lands, leg- and structure-level drill-down is a manual walk over `BacktestResult.trade_history`, and `missing_data_mode='unaggregated'` is the only structure-level daily matrix — and not a substitute.

**Extractor specification:**

The constructor takes no arguments. The primary method is:

- `extract(trade_history: list[Trade], spec: dict) -> dict`

The `spec` dictionary contains:

- `'granularity'`: `'trade'`, `'structure'`, or `'leg'`.  
  Defines the unit of output.
- `'filter'` (optional): a **callable** that receives a `Trade` and returns `True`/`False`. If omitted, all trades are included.
- `'attributes'`: a list of **attribute names** to extract from each output unit. These can be:
  - Simple scalar fields of the unit: `'trade_id'`, `'structure_id'`, `'entry_date'`, `'exit_date'`, `'tags'`, `'gross_pnl'`, `'entry_price'`, etc.
  - **Parent attributes via dot‑notation** – when the granularity is `'leg'`, attributes of the parent `Structure` or `Trade` are accessible using paths like `'structure.tags'`, `'structure.entry_date'`, `'trade.entry_date'`, `'trade.tags'`, etc. The special identifiers `'trade_id'` and `'structure_id'` are always available as shorthand for `'trade.trade_id'` and `'structure.structure_id'`.
  - Convenience derived fields: `'underlying'` (the underlying ticker derived from the contract’s `params`), `'asset_class'`, `'strike'`, `'expiry'`, etc.
  - Time‑series fields: `'daily_total_pnl'`, `'delta_ts'`, `'gamma_ts'`, etc.
  - **Execution history** – the per‑structure event log this section
    originally specified (`'event_log_flat'`) no longer exists.  The equivalent
    facts are now the execution‑log records keyed by the structure through
    `OrderMapping`: each row would be one order/fill (`structure_id`, `trade_id`,
    `date`, `side`, signed size, price, completed contract).  `DataExtractor`
    itself is **unbuilt**; the plan is to source this attribute from
    `BacktestResult.execution_log` + `BacktestResult.order_mapping` when it is
    built.

**Output format:**

The method returns a **dictionary** where each key is one of the requested attribute names and the value is:

- For a **scalar** attribute → a `pd.Series` indexed by the output unit identifier.
- For a **time‑series** attribute → a `pd.DataFrame` with dates as the row index and output unit identifiers as columns (aligned to the backtest’s full trading calendar, `NaN` where the unit wasn’t alive).

**Ordering guarantee:** The column headers in any time‑series DataFrame exactly match the index order of any scalar Series returned from the same call.

**Convenience inspection method:**

- `inspect(trade_history: list[Trade], unit_type: str, unit_id: str, cost_model: CostModel | None = None, fx_rates: dict[str, pd.Series] | None = None, start_date: str | None = None, end_date: str | None = None) -> pd.DataFrame`

Returns a date‑indexed DataFrame containing every available raw P&L, risk, component P&L, and pricing‑input time series for the specified unit.  
`unit_type` must be one of `'trade'`, `'structure'`, or `'leg'`.  
`unit_id` is the unique identifier for that unit type:
  - For `'trade'`: the `trade_id`.
  - For `'structure'`: the `structure_id`.
  - For `'leg'`: the `leg_id`.

`cost_model` and `fx_rates` are optional. They are only used to add derived columns (cumulative net P&L, USD‑converted series) and are not required for the raw data that `inspect()` returns. If omitted, only raw time‑series data from the leg is included.

This includes:

- `daily_total_pnl` (always)
- All component‑PnL lists (e.g., `delta_pnl`, `gamma_pnl`, `mtm_pnl`, `carry_pnl`) that were stored on the leg during the backtest, if P&L decomposition was configured.
- All risk‑measure time series (e.g., `delta_ts`, `gamma_ts`, `vega_ts`)
- All pricing‑input time series (e.g., `implied_vol`, `forward_price`, `rate`)

In addition, the DataFrame always contains **cumulative gross P&L** (`cum_gross`), computed from the leg’s `daily_total_pnl`.  
If a `cost_model` is supplied, it also includes **cumulative net P&L** (`cum_net`).  
If `fx_rates` is supplied and the leg’s currency is not USD:

  - The cumulative P&L columns (`cum_gross`, `cum_net`) are provided in USD as `cum_gross_usd` and `cum_net_usd`.
  - All **component PnL** columns (e.g., `delta_pnl_usd`, `gamma_pnl_usd`) are converted to USD using the same cumulative‑spot‑differencing method.
  - All **risk measures** (e.g., `delta_ts`, `gamma_ts`, `vega_ts`) are converted to USD by multiplying each day’s value by the day’s spot rate (since greeks are expressed in the leg’s local currency per unit, multiplying by spot gives the dollar‑equivalent sensitivity). The converted columns are named `delta_ts_usd`, `gamma_ts_usd`, etc.
  - The FX spot rate used for the conversion is included as a column (e.g., `fx_USDJPY`).

When `start_date` is specified, all cumulative columns are reset to zero at that date, so they represent the P&L accrued only within the window. The returned DataFrame is sliced to `[start_date, end_date]` (if provided).  
This method is purely a convenience wrapper around `extract()`; you can always reproduce its output manually.

**Examples:**

1. **“Trades entered in January 2025 – get entry/exit dates and gross P&L”**
  ```python
  'jan_trades': {
    'granularity': 'trade',
    'filter': lambda t: t.entry_date >= '2025-01-01' and t.entry_date <= '2025-01-31',
    'attributes': ['entry_date', 'exit_date', 'gross_pnl']
  }
  ```
2. **“Delta history for all legs of trades that started in January, with underlying and structure ID”**
  ```python
  'delta_jan': {
    'granularity': 'leg',
    'filter': lambda t: t.entry_date >= '2025-01-01' and t.entry_date <= '2025-01-31',
    'attributes': ['delta_ts', 'underlying', 'structure_id']
  }
  ```
  Then you can aggregate:
  ```python
  delta_df = result['delta_jan']['delta_ts']
  # By underlying
  underly_map = result['delta_jan']['underlying']
  total_delta_by_underlying = delta_df.groupby(underly_map, axis=1).sum()
  # By structure
  struct_map = result['delta_jan']['structure_id']
  total_delta_per_structure = delta_df.groupby(struct_map, axis=1).sum()
  ```
3. **“All delta history aggregated to structure level (no filter)”**
  ```python
  'delta_struct_all': {
    'granularity': 'leg',
    'attributes': ['delta_ts', 'structure_id']
  }
  ```
  Then:
  ```python
  delta_df = result['delta_struct_all']['delta_ts']
  struct_map = result['delta_struct_all']['structure_id']
  total_delta_per_structure = delta_df.groupby(struct_map, axis=1).sum()
  ```
**Example: investigating suspicious P&L around a specific date**

**Scenario:** You want to know exactly which trades contributed the most to the portfolio’s P&L in January 2025, and then drill into the largest positive or negative contributor to see what drove it (delta, vega, vol move, etc.).

**1. Identify trades that were active in January 2025 and compute their P&L over that window.**

Use `extract()` at the `'trade'` granularity to pull all trades with their entry/exit dates and gross P&L time series. Then filter to those that were alive in January and sum their daily P&L over that month.
```python
extractor = DataExtractor()
all_trades = extractor.extract(trade_history, {
    'granularity': 'trade',
    'attributes': ['trade_id', 'entry_date', 'exit_date', 'daily_total_pnl']
})
# Pull the time-series of daily P&L for each trade
pnl_df = all_trades['daily_total_pnl']               # dates x trade IDs
entries = all_trades['entry_date']                   # Series index = trade ID
exits  = all_trades['exit_date']                     # Series index = trade ID

# Restrict to trades that were alive in Jan 2025
jan_mask = (pd.to_datetime(entries) <= '2025-01-31') & (pd.to_datetime(exits) >= '2025-01-01')
jan_pnl = pnl_df.loc['2025-01-01':'2025-01-31', jan_mask].sum()   # total P&L per trade over Jan
jan_pnl = jan_pnl.sort_values(ascending=False)
# jan_pnl.index holds the trade IDs, jan_pnl.values the Jan P&L
```
**2. Get the leg IDs belonging to the biggest contributor.**

Pull leg‑level data for that trade, so you know which legs to inspect.
```python
biggest_trade_id = jan_pnl.index[0]
legs_info = extractor.extract(trade_history, {
    'granularity': 'leg',
    'filter': lambda t: t.trade_id == biggest_trade_id,
    'attributes': ['trade_id', 'structure_id', 'ticker', 'underlying', 'gross_pnl']
})
leg_ids = legs_info['trade_id'].index.tolist()
```
**3. Drill into each leg of that trade with `inspect()`.**
```python
cost_model = CostModel({"equity": EquityCostCalculator(bps=2.0)})   # from Phase 1
fx_rates = price_provider.get_fx_series(['USDJPY', 'USDHKD'])  # example

for leg_id in leg_ids:
    leg_df = extractor.inspect(
        trade_history,
        unit_type='leg',
        unit_id=leg_id,
        cost_model=cost_model,
        fx_rates=fx_rates,
        start_date='2025-01-01',
        end_date='2025-01-31'
    )
    print(f"=== Leg {leg_id} ===")
    print(leg_df)
```
This prints a DataFrame indexed by date for each leg, showing daily P&L, all risk measures (delta, gamma, vega, …), component P&L (if decomposition was configured), and any recorded pricing inputs (implied vol, forward price, etc.). You can immediately see what moved.

**4. For context, also compare the trade’s P&L against the overall portfolio and its underlying group.**
```python
# The overall and by-underlying comparison should use the same cost model and FX rates
# as the inspection for consistency. You can either reuse the Summary with those settings
# or aggregate the raw extractor data as shown below.

all_legs = extractor.extract(trade_history, {
    'granularity': 'leg',
    'attributes': ['daily_total_pnl', 'underlying']
})
jan_leg_pnl = all_legs['daily_total_pnl'].loc['2025-01-01':'2025-01-31'].sum()
underlying_map = all_legs['underlying']
jan_pnl_by_underlying = jan_leg_pnl.groupby(underlying_map).sum()
print(jan_pnl_by_underlying)
```
No new functions are needed—`extract()` and `inspect()` cover the full workflow. This example can be adapted to any date range, any filter, and any level of granularity.

### 3.12 PnL Attribution (extensible breakdown)

The framework supports decomposing daily PnL into user‑specified risk factors (carry, mark‑to‑market, delta, vega, etc.) without altering the core backtester loop.

> **Phase status:** No concrete `AssetPnlCalculator` is built in Phase 1 (equities need no decomposition, so `pnl_calculator` is always `None`). The interface and asset‑specific calculators below are the Phase 2+ design.

**AssetPnlCalculator interface:**
- An abstract class `AssetPnlCalculator` defines the contract for all asset‑specific decomposition logic:
  ```python
  class AssetPnlCalculator(ABC):
      @abstractmethod
      def compute_component_pnl(
          self,
          leg_state: LegState,
          prev_risk_measures: dict[str, float],
          current_pricing_inputs: dict[str, float],
          risk_measures: list[str]
      ) -> dict[str, float]:
          """
          Given yesterday’s risk measures (the greeks the daily P&L is attributed with) and
          today’s pricing inputs (raw observations and counterfactual valuations, §3.6),
          compute the daily component P&L for each requested measure.
          Returns a dict mapping the same keys to the P&L values.
          """
  ```
- Concrete implementations are provided for each asset class (e.g., `EquityOptionPnlCalculator`, `FXForwardPnlCalculator`). Each calculator knows the appropriate formulas (e.g., delta PnL = `delta(T-1) × dSpot`, carry = …).

**Integration with the backtester:**
- The `AssetClassConfig` contains an optional `pnl_calculator` field. When a strategy requires decomposition, the user supplies the appropriate calculator for that asset class.
- During the daily PnL step (step 1), the backtester:
  1. Fetches the risk measures from the pricer for the current date T and retrieves the stored T‑1 values from the leg.
  2. Calls `pnl_calculator.compute_component_pnl(leg_state, prev_risk_measures, current_pricing_inputs, risk_measures)`.
  3. Appends the returned values to the leg’s component PnL lists.

  The counterfactual valuations are read from `pricing_inputs` (§3.6); the previous mark is captured before this day's mark overwrites `current_price`. The exact signature is settled when this path is built.
- This entirely decouples the backtester from the asset‑specific math, so new asset classes can be added with zero changes to the backtester loop.

**Extensibility:**
- To add a new decomposition (e.g., a new risk factor), you only need to update the calculator for that asset class and extend the `risk_measures` list in the configuration. The backtester and the `LegState`’s storage remain unchanged.
- For asset classes with no decomposition (Phase 1 equities), the `pnl_calculator` is `None` and no extra work is performed.

### 3.13 Cost Model (transaction cost handling)

Transaction costs are fully decoupled from the backtester’s daily P&L loop and
are **derived from the execution log**, not from a per‑structure event log
(the cost/execution restructure removed `StrategyStructure.event_log`,
`cost_exposures`, and `write_cost_exposures`).

**Inputs.**  The `CostModel` reads

- `BacktestResult.execution_log` — one `ExecutionGroupRecord` per order group,
  each **embedding** the group it is about, so the group's `orders` and
  per‑order `fills` travel with it (each `LegFill` has the completed
  `Contract`, the signed size and the execution price); and
- `BacktestResult.order_mapping` — the frozen sidecar giving
  `structure_id = mapping.structure_for_order(order_id)` and the
  `action_group_id ↔ order_group_id` pair.

Everything the cost model needs is therefore already on the log; nothing is
re‑resolved or re‑priced, and the backtester performs no cost arithmetic.

**`CostModel.compute_costs(records, mapping) -> dict[structure_id, pd.Series]`**

```python
for record in records:                    # one per order group
    if record.outcome is not FILLED:      # BLOCKED groups cost nothing
        continue
    for order in record.order_group.orders:
        contract    = order.legs[0].contract
        calculator  = calculators.get(              # unknown pair -> ValueError
            (contract.asset_class, contract.instrument)
        )
        fills       = record.fills.get(order.order_id, ())
                                              # empty -> ValueError
        structure   = mapping.structure_for_order(order.order_id)
                                              # explicit None -> ValueError
        cost        = calculator.compute_cost(order.order_id, fills, data_feed)
        accumulate cost[record.date] under `structure`
# return {structure_id: pd.Series(date -> cost).sort_index()}
```

**`BaseCostCalculator.compute_cost(order_id, fills, data_feed=None) -> float`**
receives the order's `LegFill` tuple and returns the cost in the leg’s local
currency.  Costs are keyed by **structure**, so the `Summary` subtracts the
structure's cost series from its gross P&L.

**Key design properties:**
- **Costs can be changed without re‑running the backtest.**  The run produces
  gross P&L, the execution log and the mapping; changing cost assumptions only
  re‑computes the cost series.
- **Cost granularity matches the structure.**  Costs are incurred at trade
  entry, rolls, and each unwind, and are aggregated per structure per day.
- **Notional from the fill, not from stored per‑unit metrics.**  A calculator
  reads `fill.price` and `fill.signed_size` directly.  `pricer.compute_cost_exposure`
  is still available as a pricer capability but is **not** called by the
  framework and its result is never stored.
- **`compute_cost_exposure` is untyped.**  It returns a raw
  `dict[str, float] | None` (`{"notional_per_unit": …}`,
  `{"vega_per_contract": …}`), so a calculator that reads it gets no static
  guarantee a key exists.  *Future (finding 2.1):* a `CostExposure` `TypedDict`
  makes the per-unit metric names explicit; it changes no runtime behaviour, so
  it can land the moment a calculator first consumes the capability.
- **Cost calculators are keyed by `(asset_class, instrument)`** -- the same key
  shape the dispatcher uses, so the calculator is selected by both the broad
  class and the specific instrument.  Equity spot: a fixed bps on notional;
  options: e.g. a function of vega; swaps: e.g. a function of dv01.  An unknown
  tuple raises: `compute_costs` refuses an order it cannot cost rather than
  reporting it as free, and a calculator returning `0.0` is the explicit way to
  say an instrument is free.  Because the key comes from the
  order's first leg, a combination quoted as one package would need the
  calculator chosen by structure composition — see the §3.7.1 deferral.
- **Extensible from fixed to dynamic models.**  A calculator may take the
  optional `data_feed` for time/size/market‑dependent cost without any change
  to the backtester or trade classes.

**Phase 1 default — `EquityCostCalculator`**

```python
class EquityCostCalculator(BaseCostCalculator):
    def __init__(self, bps: float):
        self._bps = bps

    def compute_cost(self, order_id, fills, data_feed=None) -> float:
        notional = sum(abs(f.price * f.signed_size) for f in fills)
        return notional * self._bps / 10000.0
```

The `abs()` makes cost a positive charge on both opens and closes, for longs and
shorts alike.  For the long‑only reference example it is numerically identical
to the previous model (the old `leg_size_changes` on a close were already
positive magnitudes); it corrects a latent short‑side sign bug that the example
never exercises.

Usage:
```python
calculator = EquityCostCalculator(bps=2.0)
cost_model = CostModel({("equity", "spot"): calculator})
costs = cost_model.compute_costs(result.execution_log, result.order_mapping)
# costs: {structure_id: pd.Series}
```

Derivative cost models (vega/dv01) are out of scope.

### 3.14 Persistence of Backtest Results

- After the backtest completes, the entire `trade_history` list (together with any `CostModel` and `Summary` outputs) can be **serialized to disk** (e.g., via `pickle`, `joblib`, or custom JSON/Parquet writers).
- This saved state is completely independent of the backtester, pricers, and data providers. It contains:
  - Every trade, structure, and leg with full daily P&L, risk, and component breakdowns.
  - Both logs' records (`action_group_log`, `execution_log`) and the `OrderMapping` — the executed facts and the conversion sidecar every cost and summary read is derived from.
  - All user‑defined tags and metadata.
- Once reloaded, a new `Summary` instance (with a different spec, filters, or FX rates) can be applied to the saved `trade_history` without re‑running the backtest.
- This enables a workflow where a heavy backtest is executed once, and subsequent analysis, filtering, and reporting are performed interactively or at a later time, without duplicating computation.

### 3.15 Architecture summary (informal)
```markdown
Backtester
├── active_trades: list[Trade]
├── trade_history: list[Trade]
├── action_group_log: ActionGroupLog       (append-only; each action carries its action_id)
├── execution_log: ExecutionGroupLog       (append-only; one record per order group, group embedded)
├── order_mapping_builder: OrderMappingBuilder   (mutable during a run)
└── order_mapping: OrderMapping            (frozen at end of run)

Daily flow
signal (T-1 DataView)
  -> ActionGroup[]  -> ActionGroupLog.append_many  (stamps group id, emission_date,
                                                    one action_id per action)
  -> Synthesis.run (rules may only add; each new group is stamped by the log)
  -> build_order_groups (pure conversion, one OrderGroup per record)
       conversion: ContractSpec -> Contract (T-1); OrderLeg(side, qty, contract)
                   ownership edges + group pair -> OrderMappingBuilder
       -> tuple[OrderGroup, ...] { order_group_id, orders: Order[] }
  -> for each (action_record, OrderGroup):  ExecutionBackend.execute_group
       complete_contract -> price -> LegFill(contract, signed_size, price)
       -> ExecutionGroupRecord (embeds the OrderGroup) -> ExecutionGroupLog.append
       -> action_record.finalize(outcome, per_action_fill_status)
       -> commit on FILLED, reading the action record + OrderMapping only

BacktestResult
├── trade_history, trading_days, active_trades, last_processed_date
├── execution_log: tuple[ExecutionGroupRecord, ...]
├── action_group_log: tuple[ActionGroupRecord, ...]
└── order_mapping: OrderMapping

Trade
├── active_structures: list[StrategyStructure]
└── structure_history: list[StrategyStructure]

StrategyStructure
└── legs: list[LegState]
    (no event log; execution facts live on the execution log + OrderMapping)

LegState (mutable)             Contract (frozen)
├── per‑leg PnL, risk          └── resolved identity (ticker, asset_class,
└── ref → Contract                 multiplier, currency, params)
```

Cost (§3.13): `CostModel.compute_costs(result.execution_log,
result.order_mapping) -> {structure_id: daily Series}`; `Summary` subtracts the
structure cost from its gross P&L.

## 4. Validation framework (to be built after core backtester)

### 4.1 Walk‑forward cross‑validation

- Split the full historical period into multiple folds, each with a training window and a subsequent validation window.
- Use a `FoldGenerator` that:
  - Takes start_date, end_date, train_length (e.g., 2 years), validation_length (e.g., 6 months), step_size (e.g., 6 months), purge_length (equal to the maximum lookback window used by the strategy, e.g., 50 days), embargo_length (1 day to simulate realistic execution delay).
  - Yields (train_start, train_end, val_start, val_end) for each fold.
- Purging: Ensure that no data from the validation period leaks into the training set via lookback. So train_end must be at least `purge_length` before val_start.
- Embargo: Add a gap of `embargo_length` after train_end before val_start to avoid trading on information that wasn’t available.

- **Burn‑in period (optional future extension):**  
  When open positions are carried from the training window into the validation window, the first few days of validation may be distorted by legacy trades that were entered on training data. A `burn_in_days` parameter discards the P&L from the earliest part of the validation window, allowing those legacy positions to be closed by their own exit signals (or to roll off naturally) while new OOS‑driven positions are established.  
  - For **scaling‑in strategies**, the burn‑in lets the portfolio reach its intended size.
  - For **signal‑in/signal‑out strategies**, the burn‑in flushes out positions that originated on training data, leaving a clean state where all open trades reflect OOS decisions.
  Implementation is runner‑level only; the `Backtester` already supports initialisation from a pre‑existing state (see Section 3.9).

- **Combinatorial Purged Cross‑Validation (CPCV) – future extension:**  
  - For each test window, the `FoldGenerator` can produce multiple training windows of different lengths (e.g., 2, 3, and 4 years) that all end at the test start date. Running the backtester on each combination yields an **ensemble of out‑of‑sample paths** for the same test period.  
  - Aggregating these paths provides a **distribution of performance metrics** (Sharpe, maximum drawdown, etc.), which is especially valuable for non‑smooth statistics like max drawdown. This enables risk‑management insights such as worst‑case and median drawdown without introducing additional overfitting bias.  
  - Because the `Backtester` is fully parameterised and the `FoldGenerator` can trivially vary training‑window lengths, CPCV requires no changes to any core component—it is purely an extension of the walk‑forward runner.

### 4.2 Nested parameter selection (within each training window)

- **Rule‑based strategies** (e.g., SMA crossover): parameters are fixed thresholds that do not change based on the data. For each fold, the backtester is run on the full training window with each parameter combination, and the combination that yields the highest value of the selected performance metric (typically Sharpe) **on that same training window** is selected. Then the strategy is tested on the validation window. No inner train/validation split is needed.
- **Model‑based strategies** (e.g., machine learning models): parameters include both hyper‑parameters and learned coefficients that depend on the training data. To prevent selection bias, the training window is further split into **sub‑training** (e.g., first 80%) and **sub‑validation** (last 20%).
  - For each parameter combination, the model is fitted on the sub‑training set and then evaluated on the sub‑validation set using the selected performance metric.
  - The parameter combination with the highest sub‑validation metric value is selected.
  - The selected model is retrained on the full training window (sub‑training + sub‑validation) and then evaluated on the true validation window.
- In both cases, the backtester is run on the training window first to **warm up the signal** (so that any necessary lookback state is available) before continuing into the validation period. This ensures seamless transition and prevents look‑ahead.
- After all folds are complete, the out‑of‑sample `trade_history` lists from each validation window are concatenated into a single list and passed to the `Summary` module to produce the aggregated OOS net P&L series.

### 4.3 Multiple testing correction across strategies

- Over time, we will test many distinct strategies (different asset classes, signal ideas).
- Each strategy will produce an **aggregated out‑of‑sample `trade_history`** (the concatenated list of `Trade` objects from all walk‑forward folds). This raw trade list is the durable output; all derived series are produced from it.
- To decide if the best‑performing strategy is genuine, we use the **Deflated Sharpe Ratio (DSR)** (or other multiple‑testing corrections that account for strategy correlations).
- **Strategy Graveyard:** maintain a log per independent trading universe (e.g., “US Equities”, “FX”). Each entry contains:
  - **Concatenated OOS `trade_history`:** the raw list of `Trade` objects from the out‑of‑sample windows of the walk‑forward. This is serialized to disk and is the durable record of what the strategy traded.
  - **Reproducibility configuration:** a complete description of the environment used to produce the `trade_history`, sufficient to instantiate a functionally identical backtester for extension runs. This includes:
    - The signal definition (type and parameters).
    - The `pricer_map` and `asset_class_configs` used.
    - The `DataFeed` and typed data‑provider configurations, including:
      - Data source(s) (e.g., `'bloomberg'`, `'refinitiv'`, `'csv'`).
      - Observation time (e.g., `'ny_close'`).
      - **Point‑in‑time (PIT) vintage** – the specific vintage date of the data used (e.g., `'2024-06-15'`). If PIT data was not available and the final revised series was used as a proxy, this is explicitly recorded as `"final_revised"`, and the resulting look‑ahead bias is accepted for extension comparisons.
    - The `CostModel` definition (or the exact cost parameters, so the same net P&L can be reproduced).
    - Any random seeds or other non‑signal state necessary for deterministic replay.
    Signal internal state (e.g., a moving average window, an “in‑position” flag) is **not** serialized separately; it is reconstructed by the signal from the initial `PositionBook` and market data at the start of the extension run.
  - **Optional CPCV `trade_history` set:** if Combinatorial Purged Cross‑Validation was performed, the additional OOS trade histories from alternative training‑window lengths are also stored. CPCV paths cannot be generated later without re‑running the backtest with different training windows, so they must be saved at the time of the CPCV run. They are not required for DSR and may be discarded when no longer needed for risk analysis.
  - **Classification metadata:**
    - Strategy name, parameters, tags, date tested.
    - `asset_class` / `universe` label (e.g., `'US Equities'`, `'FX'`). For a multi‑asset strategy, this is a list.
    - `underlyings`: list of tickers or identifiers traded by the strategy. If the list contains more than one entry, the strategy is a basket.
    - `is_integrated`: boolean indicating whether the strategy’s legs are economically inseparable (e.g., a pair trade). If `True`, the combined OOS P&L is the atomic unit for DSR testing and must not be decomposed.
  - No pre‑computed performance metrics (Sharpe, drawdown, per‑underlying series) are stored in the graveyard. All of these are produced on demand by the `Summary` from the saved `trade_history` (or CPCV trade histories, if available).

- **Basket vs. single‑ticker strategies:**  
  - A strategy that trades a single instrument (e.g., TSLA) is assigned to the graveyard of its underlying’s asset class.
  - A strategy that applies the **same independent signal** to multiple underlyings (e.g., a timing signal that triggers separately on HSI and TPX) may be decomposed: each underlying’s OOS P&L contribution can be tested against the corresponding single‑asset graveyard.
  - A strategy whose legs are **economically inseparable** (e.g., a pair trade that longs TPX and shorts HSI; a call‑spread structure) must be treated as a single, atomic unit. Its combined OOS P&L is tested against a graveyard that reflects the strategy’s integrated nature (e.g., a “multi‑asset integrated” graveyard, or a dedicated “pair trades” graveyard). **It must not be decomposed**—the short leg may be designed to lose money, and testing it in isolation would produce meaningless statistics.
  The classification metadata includes an `is_integrated` flag to control whether per‑underlying decomposition is permitted.

- **DSR budgeting across asset classes:**  
  Each independent trading universe (e.g., “US Equities”, “FX”) maintains its own graveyard of stored `trade_history` records. When the DSR is computed for a graveyard, the required OOS net P&L series are produced **dynamically** by the `Summary` from the saved `trade_history` (and reproducibility configuration) of every strategy that belongs to that universe.  
  For a strategy that trades only US equities, its full OOS series is included directly. For a multi‑asset strategy with independent legs, the `Summary` can filter its stored `trade_history` by underlying or tag to extract the contribution to a specific asset class (e.g., the equity portion for the US Equities graveyard, the FX portion for the FX graveyard). This extraction is done on‑the‑fly; no pre‑computed per‑underlying series need to be stored.  
  The DSR then uses the correlation matrix of the assembled series to estimate the distribution of the maximum Sharpe, automatically penalising strategies that are highly correlated. Integrated strategies (e.g., pair trades) are **not** decomposed; their combined OOS series is tested as a single unit in the appropriate multi‑asset graveyard.

- **Risk‑management use of CPCV drawdowns:**  
  The pre‑deployment CPCV analysis produces a distribution of historical drawdowns (worst‑case, median, 95th‑percentile, etc.) across varied training windows. These metrics can be stored in the graveyard as a static reference. During live trading, if the actual drawdown approaches or exceeds, say, 80% of the historical worst‑case drawdown, it serves as an early warning that the strategy may be degrading.  
  **Contrast with in‑sample drawdown:** This is fundamentally different from the common but statistically invalid practice of filtering strategies by their *in‑sample* drawdown, which is always optimistic because it is measured on the same data used for optimisation. CPCV drawdowns are computed on truly unseen out‑of‑sample paths, making them honest estimates of the strategy’s real‑world risk.

- To keep all return series aligned to the same date range, the OOS `trade_history` of **every strategy in the graveyard is re‑extended up to the current date** whenever a new strategy is added. Using the stored **reproducibility configuration**, a backtester is instantiated with the same signal, pricers, data providers, and cost model as the original run, and the walk‑forward is continued over the new out‑of‑sample period. The `Summary` then produces the aligned net P&L series from the extended trade lists, and the full set is used to compute the DSR (or other correlation‑adjusted statistics).
- DSR threshold: if DSR > 0.95, consider the strategy significant. If not, do not trade it.
- Reset the graveyard only when moving to a completely independent asset class with no overlap in return history.
- In Phase 3, the graveyard will be a simple file‑based log (JSON/Parquet). In later phases, it will migrate to a **SQL database** for efficient storage and querying of many strategies.

### 4.4 Randomisation tests for skill (future extension)

- **Trade‑date randomisation test (placebo test) – timing strategies:**  
  For strategies whose edge lies in *when* to enter and exit a given instrument, a placebo test checks whether the performance is simply due to being exposed to the underlying’s beta over the strategy’s typical holding periods.
  - Extract the realised trades (entry date, exit date, holding period, P&L) from the OOS `trade_history`.
  - Randomly reassign each trade’s entry date within the OOS timeline, preserving the holding period and any overlap restrictions.
  - A dedicated **signal‑generator module** (built in Phase 2+) translates the reshuffled dates into a `TargetTrade` sequence and feeds the `Backtester`. For each of many simulations (e.g., 1,000), the `Summary` computes the chosen performance metric (typically Sharpe).
  - Compare the actual strategy’s metric to the resulting null distribution. A significantly higher actual metric indicates genuine timing skill beyond random entry.

- **Cross‑sectional bootstrap test (random asset selection) – ticker‑picking strategies:**  
  For strategies that periodically select a subset of instruments from a universe (e.g., monthly long/short baskets based on a factor), the corresponding test randomises *which* tickers are chosen, while preserving the selection frequency and position‑sizing rules.
  - From the OOS `trade_history`, identify every rebalancing date and the set of tickers that were actually selected.
  - For each simulation, at each rebalancing date, randomly draw the same number of tickers from the universe that was available at that time.
  - The same **signal‑generator module** translates the randomised selections into `TargetTrade` orders, the `Backtester` runs, and the `Summary` produces the metric to build the null distribution.
  - If the actual strategy’s Sharpe lies in the upper tail of the distribution (e.g., above the 95th percentile), the strategy demonstrates genuine selection alpha beyond what random stock‑picking would achieve.

Both tests are purely runner‑level: they use the existing `Backtester`, `Summary`, and trade data. The only new component is a **dummy‑signal generator** that converts permuted trade schedules or randomised tickers into `TargetTrade` orders—a thin, reusable module planned for Phase 2+.

### 4.5 Deployment

- Once a strategy passes DSR (and, where applicable, the appropriate randomisation test), we deploy it with parameters re‑estimated on all available data (the entire historical dataset, using the same nested selection procedure). This provides the best estimate of parameters for live trading.
- Live performance should be monitored by running the backtester in incremental mode (see Section 3.9, “Future extension – incremental backtesting”), producing a theoretical P&L each day that can be compared against actual broker‑filled trades to track slippage and strategy drift.
- The incremental theoretical P&L produced by the backtester each day is the **cleanest measure of the strategy’s ongoing performance**. Unlike actual realised P&L, which can be affected by fluctuating AUM, capital allocations, and execution timing, the theoretical OOS series reflects exactly what the strategy’s logic would produce under ideal, unconfounded conditions. This makes it the primary diagnostic for detecting strategy drift or degradation, independent of operational factors.
- Periodic refitting (e.g., monthly) follows the same walk‑forward logic, extending the training window as new data arrives.

## 5. Implementation plan (Phases)

### Phase 1: Core skeleton (minimal end‑to‑end)
Build the following in order, each tested before moving on:

1. **Contract & LegState** – `Contract` is a frozen dataclass for
   static instrument identity; `LegState` is a mutable dataclass holding
   `params`, P&L lists (`daily_total_pnl`, `current_price`,
   `current_size`, `entry_price`), risk measures, and `pricing_inputs`.
2. **DataFeed and CsvBackend** – the `DataFeed` class with `get_value()` and `get_series()` methods, and a `CsvBackend` that reads a CSV of daily adjusted close prices. Also includes a thin `EquityPriceProvider` that wraps the `DataFeed` and exposes `get_price(ticker, date)`. The backtester and pricers depend only on the `DataFeed` interface; the backend is swappable.
3. **EquityPricer** – implements `price()`, `risk_measures()` (empty for equities), `resolve_instrument()` (pass‑through for equities), and `pricing_inputs()` (returns an empty dict).
4. **StrategyStructure** – a standalone class with `legs` (list of `LegState`, always one leg in Phase 1) and lifecycle methods `open(date)`, `unwind(date, fraction=1.0)`. *(Phase-1 as-built text, superseded: sizes now change only through `apply_deltas` — see §3.2.)* Roll is not a lifecycle method; when it lands (planned) it is a synthesis rule — see §3.8. Building this as a real class from day one avoids any refactoring of `Trade`, the backtester, or signals when multi‑leg support is added later.
5. **Trade** – with `active_structures` / `structure_history`, lifecycle methods (`add_structure`, `unwind_structure`), and tags. *(Phase-1 as-built text, superseded: `unwind_structure` is now `apply_deltas` — see §3.3.)* In Phase 1 every trade contains exactly one structure with one leg. Roll is not a `Trade` lifecycle method either — see §3.8.
6. **CostModel** – `CostModel` with `EquityCostCalculator` that charges a constant bps fee on notional, applied at each structure event. Returns a dictionary of **per‑leg daily cost series** (in the leg’s local currency), matching the `Summary`’s expected interface (Section 3.13).
7. **BaseSignal** and **SMACrossoverSignal** – signal returns `TargetTrade` dictionaries with `NEW` / `UNWIND` actions; one‑day lag handled internally. *(Phase‑1 as-built text, superseded in Task 5a — see Phase 2 above: signals now return `ActionGroup`s and the `DataView` handles the lag. Left as the historical Phase‑1 record.)*
8. **Backtester** – full daily loop with P&L computation, instrument resolution, data‑availability checks, and order execution (`NEW` and `UNWIND`). Roll is not an action type; when it lands (planned) it is a synthesis rule — see §3.8. *(Phase‑1 as-built text; the data‑availability check later moved into the execution seam — see Phase 2.)*
9. **Summary** – accepts `SummarySpec`, produces standard reports (equity curve, trade summary, metrics, hit ratio, drawdown table), and calls `CostModel.compute_costs()`.
10. **Example script** – `examples/sma_crossover_example.py` that:
    - Loads a CSV of SPY daily data (date, close) from a local file.
    - Creates a `DataFeed` with a `CsvBackend`, an `EquityPriceProvider`, `EquityPricer`, a `CostModel` with `EquityCostCalculator`, `SMACrossoverSignal`, `Backtester`, and `Summary`.
    - Runs the backtest from 2020-01-01 to 2022-12-31.
    - Prints the equity curve and standard metrics.
11. **Unit tests** – for Contract/LegState, MarketData, Trade, and CostModel using pytest. StrategyStructure tests are covered by Trade tests until it becomes a standalone class.

### Phase 2: Validation

**Order pipeline (Task 5) — as built and split across three steps.**
1. **Task 5a (done; schema restructured since):** the signal action-group interface (`BaseSignal.generate_action_groups`), the T-1-clamped `DataView`, the append-only `ActionGroupLog` with the `action_group_id -> action_ids` chain, the T-1 position book, and the pass-through **conversion** stage (`action_group_to_order_group` materializes `Order` objects). Breaking: `generate_signals` and the `requires_*` flags are gone; signals return `list[ActionGroup]`.  (Originating names: `Intent`/`LegIntent`/`StructureIntent`/`WorkingSet`/`IntentLog`/`intent_to_target_trade`; see the Action schema §3.7.)
2. **Task 5b-1 (done):** the **execution seam** (`ExecutionBackend` / `SimulatedExecution` — the backtest/live parity boundary), the write-once **execution log** + `fill_id`, the execution-side cost-exposure writer (`write_cost_exposures`), and trade↔execution linkage. The data-availability pre-check collapses into `SimulatedExecution` blocking; a blocked group has `order_outcomes == (BLOCKED,)` and an execution-log `blocked(DATA_MISSING)`.  `SimulatedExecution` is all-or-nothing by as-built design (no partial fills; live partial-fill handling deferred).
3. **Task 5b-2 (superseded by Phase C):** the order-side validation stage was
   **removed**.  Calendar gating moved into the signal
   (`BaseSignal.is_tradable`), the engine gained no rejection path, and the
   action-layer disposition taxonomy was deleted.
   **Removed** in Batch A: `Contract.trading_calendar_code` and
   `Contract.settlement_calendar_codes` (never read after Phase C, never
   populated; calendars are reference data, §3.5).  The deferred
   replacement-lineage readd is registered against the **scaling rule**, its
   only consumer.

**CalendarProvider (Task 4, done):** CSV holiday files, union logic, and the per-code primitives (`trading_days`, `is_valid_day`, `next_valid_day`, `prev_valid_day`). `calendar_ticker` replaced by a required `BacktestConfig.calendar_provider` plus `simulation_calendar_codes`.

**Validation pipeline (Tasks 6-8).**
4. Implement `FoldGenerator` with purge/embargo.
5. Implement nested parameter selection: walk‑forward loop that, per fold, does grid search using a sub‑training/sub‑validation split within the train window, then evaluates best params on validation.
6. Extend Summary to aggregate out‑of‑sample trades across folds.

### Phase 3: Statistical rigor
1. Implement Deflated Sharpe Ratio calculation.
2. Build a simple Strategy Graveyard (JSON file).
3. Add a top‑level script that compares multiple strategies and reports DSR.

## 6. Technology stack

- Python 3.12
- pandas, numpy, matplotlib, pyyaml, pytest
- All code will be written in a modular, docstring‑documented style.

## 7. Important conventions

- **Signal lag:** Signal output is always based on data up to T‑1, and orders are executed at T close. A signal no longer handles the lag itself: the per-loop-day `DataView` (§3.7) structurally clamps it to `T-1` (`get_price` raises beyond the cutoff, `get_series` end-clamps), and the backtester never delays orders.
- **Vintage rule (T informs what happened, never what we decided):** The **decision side** reads only `≤ T-1` plus advance-known data — signals see the T-1 `DataView`, and the tradability gate reads reference data (the instrument reference row's tradable calendar) without pricing at T. The **execution side** owns `T`: it completes each contract, reads the loop day's prices, and owns the availability predicate (§3.9). **Conversion sits between them:** it *may know* `trade_date=T` for calendar and settlement arithmetic (a `1M` tenor rolls from the trade date), but it *may not read T-live market data*. Any decision-vintage read at conversion (e.g. PIT reference data) takes an explicit `as_of` (T-1) parameter rather than reusing the trade date, so look-ahead cannot hide behind the anchor. The rule bounds *decisions* by information that was actually available at decision time; T may be used to record what subsequently happened, but never to inform the decision itself.
- **Transaction costs:** Cost events are recorded on `StrategyStructure` objects at every lifecycle event (open, partial add, partial unwind, roll, full close). The `CostModel` converts those events into a daily cost series during the summary phase. Gross and net P&L are always separate.
- **Contract parameters:** All instrument‑specific fields beyond `ticker`, `asset_class`, `multiplier`, `currency`, and `tags` are stored in the `params` dictionary. The backtester never inspects `params`; only the pricer does.
- **Instrument resolution:** The leg dictionary built from a `ContractSpec` may omit instrument‑specific parameters (e.g., strike, maturity). The pricer’s `resolve_instrument()` resolves the resolvable fields at conversion (`trade_date=T`, §3.6); T‑live terms (e.g. `strike`) are filled in at execution by `complete_contract()`.
- **Id ownership:** An id lives on the object it names, never in a parallel
  array — an `Action` carries its own `action_id`, so
  `ActionGroupRecord.action_ids` is a *derived* view and `actions[i]` cannot
  drift from its id.  A log entry does one of two jobs: when it **adds** facts
  of its own (`outcome`, `per_action_fill_status`), it **embeds** its subject —
  `ActionGroupRecord` embeds its `ActionGroup`; when it adds **nothing**, it
  **is** that type and the log stores the object it was handed —
  `ExecutionGroupLog.append` stores the `ExecutionGroupRecord` and returns the
  same object.  Leaves carry no id: `OrderLeg` and `LegSpec` are addressed
  positionally.  A new field on an existing schema goes **last**, so positional
  construction keeps its meaning (`Action.action_id`).
- **P&L is always return‑centric:** The LegState stores daily P&L changes, not cumulative balances. Cumulative P&L, realized/unrealized splits, and other derived metrics are computed on‑the‑fly by the Summary.
- **Cost and FX are post‑processing:** The backtester never computes costs or converts currencies. Both are handled externally by the `CostModel` and the Summary (or the user), allowing assumptions to be changed without re‑running the simulation.
- **Missing data:** Data providers forward‑fill short gaps (≤ configurable limit). For longer gaps, the pricer returns `None`, the backtester records `NaN` in the leg’s P&L, but `current_price` is not updated, preserving cumulative P&L integrity.
- **T‑1 greeks for P&L attribution:** Greeks‑based P&L decomposition always uses T‑1 greeks to avoid look‑ahead bias.
- **No pre‑defined instrument universe:** The backtester does not know which instruments will be traded ahead of time. Instruments are created dynamically by the signal.
- **No partial adds for scaling in:** Strategy‑driven scaling in/out uses multiple whole structures. Partial adds and unwinds are reserved for risk‑management adjustments (e.g., delta hedging).
- **Tags are analytical, not operational:** Tags on trades, structures, and instruments are for post‑backtest filtering and grouping. They are never used by the backtester or cost model to make execution decisions.
- **Prices (Phase 1):** All prices are assumed to be dividend‑adjusted close prices, with splits and dividends already handled in the CSV. This simplification will be revisited if the framework later incorporates margin modelling, intraday execution, or cash‑flow‑aware testing. Date formats are always `YYYY-MM-DD`.
- **Data access boundaries:** The `DataFeed` is for market data only. Validation, execution, and operational data are accessed through their own dedicated interfaces, even when they share the same physical database.
- **Margin and cash flow (Phase 1 scope):** Margin calculations, funding costs, borrow fees, and cash‑flow modelling are not part of the core research framework. They belong to the **Risk & Margin** pillar described in Section 9.

## 8. Data Infrastructure Evolution

### 8.1 The DataFeed Abstraction (current state and future)

The framework uses a **DataFeed** class from Phase 1—a single, concrete class that sits between the research engine and any physical storage. Internally, it delegates to a swappable, **raw** **backend** object. The initial backend is a `CsvBackend` that reads daily adjusted close prices from CSV files. **The backend is raw; `DataFeed` is calendar-clean.** The backend returns stored rows and reference metadata verbatim; `DataFeed` fetches raw rows, applies the series' data calendar, and returns the masked, reindexed series.
```python
class DataFeed:
    def __init__(self, backend):
        self._backend = backend

    def get_value(self, dataset: str, date: str, ticker: str = None, **params) -> float:
        # guards -> get_series_calendar -> calendar check (unless "all")
        # -> get_raw_series -> None/float
        ...

    def get_series(self, dataset: str, start: str | None, end: str | None, ticker: str = None, **params) -> pd.Series:
        # guards -> get_series_calendar -> get_raw_series
        # -> anchor one-sided bounds -> generate valid days -> raw.reindex(...)
        ...

    def get_latest_observation(self, dataset: str, cutoff: str, ticker: str | None, **params) -> tuple[float | None, str | None]:
        # guards -> get_series_calendar -> get_raw_series
        # -> sort only if unsorted -> searchsorted(cutoff, "right")
        # -> backward walk skipping calendar-invalid days and NaN
        ...

    def get_holiday_dates(self, code: str) -> frozenset[str]:
        return self._backend.get_holiday_dates(code)

    def get_series_calendar(self, ticker: str) -> str:
        return self._backend.get_series_calendar(ticker)

    def get_instrument_metadata(self, ticker: str) -> dict:
        return self._backend.get_instrument_metadata(ticker)
```
**Key features:**
- `dataset` is a logical name (e.g., `eod_prices`, `spx_vol_surface`, `trump_likes_24h`).
- The backend protocol requires `get_raw_series`, `get_holiday_dates`, **and** the two reference‑data methods `get_series_calendar` / `get_instrument_metadata`; any object implementing those can serve as a backend. `get_value` / `get_series` / `get_latest_observation` are **not** backend methods — they are the calendar-clean public contract implemented by `DataFeed`.
- `get_holiday_dates(code)` returns the full holiday set for a calendar code as an immutable `frozenset[str]` of `YYYY-MM-DD` dates. It is a **dedicated contract method rather than an overload of `get_series(dataset="holidays", ticker=code)`**: overloading `ticker` would make that parameter mean "instrument" in one dataset and "calendar code" in another, and the set‑return shape does not match `get_series`'s `pd.Series`‑return shape — a caller could not tell which it was getting without knowing the dataset. The overload alternative was considered and rejected.
- **The contract asymmetry is deliberate.** `get_holiday_dates` **raises** `FileNotFoundError` for an unknown code, because calendar codes are configuration identifiers — a typo is an operator error, not a data condition. Likewise `get_value` / `get_series` now **raise** `FileNotFoundError` for a ticker with no `series_meta.csv` row: the series calendar is reference data, and an unmapped ticker is a configuration error, not a missing price. A *mapped* ticker whose CSV is missing still degrades gracefully (`None` / empty series) into the NaN mechanics (§3.4, §3.9).
- **The backend is raw; `DataFeed` is calendar‑clean.** `CsvBackend.get_raw_series` returns every stored row verbatim (no masking, no reindexing). `DataFeed.get_value` masks a calendar‑invalid day (returns `None` even when raw has a row) and `DataFeed.get_series` reindexes to the calendar‑valid days in range (`NaN` where no observation). Keeping orchestration in the feed is what lets a future `SqlBackend` stay a dumb storage adapter without duplicating calendar logic. `"all"` short‑circuits in‑code (24/7, no file); `WEEKDAY` is a committed file‑backed business‑day placeholder (§3.5).
- **Point lookups do not build the dense series.** `get_latest_observation(dataset, cutoff, ticker)` returns `(price, date)` for the most recent actual observation at or before `cutoff`, walking the raw rows backwards under the same calendar masking as `get_series`. It exists because the sizing path (`reference_price` / `reference_price_date` / `get_price(as_of=None)`) needs one observation, not a 6,000‑row `pd.date_range` + `reindex`; `get_series` remains the dense contract for windowed reads. Duplicate dates: the walk returns the later row rather than raising as `reindex` would — a deliberate robustness choice, documented on the method.
- `start=None` / `end=None` in `get_series` requests the series anchored to the raw index's own start / end; both `None` returns the full calendar‑valid series. One‑sided bounds are supported (never raised).
- The `DataFeed` is the **only** piece of code that knows whether data lives in a CSV, a SQLite database, a PostgreSQL cluster, or a Bloomberg session.
- It can be configured to select between multiple sources (`source='bloomberg'` vs `'refinitiv'`) and observation times (`observation_time='ny_close'`), enabling point‑in‑time backtests and vendor‑robustness checks.
- New methods (e.g., for point‑in‑time data) can be added to the `DataFeed` class without affecting existing consumers.
- **Calendar data via the same contract:** `get_holiday_dates` is the third dataset‑shaped method, which keeps §8.4's "served from the CSV phase onward" true and means the SQL migration replaces one backend rather than two storage paths.
- **Reference data via the same contract.** `get_series_calendar(ticker)` returns the series' data calendar code and `get_instrument_metadata(class_ticker)` returns `{underlying, asset_class, instrument, currency, multiplier, tradable_calendar}` (the `ClassTicker` is the lookup key and is not included). Both read reference CSVs at the backend base dir — `series_meta.csv` (`ticker,calendar`) and `instruments.csv` (`class_ticker,underlying,asset_class,instrument,currency,multiplier,tradable_calendar`) — cached once per backend instance, with class-ticker uniqueness asserted at load. Both **raise** `FileNotFoundError` for a missing row: reference data is a configuration identifier, not a ticker to degrade on. Example rows live under `market_data/` and test fixtures under `tests/test_data/`.

In Phase 2, an `SqlBackend` will be written, and the system will switch from CSV to SQL by changing a single constructor argument—no backtester, pricer, or signal code will change.

### 8.2 Typed Market Data Providers, Signals, and Multi‑Source Data

**Typed providers for pricers:**
Complex instruments need more than raw numbers—they need volatility surface interpolation, rate curve bootstrapping, forward curve construction, etc. These tasks are handled by typed providers that wrap the `DataFeed`.

| Provider Interface       | Purpose                                      | Example Usage                              |
|--------------------------|----------------------------------------------|--------------------------------------------|
| `EquityPriceProvider`    | Underlying asset prices (equities, ETFs)     | `get_price(ticker, date)`                  |
| `RateCurveProvider`      | Interest rate curves (single‑ or multi‑curve)| `get_discount_factor(ccy, date, tenor)`    |
| `VolSurfaceProvider`     | Volatility surfaces (equity, FX)             | `get_atm_vol(ticker, date, tenor)`         |
| `ForwardCurveProvider`   | Forward curves (equity dividends, FX points) | `get_forward(ticker, date, expiry)`        |
| `CorporateActionProvider`| Splits, dividends, symbol changes            | `get_ex_dividend_date(ticker, date)`       |

Each typed provider uses the `DataFeed` internally to fetch raw market quotes, then applies its specific financial model. Pricers are initialised with exactly the providers they need:
```python
option_pricer = EquityOptionPricer(vol_provider, rate_provider, equity_price_provider, dividend_provider)
```
*(The `dividend_provider` is a placeholder for a future dividend‑yield or projected‑dividend data provider; it is not required for Phase 1.)*

**Shared instances & caching:**
Typed providers are intended to be shared across all pricers. They may maintain internal caches keyed by date and instrument, so that repeated requests return instantly. During walk‑forward validation, a single set of provider instances is reused across all folds.

**Inheritance for similar providers:**
Where multiple asset classes share fundamentally similar data types (e.g., volatility surfaces for equities and FX), a single abstract base class (`VolSurfaceProvider`) provides common interpolation, caching, and interface logic. Concrete subclasses specialise only the data‑parsing and quote‑conversion steps.

**File organisation:**
The abstract base class lives in its own module (e.g., `vol_surface_provider.py`). Each concrete provider is in a separate file, keeping implementations independent, easy to test, and following the one‑provider‑per‑file convention.

**Signals and alternative data:**
Signals may require data that does not fit into standard market‑data categories—sentiment indicators, macro statistics, alternative data. They access this data directly through the `DataFeed`, without going through typed providers:
```python
likes = data_feed.get_value("trump_likes_24h", date="2026-06-01")
```
This gives signals maximum flexibility while still insulating them from storage mechanics.

**Multi‑source data and observation times:**
When the `SQLDataFeed` is in use, the database schema allows multiple records for the same instrument, date, and dataset, differentiated by:
- `source` (e.g., `'bloomberg'`, `'refinitiv'`) – the vendor or data origin.
- `observation_time` (e.g., `'asia_close'`, `'ny_close'`) – the specific cut at which the data was observed.

The `DataFeed` is configured with a default source and preferred observation time. For robustness testing, the entire backtest can be re‑run with a different configuration without code changes:
```yaml
data_feed:
  type: sql
  source: bloomberg           # default vendor
  observation_time: ny_close  # use New York close prices
```
```bash
python run_backtest.py --config data_feed.source=refinitiv
```
```bash
python run_backtest.py --config data_feed.observation_time=asia_close
```
### 8.3 Scope of the DataFeed (market data only)

The `DataFeed` interface is dedicated to **market and alternative data** consumed by the research engine—prices, volatility surfaces, rate curves, fundamentals, and any other inputs required for signal generation and instrument pricing.

Other data types in the platform have their own dedicated interfaces and storage, even if they eventually reside in the same SQL database:

| Data type | Examples | Interface / storage |
|-----------|----------|---------------------|
| **Market data** | Prices, vol surfaces, rate curves, alternative data | `DataFeed` (this section) |
| **Validation data** | Strategy graveyard, CPCV results, reproducibility configurations | `GraveyardStore` (see Section 4.3) |
| **Execution data** | OMS orders, fills, slippage reports | Execution pillar (see Section 9) – consumed via the research engine's synthesis/execution seam (whose internal order representation is the legacy `TargetTrade` dict) |
| **Operational data** | Risk limits, margin calls, cash balances | Risk & Margin pillar (see Section 9) |

This separation ensures that the research engine never depends on the schemas of other pillars. Adding a new execution report or a new graveyard metric requires no changes to the `DataFeed`, the pricers, or the backtester.

### 8.4 Migration Path (Phases)

- **Phase 1 (current):** The `DataFeed` class and a `CsvBackend` are implemented, providing market data from CSV files. A thin `EquityPriceProvider` wraps the `DataFeed`. No `MarketData` class exists; the abstraction is real from day one.

- **Phase 2 (SQL integration):**  
  A separate ETL (Extract‑Transform‑Load) pipeline is built to pull, clean, and store data in a SQL database. The database schema supports `source` and `observation_time` columns from the start.  
  A `SQLDataFeed` is implemented, fulfilling all the same dataset names as the CSV version. The `CSVDataFeed` is swapped out for the `SQLDataFeed` via configuration—the entire research framework remains untouched.  
  - **Calendar system:** Introduced the `CalendarProvider` (§3.5) — implemented, with holiday lists **served through the `DataFeed` contract** (`get_holiday_dates`) from the CSV phase onward: `CsvBackend` reads `market_data/holidays/{CODE}.csv` and an `SqlBackend` will serve the same method from the `holiday_calendar` table without any provider change. The provider contributes union semantics for the simulation calendar and the per‑code `is_valid_day` primitives for execution checks. It replaces the temporary `calendar_ticker` with a required `BacktestConfig.calendar_provider`. Point‑in‑time holiday data will be added when the SQL data pipeline supports versioned calendars (an additive `as_of` parameter on the same method). This is the §3.4 decision in practice: the SQL migration swaps one backend, so prices and holiday dates move together instead of through two swap points and cannot skew versions; §3.4 also records the sanctioned future split and its triggers.
  **Holiday calendars** (per currency, exchange, or instrument) are stored in the database and made available through the `DataFeed`. These serve two purposes:
    - **Pricing input:** required for computing cash‑flow schedules (swaps), converting tenors to absolute maturity dates (forwards, options), and determining settlement dates. The Pricer’s `resolve_instrument` method (Section 3.6) consumes these calendars.
    - **Liquidity masking:** for OTC instruments where data may exist on local holidays but liquidity is questionable, the `DataFeed` can use a holiday calendar to treat those dates as having no valid data, even if raw quotes exist. This ensures that pricing and P&L are only computed on days with genuine market liquidity.

- **Phase 3 (typed providers for complex instruments):**  
  As options, futures, or FX instruments are added, the corresponding typed providers (`VolSurfaceProvider`, `RateCurveProvider`, etc.) are implemented. They all consume the `DataFeed` internally, so they instantly work with both CSV (test) and SQL (production) backends.  
  This phase adds the ability to price complex derivatives, but the core simulation loop and validation pipeline do not change—new instruments are simply new pricer and data‑provider classes that plug into the existing interfaces.

- **Phase 4 (point‑in‑time data):**  
  For datasets that are revised over time (macro‑economic series, analyst forecasts, projected dividends, etc.), the SQL schema is extended to support **point‑in‑time (PIT) storage**. Each data point is stored with a `vintage_date` (the date on which the value became known), in addition to the `reference_date` (the date the value pertains to).  
  The `SQLDataFeed` is enhanced to serve PIT‑aware queries, allowing strategies to ask *“what was the GDP forecast for 2025‑Q1 as it was known on 2024‑12‑15?”* without introducing look‑ahead bias.  
  This is a significant data‑pipeline upgrade that must be completed before any strategy can use revised data honestly. When historical PIT data is unavailable, it may sometimes be necessary to use the final (fully revised) series as a proxy—but that introduces unknown look‑ahead bias, and Phase 4 exists to eliminate that situation wherever possible.

**Backward compatibility:** Every change described above is strictly additive. The backtester’s daily loop, the signal interface, the `Trade` class, and the entire validation pipeline never depend on how data is stored. They only interact with the `DataFeed` or typed provider interfaces. Strategies validated in Phase 1 will produce identical results in Phase 4, guaranteeing full reproducibility and trust.

### 8.5 Long‑term vision: standalone data platform

The data infrastructure described in this section is designed so that it can eventually be extracted into a separate, standalone data platform. The `DataFeed` interface and typed providers already form a clean API boundary. When the data layer grows to include automated ETL, multi‑vendor normalisation, point‑in‑time snapshots, and a dedicated database cluster, it will be maintained as its own project, independently of the research framework. The backtester, pricers, and signals will consume it through the same `DataFeed` interface, whether it lives locally or as a separate service.

## 9. Overall System Architecture

This research framework is one of four pillars that together form a complete systematic trading platform:

| Pillar | Purpose | Key interfaces |
|--------|---------|----------------|
| **Data** | Ingestion, cleaning, storage, and serving of market and alternative data. | Produces clean, timestamped, multi‑source data consumed by the `DataFeed`. |
| **Research** | Strategy simulation, validation, and analysis. *(This project.)* | Consumes cleaned data; produces `ActionGroup`s (the strategy layer's output), `PositionBook` snapshots (for risk), and `trade_history` (for analysis). The legacy `TargetTrade` order dict is internal to the research engine's synthesis/execution seam, not the strategy layer's boundary. |
| **Execution** | Order management, broker connectivity, and fill reconciliation. | Consumes the orders the research engine's synthesis/execution seam produces (internal `TargetTrade` dicts today); produces execution reports. |
| **Risk & Margin** | Real‑time risk monitoring, margin calculations, funding and cash‑flow modelling. | Consumes position, greek, and P&L data from the research engine and execution reports. |

Each pillar is designed to be built and maintained independently, communicating through stable, well‑defined interfaces. The research framework already implements the interfaces that the other pillars will consume, so those pillars can be developed later without any changes to the backtester or summary modules.

This section is a long‑term vision statement; none of the other pillars are required for Phase 1.

**OMS and trade lifecycle management**  
The same leg‑structure‑trade hierarchy used in the backtester carries through to production systems. In the Order Management System (OMS), a dedicated tab can display underlying‑level risks before execution, giving traders an immediate view of net exposures per ticker.

After execution, the order-assembly stages (see §3.8) produce any mechanical adjustments (rolls, hedge orders, scheduled unwinds, and other scheduled future events) which are fed to the trade lifecycle management application. In that application, the `lot_id` grouping is used to visually connect rolled structures together, so a trader can see the full history of a position across contract rolls.

This architectural continuity—from backtest to OMS to lifecycle monitoring—ensures that the same data structures and risk metrics are used consistently, reducing translation errors between research and production.

## 10. Portfolio Layer (Planned)

> **Status:** This section specifies the planned Portfolio Layer, a coordination layer that spans the Research, Risk, and Execution pillars. It is **forward‑looking and not part of the current Phase 1 or Phase 2 implementation**. It builds on the existing Backtester, Event Log, CostModel, Pricer, and Trade/Structure/Instrument classes.

> **Reconciliation with Task 5 (2026‑10‑04, revised 2026‑10‑23).** Task 5 has now realized the **order/execution primitives** this section composes: the action-group log (what a strategy wanted), the order-assembly stage (how an action group becomes an order), the execution seam (`ExecutionBackend`, the single decision point for an order's outcome), and the execution log (`ExecutionRecord`, the terminal outcome). The Portfolio Layer is the *multi-strategy composition* of those primitives: its `NettingEngine` merges N strategies' action-group/execution logs, its `RiskConstraint`/`PortfolioAllocator`/`StrategySizer` are the portfolio-level check/modify rules, and its `BaseExecutionHandler` is the live counterpart of the `ExecutionBackend` seam.

> **`strategy_id` is not a strategy-layer field.** A run has one signal, so every strategy-layer record would carry the same identifier, and a scoping API built on it would fail the moment two strategies ran in one loop. `strategy_id` is therefore re-added at the **§10 ingestion boundary**, where it has a real consumer: each saved `BacktestResult` came from one strategy, so at load time wrap it as `StrategyRun(strategy_id, result)` and tag `Trade` / `ExecutionRecord` if they are flattened. This is the single place strategy identity enters a multi-strategy composition. The §10 names (`BacktesterResult` / `BaseCostModel`) remain the forward-looking aliases for the current `BacktestResult` / `CostModel`.

> **Terminology mapping:** The Portfolio Layer specification below uses `BacktesterResult` and `BaseCostModel`; in the current codebase these correspond to `BacktestResult` and `BaseCostCalculator`/`CostModel`, respectively. When the Portfolio Layer is implemented, these names will be aligned with the existing code.

### 10.1 Core Design Principles

| ID | Principle | Rationale |
|---|---|---|
| P-1 | **Intent / Execution separation** | The strategy layer records *what it wants* (`StrategyPortfolioState`). The portfolio layer records *what actually happened* (`ActualPortfolioState`). The gap is captured in `ExecutionRecord`. |
| P-2 | **Post‑simulation computation** | All strategy backtests run independently first. The Portfolio Layer operates as a post‑processing step. Changing allocation rules, margin assumptions, or cost models **never requires re‑running any strategy backtest**. |
| P-3 | **No retroactive signal correction** | A strategy's T+1 signal is still generated against its "ideal‑world" state. When the portfolio layer rejects an order, the strategy's `StrategyPortfolioState` is **not** modified. The cost of portfolio constraints is quantified via `StrategyContribution.constraint_cost`. |
| P-4 | **Cost on net trades** | When multiple strategies trade the same instrument, transaction costs are computed on the **netted** trade, not on the sum of individual trades. |
| P-5 | **Signal / capital decoupling** | Strategy signals express target positions as **percentages only**. Absolute capital allocation is handled exclusively by the `PortfolioAllocator`. |

### 10.2 Two Parallel State Tracks

```
StrategyPortfolioState  (action groups)
  = "What I would hold if every signal were executed"
  = Raw output of the strategy backtester — never mutated
  = Produced by Backtester (Layer 2)

ActualPortfolioState  (execution)
  = "What the portfolio actually holds after risk constraints"
  = Produced by Portfolio Layer (Layer 4)
```

**The delta between the two = rejected / scaled orders = the cost of portfolio constraints.**

### 10.3 End‑to‑End Data Flow

```
┌──────────────────────────────────────────────────────────────────┐
│  Layer 2 — Strategy Layer  (parallel, mutually unaware)          │
│                                                                  │
│  Strategy 1 → Backtester → StrategyPortfolioState series         │
│                           → ActionGroupLog                       │
│  Strategy 2 → Backtester → StrategyPortfolioState series         │
│                           → ActionGroupLog                       │
│  …                                                               │
│  Strategy N → Backtester → StrategyPortfolioState series         │
│                           → ActionGroupLog                       │
└──────────────────────────────────────────────────────────────────┘
                         │
                         │  N state series + N event logs
                         ▼
┌──────────────────────────────────────────────────────────────────┐
│  Layer 4 — Portfolio Layer  (post‑processing, day‑by‑day)        │
│                                                                  │
│  Step 1  NettingEngine                                           │
│          Merge N event logs → net trade per (date, symbol)       │
│                                                                  │
│  Step 2  PortfolioAllocator                                      │
│          Total capital × allocation rules → per‑strategy capital │
│                                                                  │
│  Step 3  StrategySizer                                           │
│          Signal × allocated capital × sizing rules → target pos  │
│                                                                  │
│  Step 4  RiskConstraint                                          │
│          Validate net positions against limits → ExecutionRecord │
│                                                                  │
│  Step 5  BaseExecutionHandler.execute()                          │
│          Execute netted orders → Fill                            │
│                                                                  │
│  Step 6  PortfolioCostModel                                      │
│          Compute costs on netted trades                          │
│                                                                  │
│  Step 7  MarginCalculator + CashFlowTracker                      │
│          Compute margin requirements + cash flows                │
│                                                                  │
│  Outputs:                                                        │
│  ├── ActualPortfolioState series                                 │
│  ├── ExecutionRecord list                                        │
│  ├── NettedOrder list                                            │
│  ├── PortfolioCostResult                                         │
│  ├── MarginHistory time series                                   │
│  ├── CashFlowHistory time series                                 │
│  └── StrategyContribution list                                   │
└──────────────────────────────────────────────────────────────────┘
                         │
                         │  Converted to unified PerformanceData
                         ▼
┌──────────────────────────────────────────────────────────────────┐
│  Summary / Report / Validation  (shared, source‑agnostic)        │
│                                                                  │
│  Input: PerformanceData                                          │
│  ├── From single strategy  → SingleStrategyAdapter               │
│  └── From portfolio        → PortfolioAdapter                    │
│                                                                  │
│  Summary Engine    → metric computation                          │
│  Report Engine     → report generation                           │
│  Validation Engine → Purged WF / Deflated Sharpe                 │
│  (Validation supports two modes: SINGLE_STRATEGY / PORTFOLIO)    │
└──────────────────────────────────────────────────────────────────┘
```

### 10.4 Component Specifications

#### 10.4.1 NettingEngine

```python
class NettingEngine:
    """
    Merges event logs from N strategies into net trades
    grouped by (date, symbol).

    Problem solved:
      Strategy 1 buys SPX $1M, Strategy 2 sells SPX $0.8M
      → net trade = buy $0.2M (not $1.8M gross).
    """

    def net_orders(
        self,
        event_logs: dict[str, list[EventLogEntry]],
    ) -> list[NettedOrder]: ...


@dataclass(frozen=True)
class NettedOrder:
    timestamp: date
    symbol: str
    net_quantity: float
    net_direction: Direction          # BUY / SELL
    net_notional: float
    original_orders: tuple[OriginalOrder, ...]  # preserved for cost allocation
```

#### 10.4.2 PortfolioAllocator

```python
class BasePortfolioAllocator(ABC):
    """Decides how much capital each strategy receives.
    Fully decoupled from signal generation."""

    @abstractmethod
    def allocate(
        self,
        total_capital: float,
        strategy_signals: dict[str, StrategySignal],
        strategy_risk_profiles: dict[str, RiskProfile],
        allocation_rules: AllocationRuleSet,
    ) -> dict[str, float]:
        """Returns {strategy_id: allocated_capital}"""
        ...

# Built-in implementations
class EqualWeightAllocator(BasePortfolioAllocator): ...
class RiskParityAllocator(BasePortfolioAllocator): ...
class MaxSharpeAllocator(BasePortfolioAllocator): ...
```

#### 10.4.3 StrategySizer

```python
class BaseStrategySizer(ABC):
    """Within allocated capital, decides how much to actually deploy."""

    @abstractmethod
    def size(
        self,
        signal: StrategySignal,
        allocated_capital: float,
        market_data: MarketSnapshot,
        sizing_rules: SizingRuleSet,
    ) -> SizedPosition: ...

# Built-in implementations
class FullAllocationSizer(BaseStrategySizer): ...
class VolTargetSizer(BaseStrategySizer): ...
```

#### 10.4.4 RiskConstraint

```python
class BaseRiskConstraint(ABC):
    """Portfolio-level risk gate. Last checkpoint before execution."""

    @abstractmethod
    def check(
        self,
        sized_positions: list[SizedPosition],
        portfolio_state: ActualPortfolioState,
        margin_calculator: MarginCalculator,
        risk_limits: RiskLimitSet,
    ) -> RiskCheckResult:
        """
        Checks:
        - Margin requirement > available capital?
        - Single-name concentration > threshold?
        - Leverage > cap?
        - Sector / regional exposure > threshold?
        """
        ...


@dataclass(frozen=True)
class RiskCheckResult:
    passed: bool
    violations: tuple[RiskViolation, ...]
    adjusted_positions: list[SizedPosition] | None
```

#### 10.4.5 ExecutionRecord

```python
@dataclass(frozen=True)
class ExecutionRecord:
    """Bridges strategy intent and portfolio execution."""
    timestamp: date
    strategy_id: str
    signal: StrategySignal
    status: ExecutionStatus
    requested_quantity: float
    filled_quantity: float
    rejected_quantity: float
    rejection_reason: str | None


class ExecutionStatus(Enum):
    FILLED = "filled"
    PARTIALLY_FILLED = "partial"
    DECLINED = "declined"   # portfolio-layer gate outcome (planned); named
                            # "declined" to avoid confusion with the removed
                            # action-layer taxonomy
```

#### 10.4.6 BaseExecutionHandler

```python
class BaseExecutionHandler(ABC):
    """
    Unified execution interface.
    All upstream logic (netting, risk check, cost model) is identical
    for backtest and live. Only the handler implementation swaps.
    """

    @abstractmethod
    def execute(self, orders: list[NettedOrder]) -> list[Fill]: ...


class SimulatedExecutionHandler(BaseExecutionHandler):
    """Backtest: fills against historical prices + slippage model."""
    def __init__(self, market_data: DataFeed, slippage: SlippageModel): ...


class LiveExecutionHandler(BaseExecutionHandler):
    """Live: routes to broker / exchange API."""
    def __init__(self, broker_api: BrokerAPI): ...
```

#### 10.4.7 MarginCalculator

```python
class BaseMarginCalculator(ABC):
    """
    Standalone margin calculator. Lives in Portfolio Layer, NOT in Backtester.
    Margin is a portfolio-level concept: single-strategy margin is meaningless
    because it ignores cross-strategy hedging effects.
    """

    @abstractmethod
    def calculate_margin(
        self,
        portfolio_state: ActualPortfolioState,
        market_data: MarketSnapshot,
        margin_rules: MarginRuleSet,       # Reg T / Portfolio Margin / SPAN
        vol_estimator: VolatilityEstimator,
    ) -> MarginRequirement: ...


@dataclass(frozen=True)
class MarginRequirement:
    initial_margin: float
    maintenance_margin: float
    variation_margin: float
    margin_call_triggered: bool
```

#### 10.4.8 CashFlowTracker

```python
class BaseCashFlowTracker(ABC):
    """
    Cash flows are NOT produced by the Backtester.
    They are derived by the Pricer from holdings + contract terms.
    Portfolio Layer reads holdings, then calls Pricer.expected_cash_flows().
    """

    @abstractmethod
    def process(
        self,
        positions: dict[str, float],
        date: date,
        market_data: MarketSnapshot,
        pricer: BasePricer,
    ) -> CashFlowStatement: ...


@dataclass(frozen=True)
class CashFlowStatement:
    dividends_received: float
    coupon_payments: float
    swap_payments: float
    margin_settlements: float
    net_cash: float
```

#### 10.4.9 PortfolioCostModel

```python
class PortfolioCostModel:
    """
    Computes costs on netted trades, reusing the existing BaseCostModel.
    Input changes from raw EventLog to NettedOrder.

    Cost allocation options:
      A. Pro-rata by net contribution
      B. No allocation — deduct at portfolio level
      C. Discount each strategy by its offset ratio
    """

    def calculate_cost(
        self,
        netted_orders: list[NettedOrder],
        cost_model: BaseCostModel,
    ) -> PortfolioCostResult: ...
```

#### 10.4.10 StrategyContribution

```python
@dataclass(frozen=True)
class StrategyContribution:
    """Measures a strategy's real contribution within the portfolio."""
    strategy_id: str

    # Theoretical (standalone backtest)
    theoretical_sharpe: float
    theoretical_return: float

    # Actual (within portfolio)
    actual_sharpe: float
    actual_return: float

    # Execution statistics
    total_signals: int
    filled_signals: int
    rejected_signals: int
    fill_rate: float              # filled / total

    # Constraint impact
    constraint_cost: float        # return lost to portfolio constraints
```

### 10.5 Unified Performance Interface

```python
@dataclass(frozen=True)
class PerformanceData:
    """
    Unified performance data contract.
    Regardless of source (single strategy or portfolio),
    everything is converted to this format before entering
    Summary / Report / Validation.
    """
    returns: pd.Series
    equity_curve: pd.Series
    trades: tuple[Trade, ...]
    positions: pd.DataFrame
    benchmark: pd.Series | None
    metadata: dict[str, Any]


class SingleStrategyAdapter:
    def to_performance_data(self, result: BacktesterResult) -> PerformanceData: ...

class PortfolioAdapter:
    def to_performance_data(self, result: PortfolioResult) -> PerformanceData: ...
```

> **Summary, Report, and Validation engines consume only `PerformanceData`.**
> They are completely agnostic to whether the data came from a single strategy or a portfolio.

### 10.6 BasePricer Extension

```python
class BasePricer(ABC):
    # Existing interfaces unchanged
    @abstractmethod
    def price(self, contract: Contract, market_data: MarketSnapshot) -> float: ...

    @abstractmethod
    def greeks(self, contract: Contract, market_data: MarketSnapshot) -> Greeks: ...

    # ═══ NEW ═══
    @abstractmethod
    def expected_cash_flows(
        self,
        contract: Contract,
        start_date: date,
        end_date: date,
        market_data: MarketSnapshot,
    ) -> list[CashFlowEvent]:
        """
        Equity   → dividend events
        Bond     → coupon events
        IRS      → periodic swap leg payments
        Futures  → daily mark-to-market settlements
        """
        ...
```

> **`expected_cash_flows()` is called by the Portfolio Layer, never by the Backtester.**

### 10.7 Backtest / Live Consistency

The entire pipeline from `NettingEngine` through `RiskConstraint` through `PortfolioCostModel` is **identical** in backtest and live. The only switch is the execution handler:

```
Backtest:  SimulatedExecutionHandler  (historical prices + slippage model)
Live:      LiveExecutionHandler       (broker / exchange API)
```

The `Event Log` records intent with `status = PENDING_EXECUTION`.
The `Fill` produced by `BaseExecutionHandler` confirms execution.
The `ExecutionRecord` format is identical in both modes.

### 10.8 Order Rejection Handling

```
Day T:
  Strategy 1 signal: BUY SPX
      │
      ▼
  Portfolio Layer checks risk limits
      ├── Pass → ExecutionRecord(status=FILLED, filled=100)
      └── Fail → ExecutionRecord(status=DECLINED, filled=0,
                   rejected=100,
                   reason="SPX concentration limit exceeded")

  ActualPortfolioState:  SPX unchanged (order was rejected)
  StrategyPortfolioState: SPX +100  (strategy is unaware of rejection)

Day T+1:
  Strategy 1 signal: based on "I hold SPX" (ideal-world behaviour)
  Portfolio Layer checks again → rejects again (no actual holding)
  → Divergence between theoretical and actual performance
  → Quantified via StrategyContribution.constraint_cost
```

### 10.9 Nested Validation

```
Step 1: Validate each strategy independently (SINGLE_STRATEGY mode)
        → Eliminate overfit strategies

Step 2: Combine validated strategies
        → Produce portfolio-level PerformanceData

Step 3: Validate the portfolio (PORTFOLIO mode)
        → Check whether the combination introduces new overfitting
        → Check cross-strategy correlation stability
        → Check weight-allocation robustness
```

Both steps use the **same** `ValidationEngine` with different mode flags.

### 10.10 Hard Constraints

| ID | Constraint | Rationale |
|---|---|---|
| C-1 | **Never add margin checks inside the Backtester loop** | Pollutes strategy alpha, breaks reproducibility |
| C-2 | **Never embed cash-flow data inside StrategyPortfolioState** | Cash flows are derived from holdings, not owned by them |
| C-3 | **Never compute margin at the single-strategy level** | Margin is a portfolio concept (hedging effects) |
| C-4 | **Never retroactively modify strategy signals** | Violates stateless design and reproducibility |
| C-5 | **Changing portfolio constraints must not require re-running backtests** | Core value of post-simulation architecture |

### 10.11 Implementation Priority

| Priority | Component | Rationale |
|---|---|---|
| **P0** | `PerformanceData` + `SingleStrategyAdapter` + `PortfolioAdapter` | Unlocks shared Summary / Report / Validation pipeline |
| **P1** | `NettingEngine` + `PortfolioCostModel` | Solves multi-strategy cost offset |
| **P2** | `RiskConstraint` + `ExecutionRecord` | Solves order rejection and state divergence |
| **P3** | `PortfolioAllocator` + `StrategySizer` | Enables capital allocation and position scaling |
| **P4** | `MarginCalculator` + `CashFlowTracker` | Required before live deployment |
| **P5** | `BaseExecutionHandler` + `SimulatedExecutionHandler` | Unifies backtest / live interface |

