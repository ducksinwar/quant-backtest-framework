# Phase 2 Plan

**Status:** Working on Phase 2 – Task 6 remaining  
**Start date:** 2026-07-25 
**Target:** Complete core backtester enhancements, then code standardization (Task 6). Validation pipeline moved to `phase3_plan.md`.

---

## Phase 2 – Core Infrastructure & Abstractions

### Task 1: Summary Refactoring – Pluggable MetricCalculator & BaseReport Registries

*(Note: Tasks 1-4 contain historical descriptions from the pre-Task-5 engine.)*

- [x] **Goal:** Replace hard‑coded metric functions and report builders with a registry pattern (like CostModel). Summary becomes a thin data coordinator.
- **Deliverables:**
  - `BaseMetricCalculator` ABC + registry (wrapping existing pure functions).
  - `BaseReport` ABC + registry (each standard report becomes a class).
  - Summary retains only data orchestration and caching helpers.
  - All existing tests pass with identical output.
- **Dependencies:** None

### Task 2: Contract / LegState Split + Remove Redundant `cost_leg_id`
- [x] **Goal:** Separate static contract definition from mutable position state. Clean up legacy `cost_leg_id` field while touching those modules.
- **Deliverables:**
  - `Contract` (frozen dataclass): ticker, asset_class, multiplier, currency, tags, params.
  - `LegState` (mutable dataclass): holds a `Contract` reference, leg_id, current_price, current_size, entry_price, P&L/risk time series, pricing_inputs.
  - Pricers accept `Contract`, never `LegState`. `compute_cost_exposure` fetches market price from its provider, not from state.
  - `resolve_instrument` returns a `Contract`.
  - Backtester builds and mutates `LegState` objects; `_check_data_available` uses lightweight `Contract`.
  - **Remove `cost_leg_id`** from event log; delete `_cost_leg_id_from_exposures` helper; update tests.
  - `StrategyStructure`, `Trade`, `Snapshots`, `Summary`, `CostModel` updated mechanically.
  - **`Instrument` class removed.**
- **Dependencies:** Task 1 (to avoid merge conflicts in Summary)

### Correctness fixes (pre‑Task 3)
- [x] **Multi‑leg cost overcount:** add `leg_size_changes` to event log and use per‑leg delta in cost calculator.
- [x] Add multi‑leg proportional‑add cost test to validate the `leg_size_changes` fix (finding 3.3).
- [x] **Opening‑day P&L / pricing‑input alignment:** record 0.0 P&L and pricing inputs at trade creation; remove Summary prepend‑zero.
- [x] **None inside compute_cost_exposure:** return None from pricer when price is missing.
- [x] **Float‑equality unwind fraction:** add range guard and tolerance check for full close.
- [x] **pytest.raises(FrozenInstanceError) in frozen‑snapshot test.**

### Task 3: FX Conversion (Multi‑Currency Equities)
- [x] **Goal:** Enable backtesting non‑USD equities and consolidate P&L into a base currency.
- **Deliverables:**
  - `FxRateProvider` wrapping `DataFeed` for spot rates.
  - Cumulative‑spot conversion logic in `Summary.generate()` (via `fx_provider` + `base_currency`).
  - Converted P&L, component PnL, and risk series; equity curve gains `fx_<pair>` column.
  - All aggregated reports work with mixed‑currency legs.
- **Dependencies:** Task 2 (legs carry `currency` from `Contract`)

### Task 4: CalendarProvider
- [x] **Goal:** Shared holiday calendar service.
- **Deliverables:**
  - `CalendarProvider` class: I/O‑free calendar math — `trading_days()` (union simulation calendar), `is_valid_day()`, `next_valid_day()` (calendar‑kind‑agnostic per‑code primitives) — constructed with the shared `DataFeed`. Semantics are call‑time only; there is no directory parameter and no "no‑holidays" mode, and an unknown calendar code fails loudly.
  - `CsvBackend.get_holiday_dates(code)` + `DataFeed.get_holiday_dates(code)`: holiday dates per calendar code from `{base_dir}/holidays/{CODE}.csv`, `date` column read by name, normalized to `YYYY-MM-DD`, de‑duplicated into an immutable `frozenset`, cached per code in a namespace separate from price series, with a loud `FileNotFoundError` for a missing code and a `ValueError` for an empty date cell.
  - `BacktestConfig.calendar_provider` (required, no default) + `simulation_calendar_codes`; `calendar_ticker` removed.
  - Data‑layer `trading_days()` removed from `CsvBackend` / `DataFeed` (calendars are cross‑cutting, not market data).
- **Dependencies:** None

