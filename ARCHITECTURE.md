# Architecture

The specification of the `backtester` package: how the six layers are shaped (Part I), then one section per module and one on construction (Part II).

**Contents**

- [Part I: Architecture](#part-i-architecture)
  - [Overview](#overview)
  - [A day in the loop](#a-day-in-the-loop)
  - [Invariants](#invariants)
  - [Objects and ownership](#objects-and-ownership)
  - [Layers](#layers)
  - [Scope](#scope)
- [Part II: Specification](#part-ii-specification)
  - [Market](#market)
    - [Contract](#contract)
    - [DataFeed](#datafeed)
    - [CsvBackend](#csvbackend)
    - [CalendarProvider](#calendarprovider)
    - [TypedProviders](#typedproviders)
    - [DataView](#dataview)
    - [BasePricer](#basepricer)
    - [EquityPricer](#equitypricer)
  - [Book](#book)
    - [LegState](#legstate)
    - [StrategyStructure](#strategystructure)
    - [Trade](#trade)
    - [PositionBook](#positionbook)
  - [Pipeline](#pipeline)
    - [Orders](#orders)
    - [OrderMapping](#ordermapping)
    - [InstrumentLookup](#instrumentlookup)
    - [Execution](#execution)
    - [Actions](#actions)
    - [ActionGroupLog](#actiongrouplog)
    - [Synthesis](#synthesis)
    - [OrderConversion](#orderconversion)
    - [ExecutionLog](#executionlog)
  - [Signals](#signals)
    - [BaseSignal](#basesignal)
      - [The example signal (demonstration only)](#the-example-signal-demonstration-only)
  - [Engine](#engine)
    - [Config](#config)
    - [PnL](#pnl)
    - [Risk](#risk)
    - [Commit](#commit)
    - [Backtester](#backtester)
  - [Analysis](#analysis)
    - [StructureDataset](#structuredataset)
    - [BaseCurrency](#basecurrency)
    - [MissingData](#missingdata)
    - [CostModel](#costmodel)
    - [Reports](#reports)
    - [SpecValidation](#specvalidation)
    - [ReportWriter](#reportwriter)
    - [Summary](#summary)
  - [Constructing a run](#constructing-a-run)

<!-- The `<a id="...">` lines above headings preserve the section anchors cited by
DECISIONS.md or by a link in this document. They are load-bearing: remove one only
after every citation is re-derived. -->

# Part I: Architecture

How the system is shaped. Read this first; nothing here is per-module.

## Overview

The system is a research backtester: a strategy emits action groups, one execution seam decides the outcome of each group of orders, and every report is derived from what the run recorded rather than recomputed. There is no predefined instrument universe — the instruments arrive with the orders. Part II specifies each module in turn. The rules the code must keep are listed under [Invariants](#invariants); each settled choice, with the alternative it rejected, is recorded in [DECISIONS.md](DECISIONS.md). The package requires Python 3.12 and depends on pandas, numpy and openpyxl; the test suite uses pytest.

<a id="one-loop-day"></a>

## A day in the loop

One loop day is four steps, in the order they run: mark the book and write P&L, emit and then execute, measure risk, move to the next day. Each step consumes only what the step before it has already written, and that is what fixes the order: today's P&L is the move from yesterday's mark, so marking comes first; the signal may see nothing after T-1, so the loop hands it a `DataView` clamped to that cutoff and a book of its own positions as of T-1; risk at T must include the positions opened today, so risk comes after commit. Step 2 is the whole pipeline — emit, append, synthesise, convert, fill-or-block, commit — and the diagram below expands it.

One loop day, in the order the loop runs it. Step 2 is expanded: it is the pipeline, and the vintage line falls inside it.

```
step 1  mark and P&L, backward: price each leg at T -> append its daily P&L, hold the
        last mark on NaN
step 2  emit, then execute (vintage line inside)
        decision side (<= T-1): DataFeed -> DataView (clamped) ->
          signal.generate_action_groups -> ActionGroup[] -> ActionGroupLog
          append_many -> Synthesis.run (add-only)
        ---- vintage line ----
        order side: build_order_groups (resolve_instrument at trade_date T;
          OrderLeg(side, quantity, contract)) -> OrderMappingBuilder
        ---- execution side (T-live) ----
        ExecutionBackend.execute_group (complete_contract, price, fill | block)
          -> ExecutionGroupLog.append + ActionGroupRecord.finalize -> commit
step 3  risk, forward: risk_measures at T, on the post-commit book
step 4  next day
```

Commit is where fills become positions — it reads the action record's fills through the mapping and applies them to the trade, the structure and the leg.

The vintage line: conversion may know `trade_date = T` for calendar arithmetic only; any market read there needs an explicit `as_of <= T-1`.

An outcome is decided once, at the seam: everything before it states what is wanted, everything after it records what happened. Synthesis only adds — a rule appends its groups to the day's decisions and cannot edit a group already logged.

Governing decisions: [D-009](DECISIONS.md#d-009-a-synthesis-rule-appends-it-never-edits-a-decision), [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-014](DECISIONS.md#d-014-vintage-boundary).

<a id="important-conventions"></a>

## Invariants

- **Vintage.** The decision side reads at or before T-1, execution owns T, and
  conversion may anchor to T while its market reads stay at T-1.
- **Missing price.** A gap appends `NaN` and holds the last mark, so the next valid
  day's P&L carries the whole move.
- **Return-centric P&L.** A leg stores its daily change and never a cumulative
  balance; every total is derived from the series.
- **No check stage.** No disposition and no rejection path: a group fills or blocks
  wholly at the seam, and a missing price is a group outcome.
- **One signal per run.** Its identity is the instance, so nothing carries a strategy
  id.
- **Live loop, swappable backend.** One code path runs; only the backend is exchanged.

Governing decisions: [D-002](DECISIONS.md#d-002-pnl-is-return-centric), [D-003](DECISIONS.md#d-003-a-missing-price-appends-nan-and-holds-the-mark), [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer), [D-012](DECISIONS.md#d-012-one-signal-per-run-identity-is-the-instance), [D-014](DECISIONS.md#d-014-vintage-boundary).

## Objects and ownership

Three kinds of object. `Backtester` runs the loop and holds the live book, both logs and the mapping; `BacktestResult` is the frozen copy a finished run hands back. The book is a tree: a `Trade` groups structures, a `StrategyStructure` groups legs that are opened and closed together, and a `LegState` holds one `Contract` — the immutable identity that gets priced. What happened is recorded rather than remembered: the two logs keep the events, and `OrderMapping` keeps the ownership edges.

The objects, and what each holds; read each block downward.

```markdown
Backtester
├── active_trades: list[Trade]
├── trade_history: list[Trade]
├── action_group_log: ActionGroupLog       (append-only; each action carries its action_id)
├── execution_log: ExecutionGroupLog       (append-only; one record per order group, group embedded)
├── order_mapping_builder: OrderMappingBuilder   (mutable during a run)
└── order_mapping: OrderMapping            (frozen at end of run)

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

LegState (mutable)             Contract (frozen)
├── per‑leg PnL, risk          └── resolved identity (ticker, asset_class,
└── ref → Contract                 multiplier, currency, params)
```

Each id sits on the object it names, and is minted by the stage that creates it:

| id | lives on | minted by |
|---|---|---|
| `action_group_id` | `ActionGroup`, embedded in `ActionGroupRecord` | the action log, at append |
| `action_id` | `Action` | the action log, at append |
| `order_group_id` | `OrderGroup` | conversion |
| `order_id` | `Order` | conversion |
| `trade_id`, `structure_id` | `Trade`, `StrategyStructure` | conversion, for created content |
| `leg_id` | `LegState` | commit |

What happened is kept in three places, each answering its own question. `OrderMapping` answers where an order came from: which action group produced which order group, and, for each order, the action that asked for it and the trade and structure it landed on — so a fill can be traced back to the decision that caused it. The execution log answers what became of a group: one record per group, with the group embedded, so its id and its orders stay with the outcome. The action log answers what each action produced: its fills, grouped by the trade and structure they landed in.

The book holds positions; the logs hold what happened. Cost is not stored on any object — it is derived from the execution log after the run. Ownership is decided at conversion; whether a group filled is decided at execution.

Governing decisions: [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log), [D-017](DECISIONS.md#d-017-id-ownership), [D-018](DECISIONS.md#d-018-the-log-records-events-the-trade-objects-record-position).

<a id="layers"></a>

## Layers

| rank | layer | files | lines | holds | may import |
|---|---|---|---|---|---|
| 6 | `analysis` | 20 | 2,294 | report datasets, currency, cost, reports | `engine`, `signals`, `pipeline`, `book`, `market` |
| 5 | `engine` | 6 | 733 | config, the loop, commit, the result | `signals`, `pipeline`, `book`, `market` |
| 4 | `signals` | 3 | 267 | the alpha interface | `pipeline`, `book`, `market` |
| 3 | `pipeline` | 10 | 1,863 | actions, orders, conversion, execution, logs | `book`, `market` |
| 2 | `book` | 5 | 422 | leg, structure, trade, T-1 read model | `market` |
| 1 | `market` | 14 | 1,262 | contracts, calendars, data, views, pricers | nothing above it |

58 files (each layer's package `__init__` included) and 6,841 lines, plus the unranked `backtester/__init__.py` facade above them all.

`tests/test_architecture.py` parses every import in the package and fails on any runtime upward edge, so a violation cannot land without a visible test change.

The import direction is a permission order — `market` -> `book` -> `pipeline` -> `signals` -> `engine` -> `analysis` — in which a module may import from its own layer or from any layer below it and never from one above, and the facade `backtester/__init__.py`, which sits above all six, carries no rank and is imported by no internal module.

Governing decisions: [D-020](DECISIONS.md#d-020-no-module-imports-upward-at-runtime).

## Scope

**Where other concerns live:**

- The `DataFeed` serves market data only: validation, execution and operational data never travel through it, even when they share a physical database.
- Cost and currency are post-processing. The `CostModel` derives cost from the execution log and the `OrderMapping`, and `Summary` converts currency, so either assumption can change without re-running.
- Margin, funding, borrow fees and cash-flow modelling belong to a separate Risk & Margin pillar, out of scope for this repository.
- Intraday execution and cash-flow-aware testing are out of scope.

**What is not built:**

- Equity spot is the only instrument priced end to end. The contract and pricer shape already carries futures, options, FX forwards and swaps; none of them is priced.
- P&L decomposition, and the T-1 greeks a decomposition would read for attribution: the risk step collects measures and no calculator consumes them.
- Purged walk-forward validation and the DSR check.
- A live broker adapter: the seam exists, and only `SimulatedExecution` implements it.
- A SQL backend and point-in-time data.

Governing decisions: [D-006](DECISIONS.md#d-006-currency-conversion-is-post-processing), [D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log).

# Part II: Specification

One section per module, plus a closing section on construction; this is reference, not narrative. Each `##` is a directory under `backtester/` and each `###` is a file or a family, except the construction section, which gives the order the objects are created in.

## Market

The market layer covers three things: what an instrument is, what data exists for it, and what it is worth. Identity comes first, because everything else keys off it: two typed identifiers, a reference table that fills in the rest, and the frozen `Contract` they produce. Then the data: a feed, the backend behind it, a calendar, the typed providers, and a per-day view that clamps what a signal may see. Then pricing: one interface and one implementation.

It is the bottom layer. Every other layer reads it, and it imports nothing from above it (D-020).

A ticker with no reference row, or a calendar code with no file, raises rather than degrading; see [DataFeed](#datafeed) and [CalendarProvider](#calendarprovider).

<a id="contract-and-legstate"></a>

### Contract

A `Contract` is the resolved identity of one instrument: seven named fields and a set of terms. The pricer builds it at conversion from a `ContractSpec` that records what the caller asked for, and it is the thing `price()` takes as its argument. Two typed identifiers key it: `ClassTicker` names the tradable product, `Ticker` names the instrument.

**Identifier model (`identifiers.py`).** Two names, two scopes, two types. `ClassTicker` is the **reference-data key**: the tradable product code (`ES`, `SPY`, an option root). `Ticker` is **one instrument's symbol** (`ESZ26`, `SPY`). Both are frozen, orderable dataclasses around a single `value: str`, and both define `__str__` to return it. Neither is a `str` subclass and neither is a `NewType`, so equality with a plain string is deliberately false, and one cannot be passed where the other is expected.

The instrument reference table is a **class** table with one row per tradable product. The split therefore costs nothing for equity spot, where class and instrument coincide. For a future the class key stays `ES` while `ticker` carries the contract, so no multiplier or calendar row is duplicated per expiry. Until futures resolution lands, a contract code may act as its own class key. An instrument with no listed symbol is looked up like any other product: the class row carries the multiplier, currency and tradable calendar regardless.

**`Contract`** is an immutable dataclass, frozen and keyword-only, that captures the **resolved identity** of a financial instrument:

- `class_ticker`, the reference-data key, typed `ClassTicker`
- `ticker`, the instrument, typed `Ticker`
- `asset_class`, broad: `equity`, `fx`, `rates`
- `underlying`
- `instrument`, specific: `spot`, `future`, `option`, `forward`, `swap`
- `multiplier`
- `currency`
- `params`, the resolved terms such as `maturity`

**Reference data is authoritative for `asset_class`, `instrument`, `underlying`, `currency` and `multiplier`.** The converter stamps `Contract` identity from the instrument reference row (`DataFeed.get_instrument_metadata`; see [DataFeed](#datafeed)) at resolve time. When the row supplies no `underlying`, `__post_init__` heals it to `ticker.value`. Calendar codes are **not** `Contract` fields, because calendars are reference data and not per-run configuration (see [CalendarProvider](#calendarprovider)).

**Intent vs resolved identity.** `ContractSpec` (see [Actions](#actions)) is a **distinct type**. It carries human intent: a `tenor`, a `delta`, the ticker, and the advisory identity hints `underlying`, `asset_class`, `instrument`, `multiplier` and `currency`. `Contract` carries **resolved identity only**: a `tenor` becomes a `maturity`, a `delta` selects a `strike`, and neither the relative term nor the selection criterion survives as itself. A term that resolves into nothing, such as an option's `option_type`, is not intent — it is carried into `Contract.params` unchanged. The framework keeps the hints on the schema to record what the caller asked for, then **ignores** them and reads reference data instead, so a hint that disagrees with the reference row does not change the resolved contract. Intent stays retrievable from the action log, and the contract stays a clean identity.

**`params` holds terms, never identity.** The dictionary is populated from the `ContractSpec`'s terms and nothing else: `LegInput.params` is `dict(spec.params)`. The seven identity fields (`class_ticker`, `ticker`, `underlying`, `asset_class`, `instrument`, `multiplier`, `currency`) are separate `LegInput` fields, so they never reach it, and `ContractSpec` refuses the engine's plumbing keys (`size`, `tags`, `structure_id`, `leg_id`) at construction, so the converter cannot emit one. `pricer.complete_contract` writes a T-live term — an OTC option's `strike`, say — here at execution. It never becomes a base field, which is what keeps it inside the pricer's cache key.

The mapping is frozen: `_FrozenParams`, a `dict` subclass whose mutators raise `TypeError`. The freeze is shallow, so `Contract` is still not literally hashable; converting the mapping to a hashable form is a follow-up if hashing is needed.

The backtester never inspects `params`; only the pricer does. The one pricer that ships resolves no term and writes none, so `params` is `{}`: equity spot is the only instrument priced end to end, and the ticker is sufficient for it. Another asset class would put its terms here — a strike, a maturity — rather than add new `Contract` fields, but none of those term sets is settled and none of them is priced (see [Scope](#scope)).

**Ticker selection is upstream, and nothing selects one yet.** A `ContractSpec` names its `ticker`; conversion resolves terms and never picks a symbol. The reserved case is a product root given with a term instead — `ES` with the near contract — where something has to turn that pair into `ESZ26`. That resolution belongs upstream, in synthesis or in the signal, where the view is already clamped to T-1. If it ever moves into conversion, it must arrive with an explicit `as_of` of T-1, because which contract counts as near depends on the date, and conversion runs at T.

**Two states, one type.** A `Contract` is either **partially resolved** or **completed**. The partial one is produced at conversion from a `ContractSpec`, with every T-1-resolvable field set (ticker, asset_class, multiplier, currency, `maturity` resolved from the tenor) and the T-live fields `None`. The completed one is produced at execution by `complete_contract`, which returns a new frozen instance (`dataclasses.replace`) for pricers that declare T-live fields. The partial is superseded, never mutated. An instrument with no T-live field is complete after conversion, and completion is a no-op; equity is the one that ships. Which terms are T-live is a per-pricer policy.

<a id="the-datafeed-abstraction"></a>

### DataFeed

The **DataFeed** is one concrete class between the research engine and any physical storage. It delegates to a swappable, **raw** backend, and it is the only code that knows whether the data lives in CSV files, a SQLite database, a PostgreSQL cluster or a Bloomberg session. The first backend is a `CsvBackend`.

**The split.** The backend returns stored rows and reference metadata verbatim. The feed applies the series' data calendar: `get_value` returns `None` for a calendar-invalid day even when the raw file has a row, and `get_series` reindexes to the calendar-valid days in range, with `NaN` where no observation. Keeping that orchestration in the feed is what lets a future `SqlBackend` stay a dumb storage adapter. A backend supplies four methods — `get_raw_series`, `get_holiday_dates`, `get_series_calendar` and `get_instrument_metadata` — and any object implementing them can serve. `get_value`, `get_series` and `get_latest_observation` are not backend methods; they are the feed's own contract.

```python
class DataFeed:
    def __init__(self, backend):
        self._backend = backend

    def get_value(self, dataset: str, date: str, ticker: str = None, **params) -> float | None:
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

    def get_instrument_metadata(self, class_ticker: ClassTicker) -> dict:
        return self._backend.get_instrument_metadata(class_ticker)
```

**The reads:**

- `dataset` is a logical name. `eod_prices` is the only one served today, and any other name raises `ValueError` (`data_feed.py:22`).
- `get_holiday_dates(code)` returns the full holiday set for a calendar code as an immutable `frozenset[str]` of `YYYY-MM-DD` dates. It is a method of its own, not a dataset read through `get_series`, and it means the SQL migration replaces one backend rather than two storage paths (D-023).
- `get_latest_observation(dataset, cutoff, ticker)` returns `(price, date)` for the most recent actual observation at or before `cutoff`, walking the raw rows backwards under the same calendar masking as `get_series`. The sizing path reads one observation through it; `get_series` remains the dense contract for windowed reads. Where two rows share a date, the walk returns the later one, and `reindex` in `get_series` raises instead (D-024).
- `start=None` or `end=None` in `get_series` anchors that side of the range to the raw index's own extent. Both `None` returns the full calendar-valid series. One-sided bounds are supported and never raised.

**Missing data:**

- Missing reference data raises `FileNotFoundError`: an unknown calendar code, a ticker with no series row, or a `ClassTicker` with no instrument row.
- A missing price never raises. `get_value` returns `None`, `get_series` returns `NaN` for a day it has no price or an empty series if the file is absent, and `get_latest_observation` falls back to an earlier observation, or `(None, None)` when there is no earlier one (D-025).
- The feed never forward-fills a calendar-valid day that has no observation; the gap stays `NaN` in the dense index.
- A pricer returns `None` for an instrument that depends on a missing input. The backtester records `NaN` in the leg's P&L for that day and leaves `current_price` unchanged (see [Backtester](#backtester)).
- Forward-bridging a genuine gap lives only in `DataView.reference_price` (see [DataView](#dataview)), the one place a stale observation is legitimate.

**Lifecycle:**

- The feed is instantiated once and shared across the whole session, including every instrument, pricer and validation fold.
- New methods can be added without affecting existing consumers.
- Extra keyword arguments travel through `**params` to the backend unchanged: a source selector such as `source='bloomberg'` against `'refinitiv'`, or an observation time such as `observation_time='ny_close'`. `CsvBackend` accepts them and ignores them (`csv_backend.py:109`), and no caller passes one today. The passthrough is a seam: a backend that distinguishes a source or an observation time would read them.

How the feed is wired into a run is in [Constructing a run](#constructing-a-run).

The one-feed decision is D-008 (see DECISIONS.md#d-008-one-feed-serves-market-data-and-holiday-calendars).

### CsvBackend

`CsvBackend` is the storage adapter that a future `SqlBackend` replaces. `get_raw_series` returns every stored row verbatim. The reference and holiday CSVs are read here, once per instance.

The equity price files hold adjusted closes, with splits and dividends already applied; dates are `YYYY-MM-DD`.

- **Reference data via the same contract.** `get_series_calendar(ticker)` returns the series' data calendar code. `get_instrument_metadata(class_ticker)` returns `{underlying, asset_class, instrument, currency, multiplier, tradable_calendar}`; the `ClassTicker` is the lookup key and is not included. Both **raise** `FileNotFoundError` for a missing row: reference data is a configuration identifier, not a ticker to degrade on.
- **Reference files.** `series_meta.csv` holds `ticker,calendar`; `instruments.csv` holds `class_ticker,underlying,asset_class,instrument,currency,multiplier,tradable_calendar`. Both sit at the backend base dir, and class-ticker uniqueness is asserted at load. Example rows live under `market_data/`, test fixtures under `tests/test_data/`.
- **Holiday files.** One file per calendar code at `{backend base_dir}/holidays/{CODE}.csv`: a `date` header and one `YYYY-MM-DD` non-trading day per row. `CsvBackend` owns this convention, as it owns `<TICKER>_eod.csv`.
- **Reading them.** The `date` column is read by name, never by position. Dates are normalised with `pd.to_datetime(...)` and `strftime('%Y-%m-%d')`, then de-duplicated into a `frozenset`. An empty date cell raises `ValueError`. Extra columns warn once per file per backend instance, attributed to the provider frame so a consumer sees their own call site, and are otherwise ignored. Half-days and point-in-time vintages are out of scope.
- **Caching:** per code, in the backend, consistent with price-series caching. The cache is a **separate namespace** from prices. A ticker and a calendar code may share a name, the NYSE ticker `DE` against the German calendar code, so one dictionary would let one dataset return the other's object. The separation is structural, not conventional.

**Data-source selection (external to backtester):**

- A source is a backend behind the feed, and `CsvBackend` is the only one built. It reads one directory of CSVs, so today a source is a directory: `CsvBackend(base_dir)` wrapped in a `DataFeed`.
- The feed is built outside the engine and reaches it as `BacktestConfig.data_feed`. No engine code branches on which source it holds.
- A second source is a second `CsvBackend` and `DataFeed`, a provider built on that feed, a pricer built on that provider, and a config that names them. That is the robustness check: swap the data behind the same contract and re-run; the swap is a constructor argument, and no backtester, pricer or signal code names the storage.
- A SQL backend, and a vendor source such as Bloomberg or Refinitiv, would slot in behind the same `DataFeed`. Neither is built.

### CalendarProvider

The `CalendarProvider` is a shared service that resolves trading-day calendars for the backtester and for signals (see [BaseSignal](#basesignal)). It is **I/O-free**: it holds no directory, no file handles and no cache.

Holiday *data* arrives through the `DataFeed` contract's `get_holiday_dates` (see [DataFeed](#datafeed)). Calendar *semantics* live here: the business-day base, union and intersection arithmetic, and `"all"` handling. That split has a reason. Calendars are a cross-cutting concern, yet their raw dates are still data, so they are fetched like any other dataset. The backend owns the storage; [D-008](DECISIONS.md#d-008-one-feed-serves-market-data-and-holiday-calendars) records why that half is unified and which alternatives lost.

**Holiday calendar model:**

- Calendars are defined by holiday codes, Bloomberg-style `"US"` and `"HK"` for example.
- An instrument has one calendar code: the `tradable_calendar` on its reference row. Settlement and fixing calendars do not exist, and would belong to the cash-flow and margin work that is out of scope (see [Scope](#scope)).
- A code maps to a `frozenset` of full non-trading dates served by the backend.

**Data calendar vs tradable calendar (both are reference data).** Every price series has a **data calendar** and every instrument has a **tradable calendar**. Both live in reference data, not in per-run configuration.

The backend's series table supplies the data calendar; `DataFeed.get_series_calendar(ticker)` reads it.

The instrument reference table is keyed by the **tradable product**, not by the instrument. Its rows supply the tradable calendar that `CalendarProvider.is_instrument_tradable(class_ticker, date)` consumes through `DataFeed.get_instrument_metadata(class_ticker)`. The key is a `ClassTicker`: a product root (`ES`), a spot symbol (`SPY`) or an option root. A contract code may currently act as its own class key, until futures resolution lands.

The two calendars may differ. A data-only series such as VIX has a data calendar but no instrument row, so it is readable and not tradable.

**Default calendar.** With `None` or `[]`, `trading_days` returns every Mon-Fri business day in range and never asks the backend for a calendar: no code is resolved, no holiday file is opened. That is an explicit declaration that the run has no holiday calendars, not a fallback and not a misconfiguration, so nothing is warned. The code `"all"` returns every calendar day, weekends included, and short-circuits before any backend call.

**One helper does the arithmetic.** `is_valid_calendar_day(date, holidays)` is a module-level function in `calendar_provider.py`. It answers one question: is this date a weekday, and not in the holiday set it was handed? It keeps no state and reads no storage, because the set is passed in.

Four places use it: `CalendarProvider.is_valid_day`, `DataFeed.get_value`, `DataFeed.get_series` and `DataFeed.get_latest_observation`. Each deals with the `"all"` code before calling the helper: three branch on it, and `get_latest_observation` passes no holiday set at all. That matters because `"all"` means every calendar day, weekends included: modelled as an empty holiday set it would drop Saturday and Sunday. Because every caller handles it, the helper always receives a real code's holiday set and needs no special case of its own.

**The calendar kinds:**

| Code | Kind | Semantics | File | Tracked? |
|---|---|---|---|---|
| `"all"` (`ALL_CODE`) | In‑code | Every calendar day (24/7) | None; short‑circuit | n/a |
| `WEEKDAY` | Framework placeholder | Mon‑Fri, no holidays | `market_data/holidays/WEEKDAY.csv` (header only) | **Tracked/committed** — framework placeholder, not collected data |
| `US`, `HK`, `DE`, … | Collected data | Mon‑Fri minus market holidays | `{CODE}.csv` | Tracked (collected data) |

`WEEKDAY` exists so that a reference row has something to name: an instrument's `tradable_calendar` must be a code, and "weekdays only" needed a name. It is a framework placeholder, not collected market data. No shipped row uses it yet — the reference data names `US` for every instrument — so it is a convention waiting for its first FX pair.

**Multi-asset handling:**

- The provider supports **union** calendars for the simulation loop, and per-instrument open/closed checks for signal gating.
- A signal gates emission per ticker with `BaseSignal.is_tradable` (see [BaseSignal](#basesignal)): it emits nothing on a day its instrument's market is closed. Nothing re-checks that later, because there is no check stage on the order side: a structure is emitted whole or not at all, so there is never a set of legs to intersect calendars across.
- A ticker with no instrument reference row raises `FileNotFoundError`; the market is not treated as closed. That is what keeps an unmapped ticker a configuration error: a signal cannot emit for one and leave the failure to execution, where it would arrive as a blocked group and a data warning.
- The union calendar used for simulation may therefore introduce days on which a given leg's market is closed. Those days are **not** masked out of the feed; the leg simply has no price.

**Core methods:**

- `trading_days(holiday_codes, start, end) -> list[str]` returns the **union** calendar for simulation, inclusive of both `start` and `end`.
- `is_valid_day(holiday_code, date) -> bool` is the single-code check.
- `next_valid_day(holiday_code, date) -> str` returns the first valid day strictly after `date`. Nothing calls it today: it is there for pricers and for futures rolls, neither of which is built.
- `prev_valid_day(holiday_code, date) -> str` returns the last valid day strictly before `date`. It is the mirror of `next_valid_day`, and nothing calls it yet: it exists for a consumer that needs to walk a calendar backwards.
- `is_instrument_tradable(class_ticker, date) -> bool` resolves the product's `tradable_calendar` code from `DataFeed.get_instrument_metadata` and delegates to `is_valid_day`. `BaseSignal.is_tradable` uses it (see [BaseSignal](#basesignal)).

**Why the names differ.** `trading_days` returns the calendar the simulation runs on, and the name matches the vocabulary elsewhere (`BacktestResult.trading_days`, `Summary.generate(trading_days=...)`). The per-code primitives are `is_valid_day` and `next_valid_day`, not `is_trading_day` and `next_trading_day`, because each takes a holiday code and answers about one date: the computation does not depend on what the code represents.

**Implemented behaviour:**

- **Constructor:** `CalendarProvider(data_feed)`. Holiday access goes through the feed, so there is no directory parameter.
- **Nothing is decided at construction.** The provider stores no calendar settings, so every answer depends on the arguments of the call. Two consumers use it, and each takes its codes from one place. The simulation loop passes `BacktestConfig.simulation_calendar_codes`. The signal's `is_tradable` gate asks about one instrument, and the code comes from that instrument's reference row (see [BaseSignal](#basesignal)).
- **Calendars are facts, not per-run config.** An instrument's market calendar is reference data that belongs to the instrument, not to a backtest run. There is no per-run ticker-to-code map.
- **An unknown code raises.** Every entry point raises `FileNotFoundError` naming the code and the path it expected. A calendar code is a configuration identifier: a typo must be reported, not resolved. Both plausible defaults are wrong here — an unknown code read as empty would trade through a closed market, and the same code read as closed would suppress every emission for that instrument — and neither would say what had happened.
- **Ordering semantics (fail-loud):** `"all"` short-circuits **before any backend call**. Otherwise the code's holiday set is resolved *before* any weekend or membership test. An unknown or empty code therefore raises on **any** weekday, including Saturday and Sunday, where a weekend short-circuit would return `False` and hide the typo. Weekday evaluation and holiday-set membership come after resolution.
- **Normalization convention:** both per-code methods parse the input exactly once through one shared helper. The helper derives the calendar-day string and truncates any time component explicitly. `"2024-01-04 23:00:00"` therefore behaves exactly as `"2024-01-04"` in both methods, and the time part never leaks into `next_valid_day`'s offset arithmetic or returned value.
- **Union semantics:** the union of per-code trading days equals business days minus the **intersection** of all codes' holiday sets. A day is dropped only if it is a holiday in *every* listed code. A holiday that falls on a weekend is ignored because it is not in the business-day base. `"all"` short-circuits **before** any holiday loading, so `all.csv` is never requested, and `"all"` is never modelled as an empty holiday set, which would wrongly drop weekends.
- **Iteration guard:** `next_valid_day` raises `RuntimeError` if no valid day is found within 1000 days, so a malformed or empty calendar cannot loop forever.

### TypedProviders

A typed provider wraps the `DataFeed` and exposes one dataset family in the terms its consumer wants. Two exist, each with one consumer. `EquityPriceProvider` serves the price series a pricer reads: `EquityPricer` asks it for an adjusted close. `FxRateProvider` serves base-currency conversion: `Summary` asks it for the spot factor between two currencies, from the direct pair, its inverse, or a USD triangulation. It is spot only.

Each provider caches by its own key. `EquityPriceProvider` needs none, because a lookup is O(1) from memory. `FxRateProvider` caches the factor series per pair, keyed by `(from, to)` and independent of the window, so a later request slices what it already built. A provider whose value also depends on a strike, a delta or a tenor keys on all of it: `(HSI, 2025-12-05, strike=19000)` and `(HSI, 2025-12-05, delta=25)` are two entries. Each provider is instantiated once for the run, so the caches live as long as the instance and a walk-forward validation reuses them.

A new family is a new provider: it takes the feed in its constructor and is handed to the consumer that reads it, and no engine code learns its name. The term-structure family (`VolSurfaceProvider`, `RateCurveProvider`, `ForwardCurveProvider`) is not built.

### DataView

A `DataView` is the window a signal reads market data through, and the only one it gets: the signal holds no feed of its own. The loop builds one per loop day, clamped to `T - 1`, so the loop day's own close is unobservable: `get_price` raises for a later `as_of`, and `get_series` end-clamps.

Series arrive already clean. The feed masks each series against its data calendar and reindexes it, so calendar-invalid rows are gone and a calendar-valid day with no observation stays `NaN`. The view does no calendar math of its own.

`get_price` reads one observation. With no `as_of` it returns the most recent one at or before the cutoff, resolved by `DataFeed.get_latest_observation`, which walks the raw rows backwards and skips `NaN` under the same calendar masking; with an explicit `as_of` it reads that day. `reference_price` is the same lookup. None of them builds a dense series. `get_series` returns the other thing: the dense, calendar-valid series over the requested window, end-clamped to the cutoff.

`reference_price_date` returns the observation the sizing read used, and the signal records it on `StructureSpec.reference_price_date`. There is no staleness bound: a market closed for a week should not block sizing on the first re-open day, and the recorded date keeps a skipped entry visible. No observation at or before the cutoff is the only `None` case. Because the date rides each structure, a basket whose legs are sized on different days — SPY and HSI, with different holidays — records each structure's own observation.

<a id="pricer-basepricer--concrete-implementations"></a>

### BasePricer

**BasePricer** is an abstract class. It supplies the pieces every pricer shares: `_build_contract`, which copies a resolved leg into a `Contract`, and the `complete_contract` default. A pricer is constructed with the typed providers it requires and never receives mutable position state: `resolve_instrument` takes a `LegInput`, every other method a `Contract`. It performs no calendar math; the `CalendarProvider` owns that.

**The interface:**

- `price(contract, date) -> float | None` returns the mark-to-market price of the contract on that date. It returns `None` when a required market data input is missing, meaning no observation on that calendar-valid day.
- `risk_measures(contract, date, measures: list[str]) -> dict[str, float] | None` returns one value per requested measure for that contract and date. These are the **additive** risk exposures the engine records, `'delta'`, `'gamma'`, `'vega'` for example.
  - Only quantities that can be summed across the legs of a structure belong here. Anything non-additive (curve points, forwards, vols, rates) is a pricing input, reported by `pricing_inputs`.
  - Values are per unit, like `price()`. The engine stores `value × multiplier × current_size`, so a structure-level sum is a position-level sum.
  - The engine calls this method only when the asset class requests at least one measure (`engine/risk.py:23`). It raises when the returned dict omits a requested measure (`engine/risk.py:36`), so an empty dict is never a way to say "nothing needed". A `None` return is the sanctioned data-missing signal.
  - No shipped pricer supplies one. `EquityPricer` returns an empty dict, so an asset class that requests a measure raises at the first risk step; the method is here for a pricer whose instrument carries an additive exposure.
- `resolve_instrument(leg: LegInput, trade_date: str) -> Contract | None` turns a leg into a `Contract` at conversion, with every resolvable field already set. All instrument-specific resolution happens here, which is what keeps the backtester generic.
  - The input is the `LegInput` built from a `ContractSpec` (see [OrderConversion](#orderconversion)): the seven identity fields, typed and stamped from reference data, plus the spec's terms in `params`, in that order. The method copies identity straight across and resolves the terms it can, and it filters no key, because nothing but a term can arrive in `params`.
  - `trade_date` is a **calendar anchor, not a decision vintage**. Conversion may use T for settlement arithmetic and may not read T-live market data (see [Important conventions](#important-conventions)). A pricer that needs T-1 reference data takes an explicit `as_of` instead.
  - A `None` return means the required reference data was unavailable. The converter then fails loudly: a `None` here is a conversion error, not a block. The entry price is not part of this method; `price()` supplies it separately.
  - Only `EquityPricer` implements this today. It copies the identity and adds nothing, because an equity has no terms.
- `complete_contract(contract, date) -> Contract` runs at execution, for terms that are only known then. The default returns the contract unchanged, which is what `EquityPricer` uses; a pricer that has such a term overrides it and decides for itself when the term is needed.
- `pricing_inputs(contract, date) -> dict[str, float] | None` reports what the price was computed from that cannot be summed across legs: raw observations such as implied vol, forwards and rates, and counterfactual valuations — a price computed at one vintage from another vintage's curve. It is the counterpart of `risk_measures`, which holds only additive exposures.
  - Values are per unit, and whatever `price()` already returns must not be repeated here.
  - The engine calls it only when `record_pricing_inputs = True` and stores the result on the leg.
  - A `None` return means the price could not be computed for missing data. Recording is optional: a pricer with nothing to report returns an empty dict, which is what `EquityPricer` does.
- `compute_cost_exposure(contract, date: str) -> dict[str, float] | None` is a **pricer capability** that returns per-unit cost metrics, `"notional_per_unit"`, `"vega_per_contract"`, `"dv01_per_unit"` for example. **The framework never calls it and never stores its result** on a log record; a cost calculator may call it internally, and that use is the cost model's concern. It returns `None` when the required market data is unavailable.

**Single-instance & caching:**

- One pricer instance serves the whole run: every instrument of its asset class, every trade, every validation fold.
- A pricer that caches keys each result on the instrument and the date — `ticker`, `asset_class`, the contents of `params`, and the date. `instrument` is not part of the key because reference data already ties it to `ticker`, and a calendar never is, because calendars are not `Contract` fields.
- A term known only at execution — an option's strike, say — is written into `params` by `complete_contract`, so it is part of the key by construction. That is why it must not become a separate `Contract` field: it would fall outside the key, and two contracts differing only in it would share a cache entry. No shipped pricer has one; for equity the key is just `(ticker, date)`.
- The first call for a key does the expensive work: the base `price` always, risk measures only when the asset class asks for at least one.
- A later call that needs something uncached computes only that, from data already in hand.
- That is what makes walk-forward cheap: the same instances run every fold, so each instrument is priced once per date, and only for the measures someone reads.
- `EquityPricer` has no cache today; this describes a pricer that caches.

The backtester never needs to know *how* the pricer gets its inputs. It calls the methods and uses the numbers.

### EquityPricer

`EquityPricer` is the only concrete pricer. It prices a spot equity from the adjusted close its provider returns. Spot equity has no terms to resolve, no T-live field and no additive exposure, so every other method returns the empty or default answer: an empty dict from `risk_measures` and `pricing_inputs`, and the `complete_contract` default.

## Book

Position state, bottom up: a leg, the structure that groups legs atomically, the trade that groups structures, and the T-1 read model the signal sees.

### LegState

**`LegState`** – a mutable dataclass holding all position-level data for
a single leg (`contract`, `leg_id`, `current_price`, `current_size`,
`entry_price`, `daily_total_pnl`, `risk_measures`, `pricing_inputs`,
`tags`).  The backtester constructs and mutates `LegState` directly.  Costs are
derived from the execution log (see [CostModel](#costmodel)),
not from a per-leg marker.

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

- The LegState is a **pure data holder** for leg‑level P&L and risk. All P&L calculations are performed by the backtester (see [Backtester](#backtester)). The pricer reads `params` to know what it is pricing.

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
  - For asset classes that declare `risk_measures`, the backtester stores every requested measure as a per‑measure time series on the LegState. Only **additive** quantities belong here (e.g. `delta`, `gamma`, `vega`); the non‑additive building blocks a decomposition also needs — raw observations and counterfactual valuations — are recorded separately on `pricing_inputs` (see [BasePricer](#basepricer)).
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
  - **Pricing inputs** = raw market quotes fed into the pricer (e.g., implied vol, forward price), plus any counterfactual valuations a decomposition needs (see [BasePricer](#basepricer)). Stored only when `record_pricing_inputs = True`.
  - **Risk measures** = the pricer’s additive outputs, one per requested measure (e.g., delta, gamma, vega), which the engine scales to position risk. Stored whenever `risk_measures` is configured.

<a id="strategy-structure-atomic-leg-grouping"></a>

### StrategyStructure

A **structure** is the atomic unit of *modification*.

A `StrategyStructure` groups a set of `LegState` legs that must always be opened, scaled, and unwound together as a single unit.  
It is the natural entity for cost quotation and execution.

- **Atomic design:**  
  - `legs` – a fixed list of `LegState` instances.  
  - Leg sizes move in lockstep: `apply_deltas` is the only size-changing operation, and it applies one executed signed delta per leg. Conversion derives those deltas proportionally from the anchor, so the relative sizes of the legs are constant throughout the structure’s life.
  - No separate active/history leg lists – the whole structure is always opened or closed together.
  - Partial unwind is intended solely for risk‑management adjustments (e.g., delta hedging, dynamic hedge rebalancing). Strategy‑driven scaling‑out is always performed by closing whole structures.
  - **Contract homogeneity:** every leg of a structure shares `underlying`, `asset_class`, `instrument` and `currency`; `multiplier` is deliberately not compared. Enforced at conversion, so a structure is one quotable, one‑currency unit. A covered call or a collar mixes `instrument` (spot + option) and is therefore **two structures**, quoted and costed separately (see [Actions](#actions)).

Governing decision: [D-001](DECISIONS.md#d-001-hedge-adds-to-the-position-it-hedges-the-schema-has-a-shape-for-that).

- **Entry date and roll:**  
  - Each structure records an `entry_date` — the date it first opened, i.e. the start of its `daily_total_pnl`.  
  - Roll is not a lifecycle method.
- **No structure event log.**  `StrategyStructure` keeps no
  per-structure `event_log`, a `leg_size_changes` map, or `cost_exposures`.
  Every lifecycle fact is recorded once on the **execution log** (see [CostModel](#costmodel)):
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
    conversion (see [OrderConversion](#orderconversion)), so the structure never reconstructs a position from
    an action.

- **Cost and tags:**  `StrategyStructure` performs no cost arithmetic and holds
  no cost marker.  Structure tags are carried on the structure and are the tag
  the summary dataset uses; leg-level tags (`LegSpec.tags` / `LegState.tags`)
  are no longer read by the dataset or the order (`OrderLeg` carries no tags).

Leg-level tags are retained under D-021 (human-facing output is a valid reason for a field).

- **Analytical grouping (optional):**  
  - Underlying / instrument‑based grouping is native: the summary module can inspect the legs to determine the underlying ticker, currency pair, or asset class. No tags are needed for that.  
  - User‑defined tags: Structures can carry an optional list of string tags. Tags are copied from the `StructureSpec` when the structure is created. Tags are completely ignored by the backtester and cost model; they exist solely for the summary module.

- **Shapes:**  A structure holds one or more `LegState` legs.  Multi-leg shapes
  are intra-instrument only (see [Actions](#actions)), and every leg of one
  structure shares `currency`, so a structure is never multi-currency.  `open`
  and `apply_deltas` are the whole lifecycle; roll is not a lifecycle method.

### Trade

A **trade** is a
user-defined grouping of structures with **no single direction**; its **entry
date is fixed** from open to close (set once when the first structure is added),
and it exits when its **last** structure closes.

A `Trade` represents a strategy‑level position that may consist of one or more **strategy structures** (each an atomic grouping of instruments).  
It mirrors the backtester’s two‑list pattern: `active_structures` for currently live structures, and `structure_history` for the immutable record.

- **Internal state:**
  - `active_structures` – list of currently open `StrategyStructure` objects.
  - `structure_history` – list of **all** `StrategyStructure` objects ever added to this trade (never removed).
  - `tags` – an optional list of user‑defined string tags (e.g., `['EM_Asia', 'carry', 'live']`).  
    Tags are assigned when the trade is created (copied from the `TradeSpec`). They serve two purposes:
    - **Post‑backtest analysis:** The summary module can filter, group, and recombine trades by tag without re‑running the backtest.
    - **Signal/hedging logic:** Tags are included in the `PositionBook` snapshot (see [PositionBook](#positionbook)), so signals can read them to make state‑dependent decisions (e.g., identifying which structures are hedges vs. alpha legs).
    Tags have no effect on the core backtester loop or the cost model.
  - `entry_date: str` – the date the trade was first opened (its first structure was added).  
    Set once when the trade is created; never changes.
  - `exit_date: str | None` – the date the trade was fully closed (all structures unwound).  
    Set when the trade is removed from `active_trades`; `None` while any structure remains alive.

- **Lifecycle methods:**
  - `add_structure(structure, date)` – adds a new `StrategyStructure` to the trade. Used both when a trade is first created and later when a signal scales into a position. The structure is appended to `active_structures` and `structure_history`, and `structure.open(date)` is called.
  - `apply_deltas(structure, date, leg_deltas)` – passes one executed `(signed_delta, price)` pair per leg to `structure.apply_deltas(leg_deltas)`, so each growing leg re-weights its own entry price and the mark is never written.  When every leg reaches zero the structure is removed from `active_structures` (it stays in `structure_history`) and, if it was the trade’s last, `exit_date` is set.  A structure left with one flat leg and one live leg stays active.  Roll is not a `Trade` lifecycle method either.

- **Scaling in and out:**
  - **Scaling in** is achieved by calling `add_structure(...)` multiple times on the same trade, each time adding a new structure. (A partial add to an existing structure — `apply_deltas` with growing deltas — is reserved for hedge adjustments.)
  - **Scaling out** is achieved by applying negative deltas to one or more structures. Closing a whole structure in one action is a full-structure UNWIND; a residual is a partial unwind on the last structure.

- **P&L and risk aggregation:**  
  The authoritative P&L and risk data lives at the leg level. The `Trade` object does not store or compute aggregated values; it only holds the structures. The `Summary` and `PositionBook` consumers work from structure‑level (leg‑summed) data.

- **No cost deduction inside Trade.**  
  Cost calculation is entirely deferred to the `CostModel`, which reads the execution log and the `OrderMapping` (see [CostModel](#costmodel)).  `Trade` carries no execution linkage (`order_id` / `fill_id` / `execution_marker` were removed).

**Structures per trade.**  A trade may hold several structures; adding one is
the scaling-in path (see [Actions](#actions)), and the trade keeps a single
`entry_date` across all of them.

### PositionBook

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

- **One projection and one log.**  Each loop day builds one read-only view of
  the book: the **live tree** (`PositionBook` → `TradeSnapshot` →
  `StructureSnapshot` → `LegSnapshot`, rebuilt from `active_trades`).  The tree
  answers *what do I hold right now* — sizes, marks, risk measures and tags as
  of T-1 — so a structure that has closed is absent by construction.  Its tags
  are normalised, never deduped: a snapshot's tags are exactly the tags the
  live object holds.

No snapshot carries `exit_date`: the tree
is built from `active_trades` after `_settle_exits`, so the field would be
`None` for every element.

<a id="order-pipeline-synthesis-and-conversion"></a>

## Pipeline

What a strategy wanted, what an order is, who owns it, and the single decision point.

No order-side validation and no disposition (D-011); see [ActionGroupLog](#actiongrouplog). One decision point per order, whole-group atomicity, partial fills out of scope (D-010); see [Execution](#execution).

The day these stages run in is [One loop day](#one-loop-day); the sections below give each stage's contract.

**Layer table (netting as a future slot):**

| Layer | Input | Output |
|---|---|---|
| signal, synthesis rules | market/portfolio state | `ActionGroup` |
| order conversion | `ActionGroup` | `OrderGroup` (`orders`, 1:1 with Actions) |
| **netting — FUTURE SLOT** | orders-in | orders-out (documented only) |
| execution | an `Order` | fills |
| book application | fills | trade / structure / leg updates |
| cost | events | cost events |

### Orders

`orders.py` defines the market instruction: `OrderLeg` is one leg - `side`, `quantity` (a positive magnitude) and the resolved `contract`; `Order` is `order_id` plus a non-empty tuple of legs; `OrderGroup` is one `ActionGroup`'s orders, executed atomically.

`OrderGroup` carries an `order_group_id`, minted unconditionally at
construction, and is non-empty by construction.  It carries **no**
`action_group_id`: the group pair lives on `OrderMapping`.

`Order` carries only its own `order_id`.

### OrderMapping

The conversion sidecar: ownership edges and the group pair, written once and frozen at the end of the run.

Ownership is recorded on the frozen **`OrderMapping`** sidecar
(`backtester/order_mapping.py`): an edge `order_id → (action_id, trade_id,
structure_id)` and the group pair `action_group_id ↔ order_group_id`.
Conversion mints `trade_id` / `structure_id` for created content, appends
each edge once (never overwrites), and asserts positional invariants.

``OrderMapping`` records the ownership edge at conversion, before execution
decides.  A BLOCKED order leaves its ``order_id → action_id, trade_id,
structure_id`` edge in the mapping; consumers needing "executed only" join
with the ``ExecutionGroupLog``.  Ownership decided at conversion; outcome
decided at execution.  The single decision point is D-010
(see DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam).

**Accumulation.**  `OrderMapping` is frozen, but a run converts one batch per
day.  `Backtester` holds a private `OrderMappingBuilder`, writes edges
write-once during conversion, and freezes a single immutable `OrderMapping`
at the end of `run()`; that object is placed on `BacktestResult`.

### InstrumentLookup

`require_asset_class_config` is the single refusal for an instrument with no config: it resolves `(asset_class, instrument)` against `asset_class_configs` and raises `ValueError` naming both halves. Four call sites share it - execution's probe, conversion's new leg, the P&L step and the risk step - so the message cannot drift.

If a signal generates an instrument whose `(asset_class, instrument)` key is not present in `asset_class_configs`, the backtester raises an error immediately.

### Execution

`ExecutionBackend` is the seam: `execute_group(order_group, ctx)` decides a whole group's outcome against the loop day's market and returns one `ExecutionGroupRecord`; the engine appends it and commits only on a fill. `SimulatedExecution` is the only implementation - historical fills at the loop day's close, and the single owner of the data-availability predicate.

An execution block is a group `outcome` plus an execution-log record with `blocked_code="DATA_MISSING"` - not a separate disposition. Groups execute atomically: one failed probe blocks every order in the group, and per-order `probe_status` preserves what each order's own probe decided.

**Atomicity, partial fills and synthesis model:**

- *Group atomicity is enforced at execution (`SimulatedExecution` fill-or-block). Live execution cannot
  enforce execution-stage atomicity; in the rare case where both orders reach
  the broker and one fills while the other blocks, the live adapter records the
  group as flat (`(BLOCKED, BLOCKED, ...)`) and the trader
  unwinds manually. The cost underestimate (one unwind per occurrence) is
  bounded by the frequency of both-submitted partial fills, which is low.*
- *Partial fills are out of scope. Each order fills fully or blocks. The future
  composition mapping records quantity contributions per pre-net order, not
  per-fill allocations.*

### Actions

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
|anchor_new| = |anchor_current| + (NEW ? +q : -q)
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

**Validation split:**

- **Construction-time** (`Action.__post_init__`, data only): the matrix above,
  `quantity > 0` when present, type checks, one spec per action, and spec type
  matches shape (`TradeSpec` only on create, `StructureSpec` only on extend,
  `None` otherwise).
- **Conversion-time** (book-dependent): the partial-unwind bound
  `0 < quantity < |anchor_current|`, structure↔trade consistency, and the
  four-field contract rule for a created structure.

**Granularity.**  One `NEW` per trade creation or trade extension;
one `UNWIND` per scope addressed (a structure, a whole trade, or the whole
book).  A group may carry several `Action`s (see [OrderConversion](#orderconversion)).  There is no gate: a
structure-scoped modification is a **positive magnitude `q`** on the anchor,
converted per leg, so multi-leg and short-structure modifications are both
ordinary paths.  A full-structure unwind is the atomic close.

Synthesis attribution is carried by `provenance` alone.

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

### ActionGroupLog

- **`ActionGroupLog`** is the run's append-only emission log.  A signal
  receives the log directly and can inspect its emission history; positions
  come from the `PositionBook`.  There is no strategy-scoped view: the
  append-only behaviour is a convention, not a structural guarantee, so **a
  signal can now call `log.append()`**.  That trade-off is deliberate in a
  one-signal layer; a read-only view returns only with a real multi-strategy
  need.

History is the **action log**: `ActionGroupLog` holds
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
  wrong answer instead of an error.

**No disposition.**  An emitted `ActionGroup` has no action-layer fate, but its
record does carry the group's execution facts, written once by
`ActionGroupRecord.finalize(outcome, per_action_fill_status)`.  Write-once is a private `_finalized: bool` sentinel (never a
data field), set only after validation succeeds.

`ActionGroupRecord` carries `outcome` and `per_action_fill_status`.

The record embeds the group, so the group's id is read as
`record.action_group.action_group_id`; the record carries no id of its own.

### Synthesis

**Synthesis** (`backtester/pipeline/synthesis.py`) — the rules that mechanically
extend a day's decisions, run after the signal has emitted and before any
order exists.  A rule is `SynthesisRule(name, fn)`: `fn(records, ctx) ->
list[ActionGroup]` returns **only newly created groups**, with
`action_group_id` / `emission_date` unset.  `Synthesis.run` appends the
rule's whole batch to the action-group log in one call, which stamps it
with the declared name, and extends the working set.  The log's stamping is the
only way a rule-emitted group reaches conversion.  Synthesis may therefore only
**add**: `ActionGroupLog` has no way to edit, replace or remove a record, so
removal and replacement are inexpressible rather than checked.  A rule that
must supersede a decision will do it by appending a group that names the one it
supersedes; nothing is written over.  There is no `rules` accessor; the engine
builds `Synthesis(signal.synthesis_rules)` once per run, before the conversion
step.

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

**Reserved synthesis paths:**

- **Synthesis only adds, today.**  A rule returns newly created groups — never a
  transformation of the input — so removal and replacement are inexpressible
  rather than checked, and the log's stamping is the only way a rule-emitted
  group reaches conversion.  Synthesis auto-generates mechanical actions (roll,
  auto-unwind, hedge-rebalance) on their own schedule; scaling in/out would
  supersede a signal action with derived actions — append a new group naming the
  old one — which is why it is deferred until the naming field exists.  An empty
  `OrderGroup` is impossible by construction.
- **`AggregationContext.execution_log` / `.calendar`** are **reserved for the
  Roll / Scaling synthesis plugins, which do not exist**.  They have no
  production reader today and are deliberately kept;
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

- *Synthesis auto-generates mechanical actions (roll, auto-unwind,
  hedge-rebalance) on their own schedule; scaling in/out is deferred because it
  would supersede a signal's action with derived actions that distribute
  execution over time. Synthesis only adds: a rule returns new groups and the
  log stamps them, and `ActionGroupLog` has no way to edit or remove a record,
  so removal is inexpressible and needs no gate. A rule that must supersede a
  decision will do it by appending a group that names the one it supersedes.*

### OrderConversion

**Conversion** (`backtester/order_conversion.py`) — pure one-to-one.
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
`pricer.resolve_instrument(leg, trade_date=T)` for NEW legs; modification
legs copy `LegSnapshot.contract`.  Conversion passes the **trade date** (T):
it is a calendar anchor for tenor roll, not a licence to read T‑live market
data (see [Important conventions](#important-conventions)).  `OrderLeg` therefore carries `(side, quantity, contract)` and
`Order` carries `(order_id, legs)` — no lineage, no book target.
Ownership is recorded on the frozen **`OrderMapping`** sidecar
(`backtester/order_mapping.py`): an edge `order_id → (action_id, trade_id,
structure_id)` and the group pair `action_group_id ↔ order_group_id`.
Conversion mints `trade_id` / `structure_id` for created content, appends
each edge once (never overwrites), and asserts positional invariants.

**The `LegInput`** is built from `ContractSpec` alone: identity stamped
from the reference row, then the spec's `params` in order.  It carries no
`size`, `tags`, `structure_id` or `leg_id`.
Missing `asset_class` and a `None` resolution both fail loudly at
conversion.  A structure-scoped modification carries a positive magnitude
`q` on the anchor leg; every leg's magnitude scales by
`|leg.size| x q / |anchor|` and its direction is the action crossed with
that leg's own sign, so an unwind buys on a short and sells on a long.  A
created structure's legs must share `underlying`, `asset_class`,
`instrument` and `currency` (`multiplier` is not compared); a mixed shape
fails loudly at conversion.  A whole-book or whole-trade UNWIND fans out one
full-close `Order` per addressed structure, each with its own mapping edge.

**Multi-action groups.**  A single `ActionGroup` may carry several `Action`s.
Conversion produces one `OrderGroup` (one `Order` per action, in emission
order) and the group commits atomically.

- **Conversion-side instrument resolution (all `NEW` orders, trade-date anchor):**  
  Conversion (not commit) resolves every NEW leg: `pricer.resolve_instrument(leg, trade_date=T)`, where `leg` is the `LegInput` built from the `ContractSpec`.  
   - The returned `Contract` may be **partial** (T-live terms such as `strike` not yet written into `params`); it is stored on the `OrderLeg` and superseded by the completed copy at execution.  
   - **Anchor:** `trade_date` is `ctx.date` (the loop day T) unconditionally — there is no T-1 fallback. Tenor arithmetic anchors to the trade date; conversion still may not read T-live market data (see [Important conventions](#important-conventions)).  
   - **Nothing is discarded:** the caller sends only the spec's terms, already separated from identity, so there is no filter (see [Contract](#contract)).  `"structure_id"` and `"leg_id"` are engine plumbing and never reach `params`; `tags` is not a spec field at all.  
   - A missing `asset_class` or a `None` resolution is a **conversion-time** `ValueError` (fail loud); execution blocks only on `price()` returning `None`.  
   This step completely isolates all instrument-specific parameter resolution inside the pricer. The backtester has no knowledge of how any missing fields were filled in.

 - **LegState construction, `leg_id`, and completion (execution, T data):**  
   At execution the backend completes each leg's contract (`pricer.complete_contract(contract, T)`; a no-op for instruments with no T-live fields), prices it, and builds a `LegFill(contract, signed_size, price)`.  Commit then constructs each `LegState` from that fill:
   1. Generates a globally unique `leg_id` (e.g., a UUID); it remains unchanged for the leg's lifetime.  
   2. Uses `fill.contract` as the leg's contract and `fill.price` as both `entry_price` and the initial `current_price`.  There is no re-resolve and no fresh `price()` call at commit.

### ExecutionLog

`ExecutionGroupLog` is the run's append-only log of terminal outcomes: one record per order group, and `append(record) is record` because the record is complete before it is appended.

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

- `execution_log` – the run's append-only **execution-group log** (reset each run): one record per order group, **embedding** the `OrderGroup` it is about and carrying `date`, `outcome`, per-order `fills` and `probe_status`.  The record is complete at construction, so `append` stores the object it was handed (`append(record) is record`) and the mappings inside are shared, not copied.  Data-availability blocks live here (`blocked_code`).

## Signals

The alpha interface: what a signal sees, what it emits, and nothing else.

One signal per run and identity is the instance (D-012); see [BaseSignal](#basesignal). The signal is stateless and gated on the instrument's tradable calendar.

<a id="signal-abstract-and-example"></a>

### BaseSignal

A signal **emits action groups**, not orders: the mechanical translation from an
`ActionGroup` to an `OrderGroup` of `Order` objects is synthesis's job (see [Synthesis](#synthesis)).

The object a signal emits is an `ActionGroup`; the pipeline stage that turns it
into orders is **action group synthesis**, recorded in the `ActionGroupLog`.

- **`BaseSignal`** is an abstract class with one method:
  `generate_action_groups(data_view: DataView, action_group_log: ActionGroupLog, position_book: PositionBook) -> list[ActionGroup]`.
  It carries no `strategy_id`: a run has one signal, so identity is the
  instance itself.  Strategy tagging is re-added at the ingestion boundary
  (`StrategyRun(strategy_id, result)`), where it has a real consumer.
  The one-signal rule is D-012
  (see DECISIONS.md#d-012-one-signal-per-run-identity-is-the-instance).
  It returns :class:`ActionGroup` objects (one per action scope).  There is no
  `requires_portfolio_state` / `requires_trade_history` flag and no
  `generate_signals()`: the loop always builds the T-1 position book and never
  a trade history, so the flags that used to gate the snapshot are gone.

- **`BaseSignal.is_tradable(date, tickers) -> bool`.**  True iff every ticker's
  tradable calendar is open on `date`.  It reads the provider, which resolves
  each ticker's tradable calendar from **reference data** via
  `CalendarProvider.is_instrument_tradable` (see [CalendarProvider](#calendarprovider)).  A ticker with no instrument
  reference row is **fail-closed** (a configured provider raises
  `FileNotFoundError`); a signal constructed with no provider is
  **calendar-blind** and returns `True` for every date.  Signals call it before
  emitting, so the engine needs no check stage and a closed day is silent.

- **The signal is stateless** and calendar-unaware: it derives "am I in this
  position?" from the `PositionBook`, not from serialized state, so a
  continuation run is reproducible.

- **Sizing (fractional, T-1).**  Notional → shares happens in the signal, at the
  T-1 reference observation (the last real observation at or before the cutoff,
  no staleness bound), with no rounding.  Lot rounding and multiplier math have
  no shared helper; keeping the calculation in the signal layer avoids
  introducing target-vs-actual
  reconciliation mismatches that would occur if conversion rounded lots.  The
  observation date is persisted on the structure (`StructureSpec.reference_price_date`),
  so a later reviewer can see exactly which day's price sized each trade.

- **Separation of alpha and execution.**  The alpha signal emits
  `ActionGroup`s.  A synthesis stage (see [Synthesis](#synthesis)) runs the rules the signal declares,
  then conversion turns each record into an `OrderGroup` of `Order` objects,
  which pass straight to the execution seam (see [Execution](#execution)).
  There is no strategy-layer check stage and no rejection path.  The signal
  never builds an order.

#### The example signal (demonstration only)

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

## Engine

Configuration, the daily loop and its four steps, and the result.

The loop runs P&L (backward) -> signal (now) -> risk (forward); see [One loop day](#one-loop-day). Cost is not computed at commit; see [Commit](#commit).

### Config

- The backtester is initialised with a single configuration object (`BacktestConfig`) that bundles all settings:
  - `signal` – the `BaseSignal` instance that generates action groups.
  - `start_date`, `end_date` – the simulation period.
  - `calendar_provider` (required, no default) and `simulation_calendar_codes` – the union simulation calendar (see [CalendarProvider](#calendarprovider)).
  - `data_feed` – the feed the daily T-1 `DataView` draws from and the source of the instrument reference row the order-side conversion reads (`get_instrument_metadata`, `get_series_calendar`; see [CalendarProvider](#calendarprovider) and [DataFeed](#datafeed)).
  - `execution_backend` (default `None` → `SimulatedExecution`) – the backtest/live parity boundary (`backtester/execution.py`).  There is no converter object on the config: the pipeline is built from the signal's `synthesis_rules` on every run.
  - `asset_class_configs` – a dictionary mapping each **`(asset_class, instrument)`** tuple to an `AssetClassConfig` dataclass.  The key is built from the resolved `Contract`'s identity fields, which reference data stamped at conversion; a config entry is selected by both the broad class (`equity`, `fx`, `rates`) and the specific instrument (`spot`, `future`, `option`, ...).  
    An `AssetClassConfig` contains:
    - `pricer` – the `BasePricer` instance responsible for pricing all instruments of this asset class.
    - `risk_measures` – a list of PnL decomposition/risk measures to compute for all instruments of this type (e.g., `['mtm','carry']` for FX forwards, `['delta','gamma','vega']` for options). An empty list means no decomposition.
    - `pnl_calculator` – an **optional** instance of `AssetPnlCalculator`; the decomposition path is not built.  `risk_measures` alone is enough to store risk data: the daily risk step writes `pricer.risk_measures(...)` into `LegState.risk_measures`, and the snapshot carries the latest value whether or not a calculator exists.  Only P&L decomposition needs a `pnl_calculator`, and that path is not built; if `None` or absent, no decomposition is performed.
    - `record_pricing_inputs` – an optional boolean (default `False`). If `True`, the pricer is instructed to return the raw pricing inputs (e.g., implied vol, forward price) that were used on each date. These are stored on `LegState.pricing_inputs`.

    `pnl_calculator` must be `None` until the P&L-decomposition path exists. `Backtester` raises `NotImplementedError` if any `AssetClassConfig` sets it non-`None`; the field is kept so the forward shape stays stable.

### PnL

Step 1 of the loop, run first because the book the signal reads is projected from the marks this step writes.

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
         - **PnL decomposition is not built.**  No `AssetPnlCalculator` exists and `LegState` carries no component-P&L series; `Backtester.__init__` raises `NotImplementedError` when any `AssetClassConfig` sets `pnl_calculator`, which is what makes the absence loud at construction instead of silent in the output.  The risk measures the block below consumes *are* collected today — by the risk step (see [Risk](#risk)), from `risk_measures` alone.  What follows is the intended shape, not current behaviour:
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

### Risk

3. **Compute risk at T (forward‑looking):**  
   After all trades have been updated, for each remaining structure in `active_trades`, call `pricer.risk_measures(...)` for each leg to obtain current Greeks and other risk metrics (skip if the pricer returns `None`). Store these values on the `LegState`, scaled by the contract's multiplier and the leg's `current_size`, so each series is position-level and a structure-level sum is a position-level sum. They are stored so tomorrow's snapshot can read them; the PnL-decomposition
   path that would also consume them is not built, and no delta-hedging logic
   exists.

   The step runs after commit, so `current_size` is the end-of-day position; a structure flattened today is padded with `0.0` by `_commit_apply`, the second writer of the series.

   *Implementation note:* This risk computation uses the **post‑trade** portfolio — after all `NEW` and `UNWIND` orders for day T have been executed. Positions opened or modified today are included, ensuring that the stored greeks accurately represent the portfolio’s risk at the close of day T. This is essential for correct PnL decomposition on day T+1 and for any future delta‑hedging logic.

### Commit

The book applies what was executed, never a spec: commit reads the action record's fills and the mapping, and settles exits at the end of the group.

**Empty-trade removal and `exit_date` settle at the end of the commit.**  After
every action in a group is applied, `_settle_exits(date)` clears a stale
`exit_date` on any trade that is non-empty again (a trade emptied by an UNWIND
and re-populated by a later action in the same group is alive), then prunes
trades with no active structures.  A trade legitimately exited in the commit
has no active structures and keeps its `exit_date`.  Consequence: an
empty-but-unremoved trade is **same-day re-openable**, and that path is now
implemented.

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

- **`ROLL` orders:** not an action type.
- Tags are applied only when a new trade is created. For existing trades, tags remain unchanged.

- **Cost is not computed at commit.**  The commit phase writes no cost exposure and no event log; cost is derived after the run from the execution log (see [CostModel](#costmodel)).  `pricer.compute_cost_exposure` remains available to a cost calculator but is never called by the framework.

Commit is **fail-loud, not
transactional**: every check sits where the fact it protects is used —
`_commit_apply` for the trade/structure lookup, `_assert_fills_match` for
the fill-to-leg alignment, `StrategyStructure.apply_deltas` for the size
arithmetic — and a mid-commit abort still has no rollback; multi-action
groups do not change that contract.

### Backtester

- **Internal state:**
  - `active_trades` – list of currently open `Trade` objects. These are the *only* positions that are marked to market each day.  
    Each `Trade` object holds the relevant `StrategyStructure`(s) and their `LegState` legs, and accumulates P&L, risk, and event history.
  - `trade_history` – list of **all** trades ever opened. A trade is added to `trade_history` when it is first created and **never removed**.  
    After a trade is closed, it remains in `trade_history` in its final state; it is simply removed from `active_trades`.  
    `trade_history` provides the immutable, complete audit trail for post‑backtest analysis.
  - `action_group_log` – the run's append-only **action-group log** (reset at the start of each run): every emitted group plus the facts written once by `ActionGroupRecord.finalize`: `outcome` and `per_action_fill_status` (per-action, per-structure `LegFill` tuples).  The log also stamps one `action_id` onto each action, so the id chain is `action_group_id → action.action_id`, paired to `order_group_id` on `OrderMapping`.
  - `execution_log` – the run's append-only **execution-group log** (reset each run): one record per order group, **embedding** the `OrderGroup` it is about and carrying `date`, `outcome`, per-order `fills` and `probe_status`.  The record is complete at construction, so `append` stores the object it was handed (`append(record) is record`) and the mappings inside are shared, not copied.  Data-availability blocks live here (`blocked_code`).
  - `order_mapping` – the frozen conversion sidecar (frozen from a private builder at the end of `run()`), placed on `BacktestResult`.

- **No pre‑defined instrument universe.** The backtester does not hold a list of instruments ahead of time.  
  Instruments are created dynamically from the orders a signal's **`ActionGroup`s** become: the signal emits action groups, synthesis (see [Synthesis](#synthesis)) converts them into `Order` objects, and each `Order` specifies the `Contract` (ticker, asset class, multiplier, etc.) that the backtester uses to open a new `Trade`.  

- **Daily loop order:**  
  For each trading day T (as determined by the `CalendarProvider`'s union simulation calendar — `BacktestConfig.calendar_provider.trading_days(simulation_calendar_codes, start_date, end_date)`):

1. **Compute PnL** - see [PnL](#pnl).

2. **Request and execute today’s orders (the action-group pipeline):**  
    There is no `signal.generate_signals()` call. Each day the loop:
    1. builds the T-1 `DataView`, the `PositionBook` and the `AggregationContext`;
    2. calls `signal.generate_action_groups(data_view, action_group_log, position_book)` — the live log and book directly;
    3. appends the returned groups to the **action-group log** (`action_group_id`, `emission_date` and one `action_id` per action are stamped at emission, group and actions in a single `replace`; the loop asserts the emission date is `T`);
    4. runs the **synthesis stage** over those records (`Synthesis(signal.synthesis_rules).run(records, ctx)`; see [Synthesis](#synthesis)) — a rule may only add groups, and the stage runs even on a day the signal emitted nothing;
    5. runs **order conversion** (see [OrderConversion](#orderconversion)), producing a `tuple[OrderGroup, ...]` — one OrderGroup per record, positionally aligned, with the count asserted immediately — each holding `Order` objects with their own `order_id`; conversion also writes ownership edges and the group pair into the run's `OrderMapping` builder;
    6. for each record/OrderGroup pair **in order**, dispatches the group to the **execution seam** (`backtester/execution.py`) — the execute → append → finalize → commit ordering lives in one function, `_dispatch_order_group`.

    - **No rejection path.**  A group either fills (and commits) or blocks at execution.  The group's `outcome` and `per_action_fill_status` are written once by `finalize`.  A missing price (no observation on that calendar-valid day) is a group outcome: the execution backend decides it, the engine writes one execution-group record `blocked(code="DATA_MISSING")` (plus the single warning) and does **not** commit to the book.  An order built but blocked is discarded before persistence — never added then removed.  The signal is responsible for not emitting on a closed market (see [BaseSignal](#basesignal)).
    - *Implementation note:* the position book and trade-history snapshot are now built **every** day (the `requires_*` gates are gone), an O(#trades) cost that is negligible at strategy trade counts.

    - *Snapshot risk:* `build_position_book` copies
      each measure's latest `LegState.risk_measures` value into
      `LegSnapshot.risk_measures` through `_snapshot_risk_measures` (a fresh
      dict each call; an empty series, or a `NaN` latest value, is omitted
      rather than handed to the signal).  `_compute_risk_for_date(T)` runs
      immediately before the snapshot, so the value carried is that date's.
      The book is the signal's only view of risk (see [PositionBook](#positionbook)), which is why the copy
      matters: without it a hedge signal cannot see the delta it is hedging.
      `component_pnls` is still hardcoded empty and follows `pnl_calculator`.

3. **Compute risk** - see [Risk](#risk).

4. **Move to next day.**

- After the backtest loop, `run()` returns a **`BacktestResult`** — a frozen dataclass containing:
  - `trade_history: tuple[Trade, ...]` — every trade ever opened (immutable).
  - `trading_days: tuple[str, ...]` — the full simulation calendar (date strings).
  - `active_trades: tuple[Trade, ...]` — any trades still open at simulation end.
  - `last_processed_date: str` — the final date processed (empty string if no trading days).
  - `execution_log: tuple[ExecutionGroupRecord, ...]` — the run's execution records, each complete at construction.
  - `action_group_log: tuple[ActionGroupRecord, ...]` — the run's emitted action groups, one record each, finalized in place.
  - `order_mapping: OrderMapping` — the frozen conversion sidecar; an empty run returns an empty mapping.
  This single object is the durable output: it carries every trade and its positions, both logs' records (`action_group_log`, `execution_log`) and the `OrderMapping`. The caller passes `result.trade_history`, `result.execution_log` and `result.order_mapping` to `Summary.generate(...)`. Resuming a run from it is **not implemented**: `run()` resets its logs and book unconditionally, and a continuation needs the action log seeded into a fresh run so a signal's `ctx.action_group_log` sees the prior history . The backtester itself has no dependency on the `Summary` or `CostModel`.

- **No cost or summary logic inside the backtester.** Execution facts are recorded on the execution log but not costed; the `Summary` and `CostModel` are entirely external. This allows changing cost assumptions, FX rates, metric specs, or filtering rules without re‑running the simulation.

- **Immutability:** `BacktestResult` uses tuples to prevent accidental addition/removal of items after a run. The individual `Trade`, `StrategyStructure` and `LegState` objects are not recursively frozen: no deep-freeze protocol is implemented, so a saved object can still be mutated. `Summary` only reads, so a deep freeze would not change it.

## Analysis

Everything after the run: dataset, currency, missing data, cost, reports.

Cost and FX are post-processing, and a spec change never re-runs the loop (D-013, D-006); see [CostModel](#costmodel) and [BaseCurrency](#basecurrency).

### StructureDataset

**Dataset unit: the structure.**  `Summary` dataset is one row per **structure**, not per leg.  Each row carries
`trade_id`, `trade_entry_date`, `structure_id`, `ticker`, `currency`,
`underlying`, `tags` (structure tags), `gross` (the signed sum of the
structure's leg daily P&L series), `cost` (the structure's log-derived cost
series, zero-filled), `net` (`gross − cost`), and `*_ts` (the per-leg sum of
each risk measure).
The per‑leg keys `leg`, `leg_id`, `multiplier`, `params`, and `pricing_inputs`
are no longer emitted.  Leg P&L series in one structure must share a length and
index; a mismatch raises with the structure id.

### BaseCurrency

The conversion itself is step 4 of `Summary.generate` (see [Summary](#summary)); this section owns its inputs and outputs - the FX factor each structure is converted with, and the columns and views that expose it.

The base‑currency series from all structures are then aggregated to form the single portfolio‑level equity curve, attribution tables, and risk summaries. Portfolio‑level reports (`equity_curve`, `metrics`, `drawdown_table`, `hit_ratio`, `periodic_metrics`, `trade_summary`) always consume the base‑currency dataset.
The FX spot factor used for each conversion is included in the by‑underlying base‑currency sub‑reports (as an additional column, e.g., `fx_EURUSD`), so that the user can distinguish FX‑driven P&L from underlying‑driven P&L.  The overall portfolio equity curve does not carry FX columns. The factor rides the sub-report's `StructureDataset` (`dataset.fx`), not the `build()` call: only the report that knows which view it is building sets it, and every other report reads `None`.
`by_underlying` accepts a `currency` key (`"base"` default, `"local"`, or `"both"`) to emit base‑currency, local‑currency, or dual (suffixed `_local`) per‑underlying sheets.

An underlying that **spans currencies** is base‑only: the base dataset is already converted per structure, so no single `fx_` column applies and no local report is produced.  Under `currency="local"` such a group raises (`ValueError`); under `"both"` the secondary local pass skips it.  Grouping the two conditions in one place is what keeps a multi‑currency underlying from silently producing a mixed‑currency sheet.

If `fx_provider` is `None`, no cross‑currency aggregation is performed. Local‑currency series are kept separate, and any report that inherently requires a single‑currency portfolio (e.g., `'equity_curve'`, `'metrics'`, `'drawdown_table'`) will either be omitted or produced in a per‑underlying/currency breakdown.

**Hedged‑notional assumption.** The initial notional is assumed to be hedged, so FX movements affect only the profit and loss of the position, not the principal. The `capital` parameter is always in the base currency.

### MissingData

- `missing_data_mode`: string, `'allow_partial'` (default), `'all_or_nothing'`. Applies to **all** reports in this run. To compare different missing‑data modes, call `generate()` again with a different value.

  - `'allow_partial'` (default): Structure NaNs in P&L series are treated as zero; the true economic P&L is preserved. Risk series (`*_ts`) are zero‑filled at aggregation (`fillna(0.0)`), so a missing risk day reads as a measured zero — the registered defect described under step 2 below. It now fires for **genuine local** gaps only: an FX gap is bridged by the carried rate (step 4) and never reaches aggregation as `NaN`.
  - `'all_or_nothing'`: For every trade, if any structure has genuine missing data on a day, the P&L of all structures in that trade is zeroed and deferred to the next valid trading day. This prevents one‑sided P&L moves from creating artificial drawdowns. Risk series (`*_ts`) are forward‑filled within the trade with the last known value on those days. Structures from different trades are not affected by each other. An **FX gap is not missing data**: the rate is carried before conversion (step 4), so the day reports a bridged value instead of being zeroed and deferred.

**Alignment implementation.**  The `'all_or_nothing'` mode is
`missing_masks` + `apply_missing_masks` over
`group_structures_by_trade`: per trade, union the structures' genuine `NaN`
masks on the trading-day index (`missing_masks`), then re-derive each P&L
series from the masked cumulative sum so the deferred day lands on the next
valid day, and forward-fill `*_ts` series before reindexing them
(`fill_value=0.0`) — `apply_missing_masks`.  **The masks are computed once**,
from the local-currency rows before any mutation, and the same dict is applied
again to the converted rows: a local gap on a live, moving-rate day still
produces a base-currency revaluation that has to be suppressed.  Applying a
mask twice is a no-op: `*_ts` series are idempotent by nature (forward-fill of
a filled series, reindex of an aligned one), and the P&L branch short-circuits
once no masked day carries a value.

**Extensibility for future series types:**

The adjustment logic in `'all_or_nothing'` mode automatically handles any new time‑series fields stored on a leg, based on their naming convention:
- Series ending in `_pnl` (component P&L) follow the same cumsum‑drop‑diff deferral as gross/cost/net.
- Series ending in `_ts` (the risk-measure time series) receive a forward‑fill on masked days.
In `'allow_partial'` mode this pre-pass does not run.
No changes to the `Summary` code are required when new decomposition or risk measures are added; only the pricer and backtester need to populate the new fields.

### CostModel

Transaction costs are fully decoupled from the backtester’s daily P&L loop and
are **derived from the execution log**, not from a per‑structure event log.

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
  guarantee a key exists.
- **Cost calculators are keyed by `(asset_class, instrument)`** -- the same key
  shape the dispatcher uses, so the calculator is selected by both the broad
  class and the specific instrument.  Equity spot: a fixed bps on notional;
  options: e.g. a function of vega; swaps: e.g. a function of dv01.  An unknown
  tuple raises: `compute_costs` refuses an order it cannot cost rather than
  reporting it as free, and a calculator returning `0.0` is the explicit way to
  say an instrument is free.  Because the key comes from the
  order's first leg, a combination quoted as one package would need the
  calculator chosen by structure composition, which is deferred.
- **Extensible from fixed to dynamic models.**  A calculator may take the
  optional `data_feed` for time/size/market‑dependent cost without any change
  to the backtester or trade classes.

**Cost gaps are refusals, not silences.**  `CostModel.compute_costs` refuses
an order it cannot cost, in four places: no calculator for the
`(asset_class, instrument)` pair; an order with no legs; a `FILLED` record
that carries no fills for the order; an ownership edge with an explicit `None`
structure id.  Each raises `ValueError` naming what it refused — the
`order_id`, or the pair.  A `BLOCKED` group is still skipped: it has no costs
by definition.  `compute_cost` still returns a plain `float`, but an
understated series is now unreachable: either every filled order is costed or
the run stops.  The `cost_data_gaps` series is retired with the
skips — there is no silent gap left to report.

**The default `EquityCostCalculator`** takes a `bps` argument and charges
`sum(abs(fill.price × fill.signed_size)) × bps / 10000` per order. The `abs()`
makes cost a positive charge on both opens and closes, for longs and shorts
alike, which is the only part of the arithmetic that is not obvious.

Derivative cost models (vega/dv01) are out of scope.

### Reports

**Standard reports:**

Standard reports are predefined templates that compute specific, well‑known outputs. They can optionally be restricted to a subset of columns and configured with report‑specific parameters.

| Report name       | Description | Options | Available `'include'` groups |
|-------------------|-------------|---------|------------------------------|
| `'equity_curve'` | Daily portfolio‑level equity series. | `include` | `'gross'` (cumulative gross P&L), `'cost'` (cumulative cost), `'net'` (cumulative net P&L), `'decomposition'` (daily P&L decomposition, if configured). On the per-underlying base-currency sheets only, the curve also carries the spot FX rate that underlying's rows were converted with (e.g., `fx_USDJPY`); the portfolio-level curve never carries FX columns. **When `capital` is provided:** `'gross_pct'`, `'cost_pct'`, `'net_pct'` — cumulative P&L expressed as a percentage of capital. If `'include'` is omitted, all groups are produced. |
| `'by_underlying'` | One sheet per underlying instrument. | `include` | `'include'` is a **dictionary** mapping metric groups to their sub‑report configs. The keys are **every registered report except `'by_underlying'` itself**, and that membership is derived from the report registry at build time — registering a report is the only act needed for it to appear in each underlying's block, because there is no second list to keep in step. The consequence is that every registered report must be scopable to a single underlying; a report defined over the whole book would need an explicit exclusion. `'risk'` is listed below ahead of the report itself, as a specification. Current sub‑configs:<br>• `'equity_curve'`: `{'include': ['gross','cost','net','decomposition']}`<br>• `'trade_summary'`: `{'include': ['tags','gross_pnl','cost','net_pnl','underlying','holding_days']}`<br>• `'risk'`: `{'include': ['greeks']}`<br>• `'drawdown_table'`: `{'include': ['gross','net'], 'top_n': <int>}`<br>• `'hit_ratio'`: `{'include': ['gross','net'], 'timeframe': 'yearly'\|'monthly'}`<br>• `'metrics'`: `{'include': ['sharpe_gross', …], 'annualization': <int>}`<br>• `'periodic_metrics'`: `{'include': ['sharpe_gross', …], 'timeframe': 'yearly'\|'monthly', 'annualization': <int>}`<br>`'by_underlying'` does **not** accept a `'filter'` key directly. Wrap it in a report group to filter. |

| `'trade_summary'` | One row per trade with key attributes and P&L. | `include` | `'tags'`, `'gross_pnl'`, `'cost'`, `'net_pnl'`, `'underlying'` (comma‑separated tickers), `'holding_days'` (trading days alive, business days only). **When `capital` is provided:** `'gross_pnl_pct'`, `'cost_pct'`, `'net_pnl_pct'` — trade‑level P&L expressed as a percentage of capital. Trade ID, entry date, and exit date are always included regardless of `include`. If `include` is omitted, all groups are shown. |
| `'hit_ratio'`     | Hit ratio over a configurable timeframe, computed per trade (by entry date), not per day. | `timeframe` (default `'yearly'`), `include` | When `include` is specified, it controls which columns are produced. Supported values: `'gross'`, `'net'`, `'total_trades'`. If omitted, all three are produced. `total_trades` shows the number of trades started in each period and the overall total. The output DataFrame is indexed by the time group (e.g., year) with an additional `"total"` row at the bottom that is the hit ratio computed across **all** trades (not the average of the group ratios). |
| `'drawdown_table'`| Top N drawdowns with dates and underwater days. | `top_n` (default 10, integer ≥ 1), `include` | Same `include` logic as `'hit_ratio'`: controls gross vs. net drawdowns. |
| `'metrics'`       | Standard scalar metrics (Sharpe, Calmar, annualized return, max drawdown, return, hit ratio). | `include`, `annualization` (default 252, integer 1–365) | `include` specifies which metrics to compute (e.g., `['sharpe_gross', 'max_drawdown_gross']`). Each metric can be requested in `'gross'` or `'net'` form by adding a suffix (e.g., `'sharpe_gross'`, `'sharpe_net'`). If `include` is omitted, all available metrics are produced in both gross and net versions.<br><br>**Always available:** `return_gross`, `return_net` — total gross/net P&L over the whole simulation period (absolute dollar value).<br>**When `capital` is provided:** `annualized_return_gross`, `annualized_return_net` — annualised return expressed as a percentage of capital; `return_pct_gross`, `return_pct_net` — total return as a percentage of capital; `max_drawdown_pct_gross`, `max_drawdown_pct_net` — max drawdown as a percentage of capital; `capital` — the capital value used for percentage computations. |
| `'periodic_metrics'` | Periodic breakdown of the same scalar metrics as `'metrics'`, computed over configurable time periods. | `timeframe` (default `'yearly'`), `include`, `annualization` (default 252, integer 1–365) | Same `include` groups as `'metrics'` (return, Sharpe, max drawdown, Calmar, and when `capital` is provided, annualized return, return_pct, max_drawdown_pct). Hit ratio is **not** included (see `'hit_ratio'` for that). The output DataFrame is indexed by the time period (e.g., year) with an additional `"total"` row at the bottom computed from the full simulation series. |

**Output format for `'by_underlying'`:**

When `'by_underlying'` is requested, the `Summary` returns a dictionary keyed by `contract.underlying` (not by ticker, so two tickers on one underlying share a group). Each value is itself a dictionary containing one DataFrame per requested metric group (e.g., `'equity_curve'`, `'drawdown_table'`, `'hit_ratio'`, `'metrics'`). The groups present depend on the `'include'` parameter. Within one underlying's block, sheets are emitted in report‑registry order — the order the reports are declared in `_registry.py` — not alphabetically and not in the order of the `'include'` mapping.

In file/sheet naming, the underlying is used directly as the sheet name (e.g., `HSI`, `SPX`). If the `by_underlying` report is inside a group, the group name is prefixed as usual (e.g., `momentum_HSI_equity_curve`). This keeps names short and matches the familiar convention of using the underlying as the identifier.

All standard reports return their results as separate DataFrames (or sheets, if Excel output is specified). If you want a single combined table — for example, an overall metrics row alongside per‑underlying metrics — concatenate the relevant DataFrames yourself. This keeps the `Summary` focused on data production, not presentation.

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

- A `BaseMetricCalculator` ABC and registry (`backtester/analysis/metrics_registry.py`) provide pluggable metric calculators for sharpe, max_drawdown, return, return_pct, annualized_return, calmar, and hit_ratio. The shared helper `compute_metrics_row` is used by `MetricsReport` and `PeriodicMetricsReport`; it imposes no ordering of its own — the caller passes the column order — and an unknown metric name raises `ValueError` before anything computes. The registry's default order is `default_metric_names()` (every metric, the `_pct` family last). Capital‑dependent metrics (annualized_return, return_pct, max_drawdown_pct) are automatically excluded when no capital is set.
- A `BaseReport` ABC and registry (`backtester/analysis/reports/`) provide pluggable report classes for each standard report: equity_curve, trade_summary, metrics, periodic_metrics, hit_ratio, drawdown_table, and by_underlying. The `REPORTS` dict lives in `_registry.py`, which `__init__.py` re-exports, and maps string names to concrete report classes. Each report declares `config_schema`, one validator per key, and `spec_validation` reads it from the class, so adding a report needs no edit there.

- Adding a new metric or report requires only a new class and a registry entry; the `Summary`'s dispatch code never changes.

### SpecValidation

`validate_spec` checks the spec dict once, at construction: an unknown report name raises, and a key the report does not declare raises, because each report class declares its own `config_schema`.

A report is left out by omitting its key; `None` is not a second way to disable one, and every key in its config must be one the report declares. `include` is either absent — meaning all — or names at least one entry.

A report group exists to scope a filter: `filter` is **required** and must be callable, and every report inside the group sees the trades it admits, conjoined with any filter above it. A group without a filter is refused at construction — it would emit a duplicate of its parent's reports under a new name, which is never what was meant.

### ReportWriter

- `output`: optional output configuration.  
  - `'format'`: `'excel'`, `'csv'`, or `'parquet'`.  
  - `'path'`: the file path to write to.  
  For Excel, each report becomes a separate sheet within a single workbook. The path must include the `.xlsx` file extension (e.g., `'results/backtest.xlsx'`).  
  For CSV/Parquet, `path` is a directory (e.g., `'results/'`) — each report becomes a separate file within that folder. No file extension is needed.  
  An output name is the underscore‑joined path of all enclosing group names, the report name, and for `'by_underlying'` the underlying ticker. The string `by_underlying` does **not** appear in the output name; it is a report template, not a naming component.  
  Reports are returned as a dictionary of DataFrames, keyed by their output names.

Parameters that affect computation (annualization, cost inclusion) are specified per report, not globally, so that only the reports that need them carry the extra configuration.

### Summary

The `Summary` class provides standard reports – predefined templates for common analyses. For raw data extraction, `DataExtractor` is specified but not built.

**Summary specification (the spec dict):**

The `Summary` constructor takes a single dictionary with the following keys:

- `reports`: a dictionary that defines the reports to generate.  
  - The dictionary may optionally contain a top‑level `'filter'` key – a callable that applies to every report in this dictionary.
  - Every other key is either a **report name** or a **group name**.
    - If the key maps to a dictionary that itself contains a `'reports'` key, it is treated as a **report group**. A group must have a `'filter'` key, which applies to all reports inside it.
    - Otherwise, the key is a **report name**, and its value is the report config (which may be `True` or a sub‑dictionary with options like `'include'`, `'annualization'`, etc.). Reports do **not** accept a `'filter'` key; filtering is handled entirely by the root filter and group filters.

  Groups can be nested arbitrarily. A report’s effective filter is the logical AND of the root `'filter'` and the filters of all enclosing groups.

**`generate()` cost sources.**  `generate(trade_history, cost_model,
trading_days, ..., execution_log=None, order_mapping=None)` derives the cost
map from `cost_model.compute_costs(execution_log, order_mapping)`.  If a
`cost_model` is supplied without both sources, `generate` **fails loud**.
`generate` builds the structure rows once, converts them to the base currency
when an `fx_provider` is supplied, and passes both lists to the report tree;
nothing is retained on `Summary`.  Per-structure inspection belongs to the data extractor,
which is not built yet.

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

   2. **Aggregation and missing‑data handling:** Apply the `missing_data_mode` semantics defined in [MissingData](#missingdata) (`'allow_partial'`, `'all_or_nothing'`). In `'all_or_nothing'` mode, a day on which any structure of a trade has genuine missing data reports zero for that trade; each structure's P&L for that day is carried into the next valid day by the cumsum‑drop‑diff, so the trade's total is re‑timed, not reduced. In this mode risk series (`*_ts`) are forward‑filled by `apply_missing_masks`; under `allow_partial` they are zero‑filled by `get_daily_series`, a separate registered defect. That defect now fires only for **genuine local** gaps: an FX gap is bridged by the carried rate (step 4) and never reaches aggregation as `NaN`.

  3. **Cost application:** `CostModel.compute_costs()` returns a dictionary mapping `structure_id` to a per‑structure daily cost series, each in the structure's local currency. For each structure in the trade history, the `Summary` looks up that structure's cost series and computes its local net P&L as `net_local = gross_local - cost_local`. A structure with no entry costs zero; after (see [CostModel](#costmodel)) that happens only when no `CostModel` is configured at all, because a configured model either costs every filled order or raises.

  4. **Base‑currency conversion (if `fx_provider` provided):**  
     If `fx_provider` is not `None`, for each leg whose `currency` differs from `base_currency` (default USD):
       - The cumulative local P&L series (gross and net) and the local cost series are converted by the **cumulative‑spot method**: `cum_base = cum_local × factor_used`, then daily values are recovered by differencing. This makes the conversion path‑independent and preserves the true economic P&L: the second term `cum_local(d‑1) × (f(d) ‑ f(d‑1))` is the FX P&L on the running position.
       - Any **component PnL** series (e.g., `delta_pnl`, `gamma_pnl`) are converted with the same cumulative method.
       - **Risk measures** (e.g., `delta_ts`, `gamma_ts`) are converted by multiplying each day’s value by the day’s spot factor, producing base‑currency greeks that are directly comparable across all legs.
       - A missing observation in the FX factor series is bridged with the **last known rate** (`factor_used = factor_aligned.ffill()`) *before* conversion: the rate is carried, the converted P&L is not, so a gap day still reports the FX P&L on the running position and the cumulative‑then‑difference method is unchanged. The raw factor (gap intact) is what stays cached in `self._aligned_fx_factors` and what the `fx_<pair>` column reports, so that column is **diagnostic**: on a gap day the total uses the carried rate, and `local × fx_` will not reconcile with that day's converted value. There is no staleness bound, consistent with `reference_price`. An all‑`NaN` factor is treated like a missing pair: warn, leave the structure unconverted. A missing pair file (provider returns `None`) leaves the structure in its local currency with a warning rather than producing an all‑zeros series.
       - Conversion runs **after** missing‑data handling and cost application have been applied to the local‑currency structure data (steps 2 and 3). The `'all_or_nothing'` masks are computed **once**, from the local rows before any mutation (`missing_masks`), and applied twice (`apply_missing_masks`): locally, then to the converted rows with the same dict. The second apply is still needed — a local P&L gap on a live, moving‑rate day produces a base‑currency revaluation of the running position, which must be suppressed on that day rather than reported. Base‑currency rows are shallow copies that share their Series with the local rows, so for them the second apply is a no‑op: a masked day already holds `0.0` and there is nothing left to defer. In `'allow_partial'` mode NaN is handled implicitly by aggregation (`fillna(0.0)`).

  5. **Report generation:**  
     - Standard reports are built using predefined logic. Filters from the root `reports` dict and from any containing groups are applied. Reports do not have their own `'filter'`; all filtering is handled by the root and group levels. The data is then aggregated according to the report’s `include` spec.

- All of this runs on the **already‑saved `trade_history`** — no backtest re‑run is needed. You can change any part of the spec and call `generate()` again immediately.

**Extending the Summary module:**

- Add a standard report by writing a `BaseReport` subclass and registering it in `REPORTS`; `Summary`'s dispatch code never changes. For raw data extraction, extend the `DataExtractor` class instead (not built yet).
- The `Summary` class is a plain Python object; you can subclass it or compose it with your own analysis functions.

**Internal architecture:**

- The `Summary` class owns only the shared state (structure data, trading days, capital, missing‑data mode) and exposes public caching helpers (`get_daily_series`, `get_cumulative_series`, `get_trade_totals`) to all registered reports. It dispatches report generation through the `REPORTS` registry with no hard‑coded `_build_*` methods.

## Constructing a run

The objects are created once, in the order below, and reused across the backtest and any validation folds.

1. Create the `DataFeed` with a `CsvBackend`.
2. Create the typed data providers, passing each the `DataFeed` (see [TypedProviders](#typedproviders)).
3. Create the pricers, passing each only the typed providers it requires (see [BasePricer](#basepricer)). A pricer takes no `CalendarProvider` and never decides whether a day is tradable. Where an instrument has terms, the pricer resolves them from the trade date — a `1M` tenor matures one month from T — and may fill T-live terms at execution.
4. Create the `CalendarProvider`, passing it the `DataFeed`. Holidays are served through the backend contract exactly like prices, so it is built the same way as the typed providers (see [CalendarProvider](#calendarprovider)).
5. Create the signal, passing it the `CalendarProvider` if it should gate on tradability. It reads market data only through the T-1-clamped `DataView` the loop builds.
6. Assemble the `asset_class_configs` dictionary. Each entry's `AssetClassConfig` bundles the `pricer`, the `risk_measures` list and `record_pricing_inputs`; `pnl_calculator` stays `None` until a P&L decomposition exists.
7. Create the `Backtester` with the config: `start_date` and `end_date`, the signal, `asset_class_configs` keyed by `(asset_class, instrument)`, the `calendar_provider` (no default, so leaving it out raises `TypeError`), `simulation_calendar_codes`, the `data_feed` (it defaults to `None`, and conversion raises `ValueError` without it), and the `execution_backend`, which defaults to `SimulatedExecution`.
8. After the backtest, create a `Summary` with the desired summary spec, a plain dict validated by `analysis/spec_validation.py`, and call `summary.generate(trade_history, cost_model, ...)` to produce the requested reports.
