# Decisions

Settled architectural decisions, with the alternatives that lost.

A new decision takes the next number and goes at the end, whatever its date.

Entries are numbered in the order they are recorded, not the order they were
decided. `Since` is the date of the decision, so a backfilled entry can carry an
earlier date than the entry above it; when that happens, its status line carries
`(recorded YYYY-MM-DD)`.

Once an entry is written it is never edited. If a decision changes, we add a new
entry and mark the old one superseded.

Each entry says how it is held in place. Sometimes a test fails if the rule
breaks. Sometimes the thing is simply not in the code, so nobody can use it.
Sometimes the code has no way to express the alternative: no method does it,
or the layer order forbids it. And sometimes nothing checks it at all,
because it is a rule people follow rather than something the code can catch.
An entry may cite a second check as support.

| id | status | title |
|---|---|---|
| D-001 | ACTIVE | [A hedge adds to the position it hedges; the schema has a shape for that](#d-001-hedge-adds-to-the-position-it-hedges-the-schema-has-a-shape-for-that) |
| D-002 | ACTIVE | [P&L is return-centric](#d-002-pnl-is-return-centric) |
| D-003 | ACTIVE | [A missing price appends NaN and holds the mark](#d-003-a-missing-price-appends-nan-and-holds-the-mark) |
| D-004 | ACTIVE | [Summary is a coordinator; metrics and reports are registries](#d-004-summary-is-a-coordinator-metrics-and-reports-are-registries) |
| D-005 | ACTIVE | [Pricers take a Contract, never position state](#d-005-pricers-take-a-contract-never-position-state) |
| D-006 | ACTIVE | [Currency conversion is post-processing](#d-006-currency-conversion-is-post-processing) |
| D-007 | ACTIVE | [Union calendar for the loop, instrument calendar for gating](#d-007-union-calendar-for-the-loop-instrument-calendar-for-gating) |
| D-008 | ACTIVE | [One feed serves market data and holiday calendars](#d-008-one-feed-serves-market-data-and-holiday-calendars) |
| D-009 | ACTIVE | [A synthesis rule appends; it never edits a decision](#d-009-a-synthesis-rule-appends-it-never-edits-a-decision) |
| D-010 | ACTIVE | [An order group's outcome is decided only at the execution seam](#d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam) |
| D-011 | ACTIVE | [No check rules, dispositions or reject paths at the strategy layer](#d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer) |
| D-012 | ACTIVE | [One signal per run; identity is the instance](#d-012-one-signal-per-run-identity-is-the-instance) |
| D-013 | ACTIVE | [Cost derives from the execution log](#d-013-cost-derives-from-the-execution-log) |
| D-014 | ACTIVE | [Vintage boundary](#d-014-vintage-boundary) |
| D-015 | ACTIVE | [Backend is raw; DataFeed is calendar-clean](#d-015-backend-is-raw-datafeed-is-calendar-clean) |
| D-016 | ACTIVE | [Conversion is magnitude-based; commit applies per-leg fills](#d-016-conversion-is-magnitude-based-commit-applies-per-leg-fills) |
| D-017 | ACTIVE | [Id ownership](#d-017-id-ownership) |
| D-018 | ACTIVE | [The log records events; the trade objects record position](#d-018-the-log-records-events-the-trade-objects-record-position) |
| D-019 | ACTIVE | [class_ticker and ticker are distinct typed identifiers](#d-019-class_ticker-and-ticker-are-distinct-typed-identifiers) |
| D-020 | ACTIVE | [No module imports upward at runtime](#d-020-no-module-imports-upward-at-runtime) |
| D-021 | ACTIVE | [Human-facing output is a valid reason for a field](#d-021-human-facing-output-is-a-valid-reason-for-a-field) |
| D-022 | ACTIVE | [Pricers take a LegInput, never the spec](#d-022-pricers-take-a-leginput-never-the-spec) |
| D-023 | ACTIVE | [Holiday dates are read by their own method, not as a dataset](#d-023-holiday-dates-are-read-by-their-own-method-not-as-a-dataset) |
| D-024 | ACTIVE | [The latest observation is read from the raw rows; it does not build the dense series](#d-024-the-latest-observation-is-read-from-the-raw-rows-it-does-not-build-the-dense-series) |
| D-025 | ACTIVE | [Missing reference data raises; missing market data degrades](#d-025-missing-reference-data-raises-missing-market-data-degrades) |
| D-026 | ACTIVE | [A cost calculator takes whatever it needs; the framework hands it nothing](#d-026-a-cost-calculator-takes-whatever-it-needs-the-framework-hands-it-nothing) |
| D-027 | ACTIVE | [Strategy validation is a separate top-level package behind the facade](#d-027-strategy-validation-is-a-separate-top-level-package-behind-the-facade) |

Ids are stable and are never reused.

<a id="d-001-hedge-adds-to-the-position-it-hedges-the-schema-has-a-shape-for-that"></a>
## D-001 A hedge adds to the position it hedges; the schema has a shape for that

**Status:** ACTIVE — **Since:** 2026-06-15.

**Decision:** A signal's action may add size to a structure that already exists. No framework code creates such an add, and no shipped signal does either. The shape exists so that a hedge modifies the position it is meant to protect, rather than opening a second one beside it. It is not how you add a clip: a clip is a new structure, and this shape is for a position already open.

**Rejected:** Having no such shape, so that every hedge opens a new structure. A three-month option hedged daily would then be one option structure plus one structure per hedge. The trade count stops describing the strategy, and every piece of analysis has to re-combine what the split pulled apart. The split carries no information that the analysis wants.

**Consequences:** A broken path would surface only in a test or in a user's signal. Three checks pin the behaviour: `tests/test_actions.py::test_new_partial_add`, `tests/test_commit.py::test_multi_leg_partial_add_lands_per_leg`, and the case table in `tests/test_order_conversion.py`. A signal that uses the shape breaks no rule. The convention that the shape is for hedges has no enforcement, and it needs none, because the bookkeeping is right either way.

**Enforced by:** nothing checks this. It is a rule for whoever writes a signal.

**Source:** ARCHITECTURE.md#strategy-structure-atomic-leg-grouping

<a id="d-002-pnl-is-return-centric"></a>
## D-002 P&L is return-centric

**Status:** ACTIVE — **Since:** 2026-06-16.

**Decision:** `LegState` stores each day's P&L change and never a cumulative balance. Every cumulative, realised and unrealised figure is derived by the code that reads the series, from the mark, the size and the entry price.

**Rejected:** Keeping realised and unrealised totals on the leg and updating them at each fill and each mark. That loses because every consumer would then have to agree on when to accrue and how to split, and two of them will not agree.

**Consequences:** Any cumulative figure has to be derived. A stored total cannot drift from the series it summarises, because no total is stored.

**Enforced by:** nothing in the code does this: `book/leg_state.py` has no `cumulative`, no `realised` and no `realized` (grep returns 0).

**Source:** ARCHITECTURE.md#contract-and-legstate

<a id="d-003-a-missing-price-appends-nan-and-holds-the-mark"></a>
## D-003 A missing price appends NaN and holds the mark

**Status:** ACTIVE — **Since:** 2026-06-16.

**Decision:** On a day when the pricer cannot value a leg, the leg appends `NaN` and keeps its last mark. The leg never forward-fills the mark.

**Rejected:** Forward-filling the last price. That loses because the next valid day would report only that day's move, and the return across the gap would vanish from cumulative P&L.

**Consequences:** The next valid day's P&L covers the whole gap. Consumers must tolerate `NaN` rows.

**Enforced by:** a test fails if this breaks: `tests/test_backtester.py::test_pnl_nan_on_missing_price` asserts the NaN append only. The held mark is not asserted.

**Source:** ARCHITECTURE.md#contract-and-legstate

<a id="d-004-summary-is-a-coordinator-metrics-and-reports-are-registries"></a>
## D-004 Summary is a coordinator; metrics and reports are registries

**Status:** ACTIVE — **Since:** 2026-07-27.

**Decision:** `Summary` coordinates the reporting pass that follows a run. Metrics and reports are registered classes, `BaseMetricCalculator` and `BaseReport`. A spec dict selects them, and the registry validates that selection before any computation.

**Rejected:** A method per report and a function per metric on `Summary`. That loses because adding a report would edit the coordinator, and every new metric would widen one namespace.

**Consequences:** Adding a report means writing a class and registering it. A name that is not registered fails when the spec is checked, before anything runs.

**Enforced by:** a test fails if this breaks: `tests/test_spec_validation.py::test_unknown_report_name_is_rejected`. The `REPORTS` registry sits at `analysis/reports/_registry.py:26`.

**Source:** ARCHITECTURE.md#summary

<a id="d-005-pricers-take-a-contract-never-position-state"></a>
## D-005 Pricers take a Contract, never position state

**Status:** ACTIVE — **Since:** 2026-07-28.

**Decision:** A pricer receives an immutable `Contract` and its typed providers. It never receives `LegState` or any mutable position state.

**Rejected:** Passing the leg, so that the pricer could read size, mark or entry price. That loses because the pricer would depend on position state, and its cache key would include fields that change.

**Consequences:** Anything that depends on the position is the engine's job. A pricing input that comes from the position changes the `Contract`, not the call.

**Enforced by:** the code cannot express it: `market` sits below `book` and may not import it, so a pricer cannot see `LegState`. `grep -rn "LegState" backtester/market/pricers/` returns 0, and `tests/test_architecture.py::test_layers_are_a_permission_order` pins the layer order.

**Source:** ARCHITECTURE.md#pricer-basepricer--concrete-implementations

<a id="d-006-currency-conversion-is-post-processing"></a>
## D-006 Currency conversion is post-processing

**Status:** ACTIVE — **Since:** 2026-08-02.

**Decision:** Conversion happens after the run, inside `Summary`, through `FxRateProvider` and a configurable base currency. The loop neither converts nor knows the base currency.

**Rejected:** Converting at the fill inside the loop. That loses because the base currency and the rate source would be baked into stored P&L, and changing either would mean re-running.

**Consequences:** Both the local series and the base series are kept. A missing rate degrades one day's conversion, not the run.

**Enforced by:** the code cannot express it: base-currency conversion lives in `Summary`, which sits in the analysis layer, and `engine` may not import `analysis`. `grep -rn "base_currency"
backtester/engine/` returns 0.

**Source:** ARCHITECTURE.md#summary

<a id="d-007-union-calendar-for-the-loop-instrument-calendar-for-gating"></a>
## D-007 Union calendar for the loop, instrument calendar for gating

**Status:** ACTIVE — **Since:** 2026-09-20.

**Decision:** The loop runs on the union of the configured calendars. Tradability is decided per instrument, against that instrument's own calendar. A closed market is not masked out of the loop.

**Rejected:** Running the loop on each instrument's own calendar, or gating on the union. The first option leaves days when part of the book cannot price. The second trades a closed market.

**Consequences:** A closed leg appends `NaN` on a day the loop ran. A signal built without a calendar provider gates nothing. Where calendars live, and that the provider owns the arithmetic, is D-008.

**Enforced by:** a test fails if this breaks: `tests/test_signal.py::TestIsTradable`. `tests/test_calendar_provider.py::test_union_is_superset_of_each_individual_calendar` covers the union half.

**Source:** ARCHITECTURE.md#calendarprovider

<a id="d-008-one-feed-serves-market-data-and-holiday-calendars"></a>
## D-008 One feed serves market data and holiday calendars

**Status:** ACTIVE — **Since:** 2026-09-22.

**Decision:** One `DataFeed` contract, and one backend behind it, serves both market data and holiday calendars. `get_holiday_dates` is a method on that contract. `CalendarProvider` does no I/O and owns only calendar arithmetic.

**Rejected:** A separate calendar store or feed. That would mean two storage abstractions, two swap points, doubled configuration, and a divergence from the documented migration path.

**Consequences:** The backend contract is deliberately heterogeneous, so god-object drift has to be watched. A single `base_dir` couples the price fixtures to the calendar fixtures. The provider used to read the holiday CSVs itself, and that shape was removed because it had no SQL story and opened a second read path outside the backend. The removal was a refactor step, not a design still on the table.

**Enforced by:** a test fails if this breaks: `tests/test_data_feed.py::TestDataFeedHolidays`. `market/data/data_feed.py:155`.

**Source:** ARCHITECTURE.md#the-datafeed-abstraction

<a id="d-009-a-synthesis-rule-appends-it-never-edits-a-decision"></a>
## D-009 A synthesis rule appends; it never edits a decision

**Status:** ACTIVE — **Since:** 2026-09-26.

**Decision:** A rule returns action groups, and they are appended to the day's decisions. A rule cannot edit or drop a group that is already logged. That holds today, when a rule only adds, and it will hold when a future rule has to replace a decision: the replacement is a new group that names the one it supersedes. Superseding is adding, and nothing more.

**Rejected:** Letting a rule return an edited copy of the day's decisions. The log would keep only the final version. You could then not tell what the signal asked for, or that a rule intervened.

**Consequences:** Today nothing supersedes, so every logged group dispatches. A rule that disagrees can only add a competing group. What a superseded group does at dispatch is not designed. The naming field arrives with the first rule that needs it.

**Enforced by:** the code cannot express it: `ActionGroupLog` exposes `append` and `append_many` and no way to edit, replace or remove a record.

**Source:** ARCHITECTURE.md#order-pipeline-synthesis-and-conversion

<a id="d-010-an-order-groups-outcome-is-decided-only-at-the-execution-seam"></a>
## D-010 An order group's outcome is decided only at the execution seam

**Status:** ACTIVE — **Since:** 2026-09-29.

**Decision:** An order group's outcome is decided in exactly one place, `ExecutionBackend`. A group fills wholly or blocks wholly. The engine holds no availability check of its own.

**Rejected:** An engine-side pre-check of data availability. It lost because two places deciding one outcome can disagree. That check collapsed into `SimulatedExecution` blocking the group.

**Consequences:** Nothing in the model can represent a live partial fill. If both orders reach a broker and one blocks, the live adapter records the group flat, and a human unwinds.

**Enforced by:** a test fails if this breaks: `tests/test_execution.py::TestGroupAtomicity`.

**Source:** ARCHITECTURE.md#backtester

<a id="d-011-no-check-rules-dispositions-or-reject-paths-at-the-strategy-layer"></a>
## D-011 No check rules, dispositions or reject paths at the strategy layer

**Status:** ACTIVE — **Since:** 2026-10-22.

**Decision:** The strategy layer emits only what it is willing to dispatch. It has no check stage, no disposition taxonomy and no rejection path. Tradability is decided on the signal side, by `BaseSignal.is_tradable`. A signal calls it before emitting, so nothing is emitted on a day its instrument's market is closed. Conversion raises on bad input, and execution blocks on market reality.

**Rejected:** An order-side validation stage with an action-layer disposition taxonomy. It lost because it put a calendar rule behind an order that should never have existed, and because eligibility, risk and margin are portfolio concerns.

**Consequences:** A missing price is a group outcome plus one record in the execution log, never a disposition. A signal with no calendar provider is calendar-blind and gates nothing, and the engine has no calendar gate to fall back on. Mechanical rules do not gate orders either, because they are synthesis rules that append action groups (D-009).

**Enforced by:** a test fails if this breaks: `tests/test_signal.py::TestIsTradable`. `tests/test_backtester.py::TestCalendarGating::test_the_engine_has_no_calendar_gate`.

**Source:** ARCHITECTURE.md#order-pipeline-synthesis-and-conversion

<a id="d-012-one-signal-per-run-identity-is-the-instance"></a>
## D-012 One signal per run; identity is the instance

**Status:** ACTIVE — **Since:** 2026-10-23.

**Decision:** A run carries exactly one signal. That signal's identity is its own instance. No strategy identifier exists at the strategy layer.

**Rejected:** Running several strategies in one loop and scoping their records by `strategy_id`. That loses because capital allocation, netting and margin are portfolio concerns, and inside a one-signal run every record would carry the same id anyway.

**Consequences:** Strategy tagging would be added back only at the portfolio ingestion boundary, as a `StrategyRun(strategy_id, result)` wrapper; neither that boundary nor that type is built. Multi-strategy composition would have to wrap saved results at load. Nothing upstream of that point can scope by strategy.

**Enforced by:** a test fails if this breaks: `tests/test_signal.py::TestBaseSignal::test_identity_is_the_instance` asserts `set(vars(signal)) == {"_calendar"}`.

**Source:** ARCHITECTURE.md#signal-abstract-and-example

<a id="d-013-cost-derives-from-the-execution-log"></a>
## D-013 Cost derives from the execution log

**Status:** ACTIVE — **Since:** 2026-10-30.

**Decision:** Transaction cost is derived after the run, from the execution log plus `OrderMapping`. `StrategyStructure` stores sizes, entry prices and `entry_date`, and it holds no cost marker.

**Rejected:** Per-structure cost markers written at each lifecycle event, through `event_log`, `cost_exposures` and `write_cost_exposures`. They lost because the execution log already carries every fill, so a second surface could disagree with it. It did.

**Consequences:** A structure cannot be costed without the log and the mapping.

**Enforced by:** nothing in the code does this: `grep -rn
"event_log\|cost_exposures\|write_cost_exposures" backtester/`
returns 0.
`tests/test_cost_model.py::TestCostModel::test_costs_are_keyed_by_structure_not_leg`
pins the keying.

**Source:** ARCHITECTURE.md#strategy-structure-atomic-leg-grouping

<a id="d-014-vintage-boundary"></a>
## D-014 Vintage boundary

**Status:** ACTIVE — **Since:** 2026-11-16.

**Decision:** The decision side reads only data at `<= T-1`, plus facts that are known in advance. Execution owns `T`. Conversion may know `trade_date = T` for calendar and settlement arithmetic, but it may not read any market data for T.

**Rejected:** Letting conversion reuse `trade_date = T` as its data vintage. That lost because a decision-vintage read would then hide behind the calendar anchor. A point-in-time read at conversion has to carry an explicit `as_of` of T-1.

**Consequences:** Any new data read on the conversion side must declare `as_of`. A bare `ctx.date` read at conversion is a violation, not an optimization.

**Enforced by:** a test fails if this breaks: `tests/test_data_view.py::TestCutoffEnforcement` (`test_get_price_raises_beyond_the_cutoff`).

**Source:** ARCHITECTURE.md#important-conventions

<a id="d-015-backend-is-raw-datafeed-is-calendar-clean"></a>
## D-015 Backend is raw; DataFeed is calendar-clean

**Status:** ACTIVE — **Since:** 2026-11-16.

**Decision:** The backend returns stored rows verbatim. `DataFeed` masks each series against its data calendar and reindexes it to calendar-valid days.

**Rejected:** A calendar-aware backend. That lost because every future backend would have to reimplement masking and reindexing, and a SQL backend would then be free to fork the calendar semantics. This decision also retires the earlier "backend is calendar-aware" reading.

**Consequences:** `CsvBackend`, and any future `SqlBackend`, stay dumb storage adapters. A calendar bug is fixed in exactly one place.

**Enforced by:** a test fails if this breaks: `tests/test_data_feed.py::TestCalendarMasking::test_backend_is_raw_feed_is_clean`.

**Source:** ARCHITECTURE.md#the-datafeed-abstraction

<a id="d-016-conversion-is-magnitude-based-commit-applies-per-leg-fills"></a>
## D-016 Conversion is magnitude-based; commit applies per-leg fills

**Status:** ACTIVE — **Since:** 2026-11-18.

**Decision:** Conversion expresses a modification as a positive magnitude `q` on the anchor leg. It then scales every other leg by `|leg.size| x q / |anchor|`. Commit applies each fill's own signed size, per leg.

**Rejected:** Fraction-based conversion, or target-quantity conversion that recomputed a position from the action. That lost because a fraction cannot express a partial unwind that the fills have already decided, and because a summed fill hides what was actually executed.

**Consequences:** A full close is exact: each leg closes its own size, and no fraction or spec quantity enters the book path.

**Enforced by:** a test fails if this breaks: `tests/test_order_conversion.py::TestDeltaConversion`.

**Source:** ARCHITECTURE.md#order-pipeline-synthesis-and-conversion

<a id="d-017-id-ownership"></a>
## D-017 Id ownership

**Status:** ACTIVE — **Since:** 2026-11-20.

**Decision:** An id lives on the object it names, never in a parallel array. A log entry either embeds its subject or is that type. A new field on an existing schema goes last.

**Rejected:** Parallel id arrays, including `ActionGroupRecord.action_ids` stored as data. They lost because a derived view cannot drift from its actions, while a stored array can.

**Consequences:** Leaves carry no id of their own, so `OrderLeg` and `LegSpec` are addressed by position. Positional construction of `Action` keeps its meaning only because `action_id` is last.

**Enforced by:** a test fails if this breaks: `tests/test_actions.py::TestActionGroupRecord::test_action_ids_are_read_only`.

**Source:** ARCHITECTURE.md#objects-and-ownership

<a id="d-018-the-log-records-events-the-trade-objects-record-position"></a>
## D-018 The log records events; the trade objects record position

**Status:** ACTIVE — **Since:** 2026-11-21.

**Decision:** Two records do two jobs. The action log holds events: what was asked, in what order, and what came of it. The `Trade` objects in `trade_history` hold position: what is held, at what entry price, since when, and when it closed. Neither record substitutes for the other, and there is no third store.

**Rejected:** A per-trade table that accumulates one trade's events under its own key. It loses because it is the log's facts copied and re-keyed. The ordering, the supersessions and the blocks are all in the log already, and the copy can drift from it.

**Consequences:** "What happened on day 3" is a log question. "What do I hold, and since when" is a `Trade` question. Reading `entry_date` or `exit_date` off a live trade is a state read, and not a second event record.

**Enforced by:** nothing in the code does this: `grep -rn "TradeRecord" backtester/ tests/` returns 0.

**Source:** ARCHITECTURE.md#actiongrouplog

<a id="d-019-class_ticker-and-ticker-are-distinct-typed-identifiers"></a>
## D-019 class_ticker and ticker are distinct typed identifiers

**Status:** ACTIVE — **Since:** 2026-11-23.

**Decision:** `ClassTicker` is the reference-data key, the tradable product. `Ticker` is one instrument's symbol. Both are frozen, orderable dataclasses around a single value, and neither is a `str`.

**Rejected:** A `str` subclass or a `NewType`. Both lost because either would let a ticker be passed where a class key is expected, and equality with a plain string would silently succeed.

**Consequences:** Equality with a plain string is deliberately false. Every data-cell site must read `.value`. Reference-data signatures take the typed form.

**Enforced by:** a test fails if this breaks: `tests/test_identifiers.py`, which covers seven properties.

**Source:** ARCHITECTURE.md#contract-and-legstate

<a id="d-020-no-module-imports-upward-at-runtime"></a>
## D-020 No module imports upward at runtime

**Status:** ACTIVE — **Since:** 2026-11-30.

**Decision:** Every module belongs to one of six layers: `market`, `book`, `pipeline`, `signals`, `engine` and `analysis`, except the package facade `backtester/__init__.py`, which has no rank. A module may import only from its own layer or from a layer below it. No runtime import points upward, and no internal module imports the facade. A module that needs a name from a layer above it takes the value as an argument instead.

**Rejected:** No enforced import direction at all, relying on review. An allow-list of permitted upward edges. Both lose because a list can be widened silently, while the test carries none and fails on an edge. And keeping the one pinned edge, in which the pricer read the leg-key vocabulary from the action schema so it could subtract keys out of `params`: that lost because the subtraction only ever removed the seven identity keys the converter had just written there, and a reserved key never arrived, since `ContractSpec` refuses one at construction.

**Consequences:** Relocating a module changes its rank, and that can create a violation. The two leg-key constants, `CONTRACT_SPEC_KEYS` and `LEG_DICT_INFRA_KEYS`, stay in `pipeline/actions.py`, so `market` imports nothing from the schema and the edge is gone rather than allow-listed. The seven names are nevertheless restated in `LegInput`, because the pricer's input type must live below the pricer and cannot inherit from a type above it; that duplication is D-022's, and D-022 pins it with a test. Type-only imports remain invisible to the test by design.

**Enforced by:** a test fails if this breaks: `tests/test_architecture.py::test_layers_are_a_permission_order` asserts the permission order, an empty upward set, and that no internal module imports the facade.

**Source:** ARCHITECTURE.md#layers

<a id="d-021-human-facing-output-is-a-valid-reason-for-a-field"></a>
## D-021 Human-facing output is a valid reason for a field

**Status:** ACTIVE — **Since:** 2026-12-07.

**Decision:** A field or a record may exist because a human reads it, for post-run analysis or for building a signal, even when no production code path consumes it. "No code reads it" does not on its own justify deleting a field. One instance: leg-level tags, `LegSpec.tags` and `LegState.tags`, are kept.

**Rejected:** Dropping every field whose only reader is a human. That would strip leg-level tags and every prospective inspection surface from the output, on the false premise that unused by code means unused.

**Consequences:** A field is removed only by showing that no report, no signal and no human-facing workflow depends on it. `LegState.tags` stays part of the read model. The order path still carries no tags, because `OrderLeg` has none.

**Enforced by:** nothing checks this. It is an owner ruling dated 2026-12-07. `LegSpec.tags` and `LegState.tags` exist, and `OrderLeg` carries none.

**Source:** owner ruling 2026-12-07

<a id="d-022-pricers-take-a-leginput-never-the-spec"></a>
## D-022 Pricers take a LegInput, never the spec

**Status:** ACTIVE — **Since:** 2026-12-11.

**Decision:** A pricer receives a `LegInput`: the seven identity fields, stamped from reference data, plus the spec's terms. Conversion builds it, and the pricer builds the `Contract` from it. The type lives in `market`, so a pricer never imports the action schema to describe its own arguments.

**Rejected:** passing the `ContractSpec` itself, which would make `market` import the whole action schema — `Action`, `ActionGroup`, `Side`, `LegSpec`, `TradeSpec` — and let the pricer resolve intent at conversion. Passing a partial `Contract` instead, which loses because a `Contract` may never carry `tenor`, `delta` or `option_type`, and the input legitimately does. And passing one flat dict, which loses because the callee must then re-derive which keys are identity, which are plumbing and which are terms — that derivation was the only reason for the upward import this replaces.

**Consequences:** four declarations of the same seven names — the spec's hint fields, `CONTRACT_SPEC_KEYS`, `LegInput`, and `Contract`. The last two are pinned equal by a test, so a field added to one without the other fails rather than defaulting. Identity and terms cannot be confused at the call site, and "intent stays out of `Contract`" is visible in the signature instead of left to a paragraph.

**Enforced by:** a test fails if this breaks: `tests/test_pricers.py::TestLegInputShape` pins the two field sets equal, and `tests/test_order_conversion.py::TestLegInput` pins the converter's split.

**Source:** ARCHITECTURE.md#contract-and-legstate

<a id="d-023-holiday-dates-are-read-by-their-own-method-not-as-a-dataset"></a>
## D-023 Holiday dates are read by their own method, not as a dataset

**Status:** ACTIVE — **Since:** 2026-09-21 (recorded 2026-12-13).

**Decision:** `get_holiday_dates(code)` is a method on the data contract. It returns the calendar's holiday set as an immutable `frozenset[str]` of `YYYY-MM-DD` dates.

**Rejected:** Reading holidays as a dataset through `get_series`. The `ticker` argument would then name an instrument in one dataset and a calendar code in another, and the call would return a `pd.Series` either way. The signature would no longer say whether the result is a `frozenset` of dates or a `pd.Series`.

**Consequences:** The holiday read returns a set; the three price reads return a price, a series or a pair. A caller always knows which, because each has its own method.

**Enforced by:** `tests/test_data_feed.py` asserts the return is a `frozenset`; no `dataset="holidays"` call exists in `backtester/` or `tests/`.

**Source:** ARCHITECTURE.md#the-datafeed-abstraction

<a id="d-024-the-latest-observation-is-read-from-the-raw-rows-it-does-not-build-the-dense-series"></a>
## D-024 The latest observation is read from the raw rows; it does not build the dense series

**Status:** ACTIVE — **Since:** 2026-11-16 (recorded 2026-12-13).

**Decision:** `get_latest_observation(dataset, cutoff, ticker)` returns `(price, date)`: the most recent real observation at or before the cutoff. It finds that by walking the raw rows backwards, applying the same calendar masking as `get_series`. `DataView.reference_price`, `DataView.reference_price_date` and `DataView.get_price(as_of=None)` read through it. `get_series` stays the dense read, for windows.

**Rejected:** Taking the last row of a dense series. Answering one observation that way builds the whole series, a `pd.date_range` and a `reindex`, to read one row. It also raises on duplicate dates, where the walk returns the later row.

**Consequences:** The latest observation and the dense series read the same rows two ways, and they disagree on duplicate dates. That difference is deliberate.

**Enforced by:** a test fails if this breaks: `tests/test_data_feed.py::TestLatestObservation::test_matches_the_dense_form` holds the walk to the dense form across four tickers and seven cutoffs. `tests/test_data_feed.py::TestLatestObservation::test_never_builds_the_dense_series` fails if a `pd.date_range` is built. The duplicate-date rule has no test.

**Source:** ARCHITECTURE.md#the-datafeed-abstraction

<a id="d-025-missing-reference-data-raises-missing-market-data-degrades"></a>
## D-025 Missing reference data raises; missing market data degrades

**Status:** ACTIVE — **Since:** 2026-11-03 (recorded 2026-12-13).

**Decision:** Two kinds of miss, and they fail differently. Missing reference data raises `FileNotFoundError`: an unknown calendar code, a ticker with no series row, and a `ClassTicker` with no instrument row. Missing market data never raises. `get_value` returns `None`. `get_series` returns an empty series when the file is absent, and otherwise covers every valid day in the window with `NaN` where a day has no observation. `get_latest_observation` returns the most recent observation it can find, or `(None, None)` when there is none.

**Rejected:** Degrading every miss alike. A typo in a calendar code would then produce an empty holiday set, so every weekday would look tradable, and a missing reference row would come back as an empty series. Neither would stop the run.

**Consequences:** A configuration error stops the run at the read. A data gap reaches the leg as `NaN` and shows up in the P&L (D-003).

**Enforced by:** a test fails if this breaks: `tests/test_data_feed.py::TestDataFeedHolidays::test_unknown_code_raises_rather_than_returning_empty` pins the raise for an unknown calendar code. `tests/test_data_feed.py::TestDataFeed::test_unmapped_ticker_raises` pins the raise for an unmapped ticker. `tests/test_data_feed.py::TestCalendarMasking::test_zero_byte_csv_degrades` and `tests/test_data_feed.py::TestLatestObservation::test_full_outage_returns_none_none` pin the degrade.

**Source:** ARCHITECTURE.md#the-datafeed-abstraction

<a id="d-026-a-cost-calculator-takes-whatever-it-needs-the-framework-hands-it-nothing"></a>
## D-026 A cost calculator takes whatever it needs; the framework hands it nothing

**Status:** ACTIVE — **Since:** 2026-12-13.

**Decision:** A cost calculator turns one order's fills into a fee. The framework fixes one method, `compute_cost`, and says nothing about how the calculator is built. Each calculator is constructed by whoever assembles the run, with whatever it needs to work out its fee: a basis-point rate for a fee on traded notional, a pricer for a fee on vega or dv01, a volume source for a fee that depends on volume. The framework never builds a calculator, and never passes it a shared bundle of dependencies.

**Rejected:** Giving every calculator the same context object — the pricer, the feed, and so on. That only means something if the framework builds the calculators, which would need a registry and a factory the way reports have one; and it would decide on every calculator's behalf what it is allowed to see. Building that before a calculator needs it is speculative.

**Consequences:** Nothing checks that the pricer a calculator holds is the one configured for its asset class and instrument. A wrong one changes fees quietly rather than P&L, and the caller wires both in the same place, so the risk is accepted rather than removed.

**Enforced by:** nothing checks this. `BaseCostCalculator` declares no `__init__`, which is what leaves the choice open.

**Source:** ARCHITECTURE.md#costmodel

<a id="d-027-strategy-validation-is-a-separate-top-level-package-behind-the-facade"></a>
## D-027 Strategy validation is a separate top-level package behind the facade

**Status:** ACTIVE — **Since:** 2026-12-29.

**Decision:** Strategy validation lives in its own top-level package, `strategy_validation/`, beside `backtester/` in the same distribution and with no layer rank. Its only import from `backtester` is the facade, taken by name: `from backtester import name`, where `name` is listed in `backtester.__all__`. A plain `import backtester` is not allowed, because an attribute path from it could reach a module the facade does not export. It imports no module under `backtester/`, and no `backtester` module imports it at runtime. A name validation needs that the facade does not export is added to `__all__`, never imported deep.

**Rejected:** A layer inside `backtester/`, which would put research-workflow code under the six-layer permission order for no gain. A separate distribution, which splits one release history and one decision ledger across two distributions. Letting the new package import internal modules, which would make every internal module a promise.

**Consequences:** The package ships in the same wheel and shares the same dependency list. Its tests mirror the package tree under `tests/strategy_validation/`, and pytest runs with `--import-mode=importlib` and `pythonpath = ["tests"]` so a test basename may repeat across the two package trees. Entries written before this one cite files as `tests/test_*.py`; those files now live under `tests/backtester/`.

**Enforced by:** a test fails if this breaks: `tests/strategy_validation/test_architecture.py` scans the runtime imports of `strategy_validation/` and fails on any import other than the standard library, `numpy`, `pandas`, `openpyxl`, the package itself, and `from backtester import name` with `name` in `backtester.__all__`; a plain `import backtester` and an import of any module under `backtester/` both fail, and so does any `backtester/` module importing `strategy_validation`. Dynamic imports are outside the static scan, as for D-020.

**Source:** ARCHITECTURE.md#layers