### Task 5: Order Pipeline & Engine Rewrite
- [x] **Goal:** Replace the legacy `TargetTrade` dict execution path with a strictly layered, immutable pipeline: `Signal → ActionGroup → Synthesis → Conversion → OrderGroup → ExecutionGroupLog → Book`.
- **Deliverables:**
  - **Signal Layer:** `BaseSignal.generate_action_groups()` emits `ActionGroup`s using a T-1-clamped `DataView` and `PositionBook`. Signals are stateless and calendar-aware (`is_tradable`).
  - **Action Layer:** Immutable specs (`ContractSpec`, `LegSpec`, `StructureSpec`, `TradeSpec`) represent intent. The `ActionGroupLog` is append-only and mints IDs.
  - **Conversion Layer (`build_order_groups`):** Translates `ActionGroup` to `OrderGroup`. Identity is resolved authoritatively from `instruments.csv` via `DataFeed`. Mints the `OrderMapping` sidecar (ownership edges) and structural IDs.
  - **Execution Layer:** Book-blind `SimulatedExecution` probes all orders and fills/blocks them atomically as a group. The engine appends terminal outcomes to the `ExecutionGroupLog`.
  - **Book & Commit:** Commit reads the finalized `ActionGroupRecord` (per-action fill prices) and the `OrderMapping` sidecar to update `Trade`/`Structure`/`LegState` without re-pricing or re-resolving. Sizes come from each fill's `signed_size`, one per leg, through `apply_deltas`, and each leg's fill price travels with its delta as a `(delta, price)` pair — the mark is never written at commit; multi-leg and short-structure partial modifications are ordinary paths, and the four-field contract rule (underlying / asset_class / instrument / currency) is enforced at creation.
  - **Data Layer Boundaries:** `CsvBackend` is raw storage; `DataFeed` enforces calendar masking and dense reindexing.
- **Deferred:** Lot rounding; the individual synthesis rules (roll / auto-unwind / hedge / scaling — the stage and its additive contract exist, no rule is wired in); netting module; OTC instruments (class row, pricer, tickerless instance identity); creation-time mark convention under a divergent-fill execution backend (a new leg is marked at its fill price, not at a close; whether the entry-day fill→close move belongs to day-0 P&L, day-1 P&L, or cost is undecided, and the gap is zero while fills land at the close); `REPLACED` lineage; explicit unwind-all form; `strategy_id` at §10 ingestion; `DataExtractor`, `cost_data_gaps` and `trade_breakdown` (the only structure-level and leg-level inspection surfaces; until one lands, drill-down is a manual walk over `BacktestResult.trade_history`); package-composition cost pricing (a covered call or collar is two structures, so a package price never receives a package discount — see design_notes §3.7.1).

### Task 6: Code Cleanup & Open Source Standardization
- [ ] **Goal:** Polish the codebase for a public release. Ensure all documentation accurately reflects the final Task 5 architecture, remove any legacy artifacts left behind by iterative refactors, and enforce strict typing and test hygiene.
- **Scope:**
  - **Doc Drift Sweep:** Synchronize `design_notes.md`, `README.md`, and test counts with the final code (including §10 references and `phase3_plan.md` links). While there: fix `design_notes.md` §5's task numbering and the retired `Phase 2A` name. Two neighbouring §7 statements also contradict the code and must be rewritten against it: **"Transaction costs"** says cost events are recorded on `StrategyStructure` at every lifecycle event (§3.13 derives cost from the execution log, and `StrategyStructure` holds no cost data), and **"Missing data"** says providers forward-fill short gaps (§3.4 states the feed never forward-fills; only `DataView.reference_price` bridges a gap, and it has no staleness bound).
  - **Legacy Artifact Removal:** Remove only fields that are written but never read, **or whose every write duplicates a neighbouring field**. **Do not remove `pnl_calculator`** — it is not dead surface: `Backtester.__init__` raises `NotImplementedError` when it is set (§3.12 forward-shape).
  - **Identity Consolidation:** Migrate `LegSnapshot.ticker` / `asset_class` to read through the embedded `contract` (currently duplicated). This is a **migration, not a removal**: `ticker` has live readers, and `LegSnapshot.contract` is still `Contract | None`, so the optionality must be tightened first.
  - **Python Standardization:** Ensure complete type hints, consistent docstring styles, and proper module exports.
  - [x] **Structure lookup collapse — landed standalone, pre-Task 6:** `PositionBook.resolve_structure` is the single structure-id lookup and `_validate_structure_trade` / `_structure_state` are gone, so an ambiguous book is no longer reported as a missing structure. Not Task 6 work; it landed before Task 6 began.
- **Testing & Hardening (re-homed from the retired validation section):**
  - [ ] Invariant/property tests for P&L conservation, time-series length alignment, and missing-data deferral (finding 3.2).
  - [ ] Remaining coverage gap: the structure-level missing-data path is untested; `unaggregated` returns a DataFrame from a method annotated `-> pd.Series`, and no report consumes that shape (finding 3.4). The `total_size == 0` fallback item is obsolete — `add_size` was deleted when conversion became magnitude-based.
  - [x] B1 / B2 regression tests (NEW-extend trade validation + `LegSpec.size` positivity; bounded `reference_price` staleness).
  - [x] Whole-book unwind fan-out (one structure committed per addressed order).
  - [x] Tuple-key dispatch tests (`TestTupleKeyedDispatch`; execution probe tuple key + bare-key non-match).
  - [x] `tests/conftest.py` sandbox workaround retired — `tests/.tmp/` and the matching `.gitignore` entries deleted, suite green on pytest `tmp_path` (2026-10-23: 581 passed, 0 errors).
