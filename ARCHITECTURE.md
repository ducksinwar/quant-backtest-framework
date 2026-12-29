# Architecture

The specification of the repository: the `backtester` package — how the six layers are shaped (Part I), then one section per module and one on construction (Part II) — and the boundary with the `strategy_validation` package.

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
    - [Actions](#actions)
    - [ActionGroupLog](#actiongrouplog)
    - [Synthesis](#synthesis)
    - [Orders](#orders)
    - [OrderMapping](#ordermapping)
    - [OrderConversion](#orderconversion)
    - [Execution](#execution)
    - [ExecutionLog](#executionlog)
    - [InstrumentLookup](#instrumentlookup)
  - [Signals](#signals)
    - [BaseSignal](#basesignal)
  - [Engine](#engine)
    - [Config](#config)
    - [PnL](#pnl)
    - [Risk](#risk)
    - [Commit](#commit)
    - [Backtester](#backtester)
  - [Analysis](#analysis)
    - [CostModel](#costmodel)
    - [StructureDataset](#structuredataset)
    - [MissingData](#missingdata)
    - [BaseCurrency](#basecurrency)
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

The system is a research backtester. A strategy (the signal) emits action groups — one or more actions to apply together. One execution boundary — the single place that decides whether a group's orders execute — decides each group's outcome, and every report is derived from what the run recorded rather than recomputed. There is no predefined list of instruments — the instruments arrive with the orders. Part II specifies each module in turn. The rules the code must keep are listed under [Invariants](#invariants); each settled choice, with the alternative it rejected, is recorded in [DECISIONS.md](DECISIONS.md). The package requires Python 3.12 and depends on pandas, numpy and openpyxl; the test suite uses pytest.

<a id="one-loop-day"></a>

## A day in the loop

- `T` is the loop day, the day decisions are made for. `T-1` is the calendar day before it. **T-live** means known only when `T` arrives.
- The **vintage line** is the boundary between data from `T-1` or earlier and data from day `T`.
- The **book** is the run's current positions. A **trade** groups structures, a **structure** groups legs modified together as one unit, and a **leg** is one contract's position.
- **Synthesis** applies optional rules that mechanically add more action groups to a day's decisions. **Conversion** is the step that turns action groups into orders.
- **Fill** means execute an order. **Block** means execute none of the group's orders. **Commit** is the step that records fills as position changes.
- A position's **mark** is its last recorded price. **P&L** means profit and loss.

One loop day has four steps, in the order they run: mark the book and write P&L, emit and then execute, measure risk, and move to the next day. Each step consumes only what the step before it has already written. That is what fixes the order. Today's P&L is the move from yesterday's mark, so marking comes first. The signal may see nothing after T-1, so the loop hands it a `DataView` limited to dates on or before T-1 and a `PositionBook` snapshot of its positions as of T-1, built after risk at the end of the previous loop day (an empty book on day 1 of a cold start; on a continuation, the first loop day's book is built from the restored book at `last_processed_date`). Risk at T must include the positions opened today, so risk comes after commit. Step 2 is the whole pipeline — emit, append, synthesise, convert, fill-or-block, commit — and the diagram below expands it.

One loop day, in the order the loop runs it. Step 2 is expanded: it is the pipeline, and the vintage line falls inside it.

```
step 1  mark and P&L, backward: price each leg at T -> append its daily P&L, hold the
        last mark on NaN
step 2  emit, then execute (vintage line inside)
        decision side (<= T-1): DataFeed -> DataView (cut off at T-1) ->
          signal.generate_action_groups(data_view, action_group_log, position_book)
          -> ActionGroup[] -> ActionGroupLog append_many -> Synthesis.run (add-only)
        ---- vintage line ----
        order side: build_order_groups (resolve_instrument at trade_date T;
          OrderLeg(side, quantity, contract)) -> OrderMappingBuilder
        ---- execution side (T-live) ----
        ExecutionBackend.execute_group (complete_contract, price, fill | block)
          -> ExecutionGroupLog.append + ActionGroupRecord.finalize -> commit
step 3  risk, forward: risk_measures at T, on the post-commit book
        -> build_position_book(active_trades, T): the snapshot the next day's
        signal reads (day 1 reads the empty PositionBook on a cold start, or
        the restored book at last_processed_date on a continuation)
step 4  next day
```

Governing decisions: [D-009](DECISIONS.md#d-009-a-synthesis-rule-appends-it-never-edits-a-decision), [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-014](DECISIONS.md#d-014-vintage-boundary).

<a id="important-conventions"></a>

## Invariants

- **Vintage.** The decision side (signal and synthesis) reads data as of T-1 or earlier plus facts known in advance. Execution owns day T. Conversion may anchor calendar arithmetic to T, while its market reads stay at or before T-1.
- **Missing price.** A missing price records `NaN` and keeps the previous mark. The next valid day's P&L then carries the whole move.
- **Return-centric P&L.** A leg stores its daily P&L change and never a cumulative balance. Every total is derived from the series.
- **No validation stage.** There is no separate outcome or rejection record. A group fills or blocks wholly at the execution boundary, and a missing price becomes a blocked group.
- **One signal per run.** Each `Backtester.run()` call has one signal. Its identity is the signal object itself; a cumulative `BacktestResult` built by continuation may span several signal instances.
- **Backtest or live session.** The same loop code runs for a backtest or a live session. Only the execution backend — the adapter that fills or blocks orders — is exchanged.

Governing decisions: [D-002](DECISIONS.md#d-002-pnl-is-return-centric), [D-003](DECISIONS.md#d-003-a-missing-price-appends-nan-and-holds-the-mark), [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer), [D-012](DECISIONS.md#d-012-one-signal-per-run-identity-is-the-instance), [D-014](DECISIONS.md#d-014-vintage-boundary).

## Objects and ownership

Objects come in three kinds: run objects (`Backtester`, `BacktestResult`), the book tree, and the records (the two logs and `OrderMapping`). `Backtester` runs the loop and holds the current book, both logs and the mapping. `BacktestResult` is a read-only snapshot by contract: its tuples cannot be changed, the engine and analysis never mutate a finished result, and nested `Trade`, `StrategyStructure`, `LegState` and `ActionGroupRecord` objects remain mutable working objects because no deep-freeze protocol exists. Continuation deep-copies the state on consume and leaves the input result untouched. The book is a tree: a `Trade` groups structures, a `StrategyStructure` groups legs modified together as one unit, and a `LegState` holds one `Contract` — the immutable identity that gets priced. What happened is recorded rather than remembered: the two logs keep the events, and `OrderMapping` keeps the ownership links — which action asked for an order and which trade and structure it belongs to.

The ownership tree: what each object references. Read each block downward.

```markdown
Backtester
├── active_trades: list[Trade]
├── trade_history: list[Trade]
├── action_group_log: ActionGroupLog       (append-only; each action carries its action_id)
├── execution_log: ExecutionGroupLog       (append-only; one record per order group, group embedded)
├── _order_mapping_builder: OrderMappingBuilder   (mutable during a run)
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
├── per-leg PnL, risk          └── resolved identity (ticker, asset_class,
└── ref → Contract                 multiplier, currency, params)
```

Each id sits on the object it names and is assigned by the stage that creates it:

| id | lives on | assigned by |
|---|---|---|
| `action_group_id` | `ActionGroup`, embedded in `ActionGroupRecord` | the action log, at append |
| `action_id` | `Action` | the action log, at append |
| `order_group_id` | `OrderGroup` | conversion |
| `order_id` | `Order` | conversion |
| `trade_id`, `structure_id` | `Trade`, `StrategyStructure` | conversion, for created content |
| `leg_id` | `LegState` | commit |

What happened is kept in three places, each answering its own question. `OrderMapping` answers where an order came from: which action group produced which order group, and, for each order, the ownership links — which action asked for the order and which trade and structure it belongs to — so a fill can be traced back to the decision that caused it. The execution log answers what became of a group: one record per group, with the group embedded, so its id and its orders stay with the outcome. The action log answers what each action produced: its fills, grouped by the trade and structure they landed in.

The book holds positions; the logs hold what happened. Ownership is recorded at conversion; whether a group filled is decided at execution.

Governing decisions: [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log), [D-017](DECISIONS.md#d-017-id-ownership), [D-018](DECISIONS.md#d-018-the-log-records-events-the-trade-objects-record-position).

<a id="layers"></a>

## Layers

| rank | layer | files | lines | holds | may import |
|---|---|---|---|---|---|
| 6 | `analysis` | 20 | 2,298 | report datasets, currency, cost, reports | `engine`, `signals`, `pipeline`, `book`, `market` |
| 5 | `engine` | 6 | 890 | config, the loop, commit, the result | `signals`, `pipeline`, `book`, `market` |
| 4 | `signals` | 2 | 77 | the signal interface | `pipeline`, `book`, `market` |
| 3 | `pipeline` | 10 | 1,930 | actions, orders, conversion, execution, logs | `book`, `market` |
| 2 | `book` | 5 | 422 | leg, structure, trade, T-1 read model | `market` |
| 1 | `market` | 14 | 1,262 | contracts, calendars, data, views, pricers | nothing above it |

57 files (each layer's package `__init__` included) and 6,879 lines, plus the unranked package entry point `backtester/__init__.py` above them all.

`tests/backtester/test_architecture.py` parses the package's static runtime imports and fails on any upward edge it finds. Dynamic imports (`importlib.import_module`, `__import__`, string targets passed to monkeypatch) are outside its reach.

The import direction is a permission order: `market` -> `book` -> `pipeline` -> `signals` -> `engine` -> `analysis`. A module may import from its own layer or any lower layer, never from one above. The package entry point `backtester/__init__.py` sits above all six layers. It carries no rank and is imported by no internal module.

A second top-level package, `strategy_validation`, sits outside the layer order and has no rank. Its only import from `backtester` is the facade: `from backtester import name`, where `name` is listed in `backtester.__all__`. A plain `import backtester` is not allowed, because an attribute path from it could reach a module the facade does not export. It imports no module under `backtester/`, and no `backtester` module imports it at runtime; a name validation needs that the facade does not export is added to `__all__`, not imported deep. `tests/strategy_validation/test_architecture.py` parses the runtime imports of both packages and fails on a violation in either direction.

Governing decisions: [D-020](DECISIONS.md#d-020-no-module-imports-upward-at-runtime), [D-027](DECISIONS.md#d-027-strategy-validation-is-a-separate-top-level-package-behind-the-facade).

## Scope

**Where other concerns live:**

- The `DataFeed` serves market data only: validation, execution and operational data never travel through it, even when they share a physical database.
- Cost and currency are computed after the run: the `CostModel` derives cost from the execution log and the `OrderMapping`, and `Summary` converts local P&L to a base currency. Changing the cost model or base currency does not require re-running the backtest.
- Margin, funding, borrow fees and cash-flow modelling belong to a separate Risk & Margin pillar, out of scope for this repository.
- Intraday execution and cash-flow-aware testing are out of scope.

**What is not built:**

- Equity spot is the only instrument priced end to end. The `Contract` fields and `BasePricer` interface already accommodate futures, options, FX forwards and swaps; none of them is priced.
- P&L decomposition is not built. The risk step computes risk measures at day T after commit and stores them. A P&L decomposition on day T would read the stored T-1 values for attribution, and no P&L calculator consumes them.
- Purged walk-forward validation and the deflated Sharpe ratio (DSR) check are not built.
- A live broker adapter is not built: the execution boundary `ExecutionBackend` exists, and only `SimulatedExecution` implements it.
- A SQL backend, half-day sessions and point-in-time data are not built.

Governing decisions: [D-006](DECISIONS.md#d-006-currency-conversion-is-post-processing), [D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log).

# Part II: Specification

One section per module, plus a closing section on construction; this is reference, not narrative. Each `##` is a directory under `backtester/` and each `###` is a file or a family, except the construction section, which gives the order the objects are created in.

## Market

The market layer covers three things: what an instrument is, what data exists for it, and what it is worth. Identity comes first, because everything else keys off it: two typed identifiers, a reference table that fills in the rest, and the frozen `Contract` they produce. Then the data: a feed, the backend behind it, a calendar, the typed providers, and a per-day view that clamps what a signal may see. Then pricing: one interface and one implementation.

It is the bottom layer. Every other layer reads it, and it imports nothing from above it ([D-020](DECISIONS.md#d-020-no-module-imports-upward-at-runtime)).

`T` (the loop day), `T-1` and **T-live** are defined in [A day in the loop](#a-day-in-the-loop).

Missing reference data raises; missing market data degrades (see [DataFeed](#datafeed)).

<a id="contract-and-legstate"></a>

### Contract

A `Contract` is the resolved identity of one instrument: seven named fields and a set of resolved terms. The pricer builds it at conversion from a `ContractSpec` that records what the caller asked for, and it is the thing `price()` takes as its argument. Two typed identifiers key it: `ClassTicker` names the tradable product, `Ticker` names the instrument.

**Identifier model (`identifiers.py`).** Two names, two scopes, two types. `ClassTicker` is the **reference-data key**: the tradable product code (`ES`, `SPY`, an option root). `Ticker` is **one instrument's symbol** (`ESZ26`, `SPY`). Both are frozen, orderable dataclasses around a single `value: str`, and both define `__str__` to return it. Neither is a `str` subclass and neither is a `NewType`, so equality with a plain string is deliberately false, and one cannot be passed where the other is expected. The instrument reference table is a **class** table with one row per tradable product. The split therefore costs nothing for equity spot, where class and instrument coincide. For a future the class key stays `ES` while `ticker` carries the contract, so no multiplier or calendar row is duplicated per expiry. Until futures resolution lands, a contract code may act as its own class key.

**`Contract`** is an immutable dataclass, frozen and keyword-only, that captures the **resolved identity** of a financial instrument:

- `class_ticker`, the reference-data key, typed `ClassTicker`
- `ticker`, the instrument, typed `Ticker`
- `asset_class`, broad: `equity`, `fx`, `rates`
- `underlying`
- `instrument`, specific: `spot`, `future`, `option`, `forward`, `swap`
- `multiplier`
- `currency`
- `params`, the resolved terms, such as a maturity date

**Reference data is authoritative for `asset_class`, `instrument`, `underlying`, `currency` and `multiplier`.** The converter stamps `Contract` identity from the instrument reference row (`DataFeed.get_instrument_metadata`; see [DataFeed](#datafeed)) at resolve time. When the row supplies no `underlying`, `__post_init__` heals it to `ticker.value`. Calendar codes are **not** `Contract` fields, because calendars are reference data and not per-run configuration (see [CalendarProvider](#calendarprovider)).

**Intent vs resolved identity.** `ContractSpec` (see [Actions](#actions)) is a **distinct type**. It carries human intent: a `tenor`, a `delta`, the ticker, and the advisory identity hints `underlying`, `asset_class`, `instrument`, `multiplier` and `currency`. `Contract` carries **resolved identity only**: a `tenor` becomes a `maturity`, a `delta` selects a `strike`, and neither the relative term nor the selection criterion survives as itself. A term that resolves into nothing, such as an option's `option_type`, is carried into `Contract.params` unchanged. The framework keeps the hints on the schema to record what the caller asked for, then ignores them and reads reference data instead, so a hint that disagrees with the reference row does not change the resolved contract. Intent stays retrievable from the action log, and the contract stays a clean identity.

**`params` holds terms, never identity.** The dictionary is populated from the `ContractSpec`'s terms and nothing else: `LegInput.params` is `dict(spec.params)`. The seven identity fields (`class_ticker`, `ticker`, `underlying`, `asset_class`, `instrument`, `multiplier`, `currency`) are separate `LegInput` fields, so they never reach it. `ContractSpec` refuses keys naming identity or internal leg-dict fields (`size`, `tags`, `structure_id`, `leg_id`) at construction, so the converter cannot emit one. `pricer.complete_contract` writes a T-live term — an OTC option's `strike`, say — here at execution. It never becomes a base field, which is what keeps it inside the pricer's cache key.

The mapping is frozen: `_FrozenParams` is a shallow-frozen `dict` subclass whose mutators raise `TypeError`, so `Contract` is not hashable. The backtester never inspects `params`; only the pricer does. The shipped pricer resolves no term and writes none; `_build_contract` still copies `params` from the `LegInput`, so any terms the `ContractSpec` supplied are carried unchanged and `params` is `{}` only when the spec carried none. Equity spot is the only instrument priced end to end, and the ticker is sufficient to price it. Another asset class would put its terms here — a strike, a maturity — rather than add new `Contract` fields, but none of those term sets is settled and none of them is priced (see [Scope](#scope)).

**Ticker selection is upstream, and nothing selects one.** A `ContractSpec` names its `ticker`; conversion resolves terms and never picks a symbol. The planned case is a product root given with a term instead — `ES` with the near contract — where something has to turn that pair into `ESZ26`. That resolution belongs upstream, in synthesis or in the signal, where the view is already clamped to T-1. If it ever moves into conversion, it must arrive with an explicit `as_of` of T-1, because which contract counts as near depends on the date, and conversion runs at T.

**Two states, one type.** A `Contract` is either **partially resolved** or **completed**. The partial one is produced at conversion from a `ContractSpec` and carries the T-1-resolvable identity fields and terms; T-live terms stay absent from `params` until `complete_contract` adds them at execution. The completed one is produced at execution by `complete_contract`, which returns a new frozen instance (`dataclasses.replace`) for pricers that declare T-live terms. The partial is superseded, never mutated. An instrument with no T-live term is complete after conversion, and completion is a no-op; equity is the one that ships. Which terms are T-live is a per-pricer policy.

<a id="the-datafeed-abstraction"></a>

### DataFeed

The **DataFeed** (`backtester/market/data/data_feed.py`) is one concrete class between the research engine and any physical storage. It delegates to a swappable, **raw** backend: the backend behind it is the only code that knows whether the data lives in CSV files, a SQLite database, a PostgreSQL cluster or a Bloomberg session. `DataFeed` calls the four backend methods: it exposes three forwarding methods (`get_holiday_dates`, `get_series_calendar`, `get_instrument_metadata`), while `get_raw_series` is called inside the feed's read methods. The first backend is a `CsvBackend`. How the feed is wired into a run is in [Constructing a run](#constructing-a-run).

**The split.** The backend returns stored rows and reference metadata verbatim. The feed applies the series' data calendar: `get_value` returns `None` for a calendar-invalid day even when the raw file has a row, and `get_series` reindexes to the calendar-valid days in range, with `NaN` where no observation. Keeping that orchestration in the feed is what lets a future `SqlBackend` stay a dumb storage adapter. A backend supplies four methods — `get_raw_series`, `get_holiday_dates`, `get_series_calendar` and `get_instrument_metadata` — and any object implementing them can serve. `get_value`, `get_series` and `get_latest_observation` are not backend methods; they are the feed's own contract.

```python
class DataFeed:
    def __init__(self, backend):
        self._backend = backend

    def get_value(self, dataset: str, date: str, ticker: str = None, **params) -> float | None:
        ...

    def get_series(self, dataset: str, start: str | None, end: str | None, ticker: str = None, **params) -> pd.Series:
        ...

    def get_latest_observation(self, dataset: str, cutoff: str, ticker: str | None, **params) -> tuple[float | None, str | None]:
        ...

    def get_holiday_dates(self, code: str) -> frozenset[str]:
        return self._backend.get_holiday_dates(code)

    def get_series_calendar(self, ticker: str) -> str:
        return self._backend.get_series_calendar(ticker)

    def get_instrument_metadata(self, class_ticker: ClassTicker) -> dict:
        return self._backend.get_instrument_metadata(class_ticker)
```

**The reads:**

- `dataset` is a logical name. `eod_prices` is the only one served, and any other name raises `ValueError`.
- `get_holiday_dates(code)` returns the full holiday set for a calendar code as an immutable `frozenset[str]` of `YYYY-MM-DD` dates. It is a method of its own, not a dataset read through `get_series` ([D-023](DECISIONS.md#d-023-holiday-dates-are-read-by-their-own-method-not-as-a-dataset)); one backend and one storage path serve both market data and holiday calendars ([D-008](DECISIONS.md#d-008-one-feed-serves-market-data-and-holiday-calendars)).
- `get_latest_observation(dataset, cutoff, ticker)` returns `(price, date)` for the most recent actual observation at or before `cutoff`, walking the raw rows backwards under the same calendar masking as `get_series`. The sizing path reads one observation through it; `get_series` remains the dense contract for windowed reads. Where two rows share a date, the walk returns the later one, and `reindex` in `get_series` raises instead ([D-024](DECISIONS.md#d-024-the-latest-observation-is-read-from-the-raw-rows-it-does-not-build-the-dense-series)). A series is never forward-filled: this lookup returns the last real observation at or before the cutoff; the DataView reads use this same lookup (see [DataView](#dataview)).
- A `None` bound in `get_series` is accepted and extends that side of the range to the raw index's own extent; both bounds `None` returns the full calendar-valid series.

**Missing data:**

- Missing reference data raises `FileNotFoundError`: an unknown calendar code, a ticker with no series row, or a `ClassTicker` with no instrument row.
- A missing price never raises: `get_value` returns `None`, `get_series` returns `NaN` for a day with no price or an empty series if the file is absent, and `get_latest_observation` falls back to an earlier observation, or `(None, None)` when there is no earlier one ([D-025](DECISIONS.md#d-025-missing-reference-data-raises-missing-market-data-degrades)); the feed never forward-fills a calendar-valid day, so the gap stays `NaN` in the dense index.
- A pricer returns `None` for an instrument that depends on a missing input; the P&L step handles that `None` (see [PnL](#pnl) and [LegState](#legstate)).

**Lifecycle:**

- The caller builds one `DataFeed` and passes it through `BacktestConfig`; every provider, pricer and view in the run shares it.
- Extra keyword arguments travel through `**params` to the backend unchanged: a source selector such as `source='bloomberg'` or `'refinitiv'`, or an observation time such as `observation_time='ny_close'`. `CsvBackend` accepts them and ignores them, and no caller passes one. This is an extension point for a backend that distinguishes a source or an observation time.

### CsvBackend

`CsvBackend` (`backtester/market/data/csv_backend.py`) is the storage adapter that a future `SqlBackend` replaces, and the only backend built: a source is a `CsvBackend(base_dir)` wrapped in a `DataFeed`, and a different source would be another backend behind the same feed. `get_raw_series` returns every stored row verbatim. The reference and holiday CSVs are read here, once per instance. The equity price files hold adjusted closes, with splits and dividends already applied; dates are `YYYY-MM-DD`.

- **Reference data via the same contract.** `get_series_calendar(ticker)` returns the series' data calendar code. `get_instrument_metadata(class_ticker)` returns `{underlying, asset_class, instrument, currency, multiplier, tradable_calendar}`; the `ClassTicker` is the lookup key and is not included. Both **raise** `FileNotFoundError` for a missing row: reference data is a configuration identifier, not a ticker to degrade on.
- **Reference files.** `series_meta.csv` holds `ticker,calendar`; `instruments.csv` holds `class_ticker,underlying,asset_class,instrument,currency,multiplier,tradable_calendar`. Both sit at the backend base dir; duplicate tickers in `series_meta.csv` and duplicate class tickers in `instruments.csv` are rejected with `ValueError` at load. Example rows live under `market_data/`, test fixtures under `tests/test_data/`.
- **Holiday files.** One file per calendar code at `{backend base_dir}/holidays/{CODE}.csv`: a `date` header and one `YYYY-MM-DD` non-trading day per row. `CsvBackend` owns this convention, as it owns `<TICKER>_eod.csv`.
- **Reading them.** The `date` column is read by name, never by position. Dates are normalised with `pd.to_datetime(...)` and `strftime('%Y-%m-%d')`, then de-duplicated into a `frozenset`. An empty date cell raises `ValueError`. Extra columns in holiday files warn once per file per backend instance; the warning is attributed to the provider method that asked for holidays, not the consumer's call site, and the columns are otherwise ignored.
- **Caching:** per code, in the backend, consistent with price-series caching. The cache is a **separate namespace** from prices. A ticker and a calendar code may share a name, the NYSE ticker `DE` against the German calendar code, so one dictionary would let one dataset return the other's object. The separation is structural, not conventional.

### CalendarProvider

The `CalendarProvider` (`backtester/market/calendar_provider.py`) is a shared service that resolves trading-day calendars for the backtester and for signals (see [BaseSignal](#basesignal)). It is **I/O-free**: it holds no directory, no file handles and no cache. `CalendarProvider(data_feed)` takes the feed, so holiday dates are served by the same feed and backend as price series and read through `get_holiday_dates` (see [DataFeed](#datafeed)); calendar semantics — the business-day base, union and intersection arithmetic, and `"all"` handling — live here.

**Holiday calendar model:**

- Calendars are defined by holiday codes, Bloomberg-style `"US"` and `"HK"` for example; a code maps to a `frozenset` of full non-trading dates served by the backend.
- An instrument has one calendar code: the `tradable_calendar` on its reference row. Settlement and fixing calendars do not exist, and would belong to the cash-flow and margin work that is out of scope (see [Scope](#scope)).

**Data calendar vs tradable calendar (both are reference data).** Every price series has a **data calendar** and every instrument has a **tradable calendar**, both in reference data, not in per-run configuration. The backend's series table supplies the data calendar, read by `DataFeed.get_series_calendar(ticker)`. The instrument reference table is keyed by the **tradable product**, not by the instrument; its rows supply the tradable calendar that `CalendarProvider.is_instrument_tradable(class_ticker, date)` consumes through `DataFeed.get_instrument_metadata(class_ticker)`. The key is a `ClassTicker`: a product root (`ES`), a spot symbol (`SPY`) or an option root; a contract code may act as its own class key, until futures resolution lands. The two calendars may differ: a data-only series such as VIX has a data calendar but no instrument row, so it is readable and not tradable.

**The calendar kinds:**

| Code | Kind | Semantics | File | Tracked? |
|---|---|---|---|---|
| `"all"` (`ALL_CODE`) | In-code | Every calendar day (24/7) | None; short-circuit | n/a |
| `WEEKDAY` | Framework placeholder | Mon-Fri, no holidays | `market_data/holidays/WEEKDAY.csv` (header only) | **Tracked/committed** - framework placeholder, not collected data |
| `US`, `HK`, `DE`, ... | Collected data | Mon-Fri minus market holidays | `{CODE}.csv` | Tracked (collected data) |

`WEEKDAY` is a header-only tracked placeholder. No shipped instrument row uses it as `tradable_calendar` (the shipped instrument rows use `US`, `HK` and `DE`); the shipped FX series rows use it as their data calendar code. It exists so a reference row that needs "weekdays only" has a code to name.

**API:**

- `trading_days(holiday_codes, start, end) -> list[str]` returns the **union** calendar for simulation, inclusive of both `start` and `end`.
- `is_valid_day(holiday_code, date) -> bool` is the single-code check.
- `next_valid_day(holiday_code, date) -> str` returns the first valid day strictly after `date`. Nothing calls it: it is there for pricers and for futures rolls, neither of which is built.
- `prev_valid_day(holiday_code, date) -> str` returns the last valid day strictly before `date`. It is the mirror of `next_valid_day`; nothing calls it, and it exists for a consumer that needs to walk a calendar backwards.
- `is_instrument_tradable(class_ticker, date) -> bool` resolves the product's `tradable_calendar` code from `DataFeed.get_instrument_metadata` and delegates to `is_valid_day`.

**Semantics:**

- Nothing is decided at construction: the provider stores no calendar settings, so every answer depends on the arguments of the call. The simulation loop passes `BacktestConfig.simulation_calendar_codes`; the signal's `is_tradable` gate passes the class tickers it is checking, and each code comes from that ticker's reference row (see [BaseSignal](#basesignal)). There is no per-run ticker-to-code map.
- With `None` or `[]`, `trading_days` returns every Mon-Fri business day in range and never asks the backend for a calendar: no code is resolved and no holiday file is opened. That is an explicit declaration that the run has no holiday calendars, not a fallback and not a misconfiguration, so nothing is warned.
- `"all"` returns every calendar day, weekends included, and short-circuits before any backend call, so `all.csv` is never requested and `"all"` is never modelled as an empty holiday set, which would wrongly drop weekends.
- An unknown calendar code raises `FileNotFoundError` naming the code and the expected file path; a `ClassTicker` with no instrument reference row raises `FileNotFoundError` naming the class ticker and `instruments.csv`. Both are configuration identifiers, so a typo must be reported, not resolved: an unknown code read as empty would trade through a closed market, while read as closed it would suppress every emission for that instrument; neither would say what had happened.
- **Ordering:** for every code other than `"all"`, the holiday set is resolved before any weekend or membership test, so an unknown or empty code raises on any date, including a Saturday or Sunday, where a weekend short-circuit would return `False` and hide the typo.
- All per-code methods normalize the input exactly once through `_calendar_day`, truncating any time component. `"2024-01-04 23:00:00"` therefore behaves exactly as `"2024-01-04"`, and the time part never leaks into `next_valid_day`'s offset arithmetic or returned value.
- **Union semantics:** the union of per-code trading days equals business days minus the **intersection** of all codes' holiday sets.
- A day is dropped only if it is a holiday in *every* listed code, and a holiday that falls on a weekend is ignored because it is not in the business-day base.
- **Iteration guard:** `next_valid_day` and `prev_valid_day` each raise `RuntimeError` if no valid day is found within 1000 days, so a malformed or empty calendar cannot loop forever.
- **One helper does the arithmetic.** `is_valid_calendar_day(date, holidays)` is a module-level function in `calendar_provider.py` that answers whether a date is a weekday not in the holiday set it was handed. It keeps no state and reads no storage, because the set is passed in.
- Four places use it: `CalendarProvider.is_valid_day`, `DataFeed.get_value`, `DataFeed.get_series` and `DataFeed.get_latest_observation`. Each handles `"all"` before calling it: three branch on that code, and `get_latest_observation` passes no holiday set at all, so the helper always receives a real code's set and needs no special case.

**Consumers and gating:**

- `BaseSignal.is_tradable(date, class_tickers: list[ClassTicker]) -> bool` returns `True` only if every listed class ticker's market is open on `date`; the example signal passes a one-element list. Gating is signal-side: the engine has no check stage ([D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer)), so a signal emits nothing on a day its market is closed.
- An unmapped `ClassTicker` raises `FileNotFoundError` from `get_instrument_metadata`, in conversion (`_new_order_leg`) or in `is_instrument_tradable`. Execution does not check calendars or reference rows: it blocks only when `price()` returns `None`, and a missing `(asset_class, instrument)` configuration raises `ValueError`.
- The union calendar used for simulation may introduce days on which a given leg's market is closed. Those days are not masked out of the feed; the leg simply has no price ([D-007](DECISIONS.md#d-007-union-calendar-for-the-loop-instrument-calendar-for-gating)).

### TypedProviders

A typed provider wraps the `DataFeed` and exposes one dataset family in the terms its consumer wants. Two exist, each with one consumer. `EquityPriceProvider` serves the price series a pricer reads: `EquityPricer` asks it for an adjusted close. `FxRateProvider` serves base-currency conversion: `Summary.generate` receives it as `fx_provider` and passes it to base-currency conversion, which calls `fx_provider.get_conversion_series(...)` for the daily conversion-factor series over the window; the point lookup `get_conversion_factor(...)` is also public. The factor comes from the direct pair, its inverse, or a USD triangulation, and it is spot only.

`EquityPriceProvider` has no cache of its own; the backend caches the parsed raw series. `FxRateProvider` caches the derived factor series per pair, keyed by `(from, to)` and independent of the window, so a later request slices what it already built. A future provider whose value also depends on a strike, a delta or a tenor would key on all of it: `(HSI, 2025-12-05, strike=19000)` and `(HSI, 2025-12-05, delta=25)` would be two entries. A provider instance is built once per run (see [Constructing a run](#constructing-a-run)) and shared by its consumer. A future family would be a new provider: it takes the feed in its constructor and is handed to the consumer that reads it, and no engine code learns its name. The term-structure family (`VolSurfaceProvider`, `RateCurveProvider`, `ForwardCurveProvider`) is not built.

### DataView

A `DataView` (`backtester/market/data_view.py`) is the window a signal reads market data through, and the only one it gets: the signal holds no feed of its own. The loop builds one per loop day, clamped to `T - 1`, so the loop day's own close is unobservable: `get_price` raises `DataViewCutoffError` for a later `as_of`, and `get_series` end-clamps.

Series arrive already clean. The feed masks each series against its data calendar and reindexes it, so calendar-invalid rows are gone and a calendar-valid day with no observation stays `NaN`. The view does no calendar math of its own. `get_price` with no `as_of` uses the feed's latest-observation lookup, the last actual observation at or before the cutoff; with an explicit `as_of` it reads that day and raises `DataViewCutoffError` after the cutoff. `reference_price` and `reference_price_date` return the price and date of that same lookup. None of them builds a dense series. `get_series` returns the dense, calendar-valid series over the requested window, end-clamped to the cutoff.

`reference_price_date` reports the observation the sizing read used, and the signal records it on `StructureSpec.reference_price_date`. There is no staleness bound: a market closed for a week should not block sizing on the first re-open day, and the recorded date keeps a skipped entry visible. No observation at or before the cutoff is the only `None` case. Because the date rides each structure, a basket whose legs are sized on different days — `SPY` and `2800.HK`, on US and HK calendars — records each structure's own observation.

<a id="pricer-basepricer--concrete-implementations"></a>

### BasePricer

`BasePricer` (`backtester/market/pricers/base_pricer.py`) is an abstract class. It supplies the pieces every pricer shares: `_build_contract`, which copies a resolved leg into a `Contract`, and the `complete_contract` default. A pricer is constructed with the typed providers it requires and never receives mutable position state: `resolve_instrument` takes a `LegInput`, every other method a `Contract`. It performs no calendar math; the `CalendarProvider` owns that.

**The interface:**

- `price(contract, date) -> float | None` returns the mark-to-market price of the contract on that date. It returns `None` when a required market data input is missing, meaning no observation on that calendar-valid day.
- `risk_measures(contract, date, measures: list[str]) -> dict[str, float] | None` returns one value per requested measure for that contract and date.
- These are the **additive** risk exposures the engine records, `'delta'`, `'gamma'`, `'vega'` for example. Only quantities that can be summed across the legs of a structure belong here; anything non-additive (curve points, forwards, vols, rates) is a pricing input, reported by `pricing_inputs`.
- Values are per unit, like `price()`, and additive across legs; the engine scales each by `multiplier * current_size`, calls the method only when the asset class requests at least one measure, and raises `ValueError` when a returned dict omits a requested measure, so an empty dict is never a way to say nothing is needed (see [Risk](#risk)).
- A `None` return is the sanctioned data-missing signal. No shipped pricer supplies one: `EquityPricer` returns an empty dict.
- `resolve_instrument(leg: LegInput, trade_date: str) -> Contract | None` turns a leg into a `Contract` at conversion, with every resolvable field already set. All instrument-specific resolution happens here, which is what keeps the backtester generic.
- The input is the `LegInput` built from a `ContractSpec` (see [OrderConversion](#orderconversion)): the seven identity fields, typed and stamped from reference data, plus the spec's terms in `params`, in that order. The method copies identity straight across and resolves the terms it can, and it filters no key, because nothing but a term can arrive in `params`.
- `trade_date` is a **calendar anchor, not a decision date**: conversion may use T for settlement arithmetic and may not read T-live market data (see [Invariants](#important-conventions)); a pricer that needs T-1 reference data takes an explicit `as_of` instead.
- A `None` return means the required reference data was unavailable, which the converter treats as a conversion error and raises `ValueError`. The entry price is not part of this method; `price()` supplies it separately.
- Only `EquityPricer` implements `resolve_instrument`: it copies the identity and adds nothing, because an equity has no terms.
- `complete_contract(contract, date) -> Contract` runs at execution, for terms that are only known then. The default returns the contract unchanged, which is what `EquityPricer` uses; a pricer that has such a term overrides it and decides for itself when the term is needed.
- `pricing_inputs(contract, date) -> dict[str, float] | None` reports what the price was computed from that cannot be summed across legs: raw observations such as implied vol, forwards and rates, and counterfactual valuations — a price computed at one date from another date's curve.
- It is the counterpart of `risk_measures`, which holds only additive exposures. Values are per unit, and whatever `price()` already returns must not be repeated here.
- The engine calls it only when `record_pricing_inputs = True` and stores the result on the leg. A `None` return means the price could not be computed for missing data.
- Recording is optional: a pricer with nothing to report returns an empty dict, which is what `EquityPricer` does.
- `compute_cost_exposure(contract, date: str) -> dict[str, float] | None` is a **pricer capability** that returns per-unit cost metrics, `"notional_per_unit"`, `"vega_per_contract"`, `"dv01_per_unit"` for example.
- The framework never calls it and never stores its result on a log record; a cost calculator may call it internally, and that use is the cost model's concern. It returns `None` when the required market data is unavailable.

**Caching (forward design).** No shipped pricer caches; `EquityPricer` has no cache.

- One pricer instance per configured `(asset_class, instrument)` pair serves that pair for the whole run and every trade, built once and shared by its consumer.
- A caching pricer would key each result on the instrument and the date: `ticker`, `asset_class`, the contents of `params`, and the date. `instrument` is not part of the key because reference data already ties it to `ticker`, and a calendar never is, because calendars are not `Contract` fields.
- A term known only at execution — an option's strike, say — would be written into `params` by `complete_contract`, so it is part of the key by construction. It must not become a separate `Contract` field: it would fall outside the key, and two contracts differing only in it would share a cache entry. No shipped pricer has one; for equity the key is just `(ticker, date)`.
- The first call for a key would do the expensive work: the base `price` always, risk measures only when the asset class asks for at least one. A later call that needs something uncached would compute only that, from data already in hand.

The backtester never needs to know *how* the pricer gets its inputs. It calls the methods and uses the numbers.

### EquityPricer

`EquityPricer` (`backtester/market/pricers/equity_pricer.py`) is the only concrete pricer. It prices a spot equity from the adjusted close its provider returns. It has no cache.

- `resolve_instrument(leg, trade_date)` returns `_build_contract(leg)`: identity copied, no terms resolved.
- `price(contract, date)` calls the provider with `contract.ticker.value` and the date, returning `None` when missing.
- `risk_measures` returns `{}` and `pricing_inputs` returns `{}`.
- `complete_contract` uses the base no-op.
- `compute_cost_exposure` returns `{"notional_per_unit": price}`, or `None` when the price is missing.

## Book

Position state, bottom up: a leg, the structure that groups legs atomically, the trade that groups structures, and the T-1 read model the signal sees.

The book objects hold position; emitted events live in the action and execution logs ([D-018](DECISIONS.md#d-018-the-log-records-events-the-trade-objects-record-position)), order ownership is recorded on `OrderMapping`, and cost is derived from the execution log ([D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log), see [CostModel](#costmodel)).

### LegState

`LegState` (`backtester/book/leg_state.py`) is the mutable position state for one leg. It holds:

- `contract: Contract` - immutable instrument identity; pricers receive `Contract`, never `LegState` ([D-005](DECISIONS.md#d-005-pricers-take-a-contract-never-position-state)).
- `leg_id: str` - UUID assigned at creation for snapshots and diagnostics. It is not an aggregation key; cost is keyed by `structure_id`.
- `current_price: float` - the leg's last valid price, its mark. Commit sets it to the fill price at creation; the daily P&L step updates it only when `pricer.price(contract, date)` returns a price, and on a missing price it stays unchanged while `NaN` is appended ([D-003](DECISIONS.md#d-003-a-missing-price-appends-nan-and-holds-the-mark)). `apply_deltas` never reads or writes it.
- `current_size: float` - signed units currently open. Creation sets the fill's signed size; after creation only `StrategyStructure.apply_deltas` changes it.
- `entry_price: float` - weighted-average entry price of the open position; commit sets it to the fill price at creation. When a leg grows in absolute size, `StrategyStructure.apply_deltas` reweights it with the executed price; reductions leave it unchanged.
- `daily_total_pnl: list[float]` - daily P&L increments, never a cumulative balance ([D-002](DECISIONS.md#d-002-pnl-is-return-centric)). Creation appends `0.0`; each subsequent loop day appends `(price_today - current_price) * contract.multiplier * current_size` when a price exists, otherwise `NaN`. All cumulative figures are derived by consumers.
- `risk_measures: dict[str, list[float]]` - per-measure series. Pricer methods return per-unit values; the engine's risk step stores position-level values in local currency scaled by `contract.multiplier * current_size` for active legs. On a day the pricer returns `None`, `append_day` appends `NaN` to each existing series; it does not create keys from an empty dict. When a structure closes, [Commit](#commit) appends `0.0` to each existing risk series on its legs before the risk step; the structure has left active trading, so the risk step does not see it. Stored values are additive across legs.
- `pricing_inputs: dict[str, list[float]]` - raw pricing inputs per key, written only when `AssetClassConfig.record_pricing_inputs` is true: at leg creation for the keys the pricer returns, and each day by the P&L step via `append_day`. No P&L calculation, report or `Summary` reads it.
- `tags: list[str] | None` - optional labels copied from `LegSpec.tags` at creation. They do not affect pricing, the loop, cost or reports. They are carried into `LegSnapshot.tags` for signal-facing inspection; the structure dataset and trade summary read structure/trade tags, not leg tags ([D-021](DECISIONS.md#d-021-human-facing-output-is-a-valid-reason-for-a-field)).

`append_day(store, today, prior_len)` appends one day's values to a per-leg series store. A key not yet in the store is created with `prior_len` leading `NaN`s (one per earlier day) before today's value is appended; an existing key omitted from `today` receives `NaN`. This keeps every series index-aligned with `daily_total_pnl`.

<a id="strategy-structure-atomic-leg-grouping"></a>

### StrategyStructure

`StrategyStructure` (`backtester/book/strategy_structure.py`) groups a set of `LegState` legs into one modification unit. It carries `structure_id`, `legs` (a list of `LegState`), `tags: list[str] | None` and `entry_date: str | None`.

- `open(date)` sets `entry_date` only if it is `None`.
- `apply_deltas(leg_deltas)` takes one `(signed_delta, price)` pair per leg in leg order. It validates every leg before mutating any: wrong length raises `ValueError`; a malformed pair or non-numeric price raises `TypeError`; a delta on a flat leg (no open position, `current_size == 0.0`) or one that would flip the leg's sign raises `RuntimeError`; a delta closing a leg to zero within `rel_tol=1e-9` sets its size to `0.0`.
- On growth, `apply_deltas` reweights `entry_price` with the executed price; on reduction, `entry_price` is unchanged. It never reads or writes `current_price`.
- `StrategyStructure` does not enforce proportional deltas: conversion derives proportional order quantities from the anchor, and commit applies each fill's own `signed_size`.
- `is_flat` is true only when every leg's `current_size == 0.0`; a structure with one flat leg and one live leg stays active.
- All legs share `underlying`, `asset_class`, `instrument` and `currency`; `multiplier` is exempt. Conversion enforces this (see [Actions](#actions) and [OrderConversion](#orderconversion)).
- `tags` are copied from the `StructureSpec` (or the matching structure inside `TradeSpec`) at creation; they are carried into `StructureSnapshot.tags` and become the `tags` column in the structure dataset; they do not affect the loop, pricing or cost ([D-021](DECISIONS.md#d-021-human-facing-output-is-a-valid-reason-for-a-field)).
- Convention for signal authors, not an enforced rule: a partial add to an existing structure is intended for hedge adjustments ([D-001](DECISIONS.md#d-001-hedge-adds-to-the-position-it-hedges-the-schema-has-a-shape-for-that)); ordinary scaling in adds a new structure. Conversion accepts a partial add on any open structure.

### Trade

`Trade` (`backtester/book/trade.py`) groups structures. It carries `trade_id`, `tags: list[str] | None`, `active_structures`, `structure_history`, `entry_date: str | None` and `exit_date: str | None`.

- `add_structure(structure, date)` sets `entry_date` once if it is `None`, appends the structure to both `active_structures` and `structure_history`, and calls `structure.open(date)`. `structure_history` keeps every structure ever added and never removes one; entries are the live mutable objects, shared with `active_structures` while active.
- `apply_deltas(structure, date, leg_deltas)` delegates to `structure.apply_deltas`. When `structure.is_flat` it removes the structure from `active_structures` (it stays in `structure_history`), and when no active structures remain it sets `exit_date` to `date`; the commit step performs the trade-level cleanup (see [Commit](#commit)).
- `tags` are copied from `TradeSpec` at creation, carried into `TradeSnapshot.tags`, and emitted by the trade summary report as `tags`; they do not affect the loop, pricing or cost. Trade-level tags do not identify individual structures; structure-level tags do ([D-021](DECISIONS.md#d-021-human-facing-output-is-a-valid-reason-for-a-field)).
- `Trade` stores no P&L or risk aggregates; those live on the legs (`LegState.daily_total_pnl`, `LegState.risk_measures`).

### PositionBook

`PositionBook` (`backtester/book/position_book.py`) is the frozen T-1 read model, constructed as `PositionBook(date: str | None = None, trades: tuple[TradeSnapshot, ...] = ())`. The initial empty book before the first loop day has `date=None` and `trades=()`. Each loop day T builds a new book at the end of the day, after mark-to-market, execution/commit and the risk step, via `build_position_book(active_trades, T)`; the signal on T+1 receives it as the T-1 view. The book projects only active trades and their active structures and holds frozen snapshots, never live `Trade` or `LegState` references; closed structures are absent by construction.

All read-model types are frozen dataclasses; `LegSnapshot` is also keyword-only. Fields:

- `LegSnapshot`: `contract: Contract`, `size: float`, `entry_price: float`, `current_price: float`, `leg_id: str`, `risk_measures: dict[str, float]`, `daily_total_pnl: tuple[float, ...]`, `component_pnls: dict`, `tags: tuple[str, ...]`. `ticker` returns `contract.ticker.value`; `asset_class` returns `contract.asset_class`. `risk_measures` is a fresh dict containing each measure's most recent value when that value is not `None` or `NaN`; a measure whose series is empty or whose latest value is `None`/`NaN` is omitted. It does not scan backward for an earlier non-NaN value. `daily_total_pnl` is a tuple copy taken when the book is built. `component_pnls` is an empty dict scaffold that no current code populates. `tags` is `tuple(value or ())`, preserving duplicates rather than deduplicating.
- `StructureSnapshot`: `legs: tuple[LegSnapshot, ...]`, `structure_id: str`, `entry_date: str | None`, `tags: tuple[str, ...]`.
- `TradeSnapshot`: `trade_id: str`, `structures: tuple[StructureSnapshot, ...]`, `entry_date: str | None`, `tags: tuple[str, ...]`.

`PositionBook` has exactly two lookups:

- `holdings(ticker)` walks trades -> structures -> legs and returns a tuple of every leg whose ticker matches, in book order. Each match is a `Holding` carrying `trade_id`, `structure_id` and the matched `leg: LegSnapshot`, so the caller gets the snapshot together with its `trade_id` and `structure_id`. The walk does not short-circuit and returns every match even when the ticker is held by two structures or two legs; it returns `()` when there are no matches.
- `resolve_structure(structure_id)` returns `(owner_trade_id, StructureSnapshot)` for the first match in book order, otherwise `None`; a duplicate ID resolves to the earlier trade because IDs are assigned once and the book is a read model, not a validator.

<a id="order-pipeline-synthesis-and-conversion"></a>

## Pipeline

The pipeline turns an emitted action group into orders, decides at one point whether the group executes, and records the result.

There is no check stage and no separate outcome or rejection step between the strategy and execution: a missing price is a group outcome plus a log record ([D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer); see [ExecutionLog](#executionlog)).

One place, the execution backend, decides the outcome of each order group: it fills the group wholly or blocks it wholly, and partial fills are out of scope ([D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam); see [Execution](#execution)).

The pipeline runs inside step 2 of the loop day ([One loop day](#one-loop-day)); the sections below describe its types and stages.

**Stage table:**

| Stage | Input | Output |
|---|---|---|
| signal, synthesis rules | market/portfolio state | `ActionGroup` |
| order conversion | `ActionGroup` | one `OrderGroup` per `ActionGroup` (`ActionGroup` to orders is one-to-many; see [OrderConversion](#orderconversion)) |
| execution | `OrderGroup` | fills |
| book application | fills | trade / structure / leg updates |

### Actions

The action schema (`backtester/pipeline/actions.py`) describes what a strategy wants, before any order exists. A signal emits `ActionGroup` objects, and each group holds one or more `Action` objects. `Side` is `LONG` or `SHORT`; `ActionType` is `NEW` or `UNWIND`.

`ContractSpec` records the contract identity a leg asks for. It carries `class_ticker: ClassTicker`, `ticker: Ticker`, five optional advisory hints (`underlying`, `asset_class`, `instrument`, `multiplier`, `currency`), and `params`, an ordered tuple of `(key, value)` pairs.

`params` keys must be non-empty strings. A key that collides with a leg-dict field raises `ValueError` at construction, and reference data overrides the five hints when conversion resolves the contract.

`LegSpec` is one leg: `contract_spec` (a `ContractSpec`), `side` (a `Side`), `size`, and leg-level `tags`. The signed size is `size` for `LONG` and `-size` for `SHORT` (`signed_size`).

`StructureSpec` is a structure's content: `legs`, structure-level `tags`, and `reference_price_date` (the observation date of the price used to size the legs, or `None` when the signal sized by other means). `legs[0]` is the anchor leg. A multi-leg created structure must share one instrument identity; see [OrderConversion](#orderconversion) for the rule.

A structure's id is assigned when it is created; a content spec carries none, and `Action.structure_id` addresses an existing structure.

`TradeSpec` is a new trade's content: `structures` and trade-level `tags`, which commit applies when it creates the trade. A trade may hold several structures, which is how scaling in and grouping are expressed. Several structures in one trade never model a multi-leg instrument.

`Action` is one operation: `type` (`NEW` or `UNWIND`), at most one `spec` (`TradeSpec | StructureSpec | None`), `trade_id`, `structure_id`, `size` (a positive magnitude when present), and `action_id` (assigned by the log at emission). Ownership links for the resulting orders are recorded on `OrderMapping` (see [OrderMapping](#ordermapping)).

`ActionGroup` holds a required tuple of one or more `Action` objects. `provenance` is rejected at `ActionGroup` construction if set. `action_group_id`, `emission_date` and each `action_id` are refused by `ActionGroupLog.append` (see [ActionGroupLog](#actiongrouplog)). There is deliberately no group-level `tags` (trade-level tags ride `TradeSpec`) and no field naming a group that replaces another; replacement belongs to the planned scaling rule, which is not built.

**Action construction matrix.** Any form not listed raises `ValueError` in `Action.__post_init__`:

| type | spec | trade_id | structure_id | quantity |
|---|---|---|---|---|
| `NEW` | `TradeSpec` | – | – | – |
| `NEW` | `StructureSpec` | ✓ | – | – |
| `NEW` | – | ✓ | ✓ | ✓ (>0) |
| `UNWIND` | – | ✓ | ✓ | ✓ (>0) |
| `UNWIND` | – | ✓ | ✓ | – |
| `UNWIND` | – | ✓ | – | – |
| `UNWIND` | – | – | – | – |

`trade_id` is required on the two structure-scoped `UNWIND` rows, exactly as it is on a partial add: the converter validates it against the book.

A trade-creating `NEW` needs at least one structure, each with at least one leg; a trade-extending `NEW` needs at least one leg.

**Validation split:**

- **Construction-time** (`Action.__post_init__`, data only): the matrix above, `quantity > 0` when present, type checks, one spec per action, and the spec type matching the form (`TradeSpec` only on create, `StructureSpec` only on extend, `None` otherwise).
- **Conversion-time** (reads the book or the resolved contracts): the partial-unwind bound `0 < quantity < |anchor_current|` (`_unwind_orders`), the structure belonging to the named trade, and the instrument-identity rule for a created structure (see [OrderConversion](#orderconversion)).

**Anchor leg.** `StructureSpec.legs[0]` is the anchor leg. A modification quantity is expressed on the anchor leg; the other legs scale proportionally. A single convention lets the signed-quantity formula below be stated on one number.

**Signed quantity.** `anchor_current` is the anchor leg's signed book size. The action quantity is a positive magnitude:

```
For a modification of an existing anchor leg, where q is the positive action magnitude:

NEW:      |anchor_new| = |anchor_current| + q
UNWIND:   |anchor_new| = |anchor_current| - q

In either case the sign is unchanged:
anchor_new = sign(anchor_current) x |anchor_new|
```

The action is a positive magnitude `q` on the anchor leg. On a modification, the action type against each leg's current signed size sets direction — `NEW` grows, `UNWIND` shrinks — so an unwind buys on a short and sells on a long. On creation, direction comes from `LegSpec.side`.

**Granularity.** An action addresses one scope: a `NEW` creates a trade (`TradeSpec`), adds a structure to an existing trade (`StructureSpec` with `trade_id`), or adds size to an existing structure (`trade_id` and `structure_id` with `size`). An `UNWIND` names a structure, a trade, or nothing (the whole book); without a `size` it closes every addressed structure wholly.

**Fractional policy (interim).** An action keeps exact fractional values. Conversion carries them into `OrderLeg.quantity` unchanged: equity uses adjusted data and fractional shares are fine, so nothing rounds. Lot rounding is deferred; no lot-sizing config exists. There is no shared lot-rounding or multiplier helper, and keeping sizing in the signal avoids target-vs-actual reconciliation mismatches that converter-side rounding would create. `Action.size`, when present, must be positive at construction; the bound `size < |anchor|` on a partial unwind is checked at conversion (`_unwind_orders`); a full close is an `UNWIND` with no `size`. A zero `LegSpec.size` is accepted at construction and refused at conversion (`_new_order_leg`).

`AggregationContext` is the frozen dataclass holding what synthesis and conversion may read for one loop day: `date`, `action_group_log`, `execution_log`, `position_book`, `calendar` and `config`. `execution_log` and `calendar` have no production reader and are kept for future rules; `config` is read by conversion. The context is frozen so a rule cannot reassign its fields; `action_group_log` is shared and mutable (see [ActionGroupLog](#actiongrouplog)).

### ActionGroupLog

Each `Backtester.run()` call carries one signal, so the log keys nothing by strategy ([D-012](DECISIONS.md#d-012-one-signal-per-run-identity-is-the-instance)). The signal receives the live log object: it can read the run's history and could also call `append` or `append_many` itself, because no read-only wrapper exists. The engine is the intended writer; that is a convention, while append-only (no edit or remove) is enforced by the API.

The log owns the identifiers and the date:

- `append(group, emission_date, *, provenance)` records a group and returns its `ActionGroupRecord`. It stamps `action_group_id`, `emission_date`, one `action_id` per action, and `provenance`. The caller states the emitter as a keyword-only argument: `"signal"` for the signal's own emissions, or a synthesis rule's declared name. The log refuses a group that already carries an `action_group_id`, an `emission_date` or an `action_id`.
- `append_many(groups, emission_date, *, provenance)` appends a batch under one emitter name, preserving order, and returns its records.
- `records` returns every record in emission order; iteration walks them and `len(log)` counts them.
- `record_for(action_group_id)` returns one record or `None`.
- `by_structure(structure_id)` and `by_trade(trade_id)` scan every record (O(records) per call). A record matches when one of its actions names the id or its finalized `per_action_fill_status` contains it; each matching record appears once, in emission order. A trade-creating group (`NEW` with a `TradeSpec`) names neither id on its actions, so before `finalize` it matches neither lookup; once filled and finalized, the `trade_id` and `structure_id` recorded in its fill map make it findable. A whole-book `UNWIND` likewise names neither id and is found only through its fill map.
- `freeze()` seals the log so later appends raise `RuntimeError`; sealing is idempotent and legal on an empty log.
- `from_records(records)` rebuilds an unsealed log from an iterable of finalized `ActionGroupRecord` objects, in input order, storing each record as given without calling `append` or `finalize`; it rebuilds the `action_group_id` index, raises `TypeError` for a non-`ActionGroupRecord` item, raises `ValueError` for a missing (`None`) or duplicated `action_group_id`, and does not alias the caller's container.

`ActionGroupRecord` wraps one emitted `ActionGroup` and carries the group's execution facts, `outcome` and `per_action_fill_status`. The record embeds the group, so the group's id is read as `record.action_group.action_group_id`; the record carries no id of its own. `action_ids` derives the actions' ids in emission order; no parallel list is stored.

A `FILLED` record keys every `action_id` in `per_action_fill_status`; each value maps `trade_id` to a `{structure_id: fills}` dict, where `fills` is the `LegFill` tuple committed for that structure. The `structure_id` level exists because a whole-book `UNWIND` can close every structure of every trade. A blocked group carries `{}`.

- `finalize(outcome, per_action_fill_status)` raises `TypeError` when `outcome` is not an `ExecutionOutcome` or the map is not a dict.
- On a `FILLED` record it raises `ValueError` when the map's keys are not exactly the record's `action_ids` and `TypeError` when a value is not a dict.
- On a `BLOCKED` record it raises `ValueError` when the map is non-empty.
- It sets the private `_finalized` flag only after these checks pass, so a failed call raises and leaves the record unfinalized, and a later valid call can still succeed.
- A call on an already finalized record raises `RuntimeError`.

### Synthesis

Synthesis (`backtester/pipeline/synthesis.py`) runs after the signal emits and before any order exists. Its rules mechanically extend the day's decisions.

A rule is `SynthesisRule(name, fn)`: `fn(records, ctx) -> list[ActionGroup]` returns only newly created groups. `SynthesisRule` requires a non-empty name and a callable `fn`; rule names must be distinct, none may be `"signal"` (the `PROVENANCE_SIGNAL` label for the signal's own emissions), and `Synthesis` refuses a duplicate name at construction.

`Synthesis.run(records, ctx)` appends each rule's whole batch to the action-group log in one call, which stamps each returned group with the rule's declared name as `provenance`, and extends the working set. That stamp is the only way a rule-emitted group reaches conversion, and `Synthesis.run` returns the day's complete working set.

Synthesis can only add: `ActionGroupLog` has no way to edit, replace or remove a record, so removal and replacement cannot be expressed ([D-009](DECISIONS.md#d-009-a-synthesis-rule-appends-it-never-edits-a-decision)). A future rule that must supersede a decision would append a group naming the one it supersedes, once the planned naming field exists; nothing is written over.

Rules are stateless: a rule reads only its arguments and the fixed configuration it was built with, keeps no state between calls, and holds temporary values only within the call. Each rule receives `records`, the day's groups so far: the signal's groups for this day plus any groups added by earlier rules in the same day. The rules still run on a day the signal emitted nothing; `records` is then empty unless an earlier rule added a group. `ctx.action_group_log` is the run's full log — all days, including today's signal and earlier rules' groups — so a rule that wants only earlier days filters by `record.action_group.emission_date` (or compares it with `ctx.date`).

Rules run in the order the signal lists them in `synthesis_rules`; that order is the only ordering contract. There is no registry and no separate canonical ordering list to keep in sync, and no rule is enabled by default, so a signal that declares no rules runs no synthesis.

`Synthesis` holds only the signal's rule tuple, and the engine builds it once per run. `Synthesis.run` keeps a local working tuple for the day and passes it from one rule to the next.

No synthesis rules are built.

### Orders

`backtester/pipeline/orders.py` defines the market instruction the execution backend receives. `OrderSide` is `BUY` or `SELL`. `OrderOutcome` is `FILLED` or `BLOCKED`, the outcome of one order's probe at execution.

`OrderLeg` is one leg: `side` (an `OrderSide`), `quantity` (a positive magnitude) and the resolved `contract`. Direction is carried by `OrderSide`, not by the sign of `quantity`; this is the opposite convention to `LegSpec`, whose `size` is signed by `Side`. `Order` is `order_id` plus a non-empty tuple of legs.

`OrderGroup` is one `ActionGroup`'s orders, executed atomically. It carries an `order_group_id` generated unconditionally at construction and a non-empty tuple of `Order` objects. It carries no `action_group_id`: the group pair lives on `OrderMapping` (see [OrderMapping](#ordermapping)).

An empty `Order.legs` or `OrderGroup.orders` tuple, or a non-positive `OrderLeg.quantity`, raises `ValueError` at construction.

### OrderMapping

`OrderMapping` (`backtester/pipeline/order_mapping.py`) is the frozen record kept beside the orders. It holds two kinds of link, each written once and never changed: ownership links, `order_id` to `(action_id, trade_id, structure_id)`, which record which action, trade and structure an order came from and belongs to; and group pairs, `action_group_id <-> order_group_id`. Each order has one ownership link; one action or structure can own several orders, while each action group pairs with exactly one order group.

Ownership is recorded at conversion, before execution decides whether the group fills; a blocked group's orders keep their ownership links in the mapping. To keep only executed orders, a consumer takes the `FILLED` execution records, reads their order ids from the embedded `OrderGroup`, and looks each order up in the mapping ([D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam)).

A duplicate `order_id` in `OrderMapping.__post_init__` raises `ValueError`, as do a duplicate `action_group_id` or `order_group_id` in the group pairs. The frozen mapping exposes these lookups:

- `action_for_order(order_id)`, `trade_for_order(order_id)` and `structure_for_order(order_id)` return the action, trade and structure linked to one order.
- `orders_for_action(action_id)`, `orders_for_trade(trade_id)` and `orders_for_structure(structure_id)` are the reverse indexes.
- `action_group_for_order_group(order_group_id)` and `order_group_for_action_group(action_group_id)` read the group pair.

`OrderMappingBuilder` is the mutable form used during a run: `add_order` and `add_group_pair` refuse a duplicate with `ValueError`, the single-order and group-pair lookups work as on the frozen mapping, and `freeze()` returns the immutable `OrderMapping`. `OrderMappingBuilder.from_mapping(mapping)` seeds a builder from a frozen `OrderMapping` through `add_order` and `add_group_pair` over `mapping.ownership` and `mapping.group_pairs`, preserving their order; `freeze()` on the seeded builder equals the input mapping. `Backtester` holds a private builder, adds each link and pair once during conversion, and freezes the single `OrderMapping` placed on `BacktestResult` at the end of `run()`.

### OrderConversion

Conversion (`backtester/pipeline/order_conversion.py`) turns a day's action groups into order groups. It holds no state, so it is a set of module-level functions: `build_order_groups(records, ctx, mapping_builder=None)` processes the records in the order received and calls `action_group_to_order_group` for each one. It returns a `tuple[OrderGroup, ...]` with exactly one `OrderGroup` per record, positionally aligned with the records it received. The records are the complete set for the loop day, produced by `Synthesis`; the engine raises `RuntimeError` if the counts differ, before its duplicate-structure check. (`Synthesis`, by contrast, is a class because it holds the signal's rule tuple.)

A group carrying an unstamped action is refused with `ValueError` before any order is built or any ownership link is written, so a refused group leaves the builder untouched.

For each `NEW` leg, conversion resolves its `ContractSpec` into a possibly-partial `Contract` through `pricer.resolve_instrument(leg, trade_date=T)`. A modification leg (a partial add or unwind) copies `LegSnapshot.contract` instead. An unconfigured `(asset_class, instrument)` makes `require_asset_class_config` raise `ValueError`, and a `None` from `resolve_instrument` also raises `ValueError` at conversion; execution blocks only when `price()` returns `None`.

Conversion resolves each addressed structure and trade against the T-1 `PositionBook` and reads the anchor leg's signed size from the snapshot. A missing structure or trade, a structure that belongs to another trade, or a whole-book unwind of an empty book raises `ValueError`. A modification on a zero-size anchor or a zero-size leg, or a full close (an `UNWIND` without a size) of a zero-size leg, also raises `ValueError`. A structure-scoped modification carries a positive magnitude `q` on the anchor leg: every leg's magnitude scales by `|leg.size| x q / |anchor|`, and its direction is the action crossed with that leg's own sign, so an unwind buys on a short and sells on a long.

Every structure an `Action` creates or addresses gets its own `Order`: a structure-scoped modification or a single-structure extension produces one `Order`; a `TradeSpec` with several structures produces one `Order` per structure; and a whole-trade or whole-book `UNWIND` produces one full-close `Order` for each structure it addresses.

Neither `OrderLeg` nor `Order` stores ownership links or a book target — those are recorded on `OrderMapping` (see [OrderMapping](#ordermapping)). For each `StructureSpec` in a `NEW` action, conversion assigns a new `structure_id`, and all legs of the resulting `Order` must share `underlying`, `asset_class`, `instrument` and `currency` (`multiplier` is not compared); if they differ on those four fields, conversion raises `ValueError`. The `StrategyStructure` object itself is built later at commit from the filled `Order`, using that `structure_id`.

### Execution

`ExecutionBackend` (`backtester/pipeline/execution.py`) is the execution boundary: the one place that decides whether a group executes. Its method is `execute_group(order_group, ctx) -> ExecutionGroupRecord`. The backend receives an `ExecutionContext` with the loop day and the asset-class configs, and never mutates engine state. The engine appends the returned record to the [ExecutionLog](#executionlog) and commits the group's fills to the book only when the group's outcome is `FILLED`.

`SimulatedExecution` is the only implementation. It fills at the loop-day close and is where data availability is decided. Each order is probed first: the probe completes every leg's contract (`pricer.complete_contract(contract, T)`), prices it at `T`, and builds a `LegFill` carrying the completed `Contract`, the signed size and the price; a `None` price fails that order's probe. If any order's probe fails, the group's outcome is `BLOCKED`, the record carries no fills, and `blocked_code` is `"DATA_MISSING"`. If every probe passes, the group's outcome is `FILLED` and every order fills at the loop-day close.

`ExecutionGroupRecord.outcome` is an `ExecutionOutcome` (`FILLED` or `BLOCKED`), the group-level result. `probe_status`, keyed by `order_id`, maps each order to an `OrderOutcome` (`FILLED` or `BLOCKED`), what that order's own probe decided.

The all-or-nothing rule may not be enforceable in live execution: if orders of a group reach a live broker and some fill while others block, a trader has to unwind the filled position manually. The framework does not model that unwind, so cost would be underestimated by one unwind in that case; such cases are expected to be rare. This is a forward consequence of [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam) for a live adapter that is not built.

### ExecutionLog

`ExecutionGroupLog` (`backtester/pipeline/execution_log.py`) is one run's append-only log of terminal group outcomes, indexed by `order_group_id`. Each `ExecutionGroupRecord` covers one order group, embeds its `OrderGroup`, and carries `date`, `outcome` (an `ExecutionOutcome`), per-order `fills`, `probe_status` and `blocked_code`.

The record is complete at construction. Its constructor shallow-copies the `probe_status` and `fills` dicts, so later changes to the caller's original dicts do not alter the record. The copies are ordinary dicts, and consumers must treat them as read-only. `append(record)` stores the record as handed and returns the same object (`append(record) is record`); a duplicate `order_group_id` raises `RuntimeError`.

`freeze()` seals the log so later appends raise `RuntimeError`; sealing is idempotent and legal on an empty log. `records` returns every record in append order, iteration walks them, `len(log)` counts them, and `record_for_group(order_group_id)` returns the record for that group or `None`.

- `from_records(records)` rebuilds an unsealed log from an iterable of `ExecutionGroupRecord` objects, in input order, storing each record as given without copying or calling `append`; it rebuilds the `order_group_id` index, raises `TypeError` for a non-`ExecutionGroupRecord` item and `ValueError` for a duplicate `order_group_id`, and does not alias the caller's container.

### InstrumentLookup

`require_asset_class_config` (`backtester/pipeline/instrument_lookup.py`) resolves `(asset_class, instrument)` against `asset_class_configs` and raises `ValueError` naming both halves when the pair has no entry. Four call sites share it: the execution probe, conversion's new-leg resolution, the P&L step and the risk step.

## Signals

A strategy is a `BaseSignal` subclass: each loop day it reads the T-1 `DataView`, the `ActionGroupLog` and the T-1 `PositionBook`, and returns `ActionGroup`s. Each `Backtester.run()` call carries one signal, and the signal object itself is its identity ([D-012](DECISIONS.md#d-012-one-signal-per-run-identity-is-the-instance)).

<a id="signal-abstract-and-example"></a>

### BaseSignal

`BaseSignal` (`backtester/signals/base_signal.py`) is the abstract class a strategy subclasses. It emits `ActionGroup` objects and never `Order` objects; the framework fixes no sizing rule, and the signal supplies each leg's `LegSpec.size` (see [Actions](#actions)). It holds no market-data feed of its own: every market read goes through the T-1 `DataView` it receives (see [DataView](#dataview)).

- **Interface.** `BaseSignal` is an ABC with exactly one abstract method, `generate_action_groups(data_view: DataView, action_group_log: ActionGroupLog, position_book: PositionBook) -> list[ActionGroup]`; its constructor is `BaseSignal(*, calendar_provider: CalendarProvider | None = None)`, keyword-only and optional.
- **Tradability.** `BaseSignal.is_tradable(date: str, class_tickers: list[ClassTicker]) -> bool` is concrete: it returns `True` iff every listed `ClassTicker`'s tradable calendar is open on `date`. It resolves each product's `tradable_calendar` from reference data through `CalendarProvider.is_instrument_tradable(class_ticker, date)`; a class ticker with no instrument reference row raises `FileNotFoundError`, and a signal constructed with no provider is calendar-blind and returns `True` for every date (see [CalendarProvider](#calendarprovider)). Signals call it before emitting, and a closed day is silent.
- **Synthesis rules.** `BaseSignal.synthesis_rules: tuple[SynthesisRule, ...] = ()` is a class attribute declared on the signal; the engine reads `signal.synthesis_rules` directly and constructs `Synthesis` once per run (see [Synthesis](#synthesis)).
- **Stateless.** The signal holds no position state between days; it derives "am I in this position?" from the T-1 `PositionBook` it receives.
- **Separation.** Synthesis runs the rules the signal declares and can only append more action groups (see [Synthesis](#synthesis)); order conversion turns each record into one `OrderGroup` of `Order` objects that passes to the execution seam (see [OrderConversion](#orderconversion) and [Execution](#execution)). The strategy layer has no check stage, disposition taxonomy or rejection path ([D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer)); the signal never builds an order.

## Engine

The Engine layer runs a backtest from one `BacktestConfig` and returns a `BacktestResult`. Its loop day has four steps in order: mark the book and write P&L for T-1 to T, run the action-group pipeline for T, measure risk at T on the post-commit book, then move to the next day; see [One loop day](#one-loop-day) for why the order is fixed.

### Config

`BacktestConfig` (`backtester/engine/config.py`) is the single configuration object a `Backtester` is initialised with; it bundles the run's signal, dates, calendar, feed, execution backend and per-asset-class configuration.

- `signal` - the `BaseSignal` instance that generates action groups.
- `start_date`, `end_date` - the simulation period.
- `asset_class_configs` - a dictionary mapping each `(asset_class, instrument)` pair to an `AssetClassConfig`. The pair comes from the contract's two identity fields: the broad class (`equity`, `fx`, `rates`) and the specific instrument (`spot`, `future`, `option`, ...). A pair with no entry raises `ValueError` when looked up (see [InstrumentLookup](#instrumentlookup)).
- `calendar_provider` - the `CalendarProvider` that supplies the simulation calendar for `run()` to iterate. The field has no default, so omitting it fails at construction instead of silently falling back to a holiday-free calendar (see [CalendarProvider](#calendarprovider)).
- `simulation_calendar_codes` - the calendar codes passed to `CalendarProvider.trading_days`; the default `None` means business days only.
- `data_feed` - the `DataFeed` the daily T-1 `DataView` draws from and the source of the instrument reference row conversion reads through `get_instrument_metadata`. It defaults to `None`, which only lets a run proceed while nothing reads market data or creates a `NEW` leg: a `DataView` read then raises `RuntimeError` and converting a `NEW` leg raises `ValueError` (see [DataFeed](#datafeed), [DataView](#dataview) and [OrderConversion](#orderconversion)).
- `execution_backend` - the `ExecutionBackend` that decides each order group's outcome. `run()` resolves it once (`None` selects the default `SimulatedExecution`) and dispatches every group to its `execute_group(order_group, ctx)`; the engine appends the returned record and commits only when the outcome is `FILLED`. `SimulatedExecution` is the only implementation built: it fills at the loop-day close and blocks a group as `DATA_MISSING` when a leg has no price (see [Execution](#execution)).

Conversion has no configuration of its own: it is the module-level function `build_order_groups(records, ctx, mapping_builder)`, called on each loop day (see [OrderConversion](#orderconversion)).

Each `AssetClassConfig` configures one `(asset_class, instrument)` pair.

- `pricer` - the `BasePricer` instance responsible for pricing and measuring all instruments of that asset class.
- `risk_measures` - a list of additive risk exposure names to compute, default empty, such as `'delta'`, `'gamma'` and `'vega'`; an empty list means the risk step does not call `pricer.risk_measures` and stores nothing for the leg that day.
- `pnl_calculator` - a reserved hook for a per-asset-class P&L decomposition calculator; no concrete calculator is built. It defaults to `None` and must stay `None`: `Backtester` raises `NotImplementedError` when any `AssetClassConfig` sets a non-`None` value, so the seam exists but cannot be wired until an implementation is built.
- `record_pricing_inputs` - boolean flag, default `False`; it does not change how a price is computed. When `True`, the engine calls `pricer.pricing_inputs(contract, date)` on each loop day (even when the price is missing) and at trade creation for the entry day, recording the returned per-unit raw inputs (for example implied vol, forward price or rate) on `LegState.pricing_inputs`, one keyed series per input, kept aligned by `append_day`. The recording path works for any pricer that reports inputs, but the only shipped pricer, `EquityPricer`, returns `{}`, so for equity spot nothing is stored and `LegState.pricing_inputs` stays empty. Nothing in the framework reads these values, and unlike `pnl_calculator` the flag never raises (see [BasePricer](#basepricer) and [LegState](#legstate)).

### PnL

The P&L step `compute_daily_pnl` (`backtester/engine/pnl.py`) marks every open leg from T-1 to T and appends the day's P&L. It runs first in the loop, before the day's orders are executed, so the move is measured on the positions held at T-1's close (see [One loop day](#one-loop-day)).

The step visits each leg in each active structure of each active trade and calls `pricer.price(contract, date=T)`.

- A returned price appends `(price_today - current_price) * contract.multiplier * current_size` to `LegState.daily_total_pnl` and updates `current_price` to that price.
- A `None` price appends `NaN` and leaves `current_price` unchanged (see [LegState](#legstate) and [D-003](DECISIONS.md#d-003-a-missing-price-appends-nan-and-holds-the-mark)).

When commit creates a trade, it appends `0.0` to each new leg's `daily_total_pnl` and, when `record_pricing_inputs` is enabled, records the entry-day pricing inputs on the leg; `EquityPricer` reports none, so for equity spot this leaves `LegState.pricing_inputs` empty (see [Commit](#commit)). P&L decomposition is not built (see [Scope](#scope)).

### Risk

`compute_risk_measures` (`backtester/engine/risk.py`) runs after commit on the post-commit book, so each leg's `current_size` is its end-of-day size and positions opened or changed that day are included.

- It visits each leg in each active structure of each active trade and resolves the leg's config with `require_asset_class_config`, which raises `ValueError` for an unconfigured `(asset_class, instrument)` pair (see [InstrumentLookup](#instrumentlookup)).
- When `risk_measures` is non-empty, it calls `pricer.risk_measures(contract, date, risk_measures)`, scales each returned value by `contract.multiplier * current_size` (position-level, local currency) and appends it through `append_day`.
- A `None` return does not skip the leg: `append_day` appends `NaN` to each already-existing measure series and creates no new keys (see [LegState](#legstate)).
- A returned dict that omits a requested measure raises `ValueError` (see [BasePricer](#basepricer)).
- A structure flattened today is padded with `0.0` in each existing risk series by commit's `_commit_apply` before this step runs (see [Commit](#commit) and [LegState](#legstate)).

Risk measures are stored on each leg and carried into the position-book snapshot; no risk-based strategy logic is built (see [Scope](#scope)).

### Commit

`commit_order_group` (`backtester/engine/commit.py`) applies a fully filled order group to the live book. It reads each order's fills from the action record's `per_action_fill_status` and resolves the owning action, trade and structure through the run's `OrderMappingBuilder` (the builder frozen into `OrderMapping` at run end). It then applies the group's actions one at a time in emission order; a group may mix action kinds. Each fill contributes one leg's `(signed_size, price)`, where `signed_size` is the executed delta the book applies — no quantity is recomputed from the action's `spec` (see [OrderMapping](#ordermapping) and [ActionGroupLog](#actiongrouplog)).

- **New trade (`NEW` with a `TradeSpec`):** creates one `StrategyStructure` per order from the order's fills, adds them to a new `Trade` whose `trade_id` and structure ids come from the mapping, and appends the trade to both `active_trades` and `trade_history`; the trade's `entry_date` and each structure's `entry_date` are the loop day.
- **Structure added to an existing trade (`NEW` with a `StructureSpec`):** creates one `StrategyStructure` per order from its fills and adds it to the mapped existing trade through `trade.add_structure(...)`; its `entry_date` is the loop day.
- **Partial add to an existing structure:** applies each fill's signed delta through `trade.apply_deltas(...)`; a leg that grows has its `entry_price` reweighted at the executed price, and `current_price` is untouched (see [StrategyStructure](#strategystructure)).
- **Unwind (`UNWIND`):** structure-scoped, whole-trade and whole-book unwinds share one commit loop: each addressed structure receives one order, applied by that order's own fills. A full close (no `size`) gives every leg a signed delta equal to the negation of its current size; a partial unwind applies the proportional per-leg orders conversion computes from the action's `size` on the anchor leg (see [OrderConversion](#orderconversion)). A structure left flat is removed from `trade.active_structures`, and when it was the last active structure the trade's `exit_date` is set to the loop day (see [Trade](#trade)).

Trade-level tags come from `TradeSpec.tags` and are applied only when a new trade is created; they stay unchanged for an existing trade. Structure-level tags come from the `StructureSpec` or the matching structure inside a `TradeSpec` and are applied when each structure is created, including a structure added to an existing trade (see [Trade](#trade) and [StrategyStructure](#strategystructure)).

- After every action in the group has been applied, `_settle_exits(date)` clears a same-commit `exit_date` from any trade that has active structures again, then removes trades with no active structures from `active_trades` (they remain in `trade_history`).
- A trade emptied and re-populated within one group therefore ends the day open with `exit_date is None`; a trade genuinely closed by the commit leaves the live book keeping its `exit_date`.
- Across two same-day groups the first group has already removed an emptied trade, so reopening it in the second group raises `ValueError` — in `_commit_extend` for a new structure, or in `_commit_apply` for a partial add or unwind.

Commit computes no cost and writes no cost event: the framework never calls `pricer.compute_cost_exposure`, and cost is derived after the run from the execution log (see [CostModel](#costmodel) and [Scope](#scope)).

Commit is fail-loud, not transactional: it does not roll back, and each check sits where the fact it protects is used:

- The trade lookup sits in `_commit_extend`.
- The trade and structure lookups sit in `_commit_apply`.
- The fill-to-leg count and ticker checks sit in `_assert_fills_match` and `_build_structure_from_order`.
- The missing-fill `KeyError` sits in `_fills_for_order`.
- The size arithmetic sits in `StrategyStructure.apply_deltas`.

### Backtester

`Backtester` (`backtester/engine/backtester.py`) owns a run: it holds the configuration and live state, executes the daily loop and returns a `BacktestResult`. There is no predefined instrument universe; instruments arrive with the orders (see [Overview](#overview)).

The run's state is exposed through read-only properties that return the live objects, with private fields mirroring each property alongside `_config` and `_order_mapping_builder`.

- `active_trades` - the list of currently open `Trade` objects, the only positions marked to market each day; each `Trade` holds its active structures and `LegState` legs.
- `trade_history` - the list of every trade ever opened; a closed trade remains in its final state here and is removed from `active_trades`.
- `trading_days` - the calendar the most recent run simulated; after a continuation it is the cumulative calendar, prior windows followed by the new window.
- `action_group_log` - the run's append-only action-group log of every emitted group (see [ActionGroupLog](#actiongrouplog) and [OrderMapping](#ordermapping)).
- `execution_log` - the run's append-only execution-group log of each group's terminal outcome (see [ExecutionLog](#executionlog)).
- `order_mapping` - the frozen conversion sidecar, frozen from `_order_mapping_builder` at the end of `run()` and placed on `BacktestResult`; it is `None` before a run ends.

`run(initial_state: BacktestResult | None = None) -> BacktestResult` starts cold when `initial_state` is `None` and resumes from a prior result otherwise; a wholly empty `BacktestResult` (no `trading_days`, `trade_history`, `active_trades`, `execution_log`, `action_group_log`, `order_mapping.ownership` or `order_mapping.group_pairs`, and `last_processed_date == ""`) behaves as `None`, and any other non-`None` value that is not a `BacktestResult` raises `TypeError`.

- **Cold start.** With no state to resume, `run()` resets the logs, mapping builder and book state unconditionally, computes the window through `calendar_provider.trading_days(simulation_calendar_codes, start_date, end_date)`, and returns an empty `BacktestResult` with `last_processed_date=""`, frozen empty logs and an empty `OrderMapping` when the window is empty. Otherwise it builds `Synthesis` once from `signal.synthesis_rules` (see [Synthesis](#synthesis)), selects the execution backend, starts from an empty `PositionBook` and iterates the window.
- **Validation.** Before any state is touched, a non-empty `initial_state` raises `ValueError` when `trading_days` is empty, `last_processed_date` is not `trading_days[-1]`, an active trade is not the same object as one in `trade_history`, an active trade has no active structure, an active structure is not the same object as one in that trade's `structure_history`, or an `action_group_log` record is unfinalized (`outcome is None`); a half-empty result raises the same way and is never silently discarded.
- **Contiguity.** The new window is `calendar_provider.trading_days(simulation_calendar_codes, start_date, end_date)` on the union calendar; an empty window requires `start_date <= end_date` and `start_date > last_processed_date`, while a non-empty window requires `window[0] > last_processed_date` (an overlap raises `ValueError`) and `calendar_provider.trading_days(simulation_calendar_codes, last_processed_date, window[0]) == [last_processed_date, window[0]]` (a gap raises `ValueError`, including a last date that is not a trading day on the new union calendar); `next_valid_day` is not used and the union arithmetic stays in the calendar provider.
- **Restore.** One `copy.deepcopy` over a single tuple holding `active_trades`, `trade_history`, `action_group_log` and `execution_log` copies the shared graph under one memo, so an open `Trade` is the same copied object in `active_trades` and `trade_history` and a structure's active entries are the same copied objects as its history entries; the logs are rebuilt with `from_records` (see [ActionGroupLog](#actiongrouplog) and [ExecutionLog](#executionlog)), the builder with `from_mapping` (see [OrderMapping](#ordermapping)), `trading_days` is copied, and the input result is untouched. The restored logs are unsealed for the run and sealed at its end; existing ids are kept and new ids are minted as UUIDs appended without collision.
- **Continuation loop.** `run()` loops only the new window's days; the first loop day's `PositionBook` is `build_position_book(copied_active, last_processed_date)` rather than an empty one, and synthesis, execution-backend resolution, the daily loop and log sealing work as on a cold start.
- **Cumulative result.** The returned `BacktestResult` is cumulative: `trade_history`, `active_trades`, `trading_days`, `execution_log` and `action_group_log` hold prior state followed by the new window's state, `last_processed_date` is the new window's last day, and `order_mapping` is the frozen mapping with all prior and new edges; every `Backtester` property mirrors this cumulative state after `run()`.
- **Empty forward window.** A valid empty continuation window skips the loop and returns an independent deep-copied prior state with the prior `trading_days`, `last_processed_date`, logs, mapping and restored book, with both logs sealed and every property mirroring that state.
- **Signal and config contract.** The signal comes from the new config and may differ across `run()` calls for recalibration; the data feed, pricers, calendar provider, `simulation_calendar_codes`, execution backend and per-asset-class config fields (`risk_measures`, `record_pricing_inputs`) must stay identical by caller contract, and the engine does not verify them — changing them between continuation windows is unsupported.

On each trading day T the loop builds the day's `AggregationContext` and T-1 `DataView` for the pipeline step (see [Actions](#actions) and [DataView](#dataview)), then runs the phases in the order given by [One loop day](#one-loop-day).

- After conversion, `_validate_no_duplicate_structure_mods` raises `ValueError` when two orders in the day's groups target the same existing `structure_id`.
- Each record and its `OrderGroup` are dispatched in order to `_dispatch_order_group`: execute, append the execution record, finalize the action record, and commit only when the outcome is `FILLED`. On a missing price, `SimulatedExecution` builds the blocked record (`blocked_code="DATA_MISSING"`, with per-order `probe_status`) and emits the single warning; the engine appends that record, finalizes the action record with the per-action fill status and does not commit, so a built-but-blocked structure is never added to `trade_history` or `active_trades`. There is no rejection path (see [D-010](DECISIONS.md#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam), [D-011](DECISIONS.md#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer), [BaseSignal](#basesignal) and [Pipeline](#pipeline)).

After the loop, `run()` freezes the order mapping builder and both logs and returns a `BacktestResult` with fields `trade_history`, `trading_days`, `active_trades`, `last_processed_date`, `execution_log`, `action_group_log` and `order_mapping`. The result is a read-only snapshot by contract (see [Objects and ownership](#objects-and-ownership)); the caller passes `result.trade_history`, `cost_model`, `result.trading_days`, `result.execution_log` and `result.order_mapping` to `Summary.generate(...)` (see [Summary](#summary)); the backtester has no dependency on `Summary` or `CostModel`.

## Analysis

The Analysis layer turns a completed run into reports: it derives cost from the execution log, builds the structure data, handles missing data, converts to base currency, builds the report tree from a spec validated when `Summary` is constructed, and optionally writes output. The stages are [CostModel](#costmodel), [StructureDataset](#structuredataset), [MissingData](#missingdata), [BaseCurrency](#basecurrency), [Reports](#reports), [SpecValidation](#specvalidation), [ReportWriter](#reportwriter) and [Summary](#summary).

Cost and FX are post-processing, and changing the cost model, FX source or report spec never re-runs the loop ([D-013](DECISIONS.md#d-013-cost-derives-from-the-execution-log), [D-006](DECISIONS.md#d-006-currency-conversion-is-post-processing)).

### CostModel

`CostModel` (`backtester/analysis/cost_model.py`) derives transaction cost from a finished run's execution log and order mapping; the backtester and the structures store no cost. `CostModel(calculators, data_feed=None)` exposes `compute_costs(records, mapping) -> dict[str, pd.Series]`: one series per `structure_id` with at least one filled order, with index name `date`, series name `cost` and an index sorted ascending; an empty input returns `{}`. The records are execution records, each embedding its `OrderGroup` and carrying per-order `fills` with the completed `Contract`, signed size and execution price. `mapping` is the `OrderMapping` used for `structure_for_order(order_id)`. Only `FILLED` groups contribute costs; every other outcome is skipped, and a `BLOCKED` group has no costs. Every filled order is aggregated per structure per day, and several orders of one structure on the same day sum into one value.

`BaseCostCalculator.compute_cost(order_id, fills, data_feed=None) -> float` returns the cost in the leg's local currency. `calculators` is a mapping keyed by `(asset_class, instrument)`, taken from the order's first leg (`order.legs[0].contract`) and matching the key shape the dispatcher uses. Fills carry everything a fixed calculator needs; the optional `data_feed` is passed to calculators for time-, size- or market-dependent costs. `EquityCostCalculator(bps)` charges `sum(abs(fill.price * fill.signed_size)) * bps / 10000` per order. The `abs()` makes the cost a positive charge on both opens and closes for long and short positions.

**Worked example.** With `bps=10`, a fill of 100 shares at 450 costs `abs(450 * 100) * 10 / 10000 = 45.0`. An unwind fill of `-100` shares at 455 costs `abs(455 * -100) * 10 / 10000 = 45.5`, so both sides of the round trip are charged positively.

`compute_costs` refuses a gap with `ValueError` instead of treating it as free: an order with no legs; no calculator for the order's `(asset_class, instrument)`; a `FILLED` record with no fills for the order; and an ownership edge with an explicit `None` structure id. A calculator that returns `0.0` is the explicit way to mark an instrument free. Only `EquityCostCalculator` is built. `pricer.compute_cost_exposure` is not called by the framework and its result is never stored; it is the seam for cost models that need cost exposures from pricers, for example vega for options, and it is annotated `dict[str, float] | None`, giving no key-level type guarantee to a caller (see [BasePricer](#basepricer) and [Commit](#commit)).

### StructureDataset

`StructureDataset` (`backtester/analysis/structure_dataset.py`) is the report boundary: it carries the structure data in local and base currency views. `Summary` passes `StructureDataset(local=structure_data, base=base_structure_data)`, and reports read `dataset.base` unless they explicitly read both views. `dataset.fx` is an `FxFactor(pair_key, factor)` or `None`: it is set only on a per-underlying base sub-dataset whose underlying has one non-base currency and a cached factor, and it is `None` on every dataset `Summary` builds, so the portfolio equity curve has no FX column. Only `equity_curve` (`EquityCurveReport`) reads it, to add an `fx_<local><base>` column (for example `fx_EURUSD`).

`extract_structure_data` builds one dict per structure over `trade.structure_history`, so closed structures remain in the data. Each dict has:

- `trade_id`, `trade_entry_date` (the trade's entry date), `structure_id`, `ticker`, `currency`, `underlying` and `tags` (structure tags).
- `gross`: the sum of the legs' `daily_total_pnl` Series, indexed by the trading dates from the structure's entry date.
- `cost`: the structure's cost series reindexed to the `gross` index with `fill_value=0.0`.
- `net`: `gross - cost`.
- `f"{measure}_ts"` for each risk measure: the sum of that risk measure across the structure's legs. Each non-empty series must match the length of `gross` and uses the `gross` index.

Alignment and extraction errors raise `ValueError` naming the structure and, where the check walks a trade, the trade. The per-structure alignment rules apply when a leg's `daily_total_pnl` is non-empty:

- Date errors: a missing or blank structure `entry_date`, or an entry date or trade exit date not in `trading_days`, raise.
- Calendar and trade-window overruns: P&L extending past the simulation calendar or past the trade window raises.
- Structural errors: a structure with no legs, leg P&L series with differing lengths or indexes, and a non-empty `*_ts` series whose length differs from `gross` raise.

`extract_structure_data` emits no component `_pnl` columns; component P&L is a forward extension that would require changes in the extractor, `apply_missing_masks`, base-currency conversion and the reports as well.

### MissingData

Missing-data handling (`backtester/analysis/missing_data.py`) is controlled by `missing_data_mode`, which decides how a date with a missing P&L value is reported. It is a top-level `Summary` spec key read and validated in `Summary.__init__`: only `'allow_partial'` and `'all_or_nothing'` are accepted, and any other value raises `ValueError`. It applies to all reports in the run and is fixed on the instance, so comparing two modes requires constructing a new `Summary(spec)`.

- `'allow_partial'` (default): a missing P&L value counts as zero at aggregation, and the rest of the structure's data is reported normally. Risk `*_ts` series are zero-filled at aggregation too, so a missing risk day reads as a measured zero. An FX gap is bridged by the carried rate during conversion and never reaches aggregation as `NaN`.
- `'all_or_nothing'`: each trade gets one mask. If any structure in that trade has `NaN` in `gross` on a date, that date is masked for every structure in the trade. For `gross`, `cost`, `net` and any `_pnl` series, masked days are set to `0.0`, and the amount from each masked day is added to the next unmasked day (if there is one). `*_ts` series are forward-filled and reindexed to `trading_days` with `fill_value=0.0` for every structure of the trade on all days, not only masked days. A mask never crosses trades: a gap in one trade does not mask another trade's days.

**Worked example.** Two structures, A and B, in the same trade over four trading days:

| Structure | 2024-01-02 | 2024-01-03 | 2024-01-04 | 2024-01-05 |
|---|---:|---:|---:|---:|
| A `gross` (local) | 0 | 10 | `NaN` | 4 |
| B `gross` (local) | 0 | 5 | 6 | 0 |

A is missing on 2024-01-04, so the trade's mask covers that date for both structures. Under `all_or_nothing` the resulting `gross` series are:

| Structure | 2024-01-02 | 2024-01-03 | 2024-01-04 | 2024-01-05 |
|---|---:|---:|---:|---:|
| A `gross` | 0 | 10 | 0 | 4 |
| B `gross` | 0 | 5 | 0 | 6 |

B's 6 on 2024-01-04 is zeroed there and lands on the next unmasked day, 2024-01-05, adding to the 0 that was already there. A's `NaN` becomes 0 and its 4 stays on 2024-01-05. Both totals are unchanged: A sums to 14 and B sums to 11.

In `'all_or_nothing'` with `fx_provider`, masks are computed once from the local structure data before any mutation and applied a second time to the base-currency view after conversion (see [BaseCurrency](#basecurrency)). A mask is one per trade, the union of each structure's `gross.isna()` reindexed over `trading_days`; it describes the local data, not the currency that data is expressed in, so the same masks serve the converted view. Base-currency structures share their Series with the local dicts and are already masked, so the second pass leaves them unchanged. Converted structures get new Series from conversion, which can put a nonzero base-currency value back on a masked day for `gross`, `cost`, `net` and `_pnl`: even when local P&L is zero that day, a rate move revalues the running position. The second pass zeros that value again and defers it to the next unmasked day. The `*_ts` branch only repeats the forward-fill and reindex. Reapplying the masks is bit-identical for already-zeroed dicts: the P&L branch short-circuits when no masked day carries a nonzero value, and the `*_ts` branch is naturally idempotent.

### BaseCurrency

`build_base_structure_data` (`backtester/analysis/base_currency.py`) converts the local structure data to the base-currency view used by reports. Conversion runs per structure dict whose `currency` differs from `base_currency`; dicts already in the base currency are copied through. It runs after missing-data handling on the local dicts (see [MissingData](#missingdata)).

`gross`, `net`, `cost` and any key ending `_pnl` use the cumulative-spot method. The local series fills `NaN` with `0.0`, is cumulatively summed, multiplied by the running factor, and differenced back to a daily series: `cum_local = series.fillna(0.0).cumsum()`, `cum_base = cum_local * factor_used`, and `daily_base = cum_base.diff()`. On the first date `cum_base` is not `NaN`, `daily_base[first_valid] = cum_base[first_valid]` because `diff()` has no earlier value to subtract; remaining `NaN` days are filled with `0.0`. The method assumes the initial notional is hedged, so FX movements affect only the profit and loss of the position, not the principal; `capital` is always in the base currency. Every `*_ts` series is reindexed to the trading-day index and multiplied directly by that day's factor.

Each factor is cached under `fx_<local><base>` in `Summary.fx_factors` (see [Summary](#summary)): on a miss it is requested from `fx_provider.get_conversion_series(structure_currency, base_currency, first_day, last_day)`, aligned as `factor_aligned = factor.reindex(td_index)`, and the gap-intact aligned series is stored. `factor_used = factor_aligned.ffill()` bridges missing rate observations, with no staleness bound. The raw gap-intact factor is what the `fx_` columns expose, so the column is diagnostic and does not reconcile with the converted total on a gap day. A missing provider series or an all-`NaN` factor warns and leaves the structure dict unconverted in its local values; conversion never produces an all-zeros series.

If `fx_provider` is `None`, base-currency conversion is skipped and the base view is a new list holding the same local structure dicts (`base_structure_data = list(structure_data)`), not independent copies. Reports reading `dataset.base` therefore sum structures of different currencies as raw local amounts, with no error, warning or per-currency breakdown.

### Reports

Each report is a `BaseReport` subclass registered in `REPORTS`. `BaseReport.build(summary, trades, dataset, report_config, output_name) -> dict[str, pd.DataFrame]` is the report entry point: `Summary` calls it for top-level reports, and `by_underlying` calls it for sub-reports.

- A report returns separate DataFrames keyed by output name, reads the base structure data (`dataset.base`) unless stated otherwise, and returns `{}` when it has nothing to emit, so its output keys are absent from the result.
- `report_config` arrives already validated, so a report assumes the declared types and does not revalidate it.
- `Summary.normalize_config(config, report_name)` turns `True` into `{}` and returns a dict config unchanged, raising `TypeError` for any other shape.
- For reports other than `by_underlying`, an `include` option, when present, is a non-empty list of tokens the report declares; omitting it produces all tokens.
- `by_underlying`'s `include` is a non-empty mapping of report names to configs, described below.
- Output naming lives in [ReportWriter](#reportwriter).

| Report | Options | Output |
|---|---|---|
| `equity_curve` | `include`: `gross`, `cost`, `net`, `gross_pct`, `cost_pct`, `net_pct` | One frame keyed by output name; cumulative series as columns. |
| `by_underlying` | `include`: mapping of report name to config; `currency`: `"base"` (default), `"local"`, `"both"` | Flat dict of per-underlying sub-report frames, one block per underlying. |
| `trade_summary` | `include`: `holding_days`, `tags`, `underlying`, `gross_pnl`, `cost`, `net_pnl`, `gross_pnl_pct`, `cost_pct`, `net_pnl_pct` | One row per trade, keyed by output name. |
| `hit_ratio` | `timeframe`: `"yearly"` (default) or `"monthly"`; `include`: `gross`, `net`, `total_trades` | One row per period plus a `total` row, keyed by output name. |
| `drawdown_table` | `top_n`: integer >= 1 (default `10`); `include`: `gross`, `net` | Separate `gross` and `net` frames; output keys follow [ReportWriter](#reportwriter). |
| `metrics` | `include`: every `<metric>_gross` or `<metric>_net` label, plus `capital`; `annualization`: integer 1-365 (default `252`) | One row of scalar metrics. |
| `periodic_metrics` | `timeframe`: `"yearly"` (default) or `"monthly"`; `include`: same `<metric>_gross` or `<metric>_net` vocabulary except `hit_ratio`, with no `capital` token; `annualization`: integer 1-365 (default `252`) | Indexed by period with a `total` row. |

Report-specific rules and edge cases:

- `equity_curve`: `*_pct` columns appear only when `capital > 0`; an `fx_<local><base>` column appears only when `dataset.fx` is set.
- `trade_summary`: iterates the filtered `trades`, one row per trade; totals and `underlying` come from `dataset.base`, with `underlying` joining sorted distinct `d["underlying"]` values with commas; always includes `trade_id`, `entry_date` and `exit_date`; `tags` joins the trade's tags with commas, or is empty when it has none; `holding_days` counts inclusive simulation trading days from entry to exit or simulation end and is `0` when entry is not in the trading days; percentage columns appear only when `capital > 0`.
- `hit_ratio`: one row per time period plus a `total` row computed over all trades, not an average of group ratios; a hit ratio is the share of trades with positive total P&L and `total_trades` counts trades; columns are `hit_ratio_gross`, `hit_ratio_net` and `total_trades` as included, in that fixed order; unparsable entry dates raise `ValueError` naming the trade ids.
- `drawdown_table`: columns `start`, `end`, `trough_date`, `peak`, `trough`, `drawdown`, `underwater_days`, plus `drawdown_pct` after `drawdown` when `capital > 0`; rows are the `top_n` deepest episodes, and a variant with no drawdown produces no frame; the running maximum is floored at `0` so opening `0` is a peak.
- `metrics`: the `capital` column is added when `capital > 0` and `capital` is included or `include` is omitted.
- `periodic_metrics`: indexed by period with a `total` row computed from the full series; metrics are computed over each period; periods are derived from `summary.trading_days`, and it returns no frame when that list is empty.

- `by_underlying` reads `dataset.base` and `dataset.local` according to `currency`, groups rows by `d["underlying"]`, and builds each selected sub-report with a `StructureDataset` scoped to that underlying.
- Omitting `include` builds every registered report except `by_underlying` itself, in `REPORTS` registry order; when present, `include` maps a registered report name other than `by_underlying` to that report's config, and the mapping's order is not emission order because sheets follow `REPORTS` registry order.
- The `currency` option selects the views: `"base"` (default) reads `dataset.base`, `"local"` reads `dataset.local` and raises `ValueError` for an underlying that spans currencies, and `"both"` emits a base pass followed by a local pass that skips underlyings in the base currency and multi-currency underlyings.
- The result is one flat dict holding each underlying's sub-report frames.
- `by_underlying` imports `REPORTS` inside `build` to avoid a circular import while the reports package initializes.

- The metric registry is `METRIC_CALCULATORS` (`backtester/analysis/metrics_registry.py`). Its metrics are `return`, `return_pct`, `sharpe`, `max_drawdown`, `max_drawdown_pct`, `annualized_return`, `calmar` and `hit_ratio`, each requested with a `_gross` or `_net` suffix; `return_<label>` (total P&L) is always available.
- `compute_metrics_row` is shared by `MetricsReport` and `PeriodicMetricsReport`; it imposes no column ordering of its own because the caller passes the column order, and it filters out the capital-dependent metrics `annualized_return`, `return_pct` and `max_drawdown_pct` when `capital is None or capital == 0`.
- An unknown metric name raises `ValueError` before anything computes.
- `default_metric_names()` returns every metric with the `_pct` family last, and `metrics` and `periodic_metrics` use that order when `include` is omitted.
- With an explicit `include`, `metrics` and `periodic_metrics` keep the include order within each label, emitting gross columns before net columns.

`REPORTS` lives in `backtester/analysis/reports/_registry.py` and is re-exported by `backtester/analysis/reports/__init__.py`; it maps report names to `BaseReport` subclasses. Each report declares `config_schema`, one validator per key, and `spec_validation` reads it from the class. Adding a metric needs an entry in `METRIC_CALCULATORS`; adding a report needs a `BaseReport` subclass and a `REPORTS` entry, with any config keys it reads declared in `config_schema`. `Summary` dispatch does not change per report.

A full spec example: flat reports, two filtered groups, a per-underlying breakdown and an Excel output block.

```python
spec = {
    'reports': {
        'equity_curve': {'include': ['gross', 'net']},
        'momentum': {
            'filter': lambda t: 'momentum' in t.tags,
            'reports': {
                'equity_curve': {'include': ['gross']},
                'metrics': {'include': ['sharpe_gross']},
                'drawdown_table': {'top_n': 5}
            }
        },
        'carry': {
            'filter': lambda t: 'carry' in t.tags,
            'reports': {
                'equity_curve': True,
                'trade_summary': True
            }
        },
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
#   momentum_drawdown_table_gross
#   momentum_drawdown_table_net
#   carry_equity_curve
#   carry_trade_summary
#   HSI_equity_curve
#   HSI_metrics
#   SPX_equity_curve
#   SPX_metrics
#   ... etc.
```

### SpecValidation

`validate_spec` (`backtester/analysis/spec_validation.py`) validates only the `reports` tree. It runs once at `Summary` construction, against the registry as it stands then; a report registered into `REPORTS` after a `Summary` is built cannot be used by that instance, while registering before construction works, and a report missing from `REPORTS` when its output is built raises `RuntimeError`. It returns `None` on success and raises on the first problem it finds. It walks the tree depth-first in the author's write order; at each node it handles a `filter` key, treats a value that is a dict containing `reports` as a group, and otherwise resolves the key against `REPORTS` and validates its config. `validate_spec` raises `TypeError` when the `reports` value is not a dict or a group's `reports` value is not a dict.

- An unknown report name raises `ValueError`. A report is left out by omitting its key. A report config must be `True` or a dict; any other value, including `None`, raises `TypeError`.
- Every config key must be declared in that report's `config_schema` and pass the key's validator: `Tokens`, `OneOf`, `Int` or `SubReports`. Unknown keys are reported before value errors, and among value errors the first key in the author's write order wins.
- `Tokens` takes a non-empty list or tuple of strings drawn from its vocabulary; a wrong container type raises `TypeError`, and an empty list or unknown token raises `ValueError`. `OneOf` takes a string from a fixed set and rejects any other value with `ValueError`. `Int` takes an int within optional bounds; a non-integer, including `bool`, raises `TypeError`, and an out-of-range value raises `ValueError`. `SubReports` takes a non-empty mapping of report names to configs; a non-dict raises `TypeError`, and an empty mapping raises `ValueError`.
- `SubReports` yields its sub-report configs to the validator, which validates each sub-config as that report's config. Each name is checked against `REPORTS`; unknown, self-referential and cyclic names raise `ValueError`. The cycle check tracks report names already being validated on the current branch, not group keys, so a group named after a report does not trip it.
- A report group is a dict carrying `reports`. It takes only `filter` and `reports`; any other group key raises `ValueError`. Its `reports` value must be a dict, otherwise `TypeError`; its `filter` is required and must be callable.
- The root `filter` is optional. A missing group `filter` or any non-callable `filter` at any level raises `ValueError`. Group filters combine with enclosing filters by logical AND. A report config never carries a `filter` key.

### ReportWriter

`output` is a top-level `Summary` spec key, read in `Summary.__init__`. The writer module `backtester/analysis/report_writer.py` validates it with `validate_output_spec` and writes frames with `write_results`. When `output` is absent or `None`, `generate` writes no files. `validate_output_spec` runs in `Summary.__init__`, so a bad output block fails at construction, and again in `write_results`, so direct callers get the same check.

`validate_output_spec(output_spec) -> tuple[str, str]` returns `(format, path)` with defaults filled in. `output` must be a dict, otherwise `TypeError`; an empty dict or an unknown key raises `ValueError`. The allowed keys are `format` and `path`, with defaults `format="csv"` and `path="summary_output"`. `format` is `"excel"`, `"csv"` or `"parquet"`; any other value raises `ValueError`. `path` must be a non-empty string; a non-string or empty value raises `ValueError`.

- `format="excel"`: writes one workbook with one sheet per report, creates missing parent directories, truncates each sheet name to 31 characters, and uses `path` as the workbook path without a framework suffix check (for example `'results/backtest.xlsx'`). The 31-character truncation map is computed and checked for collisions before the parent directory is created or the workbook is opened; two output names that truncate to the same sheet name raise `ValueError` naming both keys, a collision writes nothing, and no sheet name is silently renamed. Sheets are written in the order their frames appear in `results`.
- `format="csv"` or `"parquet"`: treats `path` as a directory, creates it if needed, and writes `<name>.csv` or `<name>.parquet` per report in the order their frames appear in `results`.

Output naming: an ordinary report's output name is the underscore-joined enclosing group names followed by the report name. `drawdown_table` appends `_gross` and/or `_net` to that name. `by_underlying` ignores its `output_name` and produces keys of the form `<underlying>_<subreport>`, with `_local` appended on the `both` local pass; its keys never include `by_underlying` and are never prefixed by an enclosing group name.

### Summary

`Summary` (`backtester/analysis/summary.py`) is the analysis entry point. Construct it once from a spec dict, then call `generate()` with the saved run output to build the report tree and optionally write it. The constructor takes a single dict whose allowed top-level keys are exactly `reports`, `missing_data_mode` and `output`. A non-dict spec raises `TypeError`; an unknown key raises `ValueError`. The constructor copies the spec containers and keeps callables by reference, then validates the `reports` tree, the missing-data mode and the `output` block. It does not re-read the spec later: per-call inputs passed to `generate()` may change between calls, while changing the spec requires constructing a new `Summary(spec)`. `reports` defaults to `{}` and `output` to `None`; `missing_data_mode` defaults to `'allow_partial'` and accepts only `'allow_partial'` or `'all_or_nothing'`, as described under [MissingData](#missingdata). The `reports` tree follows [SpecValidation](#specvalidation), and `output` follows [ReportWriter](#reportwriter).

A standard initialization constructs a `Summary` from a spec dict:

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

`generate` accepts the saved run output with this signature:

```python
generate(trade_history: list[Trade], cost_model: CostModel, trading_days: list[str], base_currency: str = "USD", fx_provider: FxRateProvider | None = None, capital: float | None = None, execution_log=None, order_mapping=None) -> dict | None
```

- `cost_model`: may be `None`. When it is not `None`, both `execution_log` and `order_mapping` must be provided or `generate` raises `ValueError`, and the cost map is `cost_model.compute_costs(execution_log, order_mapping)`; otherwise the cost map is `{}`.
- `base_currency`: the base currency that conversion targets (default `"USD"`); without `fx_provider` no conversion occurs (see [BaseCurrency](#basecurrency)).
- `fx_provider`: optional `FxRateProvider` wrapping the `DataFeed`. When provided, structures whose `currency` differs are converted; when omitted, conversion is skipped (see [BaseCurrency](#basecurrency)).
- `capital`: optional capital amount; its effect on metrics and percentage columns is described under [Reports](#reports).
- Report options (`include`, `annualization`, `timeframe`, `top_n`, `currency`) are per report. The global inputs affecting every report are `base_currency`, `fx_provider` and `capital` passed to `generate`, plus `missing_data_mode` in the `Summary` spec.

The run proceeds in this order:

- Build the structure data from `trade_history`, the cost map and `trading_days` (see [StructureDataset](#structuredataset)).
- Apply missing-data handling to the local dicts (see [MissingData](#missingdata)).
- Convert the structure data to base currency when `fx_provider` is provided, reapplying the `all_or_nothing` masks to the converted view (see [BaseCurrency](#basecurrency) and [MissingData](#missingdata)).
- Build the report tree report by report, applying each report's effective filter to the trade history before building that report (see [SpecValidation](#specvalidation) and [Reports](#reports)).
- Write output when `output` is configured (see [ReportWriter](#reportwriter)).

`Summary` is a plain Python object and can be subclassed or composed with other analysis code. Report-facing properties and helpers:

- `capital`, `trading_days`, `base_currency`: the values of the most recent `generate()` run.
- `fx_factors`: the live aligned-factor cache mapping from the most recent `generate()`; the binding is read-only, the mapping is populated in place during conversion, and callers must not mutate it (see [BaseCurrency](#basecurrency)).
- `get_daily_series`, `get_cumulative_series`, `get_trade_totals`: shared helpers reports call with the structure dicts for a daily sum, a cumulative sum and per-trade totals; they use the `Summary` caches.
- `normalize_config`: static helper returning a report's config as a dict (see [Reports](#reports)).

Run-scoped state resets at the start of each `generate()` call.

## Constructing a run

The data feed, providers, pricers, calendar provider and signal can be created once and shared. A `Backtester` is bound to one `BacktestConfig`, and a `Summary` to one spec. Reporting reads the saved `BacktestResult` plus an optional cost model and FX provider.

```python
backend = CsvBackend(base_dir="market_data")
data_feed = DataFeed(backend)
price_provider = EquityPriceProvider(data_feed)
fx_provider = FxRateProvider(data_feed)  # optional; omit fx_provider= below to skip conversion
equity_pricer = EquityPricer(price_provider)
calendar_provider = CalendarProvider(data_feed)
signal = ...  # BaseSignal subclass instance; see step 5
asset_class_configs = {("equity", "spot"): AssetClassConfig(pricer=equity_pricer)}
config = BacktestConfig(signal=signal, start_date="2000-01-01", end_date="2025-12-31", asset_class_configs=asset_class_configs, calendar_provider=calendar_provider, simulation_calendar_codes=["US", "HK", "DE"], data_feed=data_feed)
result = Backtester(config).run()
cost_model = CostModel(calculators={("equity", "spot"): EquityCostCalculator(bps=2.0)})
summary = Summary({"reports": {"equity_curve": True, "metrics": True}, "output": {"format": "excel", "path": "results/backtest.xlsx"}})
results = summary.generate(list(result.trade_history), cost_model, list(result.trading_days), base_currency="USD", fx_provider=fx_provider, capital=100_000, execution_log=result.execution_log, order_mapping=result.order_mapping)
```

1. Create the feed with `CsvBackend(base_dir=...)` and `DataFeed(backend)`; see [CsvBackend](#csvbackend) and [DataFeed](#datafeed).
2. Build the typed providers on the feed: `EquityPriceProvider(data_feed)` for the equity pricer, and `FxRateProvider(data_feed)` only for reporting (`Summary.generate(fx_provider=...)`; no engine or pricer uses it); see [TypedProviders](#typedproviders).
3. Create the pricer with `EquityPricer(price_provider)`; it is the only built pricer and takes only its typed provider; see [EquityPricer](#equitypricer) and [BasePricer](#basepricer).
4. Create the calendar provider with `CalendarProvider(data_feed)`; see [CalendarProvider](#calendarprovider).
5. Instantiate your `BaseSignal` subclass as `signal`. `calendar_provider=` is keyword-only and optional; pass it when the signal should gate on tradability, otherwise it is calendar-blind; see [BaseSignal](#basesignal).
6. Build `asset_class_configs` keyed by `(asset_class, instrument)`, each value an `AssetClassConfig(pricer=...)`. Its defaults are `risk_measures=[]`, `record_pricing_inputs=False` and `pnl_calculator=None`; a non-`None` `pnl_calculator` makes `Backtester` raise `NotImplementedError`; see [Config](#config).
7. Construct `BacktestConfig(...)` with the fields shown (optional `execution_backend=None` selects `SimulatedExecution`), then call `result = Backtester(config).run()`. `BacktestResult` carries the tuple fields `trade_history`, `trading_days`, `active_trades`, `execution_log` and `action_group_log`, plus `last_processed_date` and `order_mapping`; reporting receives `list(result.trade_history)` and `list(result.trading_days)`; see [Backtester](#backtester) and [Config](#config).
8. Reporting setup: build `CostModel(calculators=...)` keyed by `(asset_class, instrument)` (only `EquityCostCalculator(bps)` is built) and `Summary(spec)`. `Summary.__init__` validates the spec as a whole: the allowed top-level keys, `missing_data_mode`, the `reports` tree through `validate_spec` and `output` through `validate_output_spec`; see [Summary](#summary), [Reports](#reports) and [SpecValidation](#specvalidation).
9. Reporting call: pass the arguments shown to `summary.generate(...)`: `cost_model=None` is allowed and gives an empty cost map, while a non-`None` `cost_model` requires both `execution_log` and `order_mapping` or raises `ValueError`. Omitting `fx_provider` skips conversion, so mixed currencies sum as raw local amounts (see [Summary](#summary) and [BaseCurrency](#basecurrency)); `capital` is optional and in the base currency. `generate` returns a dict of DataFrames and writes files when the spec has an `output` block (see [ReportWriter](#reportwriter)).
