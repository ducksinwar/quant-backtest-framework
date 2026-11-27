# Phase 2 Work Log — Task 5, Part 3: review and clean up

This document continues from `worklog_phase2_task5_2.md` (archived).

## Table of Contents

- [2026-11-16 – Worklog split (Phase 2 → Task 1-4 + Task 5.1 + Task 5.2)](#2026-11-16--worklog-split-phase-2--task-1-4--task-51--task-52)
- [2026-11-16 – Worklog restructuring](#2026-11-16--worklog-restructuring)
- [2026-11-16 – Boundary correction: raw backend, calendar-clean DataFeed](#2026-11-16--boundary-correction-raw-backend-calendar-clean-datafeed)
- [2026-11-16 – Reference observation without a dense series](#2026-11-16--reference-observation-without-a-dense-series)
- [2026-11-16 – Conversion anchors `resolve_instrument` to the trade date (T)](#2026-11-16--conversion-anchors-resolve_instrument-to-the-trade-date-t)
- [2026-11-16 – Plan restructuring: Phase 2 Task 5 rewrite, Task 6 placeholder, Phase 3 plan](#2026-11-16--plan-restructuring-phase-2-task-5-rewrite-task-6-placeholder-phase-3-plan)
- [2026-11-16 – Re-homing the five orphaned review findings](#2026-11-16--re-homing-the-five-orphaned-review-findings)
- [2026-11-18 – Conversion is magnitude-based; commit applies per-leg fills](#2026-11-18--conversion-is-magnitude-based-commit-applies-per-leg-fills)
- [2026-11-19 – Synthesis stage split out of `OrderAssembly`](#2026-11-19--synthesis-stage-split-out-of-orderassembly)
- [2026-11-19 – `OrderAssembly` deleted; module renamed to `order_conversion.py`](#2026-11-19--orderassembly-deleted-module-renamed-to-orderconversionpy)
- [2026-11-20 – One id convention, embedded subject, one execution type](#2026-11-20--one-id-convention-embedded-subject-one-execution-type)
- [2026-11-21 – `_probe` returns fills or `None`](#2026-11-21--_probe-returns-fills-or-none)
- [2026-11-21 – Snapshot completeness: lifecycle fields and three-level tag bags](#2026-11-21--snapshot-completeness-lifecycle-fields-and-three-level-tag-bags)
- [2026-11-21 – `TradeRecord` deleted; the action log is the only history surface](#2026-11-21--traderecord-deleted-the-action-log-is-the-only-history-surface)
- [2026-11-22 – `find_holding` replaced by `holdings`; the signal states its own premise](#2026-11-22--find_holding-replaced-by-holdings-the-signal-states-its-own-premise)
- [2026-11-22 – `PortfolioState` folded into `PositionBook`; one read-model module](#2026-11-22--portfoliostate-folded-into-positionbook-one-read-model-module)
- [2026-11-23 – `class_ticker` vs `ticker`: typed identifiers](#2026-11-23--class_ticker-vs-ticker-typed-identifiers)
- [2026-11-24 – Fill prices travel with their deltas; the commit preflight goes](#2026-11-24--fill-prices-travel-with-their-deltas-the-commit-preflight-goes)
- [2026-11-27 – Dataset unit and missing-data mode names](#2026-11-27--dataset-unit-and-missing-data-mode-names)
- [2026-11-27 – `SMACrossoverSignal` sets no advisory contract hints](#2026-11-27--smacrossover-signal-sets-no-advisory-contract-hints)
- [2026-11-28 – FX gaps carry the last rate; one mask, computed once](#2026-11-28--fx-gaps-carry-the-last-rate-one-mask-computed-once)

---

## 2026-11-16 – Worklog split (Phase 2 → Task 1-4 + Task 5.1 + Task 5.2)

### Prompt
The original `docs/worklog_phase2.md` grew to nearly 6,000 lines. This size caused significant friction for human readability and consumed massive context windows when fed to AI agents. We needed to split the document into three logical eras: Phase 2 Foundation (Tasks 1-4), Task 5 Core Build, and Task 5 Review/Cleanup.

### Changes applied
- Deleted `docs/worklog_phase2.md` (5,969 lines).
- Created `docs/archive/worklog_phase2_task1-4.md` (2,642 lines): Covers the Summary refactor, FX conversion, and initial CalendarProvider. Appended navigation to point to Task 5.
- Created `docs/archive/worklog_phase2_task5_1.md` (1,243 lines): Covers Task 5a (Intent), 5b (Execution Seam), and the Intent re-work. Appended navigation pointing to Task 5.2.
- Created `docs/worklog_phase2_task5_2.md` (2,137 lines): Covers Phase A/B/C, the read-only audit, and bug fixes (B1/B2).
- Rebuilt the Table of Contents for each new file to provide complete, localized navigation.
- Verified all TOC anchors resolve correctly.
- Verified byte-identical CRLF preservation for the moved bodies.
- Confirmed no tracked files referenced the old `worklog_phase2.md` filename.

### Test impact
None. Docs-only change. `pytest` remained green at 629 passed.

## 2026-11-16 – Worklog restructuring

### Prompt
The previous worklog split resulted in an active file (`task5_2`) that was too large (2,137 lines) while still having significant Task 5 cleanup remaining (DataFeed refactor, doc-sync, manual review fixes). This task archives `task5_2` and creates this new active file (`task5_3`) to provide ample room for the remaining logs.

### Changes applied
- Moved `docs/worklog_phase2_task5_2.md` to `docs/archive/`.
- Created `docs/worklog_phase2_task5_3.md` (this file).
- Updated navigation links in the archived files to point here.

### Test impact
None. Docs-only change.

## 2026-11-16 – Boundary correction: raw backend, calendar-clean DataFeed

### Prompt
The calendar refactor had made `CsvBackend` calendar-aware, violating the §8.1 backend abstraction: a future `SqlBackend` would have to duplicate masking and reindexing. This task moves that orchestration up to `DataFeed` and reduces `CsvBackend` to a dumb storage adapter.

### What changed
- **`backtester/data/csv_backend.py`** — removed the `calendar_provider` import (`ALL_CODE`, `is_valid_calendar_day`). Renamed `_load_csv` → `_load_raw_csv` and `_price_cache` → `_raw_series_cache`. Added `get_raw_series(dataset, ticker)` (guards on `dataset != "eod_prices"` / `ticker is None`, then returns the raw series). Deleted `get_value`, `get_series` and `_is_calendar_valid`. `get_holiday_dates`, `get_series_calendar`, `get_instrument_metadata`, `_load_holidays`, `_load_instruments` and `_load_series_meta` are unchanged. Imports are now `os`, `warnings`, `pandas` only.
- **`backtester/data/data_feed.py`** — added `pandas`, `ALL_CODE`, `is_valid_calendar_day`. `get_value` and `get_series` now own the clean contract: guards, `get_series_calendar` (fail loud on an unmapped ticker), calendar check / day generation (`"all"` short-circuits before the holiday lookup), `get_raw_series`, then `None`/`float` or `raw.reindex(valid_days)`. One-sided bounds still anchor to `raw.index[0]` / `[-1]`. The three metadata delegations are unchanged.
- **`backtester/data_view.py`** — docstrings and the one inline comment now attribute masking to the `DataFeed` instead of the backend (no behavioural change).
- **`examples/sma_crossover_example.py`** — comment now says the `DataFeed` applies the masked series (no behavioural change).
- **Tests** — `tests/test_csv_backend.py` retargets every read to `get_raw_series` and asserts raw, unmasked rows (`TestCalendarMasking` deleted). `tests/test_data_feed.py` gains the masking/reindexing suite (holiday masking in `get_value`; exclusion + dense `NaN` reindex in `get_series`; `"all"`; `WEEKDAY`; unmapped-ticker ordering; one-sided bounds; empty/zero-byte CSVs; an explicit backend-raw/feed-clean contrast; `"all"` short-circuit before holiday lookup). `tests/test_calendar_provider.py::StubBackend` now implements `get_raw_series`, and the old `CsvBackend._is_calendar_valid` short-circuit test moved to `DataFeed`. `_MockFeed` (`test_fx_rate_provider.py`) and `_StubFeed` (`test_order_assembly.py`) emulate the **DataFeed** contract and keep their clean signatures; the `MagicMock` feeds in `test_signal.py`, `test_data_view.py` and `test_backtester.py` are unchanged. Stale "backend masks" comments in `test_data_view.py` / `test_backtester.py` were reworded.
- **`design_notes.md`** — §3.4 (missing-data line, holiday-masking bullets), §3.5 (data-calendar ownership, shared primitive, placeholder note), §3.7 (two `DataView` bullets) and §8.1 (code block, backend protocol, masking bullet) now state: "Backend is raw; `DataFeed` is calendar-clean."

### Test impact
`629 → 633 passed, 2 warnings` (net +4). Per-file:
- `tests/test_csv_backend.py`: 40 → 30 (−10): `TestCalendarMasking` (9) moved to `test_data_feed.py`; the old `get_value`/`get_series` tests (10) collapsed into 10 raw `get_raw_series` tests; one extra raw-holiday-row test added.
- `tests/test_data_feed.py`: 11 → 25 (+14): the 9-test masking suite moved here (plus 3 new: backend-raw/feed-clean contrast, `"all"` short-circuit, `ALL_CODE` constant) and `TestDataFeed` gained `get_series(ticker=None)` and unmapped-ticker coverage.
- `tests/test_calendar_provider.py`: 101 → 101 (0): `StubBackend` switched to `get_raw_series`; `test_backend_all_short_circuits_before_helper` became `test_feed_all_short_circuits_before_helper`.
The two warnings are the pre-existing execution "data not available" warnings.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  python -m pytest -q        629 -> 633 passed, 2 warnings
Gate 3  csv_backend.py greps (call sites use \bget_value\( / \bget_series\()
        _load_csv 0 | _price_cache 0 | _is_calendar_valid 0
        pd.date_range 0 | ALL_CODE 0 | is_valid_calendar_day 0
        get_value( 0 | get_series( 0 | calendar_provider import 0
        data_feed.py: pd.date_range, reindex, ALL_CODE, is_valid_calendar_day,
          get_raw_series, get_series_calendar, get_holiday_dates all present
        repo-wide _load_csv/_price_cache/_is_calendar_valid: 0 source hits
```
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/mask_pre`, `mask_post`); repo `results/` not
written.

## 2026-11-16 – Reference observation without a dense series

### Prompt
`DataView` resolved `reference_price` / `reference_price_date` by asking
`DataFeed.get_series(None, cutoff)` for the whole history, reindexing thousands
of calendar days, only to `dropna()` and keep the last row.  Add a point lookup
that walks the raw rows backwards.

### What changed
- **`backtester/data/data_feed.py`** — new `get_latest_observation(dataset,
  cutoff, ticker, **params)`: guards, `get_series_calendar` (fail loud on an
  unmapped ticker), `get_raw_series(dataset, ticker, **params)`, sort only when
  the index is not monotonic, `searchsorted(cutoff, side="right")`, then a
  backward walk skipping calendar-invalid days (`"all"` short-circuits before
  the holiday lookup) and `NaN`.  Returns `(float, "YYYY-MM-DD")` or
  `(None, None)`.  `get_holiday_dates`' docstring now lists the new method.
- **`backtester/data_view.py`** — `_latest_observation` (shared by
  `reference_price`, `reference_price_date` and `get_price(as_of=None)`) now
  delegates to the new feed method; docstrings updated.  The helper is named
  `_latest_observation`, not `_reference_observation`: it was renamed in the
  previous task and this change lands on the current name.
- **Tests** — `make_view` in `test_signal.py` (cutoff-aware `latest` side
  effect) and `TestTrailingGap` in `test_data_view.py` (now a real `DataFeed`
  fixture) provide real `get_latest_observation` implementations;
  `test_data_feed.py` gains `TestLatestObservation` (dense-form parity across 4
  tickers × 7 cutoffs, trailing NaN, holiday row, `"all"` weekend, outage,
  pre-history cutoff, inclusivity, unmapped ticker, never-builds-a-date-range);
  `test_data_view.py` gains a delegation test;
  `test_all_short_circuits_before_holiday_lookup` covers the new method too.
- **Docs** — `design_notes.md` §3.7 and §8.1 state that the sizing path uses
  the backward raw walk, not a dense series.

### Notes
- `DataView.get_series` (alpha lookback) still generates a dense series; this
  change optimizes the point-lookup path only.
- Duplicate dates: unlike the `reindex` path, the walk silently takes the later
  row; documented in `get_latest_observation`'s docstring (no fixture produces
  that case today, so no test).

### Test impact
`633 -> 644 passed, 2 warnings` (net +11: +10 `TestLatestObservation`, +1
delegation).  The two warnings are the pre-existing execution "data not
available" warnings.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  python -m pytest -q        633 -> 644 passed, 2 warnings
Gate 3  data_view.py: _latest_observation -> get_latest_observation only;
          get_series remains only in the public window reader and its docstrings
        data_feed.py: def get_latest_observation present; **params threaded to
          get_raw_series
        tests: 0 bare MagicMock stubs — test_signal's latest() computes from the
          price series (cutoff-sliced); test_data_view returns a concrete tuple;
          TestTrailingGap uses a real DataFeed
        pd.date_range patched to raise inside test_never_builds_the_dense_series
```
Extra validation (not a committed test): 54 real-`market_data` parity cases
(9 tickers × 6 cutoffs from 2000 to 2024) matched
`get_series(None, cutoff).dropna()`'s last `(value, date)` exactly.

No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/obs_pre_clean`, `obs_post_clean`); repo
`results/` not written.

2026-11-16 – Calendar predicate extraction: `_is_base_week_and_not_holiday` is now the only `weekday()` site in `backtester/calendar_provider.py` — `is_valid_calendar_day`, `next_valid_day`, `prev_valid_day` and `_is_business_day` (via the new `_NO_HOLIDAYS` empty set) all delegate to it; pure refactor, `"all"` short-circuits and fail-loud ordering untouched, 644 passed, Method A SMA SHA `da142838…` unchanged.

2026-11-16 – Legacy rejection-terminology scrub: `backtester/order_assembly.py` module docstring, `build_order_groups` docstring and the removed-ActionGroup `ValueError` now say assembly does not drop groups and fails loud (`ValueError`) on invalid transformations, replacing the stale "rejection is exclusively conversion-stage" claim; strings only, 644 passed, Method A SMA SHA `da142838…` unchanged.

2026-11-16 – Final rejection-vocabulary scrub complete: `order_assembly.py` now says rule-emitted groups are *refused* (module docstring + the stamping-stage `ValueError`), and `design_notes.md`'s reserved-synthesis-paths and atomicity passages replace "never rejects or drops" with "does not drop groups, and fails loud (ValueError) on any invalid transformation" — zero `reject` left in `backtester/order_assembly.py`; strings only, 644 passed, Method A SMA SHA `da142838…` unchanged.


## 2026-11-16 – Conversion anchors `resolve_instrument` to the trade date (T)

### Prompt
`_resolution_date` was a legacy artifact: it passed the T-1 snapshot's date to
`resolve_instrument`, with an inconsistent fallback to the loop day on day 1.
A relative tenor must anchor to the **trade date**, so a `1M` forward matures a
month from T, not from the T-1 book mark.  The helper is removed, conversion
passes `ctx.date`, and the parameter is renamed `trade_date` so the anchor
cannot be mistaken for a decision vintage.

### What changed
- **`backtester/pricers/base_pricer.py`** — `resolve_instrument(leg_dict,
  trade_date)` (was `date`), with a docstring stating that `trade_date` is T and
  a calendar anchor only; a pricer that needs T-1 reference data (PIT) takes an
  explicit `as_of`.
- **`backtester/pricers/equity_pricer.py`** — signature renamed; logic untouched
  (the equity pricer still ignores the argument).
- **`backtester/order_assembly.py`** — `_resolution_date` deleted, including the
  day-1 fallback; `_new_order_leg` calls
  `resolve_instrument(enriched, trade_date=ctx.date)` **by keyword**, so a pricer
  left on the old signature fails with `TypeError` instead of silently shifting
  the anchor.  The module docstring's *Resolved identity* paragraph restates the
  anchor and the `as_of` rule.
- **`tests/test_order_assembly.py`** — new `_RecordingPricer` and
  `TestResolveInstrumentAnchor`: day 1 (`PositionBook()`, empty) and day N
  (populated book dated 2024-01-05, `ctx.date` 2024-01-08) must both record
  `["2024-01-08"]`.  `_Config` grew an optional `pricer=` argument.
- **Test stubs** — 7 `resolve_instrument` signatures renamed to `trade_date`
  (`test_backtester.py` x4, `test_execution.py` x2, `test_order_assembly.py`).
  No test referenced `_resolution_date`, so no assertion was rewritten.
- **`design_notes.md`** — §3.1 gains a *Ticker selection is upstream* paragraph;
  §3.6 documents `trade_date` and the calendar-anchor / `as_of` split; §3.8 and
  §3.9 state that conversion passes `trade_date=T` (the T-1 fallback note is
  gone); §7 rewrites the vintage rule (conversion *may know* T for calendar
  arithmetic, *may not read* T-live market data) and drops the stale "the order
  side does no `resolve_instrument`" clause; §7's *Instrument resolution* bullet
  now says conversion resolves and `complete_contract` fills T-live terms.

### Notes
- **§3.1 was not a contradiction.**  The quoted identity line — *"ticker is the
  exchange symbol (root at emission, resolved at conversion)"* — does not exist
  in `design_notes.md`: `grep "exchange symbol"` and
  `git log -S"root at emission"` both return nothing.  The upstream-selection
  statement was therefore **added** to the *Intent vs resolved identity*
  paragraph rather than substituted for a sentence that was never written.
- **Negative control.**  Restoring the old T-1 behaviour in an out-of-tree copy
  makes the day-N case fail with `['2024-01-05'] != ['2024-01-08']`; the day-1
  case passes either way (the legacy fallback was already `ctx.date`).  The pin
  is on the day-N path, which is exactly where the helper differed.

### Test impact
`644 -> 646 passed, 2 warnings` (net +2: the two `TestResolveInstrumentAnchor`
cases).  The two warnings are the pre-existing execution "data not available"
warnings.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  python -m pytest -q        644 -> 646 passed, 2 warnings
Gate 3  grep "_resolution_date" -> 0 hits (repo-wide, run before this entry)
        resolve_instrument signatures use `trade_date` (2 sources, 7 test stubs)
        TestResolveInstrumentAnchor present (2 cases, recording stub pricer)
```

No `git commit`, no push.  Gate 1 ran out-of-tree
(`%TEMP%/opencode/rsn_tree_pre`, `rsn_tree_post`); the negative control ran in
`%TEMP%/opencode/rsn_negctl2`.

## 2026-11-16 – Plan restructuring: Phase 2 Task 5 rewrite, Task 6 placeholder, Phase 3 plan

### Prompt
`docs/phase2_plan.md` had drifted from the code.  Its Task 5 entry still
described the three-step action-group delivery, while the as-built pipeline is
the full engine rewrite (`Signal → ActionGroup → OrderAssembly →
OrderGroup → ExecutionGroupLog → Book`).  The validation pipeline
(formerly Phase 2B) is disjoint from the backtester core and needed its own
plan document, and the remaining release polish had no plan entry at all.

### What changed
- **`docs/phase2_plan.md`** — Target line rewritten to drop the Phase 2B / 2C
  pointers (final wording in the follow-up below).  Task 5 replaced wholesale by
  a concise per-layer deliverable summary; the four `####` sub-sections it
  carried (gate registry, deferred registrations, explicit unwind-all form, R7
  digest reconcile) went with it.  New `### Task 6: Code Cleanup & Open Source
  Standardization` appended.  `## Phase 2B – Validation Pipeline`,
  `## Phase 2C (Future) – Risk Bridge` and `## Phase 3+ (Future)` deleted.
- **`docs/phase3_plan.md`** — new file: core validation pipeline
  (`FoldGenerator`, walk-forward runner, aggregated OOS summary), statistical
  rigor (DSR, Strategy Graveyard, randomisation tests), plus the Phase 4 risk
  bridge pointer.

### Follow-up (reviewer corrections)
- **Target line, final** — "Complete core backtester enhancements, then code
  standardization (Task 6). Validation pipeline moved to phase3_plan.md."  No
  `2B` / `2C` / `Phase 3+` string survives anywhere in the file (grep at close),
  and `**Status:**` narrowed to "Working on Phase 2 – Task 6 remaining".
- **Section renamed** — `## Phase 2A – Core Infrastructure & Abstractions` is now
  `## Phase 2 – Core Infrastructure & Abstractions`.  This also settles the Task 6
  placement objection raised in the pass-1 notes: Task 6 no longer sits under a
  heading that names only the infrastructural half of the phase.  The file's nine
  narrow-no-break-space separators (U+202F, between `Phase`/`Task` and the number)
  were normalized to ASCII spaces in the same pass, so `grep "### Task 1"` and the
  heading anchors now behave uniformly across Tasks 1-6.
- **Tasks 1-4 labelled as history** — one italic line at the head of Task 1:
  *(Note: Tasks 1-4 contain historical descriptions from the pre-Task-5
  engine.)*  The prose itself (`event_log`, `original_entry_date`, `roll`) was
  left untouched, as instructed.
- **Task 6 blockers check** — verified against the code, not against the plan:
  `pnl_calculator` is live surface (`Backtester.__init__` raises
  `NotImplementedError` when it is set, §3.12) and stays explicitly protected;
  `LegSnapshot.ticker` is a **migration**, not a removal
  (`tests/test_backtester.py:228` and `:719` read it, and `LegSnapshot.contract`
  is still `Contract | None`, so the optionality has to be tightened first).
- **A third instance of the same failure mode was found and fixed** — the
  Legacy-Artifact bullet named `blocked_by` as dead surface.  It is not:
  `ExecutionGroupReport.blocked_by` is set by `SimulatedExecution` and asserted
  in `tests/test_execution.py:196`; only the `ExecutionGroupRecord` copy
  (`execution_log.py:30`, written at `:60`) has no reader.  The bullet now scopes
  the audit ("remove only fields that are written but never read") instead of
  naming a live field.
- **Testing & hardening re-homed into Task 6** — the deleted list now sits under
  Task 6 as *Testing & Hardening*, statuses reconciled: B1/B2, whole-book unwind
  and tuple-key tests are `[x]` — all landed in the corrective task
  (`docs/archive/worklog_phase2_task5_2.md`: 5d-1a / 5d-1b for B1 and B2, the
  whole-book fan-out entries, `TestTupleKeyedDispatch`); the missing-data
  coverage gap now reads "structure-level", because `Summary`'s dataset unit is
  the structure (`summary.py:68`) and `per_leg` is only a legacy mode name; the
  two open items stay `[ ]`.
- **Annualization note moved to `docs/phase3_plan.md`** under *Core Validation
  Pipeline*, with the closing "when the validation pipeline lands" retargeted at
  Task 3 (aggregated OOS summary).  `phase3_plan.md` also gains the supersession
  line *Supersedes the former Phase 2B validation pipeline.*

### Known temporary drift
Both instances are Task 6 scope.

- **Retired section name** — `README.md:149` still says "Phase 2A (Tasks 1–4) +
  Task 5 (order pipeline) implemented".  The heading is now `## Phase 2`, so every
  "Phase 2A" mention is stale wording, not a missing plan.  (`README.md` carries
  no `phase2_plan` link and no Phase 2B reference, so nothing else there breaks.)
- **Out-of-sync task numbers in `design_notes.md` §5** — the roadmap still reads
  `**Validation pipeline (Tasks 6-8).**` (line 1872; items 4-6 are
  `FoldGenerator`, nested parameter selection and OOS aggregation) and
  `### Phase 3: Statistical rigor` (line 1877).  Both numbers now mean
  something else: Phase 2 **Task 6** is code cleanup, and Phase 3 **is** the
  validation pipeline, whose statistical rigor is Tasks 4-6.  Exact edit for the
  doc sweep: replace the "Tasks 6-8" line with a pointer to `phase3_plan.md`
  Tasks 1-3, and demote "Phase 3: Statistical rigor" to a subsection of the
  Phase 3 plan (Tasks 4-6).

`design_notes.md` and `README.md` were intentionally left untouched here; earlier
worklogs keep their historical `Phase 2B` references on purpose.

### Test impact
None.  Docs-only change — no `.py` files touched, no test count movement.

## 2026-11-16 – Re-homing the five orphaned review findings

### Prompt
Deleting the old Phase 2C / Phase 3+ sections orphaned five review findings.
Before writing them back into `design_notes.md`, each had to be re-validated
against the as-built Task 5 architecture — some may already be obsolete.

### Verdicts
| Finding | Item | Verdict | Home |
|---|---|---|---|
| 1.5 | `cost_data_gaps` reporting | still valid | §3.10 |
| 2.1 | `CostExposure` `TypedDict` | still valid | §3.13 |
| 2.5 | `MissingDataAligner` extraction | still valid | §3.10 |
| 2.4 | `LegSnapshot.risk_measures` | still valid, cause refined | §3.9 |
| — | `LegState.original_intent` | **superseded** | §3.6 (tension only) |

### Evidence
- **1.5** — `cost_model.py:60-68` has three silent `continue` paths (no
  calculator for the `(asset_class, instrument)` key, no fills, no
  `structure_id`) and `compute_cost` returns a bare `float`; `cost_data_gaps`
  has zero hits repo-wide.
- **2.1** — `compute_cost_exposure` is `dict[str, float] | None` on both
  `BasePricer` and `EquityPricer`; no `TypedDict` anywhere in `backtester/`.
- **2.5** — `summary.py:217-266`: `_adjust_for_missing_structures` is still a
  private `Summary` method (with `_group_structures_by_trade`), unchanged in
  shape; the dataset is structure-keyed (`summary.py:68`).
- **2.4** — `backtest_engine.py:375-393` still passes
  `risk_measures={}` / `component_pnls={}`.  The cause is narrower than
  "greeks are not computed": `_compute_risk_for_date(T)` (`.py:252-270`) already
  appends every requested measure to `LegState.valuation_data`, and it runs at
  `.py:193` immediately before the snapshot at `.py:195`.  Only the copy into
  `LegSnapshot` is missing.
- **original_intent** — `LegState` (`instruments.py:46-54`) has no such field,
  but §3.6 line 479 already declares intent to live on `ContractSpec` in the
  action log.  The requirement is superseded; the surviving problem is
  persistence: `BacktestResult` (`backtest_engine.py:79-87`) carries no action
  log, and `Backtester.action_group_log` is reset per run (`.py:106/117`), so a
  post-run consumer cannot resolve intent.  Also recorded: `_build_contract`
  (`base_pricer.py:18-31`) copies every non-infra key into `Contract.params`, so
  "intent stays out of `Contract`" is a per-pricer obligation, not enforcement.

### What changed
- **`design_notes.md`** — five insertions, +57 lines, no existing line edited:
  §3.10 *Cost gaps are silent today* (finding 1.5) and *Alignment
  implementation* (2.5); §3.13 a `compute_cost_exposure`-is-untyped bullet
  (2.1); §3.9 a *Snapshot gaps* bullet (2.4); §3.6 the
  `LegState.original_intent`-is-not-the-fix paragraph, which drops the old
  requirement and records the log-persistence tension instead.
- LF preserved (the file is LF, unlike `docs/`); no `.py` files touched.

### Test impact
None.  Docs-only change; `pytest` not run.

2026-11-16 – `LegSnapshot.risk_measures` is no longer hardcoded: `_build_portfolio_state` copies each measure’s latest `LegState.valuation_data` value into the snapshot (fresh dict; empty series and `NaN` omitted; `component_pnls` stays empty until §3.12’s `pnl_calculator`), so signals see risk again once options/futures land — equities still yield `{}`; 649 passed, Method A SMA SHA `da142838…` unchanged (257 / 46,189 / 39,979 / 230 / stderr empty).

## 2026-11-17 – Deleting the unreachable guard in `_validate_structure_trade`

### Prompt
`_validate_structure_trade` opened with a `structure_id is None` early return,
but both call sites are already inside a `structure_id is not None`
branch (`_action_to_orders:108` guards `_partial_add_order`, and
`_unwind_orders:235` guards itself), so the guard was unreachable.  A silent
pass inside a `_validate_*` helper is also the wrong semantic.  Narrow the
helper to take the raw ids so a missing structure fails loudly at the registry
lookup instead.

### What changed
- **`backtester/order_assembly.py` — `_validate_structure_trade`** — signature
  is now `(structure_id: str, trade_id: str | None, book: PositionBook) -> None`;
  the `action.structure_id is None` early return is gone, and the body reads
  the parameters instead of `action` / `ctx`.  `TypeError`-free at the call
  sites because both already guarantee a non-`None` structure id.  Message
  text is byte-identical on every reachable path — only the interpolation
  source changed (`action.structure_id` -> `structure_id`, `action.trade_id` ->
  `trade_id`) — so the tests that pin it still match.
- **Both call sites — `_partial_add_order` and `_unwind_orders`** — now pass
  `action.structure_id`, `action.trade_id` and `ctx.position_book`.
  Validation still runs before `_structure_state`, so the failure order is
  unchanged: an unknown structure raises "not present in the T-1 book" before
  the state lookup could raise its own error.
- **Imports** — `from typing import TYPE_CHECKING` plus a guarded
  `from backtester.position_books import PositionBook`.  The module already has
  `from __future__ import annotations` at `:44`, so the name is never needed at
  runtime: no import cycle and no startup cost.
- **Out of scope, untouched** — `_structure_state`, `_partial_add_order`,
  `_unwind_orders` bodies and the two `is not None` dispatch guards.
  `design_notes.md` needs no change: this helper is not documented there.

### Test impact
`649 -> 649 passed, 2 warnings`.  No test calls the helper directly (zero hits
for `_validate_structure_trade` in `tests/`), and the three tests that pin the
two messages assert the same strings (`test_unwind_of_an_unknown_structure`,
`test_structure_missing_from_book_fails_loud`, and the `belongs to trade`
case), so the count is unchanged by construction.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  python -m pytest -q        649 -> 649 passed, 2 warnings
Gate 3  _validate_structure_trade: 1 definition + 2 call sites, all
          (structure_id, trade_id, book); 0 (action, ctx) calls; 0 hits in tests/
        order_assembly.py: "structure_id is None" -> 0 hits;
          "structure_id is not None" -> 2 (unchanged)
        helper body references neither `action` nor `ctx`
```

No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in an
out-of-tree copy (`%TEMP%/methoda/tree`); repo `results/` not written.


## 2026-11-17 – Collapsing the structure lookup into `PositionBook.resolve_structure`

### Prompt
`_validate_structure_trade` and `_structure_state` answered the same question
against the same frozen `PositionBook`, and both callers invoked them
back-to-back.  Two walks, two failure sites, and `_structure_state`'s raise was
unreachable.  Worse, the validator's `except ValueError` swallowed
`trade_id_for_structure`'s **ambiguity** error and rewrote it as "not present in
the T-1 book" — a wrong diagnostic (latent today: structure ids are minted per
order, so no two active trades share one).  Collapse the pair into one lookup on
the book, landed standalone so it does not ride along with the `LegSnapshot`
identity migration.

### What changed
- **`backtester/position_books.py`** — new private `_structure_index()`: one
  traversal returning `structure_id -> (owner_trade_id, snapshot)`.
  `structure_to_trade` and the new `resolve_structure` both read it;
  `trade_id_for_structure` keeps its signature and reaches the index through
  `structure_to_trade`.  The module docstring names `_structure_index` as the
  single traversal **for structure-id lookups** only — `find_holding` still
  enumerates trades -> structures -> legs on its own.
- **`backtester/order_assembly.py`** — `_validate_structure_trade` and
  `_structure_state` deleted; one `_target_structure(structure_id, trade_id,
  book)` decides what a miss means for the action (absent -> "not present in
  the T-1 book", wrong owner -> "belongs to trade").  Both converter call sites
  collapsed to one call.  No `try/except ValueError` wraps a book lookup any
  more, so an ambiguous book propagates as an ambiguous book.
- **Tests** — `tests/test_actions.py::TestPositionBook` gains six cases
  (`resolve_structure` returns the owner and the *same* snapshot object;
  `None` for an absent id; ambiguity raises; a repeated id inside one trade is
  not ambiguous and returns the first snapshot; an ambiguous structure
  elsewhere still fails an unrelated clean id; the two lookups raise the same
  message string).  `tests/test_order_assembly.py::TestConverterFailLoud` gains
  three `_convert(_partial_add(...))` cases (unknown structure, another trade's
  structure, and a valid target in a book that is ambiguous elsewhere).  The
  three pinned message tests were not touched.  A `_snapshot_leg` helper was
  extracted from `_snapshot` in `test_actions.py` (identical leg construction).

### Preserved semantics
The ambiguity policy moved house, it did not change:
1. The check is **book-wide**, not target-scoped — an ambiguous structure
   anywhere fails every lookup.
2. It compares **distinct owners** — a repeated `structure_id` inside one trade
   is not ambiguous.
3. For such a repeat the **first snapshot wins**, as the old linear scan did.
4. Both registry messages are **byte-identical**; the ambiguity message was
   verified byte-identical against the pre-change tree on two traversals
   (two-trade and reversed insertion order).

### Dead-surface registration
After this change `trade_id_for_structure` has **no production caller** (its only
one lived inside the deleted validator) and `structure_to_trade` is reachable
only through it.  Both are **retained as pinned public book API**, not candidates
for deletion: `tests/test_actions.py` exercises both directly.  Recorded here so
a future dead-surface sweep does not remove them on a repo-wide grep.

### Test impact
`649 -> 658 passed, 2 warnings` (net **+9**, the nine cases above; the expected
delta).  The two warnings are the pre-existing execution "data not available"
warnings.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  python -m pytest -q        649 -> 658 passed, 2 warnings
Gate 3  _validate_structure_trade 0 | _structure_state 0
        resolve_structure: 1 def + 1 call (`_target_structure`) + 6 tests
        _target_structure: 1 def + 2 converter call sites
        _structure_index: 1 def + 2 direct callers
          (structure_to_trade, resolve_structure); trade_id_for_structure is
          indirect
        order_assembly.py: 0 try/except ValueError around a book lookup;
          0 "no active trade holds structure"
        four messages verbatim: "not present in the T-1 book" /
          "belongs to trade" (converter); "do not map to exactly one" /
          "no active trade holds structure" (book)
        structure_to_trade / trade_id_for_structure signatures unchanged
```

No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/methoda/pre`, `%TEMP%/methoda/post`); repo `results/`
not written.

## 2026-11-18 – Conversion is magnitude-based; commit applies per-leg fills

### Prompt
Three defects shared one root cause: the engine did not treat a position as a
signed book.  **(a)** A partial add or partial unwind on a short structure moved
the position the wrong way, because `add_size` scaled by a share of the *total*
and `unwind` multiplied every leg by `(1 - fraction)` regardless of sign.
**(b)** A multi-leg structure drifted from what was actually executed: commit
re-derived the leg sizes from a spec quantity or from a summed fill and a
`fraction`, not from the per-leg fills.  **(c)** Two gates —
`_gate_multi_leg` and `_gate_short` — refused the multi-leg and short paths
outright, which masked both defects on every reachable route.  Fix all three,
delete the gates, and make the structure's contract rule explicit.

**One implementation, one diff.**  No staged milestones.

### What changed
- **`backtester/order_assembly.py`** — `_delta_legs(structure, q, *, unwind)` is
  **magnitude-based**: `q` is a positive magnitude on the anchor, every leg's
  magnitude is `|size_i| * q / |anchor|`, and direction is the action crossed
  with that leg's own sign (`+` for `NEW`, `-` for `UNWIND`), so an unwind buys
  on a short and sells on a long.  The trailing `if not legs` guard and the
  `delta == 0` skip are gone; a zero-size leg now raises.  `_full_close_legs`
  emits `side = opposite(sign(size_i))`, `quantity = |size_i|` and raises on a
  zero-size leg instead of skipping it.  Both call sites pass `unwind=` as a
  keyword.  `_assert_homogeneous(legs, structure_id)` is new and is called from
  `_content_order` after the legs resolve: it builds a **set** of
  `(underlying, asset_class, instrument, currency)` and raises when it holds
  more than one shape, reporting every distinct shape.  Being set-based it
  needs no non-empty precondition (`StructureSpec.__post_init__` does not
  reject empty legs; only `Action._validate_new` does, two frames away) and it
  compares no `multiplier`.  `_gate_multi_leg` and `_gate_short` are deleted
  along with their four call sites; the module docstring's anchor paragraph is
  rewritten and a *Structure rule* paragraph is added.
- **`backtester/strategy_structure.py`** — `add_size` and `unwind` are deleted;
  `apply_deltas(deltas)` applies one executed signed delta per leg in leg
  order after validating **every** leg, so a rejected delta leaves all sizes
  and entry prices untouched.  A leg that grows re-weights its own entry price
  as `(entry*|old| + price*|delta|) / |new|` — correct for shorts without a
  sign special case; a reduction leaves it alone.  `math.isclose(delta, -old,
  rel_tol=1e-9)` turns a tolerance close into an exact `0.0`.  A delta that
  would flip a leg's sign raises (a flip is two actions in one group).
  `is_flat` is new.  `import math` added.
- **`backtester/trade.py`** — `add_to_structure` and `unwind_structure` are
  deleted; `apply_deltas(structure, date, deltas)` delegates and then removes a
  flat structure from `active_structures`, setting `exit_date` when it was the
  last.  The removal predicate is now **`is_flat`**, not a fraction.
- **`backtester/backtest_engine.py`** — `_commit_order_group` has three arms
  only: `NEW`+`TradeSpec` → `_commit_open`, `NEW`+`StructureSpec` →
  `_commit_extend`, everything else → `_commit_apply`.  `_commit_apply` reads
  each order's fills, writes the fill prices per leg, and calls
  `trade.apply_deltas(..., tuple(f.signed_size for f in fills))` — no spec
  quantity, no summed fill, no fraction.  `_commit_add`, `_commit_unwind` and
  `_target` are deleted.  `_apply_fill_prices`, `_assert_commit_preconditions`,
  `_settle_exits`, `_commit_open` and `_commit_extend` are untouched.
- **`backtester/summary.py`** — `_extract_structure_data` writes
  `"underlying": first.contract.underlying` next to `ticker` and `currency`.
- **`backtester/reports/by_underlying.py`** — groups on `d["underlying"]`
  instead of `d["ticker"]`; a group spanning currencies is **base-only**.
- **`backtester/reports/trade_summary.py`** — the `underlying` column now joins
  `{d["underlying"] for d in trade_legs}`, not the tickers.  Output-inert for
  every existing fixture (`Contract.underlying` self-heals to the ticker).
- **`backtester/actions.py`** — docstring only: the legal multi-leg shapes are
  intra-instrument (call spread, vertical spread, calendar spread, straddle) —
  FX forward and basket are removed, and a covered call / collar is stated as
  two structures; side attribution is split into creation (`LegSpec.side`) and
  modification (action type against the signed size).
- **`design_notes.md`** — §3.2 (four-field rule bullet; lifecycle list is
  `open` + `apply_deltas`), §3.3 (lifecycle merged into `apply_deltas`),
  §3.7.1 (intra-instrument shapes, `q` as a magnitude, both gates struck from
  the validation split, the `(deferred)` package-composition note added),
  §3.8 (anchor scaling and the contract rule), §3.9 (commit reads fills only;
  the fraction formula is gone), §3.10 (`by_underlying` groups on
  `contract.underlying`; spanning currencies is base-only), §3.13 (one line
  pointing at the §3.7.1 deferral next to the `(asset_class, instrument)`
  keying bullet), §3.15 (items 4-5 marked Phase-1 as-built / superseded, the
  section's own convention).
- **`docs/phase2_plan.md`** — `:71` drops "short-structure partial
  modifications" and records package-composition pricing as the deferral;
  `:83`'s `total_size == 0` gap is marked obsolete (`add_size` no longer
  exists); `:69` records multi-leg and short partial modification as completed.

### `by_underlying` currency semantics (settled policy)
An underlying that spans currencies is **base-only**.  The base dataset is
already converted per structure, so no single `fx_` column applies: under
`currency="base"` and `"both"` the group emits a base report with no `fx_`
column, the secondary local pass skips it, and under `currency="local"` it
raises.  The local `currency` label survives `_build_base_structure_data`
(`out = dict(leg)`, `dict(d)` for base-currency rows), which is what makes the
span detectable after conversion.  `dataset is leg_data` is unchanged from the
original secondary-pass detection.

### Test impact
`658 -> 700 passed, 2 warnings` (net **+42**).  Per file:
- `tests/test_order_assembly.py` 70 → 93 (+23): `TestGates` (3) deleted;
  `TestHomogeneity` +7 (each of the four shared fields refused in one
  parametrize, the multiplier positive case, two-tickers-one-underlying, and
  the retired HSI-future + SPY-stock shape with a comment saying the
  `asset_class="equity_future"` hint is deliberately left as it was);
  `TestDeltaConversion` +11 (a 10-row matrix — `q` = 0.5 / 2 / 9.9, positive and
  negative anchor, add and unwind, same-sign and mixed-sign legs, each row
  asserting per-leg `OrderLeg.side`/`quantity` **and** the resulting book
  sizes, plus the `[-10, +20]` @ `q=2` → `-12/+24` / `-8/+16` example);
  `TestMultiLegPartialModification` +2 (conversion *and* book, homogeneous
  legs); `TestSingleLegPartialEquivalence` +4; two new fail-loud cases
  (zero-size leg on a modification, flat leg on a full close).  Corpus:
  `new_multi_leg_including_a_short_leg` is now a long call / short put on SPX,
  and `new_multi_structure`'s second structure is a long straddle —
  `EXPECTED_ORDERS` and the expected book state updated for **both**
  structures.  `_REFERENCE` gains the option and homogeneity rows; `_books_for`
  and `_structure` helpers added; `_multi_leg_books` retargeted with contracts
  matching its tickers.
- `tests/test_strategy_structure.py` 11 → 19 (+8): every `add_size`/`unwind`
  caller becomes `apply_deltas` asserting sizes; new coverage for short growth
  re-weighting, reduction leaving the entry price alone, the tolerance close,
  non-proportional per-leg deltas, one-flat-leg-stays-active (built from two
  non-zero legs in a **single** call), all-flat, and three rejections
  (length mismatch, flat leg, sign flip) that assert sizes and entry prices are
  unchanged after the raise.
- `tests/test_summary.py` 32 → 38 (+6): `_make_trade` / `_make_trade_currency`
  use `apply_deltas([-l.current_size for l in structure.legs])` so a future
  multi-leg fixture cannot trip the length guard; `TestSummaryByUnderlyingIdentity`
  +5 (two tickers → one report; the base dataset keeps `underlying` *and* the
  local `currency` label; a spanning underlying is base-only, emits no `_local`
  sheet under `"both"`, and raises under `"local"`);
  `TestTradeSummaryUnderlyingColumn` +1.
- `tests/test_backtester.py` 68 → 72 (+4): `TESTY,TEST,...` added to
  `_INSTRUMENTS_CSV` and `TESTY,US` to `_SERIES_META_CSV` (the fixture's
  `underlying` must match `TEST`, which is what makes a legal two-leg structure
  possible); `simple_csv` writes `TESTY_eod.csv`; `TESTX` untouched.
  `TestMultiLegFullClose`'s two cases move to `TEST` + `TESTY` (they would now
  be refused as a mixed structure).  `test_unwind_applies_fills_then_unwinds`
  renames to `..._applies_deltas` and patches `apply_deltas` instead of the
  deleted `unwind`.  `TestMultiLegPartialModification` +2 (multi-leg partial add
  and unwind through the real engine, asserting per-leg book sizes);
  `TestApplyDeltasCommit` +2 (exact close and under-close only — a tolerance
  close is book-level only because the commit tripwire rejects
  `quantity > |current_size|`).
- `tests/test_actions.py` — **no change**: its only match,
  `test_unwind_structure_requires_a_trade_id`, is an `Action`-shape test.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  python -m pytest -q        658 -> 700 passed, 2 warnings
Gate 3  _gate_multi_leg 0 | _gate_short 0 | add_size 0 | add_to_structure 0
        unwind_structure 0 | _commit_add 0 | _commit_unwind 0
        \b_target\b 0 | by_underlying d["ticker"] 0        (all under backtester/)
        tests/: add_to_structure 2 + unwind_structure 1 -- corpus key
          "new_partial_add_to_structure" (x2) and the Action-shape test name
          test_unwind_structure_requires_a_trade_id; no calls
        docs: design_notes §3.15 items 4 and 5 marked Phase-1 as-built /
          superseded; §3.8's future-extension list no longer claims multi-leg
          or short-structure partial modifications (flip / delta-hedge /
          scaling / netting remain); §3.10's Underlying level states the
          spans-currencies base-only rule; docs/archive/worklog_phase1.md
          historical mentions left as the record
```
Gate 1 proves only that **creation and full close are untouched** — the example
never partial-modifies, so it cannot observe the conversion change.

No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in an
out-of-tree copy (`%TEMP%/methoda/tree`); repo `results/` not written.

2026-11-18 – Book-lookup helper rename: `_target_structure` → `_structure_snapshot` and `_trade_state` → `_trade_snapshot` in `backtester/order_assembly.py` — both named for the snapshot they return and both take the `PositionBook` (the four call sites now pass `ctx.position_book`), `TradeSnapshot` added beside `StructureSnapshot` in the `TYPE_CHECKING` import; pure rename, same messages, same raising conditions, same order of checks, 700 passed, Method A SMA SHA `da142838…` unchanged (257 / 46,189 / 39,979 / 230 / stderr 0).

## 2026-11-19 – Synthesis stage split out of `OrderAssembly`

### Prompt
`OrderAssembly.build_order_groups` ran the rules *and* converted, which forced
two gates: a rule could neither add a group (there was no way to stamp it) nor
remove one.  Auto-unwind, roll and hedge all need to create actions, so the gate
blocked the stage's purpose.  Synthesis becomes its own module and stage between
the signal and conversion; `OrderAssembly` becomes pure one-to-one conversion.
Synthesis may **only add** for now — retirement / replacement (scaling) stays
deferred.

### What changed
- **`backtester/synthesis.py` (new).**  `Synthesis(rules)` rejects a
  non-callable rule at construction and runs `rule(records, ctx) ->
  list[ActionGroup]` in declaration order.  Every returned group is appended to
  `ctx.action_group_log` — which stamps `action_group_id` / `emission_date` and
  mints `action_ids` — and absorbed into the working tuple.  Rules are
  stateless; `records` is **day-scoped** (the groups emitted or synthesised for
  the loop day, including a day the signal emitted nothing) while
  `ctx.action_group_log` is **run-cumulative**.  `DEFAULT_RULE_ORDER` moved here
  as ordering metadata only: no rule is wired in and `Synthesis` never falls
  back to the tuple.  There is no `rules` accessor.
- **`backtester/order_assembly.py`.**  Deleted `DEFAULT_RULE_ORDER`, `__init__`
  (`self._rules`), the `rules` property, the rule loop, and the whole
  `known` / `survivors` block with both gates (unstamped group, group never
  appended, duplicate `action_group_id`, removed group).  The class is no-arg;
  `build_order_groups(records, ctx, mapping_builder=None)` is a comprehension
  over the records, one `action_group_to_order_group` call each.  The module
  docstring now says conversion only, and the input `action_ids` /
  `action_groups` parallelism check is gone with the parameter.
- **`backtest_engine.py`.**  `BacktestConfig.order_assembly` deleted — the
  field, its docstring comment and the `or` fallback.  `run()` builds
  `assembly = OrderAssembly()` and
  `synthesis = Synthesis(self._config.signal.synthesis_rules)` once, beside
  each other and outside the loop; each day now runs `append_many` →
  `synthesis.run` → `build_order_groups` → the count assertion → duplicate
  validation → dispatch.  The assertion sits immediately after conversion:
  `len(order_groups) != len(records)` raises `RuntimeError`.  It is defence for
  the pipeline this task creates, not a fix for a live bug — the deleted gates
  made a surplus order group unreachable, so nothing in production could hit it.
- **`signals/base_signal.py`.**  `synthesis_rules: tuple[Callable, ...] = ()`
  declared on `BaseSignal`.  The engine reads the attribute directly (no
  `getattr` fallback): a `BaseSignal` subclass that misspells an override keeps
  the empty default and silently runs no rules, while an object that does not
  inherit `BaseSignal` (a bare callable, a non-magic stub) raises
  `AttributeError`.  No introspection detects a typo.
- **Tests.**  `tests/test_synthesis.py` new, nine cases: pass-through with the
  log unchanged, one rule stamped by the log, two rules composing in order with
  the second seeing the first's record in both `working` and the log, both stamp
  refusals pinned, non-callable rejected at construction, no-arg `Synthesis()`
  running nothing, day scope versus the cumulative log, a rule returning `[]`
  changing nothing, and `DEFAULT_RULE_ORDER` as metadata only.
  `tests/test_order_assembly.py` drops the two `build_order_groups` gates and
  the whole `TestPluginChain` class; the parallel-`action_ids` refusal retargets
  to `action_group_to_order_group`, which still owns it; `test_empty_patch`
  re-signatures to `build_order_groups((), ctx)`; every surviving call site
  passes records and a new test pins N records → N positionally aligned order
  groups.  `tests/test_backtester.py` sets `synthesis_rules = ()` on both signal
  doubles and adds three cases: a quiet day (signal emits `[]`, a rule adds a
  group, conversion and execution still run and the book changes), a declaring
  signal whose rule adds a `NEW` group creating its own trade in the same loop
  (both records finalized, two execution-group records), and the length guard
  (patched `build_order_groups` returning `order_groups[:-1]`, with the input
  asserted non-empty first).
- **Docs.**  `README.md` — pipeline diagram, signals bullet (anything assigned
  to `BacktestConfig.signal` must expose `synthesis_rules`; `BaseSignal` covers
  subclasses, so a bare callable signal is no longer sufficient), module tree,
  config bullet.  `actions.py` / `orders.py` pipeline docstrings now show the
  record-based form with the synthesis stage.  `design_notes.md` — §2 tree gains
  `synthesis.py`; §3.7's separation note stops implying that synthesis converts;
  §3.8 rewritten as two stages (the "converter also runs the chain" paragraph
  and the `SynthesisChain` + `OrderConverter` split promise deleted, the
  `DEFAULT_RULE_ORDER` reference moved to `synthesis.py`, "rule-emitted groups
  are rejected until the stamping stage lands" deleted); §3.9 loses the
  `order_assembly` config bullet and gains the synthesis step in the loop order;
  §3.15's daily flow inserts the stage.  `docs/phase2_plan.md` — the
  stage-split deferral is gone, the individual rules stay deferred.
- **Scaling stays deferred.**  A retired group would stay in the log
  unfinalized, so `ActionGroupRecord` needs a superseded-before-execution fact
  (`finalize` is write-once); the derived group needs lineage to the original;
  the next scale-in must come from the log, not internal state.  Note also that
  `AggregationContext` offers no sanctioned T-1-clamped market-data interface —
  `config.data_feed` is reachable, but reading it bypasses the vintage contract.

### Test impact
`700 → 704 passed, 2 warnings` (net +4).  Per file:
- `tests/test_synthesis.py` 0 → 9: six new, three relocated from
  `test_order_assembly.py` (`test_default_rule_order_is_the_documented_chain`,
  `test_rules_run_in_configured_order`, `test_non_callable_rule_is_rejected`).
- `tests/test_order_assembly.py` 93 → 85 (−8): nine removed — six deleted
  outright (`test_action_ids_must_be_parallel_to_the_groups`,
  `test_unstamped_action_group_is_rejected`,
  `test_duplicate_action_group_id_is_rejected`,
  `test_a_rule_that_removes_a_group_fails_loud`,
  `test_a_rule_may_not_emit_a_group_never_appended`,
  `test_rules_property_is_the_configured_tuple`) and three relocated — plus one
  added (`test_n_records_yield_n_order_groups_positionally_aligned`); two
  surviving tests re-signatured (`test_empty_patch`, the parallel-ids refusal).
- `tests/test_backtester.py` 72 → 75 (+3).
The two warnings are the pre-existing execution "data not available" warnings.

### Review corrections (folded in before applying)
1. `design_notes.md` §3.8 — the `AggregationContext` bullet no longer claims
   `.config` is reserved: conversion already reads it for `data_feed` and
   `asset_class_configs` (`_new_order_leg`), and a future rule may read it too.
   Only `.execution_log` / `.calendar` are reserved for synthesis plugins.
2. Gate 2 names the command actually used:
   `D:/anaconda3/envs/backtest/python.exe -m pytest -q` — `conda` is not on
   PATH here, so the documented fallback is the reproducible form of the
   700 → 704 comparison.
3. `test_action_ids_must_be_parallel_to_each_group` renamed to
   `test_action_ids_must_be_parallel_to_the_actions`: it now exercises the
   group's own actions, not a per-group id list, and the old name described a
   parameter that no longer exists.
4. `OrderMappingBuilder` moved to the module-level import block in
   `tests/test_order_assembly.py`; the two pre-existing function-local imports
   of it (the positional-alignment test and `_convert`) fold into the same
   import, and `_convert` loses its dead `builder = None`.
5. `design_notes.md:916-917` — the `TradingSchedule (future)` paragraph no
   longer says the rules "transform action groups": they **add** groups, and
   scaling in/out *additionally* needs to retire the group it derives from,
   which points at the §3.8 deferral instead of implying the capability exists.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q   700 -> 704 passed,
        2 warnings  (conda not on PATH -> documented env-python fallback)
Gate 3  \.rules\b 0 | BacktestConfig.order_assembly 0
        OrderAssembly( : the engine construction only -- the class takes no arguments
        build_order_groups( : the definition, the engine call, two pipeline
          docstrings, seven test calls
        DEFAULT_RULE_ORDER : its definition in synthesis.py (plus the
          base_signal comment and the test import/assertion)
        order_assembly.py imports no synthesis module; no docstring or
          design-note line claims synthesis runs inside OrderAssembly
```
Gate 3 is source-scoped.  Three binary `__pycache__` files under `backtester/`
still match `\.rules\b` (`order_synthesis` and `check_rules`, whose sources no
longer exist, plus the stale `order_assembly` bytecode); they are gitignored
build output, and no `.py` file matches.  `BacktestConfig.order_assembly`
appears only in this entry's own prose (the deletion note and the Gate 3 line).

No production signal declares rules (`SMACrossoverSignal` inherits the empty
tuple), so `Synthesis(())` returns the same records and the example is inert.
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in an
out-of-tree copy (`%TEMP%/methoda/applied`, built from the post-apply repo);
repo `results/` not written.

## 2026-11-19 – `OrderAssembly` deleted; module renamed to `order_conversion.py`

### Prompt
After the synthesis split `OrderAssembly` had no arguments, no state, no
subclass, and no injection point (`BacktestConfig.order_assembly` was gone);
`build_order_groups` reads nothing off `self`.  A class that holds nothing is a
namespace pretending to be a seam.  The stage every other artefact calls
**conversion** should be named that, in the module and in the test file alike.

### Changes applied
1. **`OrderAssembly` deleted.**  `build_order_groups(records, ctx,
   mapping_builder=None)` is a module-level function, placed where the class
   was; `action_group_to_order_group` is unchanged and still public.
2. **Module and test file moved, not shimmed:** `backtester/order_assembly.py`
   → `backtester/order_conversion.py`, `tests/test_order_assembly.py` →
   `tests/test_order_conversion.py`.  The move was a plain write-then-delete,
   not `git mv`: the index already carries this owner's staged entries and the
   task must not add to them.  Git still detects the rename by similarity.
   **Node ids moved** with the file (e.g.
   `tests/test_order_assembly.py::TestBuildOrderGroups` →
   `tests/test_order_conversion.py::TestBuildOrderGroups`); the collected count
   did not (704 both sides).
3. **Engine** imports the function (`from backtester.order_conversion import
   build_order_groups`) and calls it at the former
   `assembly.build_order_groups(...)` site.  The `assembly = OrderAssembly()`
   line is gone; the local had exactly two uses (assignment, one call), so no
   `NameError` can hide behind the deletion.
4. **The length-guard test patches the engine's bound name** —
   `monkeypatch.setattr(engine_module, "build_order_groups", truncating)`, and
   `truncating` loses its `self`.  Patching
   `backtester.order_conversion.build_order_groups` instead would leave the
   engine's binding intact and the test would pass vacuously.
5. **`Synthesis` stays a class**: it holds `_rules`, the per-run configuration
   declared by the signal.  Conversion holds nothing, so it is a function; the
   asymmetry is the point, and §3.8 now records it.
6. **Docs:** §2 tree, §3.8 (signature, module path, and the
   class/function reason), §3.15's daily flow, §3.9's config line, the
   `AggregationContext.config` note, §5's Task 5a paragraph, both pipeline
   docstrings (`actions.py`, `orders.py`), `base_signal.py`'s "order-assembly
   stage", the `README.md` tree line, and `phase2_plan.md`'s goal chain
   (`→ Conversion →`) plus its Conversion Layer bullet.  In the Task 5a
   paragraph the identifier is **dropped, not substituted**:
   `build_order_groups` did not exist in Task 5a and `OrderAssembly` had not
   been named yet, so either name would be invented into a past state.
7. **Opportunistic, not part of the rename:** `design_notes.md`'s TOC entry
   still pointed at `#38-order-assembly-synthesis-chain` while the heading had
   become "3.8 Order pipeline: synthesis and conversion" in the synthesis
   split.  A broken anchor naming the retired stage, inside the section being
   edited, was fixed in passing.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q   704 -> 704 passed,
        2 warnings  (conda not on PATH -> documented env-python fallback);
        node ids moved with the rename, the count did not
Gate 3  OrderAssembly 0 | order_assembly 0, across backtester/ tests/ examples/
          and README / design_notes / phase2_plan; no order_assembly.py or
          test_order_assembly.py on disk; build_order_groups = the definition,
          the engine import and call, the guard's two engine_module references,
          seven test calls; action_group_to_order_group unchanged, public, four
          direct test callers
```

The checksum is inert here by construction: the example declares no synthesis
rules, conversion is pure, and a class wrapper and a function wrapper emit the
same bytes — which is the evidence that this was a rename, not a rewrite.

No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in an
out-of-tree copy built from the post-apply repo; repo `results/` not written.

## 2026-11-19 – `DEFAULT_RULE_ORDER` deleted

### Prompt
`DEFAULT_RULE_ORDER` had no production reader — nothing looked it up, no rule
registered against it, and `Synthesis` defaults to `()` rather than to the
tuple.  Its value was duplicated in `design_notes.md` §3.8, which also said
nothing was wired in, so the constant was a second source of truth for an order
that is actually determined by `signal.synthesis_rules`.  Delete it and the two
sentences that pointed at it.

### What changed
- **`backtester/synthesis.py`** — the constant and its `#:` comment block
  deleted.  The unused `ActionGroup` entry in the `TYPE_CHECKING` import was
  already gone; `ActionGroupRecord` and `AggregationContext` remain, and both
  are used in `run`'s annotations.
- **`backtester/signals/base_signal.py`** — the attribute comment no longer
  points at a symbol that will not exist: the declared order is the only
  ordering contract, there is no registry or canonical tuple, and an empty tuple
  still means no mechanical synthesis.
- **`design_notes.md:807-811`** — §3.8's paragraph is prose now: rules run in
  the order the signal declares them, there is no registry and no canonical
  tuple to keep in sync, no rule is wired in by default, and the intended
  future sequence (`roll -> auto-unwind -> hedge-rebalance -> scaling`) is
  stated inline instead of as a literal.  Netting stays deliberately absent.
- **`tests/test_synthesis.py`** — `test_default_rule_order_is_metadata_only`
  deleted, `DEFAULT_RULE_ORDER` dropped from the import.  Both halves were
  already covered: "no rules runs nothing" by
  `test_no_rules_returns_the_input_records` and `test_no_rules_runs_nothing`,
  and ordering by the two-rules-compose case.

### Why the reversal
The tuple was moved into `synthesis.py` during the synthesis split as ordering
metadata, on the assumption that future plugins would register against it.  On
review nothing reads it and the same chain was written out in §3.8, so the order
that actually governs a run — `signal.synthesis_rules` — had a rival definition
free to drift.  Deleting the constant leaves one contract.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q   704 -> 703 passed,
        2 warnings  (conda not on PATH -> documented env-python fallback; the
        deleted assertion is the entire delta)
Gate 3  DEFAULT_RULE_ORDER: 0 hits in backtester/ tests/ examples/, and 0 in
        README.md / design_notes.md / docs/phase2_plan.md
        synthesis_rules: declared on BaseSignal, read at backtest_engine.py:140
        synthesis.py TYPE_CHECKING: ActionGroupRecord + AggregationContext only,
          both used in run's annotations
```

The checksum is inert by construction: the example's signal declares no rules,
so the deleted tuple never touches a run.  No `git commit`, no push, no backups,
no in-tree scratch dirs; Gate 1 ran in an out-of-tree copy built from the
post-apply repo; repo `results/` not written.

## 2026-11-20 – One id convention, embedded subject, one execution type

### Prompt
Three coupled changes plus one dead-field removal, in one diff.  The
`action_ids` parallel array becomes an `action_id` **on** each `Action`; the
execution type embeds its `OrderGroup`; `ExecutionGroupReport` merges into
`ExecutionGroupRecord`, which moves to `execution.py`; and `blocked_by` is
deleted.  The arithmetic must not move: the canonical SMA checksum has to stay
inert.

### The three changes
1. **`action_id` lives on the action.**  `Action` gains
   `action_id: str | None = None` **last**, so every positional construction
   keeps working — and there are none to break: an AST sweep over `backtester/`,
   `tests/` and `examples/` finds zero `Action(...)` calls with positional
   arguments, before or after.  `ActionGroupRecord` drops `_action_ids` from
   `__slots__` and from its constructor; `action_ids` is a derived
   `tuple[str, ...]` read off the actions, and the constructor refuses a group
   whose actions are not all stamped.  `finalize` validates
   `per_action_fill_status` against that property, so the write-once invariant
   and its message are unchanged.  `ActionGroupLog.append` stamps the group and
   its actions in one `replace`, and refuses a group whose actions already
   carry ids.
2. **A log entry *is* its subject when it adds nothing.**
   `ExecutionGroupReport` is gone.  `ExecutionGroupRecord` is defined in
   `execution.py`, returned by `ExecutionBackend.execute_group`, constructed by
   `SimulatedExecution` with the group it was handed, and imported by
   `execution_log.py` for the `isinstance` guard.  `ExecutionGroupLog.append`
   stores **that object** — `append(record) is record` — indexed by
   `record.order_group.order_group_id`.
3. **`blocked_by` deleted.**  The category stays in `blocked_code` (not
   renamed); which orders blocked is already `probe_status`, keyed by
   `order_id`.  The blocked branch now passes only `blocked_code`, so the
   `failures` list and its unpack are gone and the branch tests
   `if any(fills is None for fills, _reason in probes)`.  `_probe` keeps its
   `(fills, reason)` return; only the consumer changed.

### Two invariants removed
- **`action_ids` must be parallel to `action_group.actions`.**  The check
  existed twice — the record's constructor and
  `action_group_to_order_group` — because the id lived *beside* the actions.
  With the id on the action there is no pair to align: the invariant is not
  weakened, it becomes unstateable.  Both sites are replaced by "every action
  carries an `action_id`", raising
  `... carries an unstamped action; ids are minted by ActionGroupLog.append`.
- **The log snapshots what it is handed.**  `append` used to rebuild the record
  from the payload field by field (`orders=tuple(...)`,
  `probe_status=dict(...)`, `fills=dict(...)`), and that copy was the only thing
  keeping a caller's later mutation out of the log.  With the record complete at
  construction the copy has no job: `__post_init__` takes the two shallow copies
  once, and `append` stores the object.

Both moves put the guarantee at **construction** rather than at **append**.
Nothing asserted the old append-time copy — Phase 0 looked for a test that
mutates a payload after `append` and found none — so no test migrated; the new
guarantee is covered by new tests instead.

### Why the merge
`ExecutionGroupLog.append` added no fact.  Phase 0 quoted it and checked: no
sequence number, no log-side timestamp, no derived field — every field of the
record came from a field of the payload, `blocked_by` included.  A second type
with a field-for-field identical field list, existing only to be stored, is a
class pretending to be a seam, and it made `append` look like a transformation
when it was a copy.  Adding no fact is exactly the condition under which a log
entry should *be* its subject rather than embed it; `ActionGroupRecord` embeds
its `ActionGroup` precisely because it does add facts (`outcome`,
`per_action_fill_status`).

### The preflight `None` check replaces the parallel check
`action_group_to_order_group(action_group, ctx, mapping_builder=None)` now reads
the ids off the actions and checks them **before** any order is minted or any
mapping edge written:

```python
    action_ids = tuple(action.action_id for action in action_group.actions)
    if any(aid is None for aid in action_ids):
        raise ValueError(...)
    # only now mint orders and write ownership edges
```

The old parallel check had that preflight property — it ran before the builder
was touched — and it had to survive the rewrite: a refused group must leave the
`OrderMappingBuilder` exactly as it found it.  `build_order_groups` now passes
only `record.action_group`; the argument that carried the parallel tuple is gone
from the signature.

### Plain dicts, for picklability
`probe_status` / `fills` stay ordinary `dict`, shallow-copied in
`__post_init__`.  No `MappingProxyType`: it would make the record unpicklable
and would not make `Contract.params` beneath a leg any less mutable, so it would
buy the appearance of immutability at the cost of the persistence path (§3.14).
The tests cover what the freeze does claim: mutating the source dicts after
construction does not reach the record, and `pickle.dumps` / `copy.deepcopy`
round-trip.  Neither existed before — a sweep for `deepcopy` / `pickle` /
`asdict` over the records found zero — so both are new tests, not migrations.

### `blocked_by`: referenced at a construction site is not read
The field was written by `SimulatedExecution` (`blocked_by=trigger_reason`),
copied field for field by `append`, and asserted once, at
`tests/test_execution.py:196`.  **Phase 0's premise — that no test asserts it —
was wrong; `docs/phase2_plan.md` Task 6 was right about that.**  The assertion
did not make the field a fact.  `_probe` returns exactly one non-`None` reason,
the literal `"DATA_MISSING"`, so `blocked_by` held the same constant as
`blocked_code`, and the assertion compared it to that same constant: a field
whose every write is a duplicate of its neighbour, and whose only read is a
comparison against that neighbour, is a copy, not a fact.  The assertion moved
to `blocked_code` — the same string — rather than being deleted, so the test
keeps its coverage and the count does not move.  Task 6's bullet lost the
example and kept the principle, and that principle had to be **extended** for
this field: "written but never read" does not cover it — it *was* read — so the
bullet now reads "written but never read, **or whose every write duplicates a
neighbouring field**".  The `pnl_calculator` caveat is unchanged.

### The engine's naming split
One function has both records in scope: `_dispatch_synthesized_order` took
`record` — the action record — while also holding the backend's return value.
It is now `action_record` / `execution_record`, and the split reaches
`_per_action_fill_status` and `_fills_for_order`, which each take one record and
must say which.  `_per_action_fill_status` iterates
`execution_record.order_group.orders` and reads `execution_record.fills`;
`_fills_for_order` keeps reading the action record.  The commit phase
(`_commit_order_group` and below) still names its single record `record`: it
never sees an execution record, so the ambiguity does not arise there.

### Everything else that moved
- `cost_model.py` reads `record.order_group.orders`.
- Four test modules import `ExecutionGroupRecord` from `backtester.execution`;
  `tests/test_execution_log.py` fixtures build it with `order_group=` and a real
  `Order` (an `OrderGroup` validates its members, so the old `_Order` stub could
  not survive), and `test_append_returns_a_record` asserts `rec is input_record`.
- Three `ActionGroupRecord` constructions rewritten.
  `test_actions.py`'s `test_action_ids_must_be_parallel_to_actions` became
  `test_an_unstamped_action_is_refused` with its fixture left **unstamped** —
  stamping it would remove the exception the test exists to provoke.
- `test_order_conversion.py`'s `_convert` stamps through the log only when the
  corpus handed it a bare group, so it never stamps twice (the log refuses a
  preset id); `test_conversion_records_the_group_pair_and_ownership` keeps its
  own stamping but calls `action_group_to_order_group` directly, and asserts the
  mapping's action id against
  `stamped.action_group.actions[0].action_id`.  The module-level `ACTION_ID`
  constant lost its last reader and is deleted.
  `test_action_ids_must_be_parallel_to_the_actions` became
  `test_converter_refuses_an_unstamped_action`, called directly rather than
  through `_convert` for the same reason.
- `test_execution.py`'s locals are `record` throughout;
  `test_report_carries_group_identity` is now
  `test_record_carries_the_group_it_was_handed` and asserts identity
  (`record.order_group is group`), which the old field copy could not.
- Two `test_backtester.py` converter calls drop the `action_ids` argument and
  keep their existing stamping; `record.orders` / `record.order_group_id` reads
  follow the field move.

### Docs
- **§7** gains the project-wide rule: an id lives on the object it names,
  never in a parallel array; a log entry embeds its subject when it adds facts
  and *is* that type when it adds none; leaves stay positional.  Placement was
  corrected in review: the rule spans action, order, execution and log, while
  §3.1's subject is `Contract` / `LegState`, so it is **not** in §3.1.
- **§2** tree, **§3.8** (the `blocked_by` bullet, the Referenceability chain),
  **§3.9** (log bullets, the daily-loop stamping step, the commit paragraph's
  "live report is discarded"), **§3.13** (inputs bullet and the
  `record.order_group.orders` sketch), **§3.15** (tree line and daily flow), and
  the **README** tree.
- `docs/phase2_plan.md` Task 6 — the `blocked_by` example removed; the principle
  and the `pnl_calculator` caveat kept.

### Deferred to Task 6
**§5 Task 5b-1 prose is stale on three names, not one.**  `fill_id`,
`write_cost_exposures` and `order_outcomes` are all gone, as is `write-once`.
Not touched here: fixing one word inside a sentence that names three other
removed artifacts would make the entry read as a current description.  The
Task 6 fix is one phrase, not a rewrite — give 5b-1 the
`(done; schema restructured since)` qualifier Task 5a already carries.

### Test impact
`703 → 706 passed, 2 warnings` (net +3): five tests added, two deleted.  Added —
three contract tests (`test_append_refuses_a_preset_action_id`,
`test_source_dicts_are_copied_at_construction`,
`test_record_is_picklable_and_deepcopyable`) and the two refusals that replace
the parallel checks; deleted — the two parallel-check tests they replace.  Also
count-neutral: three `ActionGroupRecord` constructions, four test-module imports
and one fixture kwarg (`blocked_by="DATA_MISSING"` at
`tests/test_execution_log.py:53`) rewritten, the `blocked_by` assertion moved to
`blocked_code`, and two `_report`-era helpers reworked:
`tests/test_execution_log.py`'s module-level `_report` is renamed `_record` and
now builds an `OrderGroup`, while `test_cost_model.py`'s `_record` keeps its
name and only changes its body.
`record_for_group` coverage is pre-existing.  The two warnings are the
pre-existing execution "data not available" warnings.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q   703 -> 706 passed,
        2 warnings  (conda not on PATH -> documented env-python fallback)
Gate 3  scoped to backtester/ and tests/ Python sources
        ExecutionGroupReport 0 | blocked_by 0 | action_ids= 0 | MappingProxyType 0
        record.orders / record.order_group_id 0
        from backtester.execution_log import ExecutionGroupRecord 0
          (the log's own ExecutionGroupLog import is the expected site)
        engine parameters named `record` where both records are in scope 0
          (only _dispatch_synthesized_order and _per_action_fill_status hold both)
        positional Action(...) constructions broken by the new last field 0
          (AST sweep, repo-wide, before and after)
        execution.py imports nothing from execution_log.py
```

The checksum is inert by construction: the example's signal emits one action per
group and declares no synthesis rules, and the ids it carries are normalised
away, so moving an id from a parallel tuple onto the action changes no byte of
the report.  No `git commit`, no push, no backups, no in-tree scratch dirs; Gate
1 ran in out-of-tree copies built from the pre- and post-apply trees; repo
`results/` not written.

## 2026-11-21 – `_probe` returns fills or `None`

### Prompt
`SimulatedExecution._probe` returned
`(fills, None) | (None, "DATA_MISSING")`.  The second element had one reader,
`ExecutionGroupRecord.blocked_by`, and the 2026-11-20 entry deleted that field
("One id convention, embedded subject, one execution type"); since then the
reason was written on every probe and read nowhere.  The helper now returns
`tuple[LegFill, ...] | None`.

### What changed
- **`execute_group`** — the local list is `fills_per_order` (was `probes`), and
  the three `(fills, _reason)` unpacks are `for order, fills in ...`.  The
  rename is load-bearing: with the pair gone, the local name is the only place
  that says the list holds per-order fills.  The blocked branch keeps
  `blocked_code="DATA_MISSING"` and the `warnings.warn` verbatim.
- **`_probe`** — the signature gains `-> tuple[LegFill, ...] | None` (the return
  annotation goes on the signature; parameters stay unannotated to match the
  method's existing style); `return None, "DATA_MISSING"` becomes `return None`
  and `return tuple(fills), None` becomes `return tuple(fills)`.  The docstring
  records why the reason is not a probe result, so a future reader does not
  re-add it.
- **`probe_status`** — unchanged apart from the unpack:
  `OrderOutcome.FILLED if fills is not None else OrderOutcome.BLOCKED`.
- Nothing else in the file moves.  No test changes.

### What the tuple was
Probes were built as a list of per-order results, and the reason rode alongside
the fills so `execute_group` could name *why* a group blocked.  When the record
stopped carrying a reason, the value was still produced, still unpacked three
times, and still discarded three times: a value written and never read.

### Why not `Filled` / `Blocked(code)`
A variant return type would make the reason explicit instead of implicit, but it
buys a consumer that does not exist.  `Blocked` would still need somewhere to
put the code, and the record has no per-order home for it: `blocked_code` is per
**group** — one literal, because exactly one code exists — while `probe_status`
already answers the per-order question, *did this order block*, which is all
anything reads.

### If per-order codes are ever needed
Two changes, not one.  `probe_status`'s value type must widen (`OrderOutcome` to
something carrying a code) **and** `execute_group`'s `blocked_code` must be
derived from the blocking orders instead of the hardcoded literal.  Widening the
value type alone would leave that literal lying: every distinct per-order reason
would still be reported as `"DATA_MISSING"` at the group level.  That is the
reason to collapse now rather than carry a placeholder.

### Test impact
None.  Five `DATA_MISSING` occurrences in `tests/` — four assertions on
`blocked_code` and one record-constructor kwarg — every one of them about a
record, never about a probe return; `tests/test_execution.py` exercises `_probe`
only through `execute_group`.  The suite is unchanged at `706 passed,
2 warnings`.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q   706 passed,
        2 warnings  (conda not on PATH -> documented env-python fallback)
Gate 3  grep counts (scope stated per row)
        backtester/ + tests/   _reason 0 | return None, "DATA_MISSING" 0
        execution.py only      return None, 0 | probes 0
                               _probe 2 (one def, one call)
                               DATA_MISSING 2 (record docstring + blocked_code=)
                               fills_per_order 4 (assignment + three consumers)
        tests/ only            _probe 3 | probes 1 | DATA_MISSING 5
                               all pre-existing and unchanged; every DATA_MISSING
                               hit is a record's blocked_code, never a probe return
Gate 4  execution.py CR = 0 before and after; this file's CR count = LF count
```

The checksum and the suite are inert by construction: the reason never entered
any record — `blocked_code` is per group and is still the literal — so no byte
of the report and no assertion anywhere moves.  No `git commit`, no push, no
backups, no in-tree scratch dirs; Gate 1 ran in out-of-tree copies built from
the pre- and post-apply trees; repo `results/` not written.

## 2026-11-21 – Snapshot completeness: lifecycle fields and three-level tag bags

### Prompt
Add the lifecycle and label fields the live position tree is missing, and give
the signal-facing history record tag bags at all three levels, keyed by id.
One implementation, one diff.  No arithmetic changes: no signal in the repo
reads any of these fields, so the canonical checksum must stay inert.

### What changed

`backtester/snapshots.py` — four dataclass changes:

- `LegSnapshot` appends `tags: tuple[str, ...] = ()` after `contract`.
- `StructureSnapshot` appends `entry_date: str | None = None` and
  `tags: tuple[str, ...] = ()` after `structure_id`.
- `TradeSnapshot` appends the same two fields.
- `TradeRecord` renames `tags` → `trade_tags`, widens `entry_date` to
  `str | None`, and appends `structure_tags` / `leg_tags` as
  `tuple[tuple[str, tuple[str, ...]], ...] = ()`.

`backtester/backtest_engine.py` — two module-level helpers and their call
sites:

- `_tag_tuple(value)` (`tuple(value or ())`) at the three snapshot
  constructions and at `trade_tags=`, the structure bag's inner list and the
  leg bag's inner list: six fields.
- `_unique_tags(tags)` (`tuple(dict.fromkeys(tags))`) inside the two bag
  expressions only.
- `_build_portfolio_state` passes `entry_date=structure.entry_date` and
  `entry_date=trade.entry_date`.
- `_build_trade_history_snapshot` passes `entry_date=trade.entry_date` with no
  guard, `trade_tags=_tag_tuple(trade.tags)`, and walks
  `trade.structure_history` to build the two bags.

Design notes: a new §3.7 paragraph places the two projections side by side and
states that the archive stays `BacktestResult.trade_history`.  §3.3 is
untouched: once the tree carries tags, its "tags are included in the
`PortfolioState` snapshot" claim is true as written.

### `None`, never `""`

`""` compares less than every real date, so a missing date would become a
wrong answer instead of an error.  `Trade.entry_date` is `str | None` and is
`None` until the first structure; the builder passes it straight through.  The
old `entry_date=trade.entry_date or ""` was the only `or ""` in
`backtest_engine.py` and is gone.  `exit_date` already was `str | None` and is
passed unchanged — it never carried a guard.

No snapshot gets an `exit_date`: the tree is built from `active_trades` after
`_settle_exits` clears stale same-commit dates, so the field would be `None`
for every element.  A field that is always `None` is a lie with a type.

### Three rejected tag-bag shapes

- **A dict** (`dict[str, tuple[str, ...]]`): `TradeRecord` is a frozen
  dataclass and must stay hashable; a dict breaks `hash(record)`.
- **A bare positional tuple** (`tuple[tuple[str, ...], ...]`): no anchor in
  the object.  A reader cannot tell which bag belongs to which structure or
  leg without re-deriving the traversal order, so the bag would depend on an
  unwritten convention.
- **A flat tuple of every tag**: loses the owner entirely — it cannot answer
  "has *this* structure ever carried X".

Adopted: `(id, tags)` pairs, following `ContractSpec.params`
(`actions.py:164`) — hashable, order-preserving, and anchored.

### Traversal: `structure_history`, not `active_structures`

`Trade.structure_history` is append-only: only `add_structure` appends, and
nothing prunes it.  `_remove_from_active` filters `active_structures` only,
and `apply_deltas` zeroes `current_size` without removing legs.  A fully
closed structure therefore keeps its legs, and their tags, forever.  That is
what lets `structure_tags` still contain a structure the trade has since
closed — the one question this record exists to answer.

Ordering is `structure_history` order; within each bag, first-seen tag order.
Dedupe scope: bag keys are unique by construction (one `structure_history`
entry per structure, uuid `leg_id`), so dedupe applies only to tag strings
inside one owner's bag and nowhere else.  Upstream spec normalisation
(`actions.py:202`) does not dedupe, so the repetition is live behaviour.

### Normalisation and dedupe stay separate

`_tag_tuple` is normalisation only; folding `dict.fromkeys` into it would
dedupe the snapshot tags too, making `LegSnapshot.tags` disagree with
`LegState.tags`.  That is a defect, not an optimisation.
`test_snapshot_preserves_duplicate_leg_tags` pins it: a leg tagged
`["dup", "dup"]` must project `("dup", "dup")`, so a future fold fails loudly.

The names are `_tag_tuple` / `_unique_tags`, not `_tags` / `_unique`:
`Backtester` already carries `_trade_tags` / `_structure_tags` static methods,
and three names differing only by prefix at adjacent call sites would read
badly.

### The rename

`TradeRecord.tags` → `trade_tags`.  It had one production builder and three
test fixtures, all keyword constructions; no code read it.  `Summary` filters
receive `Trade` objects (`_filter_trades`, `summary.py:310-313`), so
`summary.py` cannot move, and `PositionBook.trade_history` keeps its name in
this batch.

### `LegSnapshot.tags` has no in-repo reader

Nothing under `backtester/signals` reads `tags` or `entry_date`; the grep is
empty.  The field is a documented analysis surface — the live tree now carries
the same labels the archive does — not a response to an existing consumer.
`component_pnls` stays the §3.12 stub: present as a dataclass default, never
filled, never removed.

### Test impact

`706 passed` → `712 passed, 2 warnings`.  Six new tests in
`tests/test_backtester.py::TestSnapshotLifecycleAndTagBags`:

1. all three snapshot levels carry `entry_date` and tags, plus the record's
   three tag fields;
2. a structure closed through `Trade.apply_deltas` survives in
   `structure_tags` and `leg_tags` (legs intact, size 0) while the live tree
   drops it;
3. dedupe within one bag, first-seen order preserved, and the same tag on two
   structures present in both bags;
4. a snapshot preserves duplicate leg tags;
5. `entry_date` is `None`, never `""`;
6. `hash(record)` succeeds with populated bags (used as a dict key).

The three `TradeRecord(...)` fixtures moved `tags=` → `trade_tags=`.

### Gates

```
Gate 1  Method A canonical SMA SHA (out-of-tree pre/post copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q   712 passed,
        2 warnings  (conda not on PATH -> documented env-python fallback)
Gate 3  grep counts (scope stated per row)
        backtest_engine.py  TradeRecord( kwargs: \btags= 0, trade_tags= 1
                            (seven kwargs, quoted in full below)
        tests/              \btags= in a TradeRecord( kwarg list 0
        backtester/         structure_tags 9 (6 field: snapshots 57/60/81/83,
                            engine 478/497; 3 are the pre-existing
                            _structure_tags method at 632/652/703)
                            leg_tags 4 (snapshots 57/84, engine 485/498)
        snapshots.py        exit_date inside TradeSnapshot / StructureSnapshot
                            bodies 0
                            component_pnls 1 (snapshots.py:15, unchanged)
        backtest_engine.py  or "" 0 (was 1 at :447)
                            dict.fromkeys inside _tag_tuple 0
                            (_tag_tuple body: return tuple(value or ()))
        reports/hit_ratio.py or "" 1, unchanged (outside this change)
Gate 4  snapshots.py CR 0 (47 -> 84 LF); backtest_engine.py CR 0 (736 -> 784 LF);
        this file CR = LF after the append (whole-file copy, no patch/git apply)
```

The `TradeRecord(` construction, quoted in full:

```
                TradeRecord(
                    trade_id=trade.trade_id,
                    entry_date=trade.entry_date,
                    exit_date=trade.exit_date,
                    trade_tags=_tag_tuple(trade.tags),
                    is_open=trade.exit_date is None,
                    structure_tags=structure_tags,
                    leg_tags=leg_tags,
                )
```

The checksum is inert by construction: the canonical signal reads none of the
new fields (`backtester/signals` has zero hits for `tags` / `entry_date`), and
`Summary` reads live `Trade` / `StrategyStructure` objects, not the record.  No
`git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree pre/post copies; repo `results/` not written.

## 2026-11-21 – `TradeRecord` deleted; the action log is the only history surface

### Prompt
Two parts, one diff.  `per_action_fill_status` gains the trade level it was
missing, then the derived per-trade record is deleted: the action log becomes
the only history surface, the live tree stays the only position surface.
Deleting the record is safe only because the fill map can now say which trade a
group committed to — `structure_id` already rode it, `trade_id` did not, and
nothing else on the record bridged an action to the trade it created.

### What changed
- **`backtester/actions.py`** — the `ActionGroupRecord` and `finalize`
  docstrings describe `{action_id: {trade_id: {structure_id: fills}}}`.
  Signature and validation are untouched.
- **`backtester/action_group_log.py`** — `_by_structure` and `_by_trade` are
  deleted with their append-time blocks; `by_structure` and `by_trade` scan
  `self._records`.  `append` now has no indexing block at all.
- **`backtester/backtest_engine.py`** — `_per_action_fill_status` gains the
  middle level via `setdefault(trade_id, {})`; `_fills_for_order` indexes one
  deeper; `_build_trade_history_snapshot`, `_unique_tags`, the `TradeRecord`
  import and the `trade_history_snapshot` variable are gone; the loop builds
  `PositionBook(portfolio_state)`.
- **`backtester/position_books.py`** — the `trade_history` field and the
  `TradeRecord` import are gone; the module docstring says position view.
- **`backtester/snapshots.py`** — `TradeRecord` is deleted, and the two
  snapshot docstrings that pointed at it now point at the log.
- **`design_notes.md`** — §3.7 is one projection plus one log; §3.9
  recovers continuation state from `PortfolioState` only.

### Why the record was deleted, not cached
`_build_trade_history_snapshot` walked every trade in `trade_history` and every
structure in `structure_history` on every loop day, rebuilding tuples that had
not changed since the day before.  Measured on the 5,000-position fixture:
**82.75 ms/day**, i.e. **206.9 s** over a 2,500-day run, for a view no
production reader consumes.

Caching it would have put a second stateful object beside an append-only log
that already holds the facts — a cache of a cache, with its own invalidation
protocol to get wrong.  If a scope lookup ever gets hot the cache belongs
**inside** the log (both accessor docstrings say so), never beside it as a
second record type.

### Why `trade_id` rode `per_action_fill_status`, not the group
A group can create more than one trade (two `NEW` + `TradeSpec` actions) and
can address others (one `UNWIND` per trade).  A group-level `_trade_ids` set
would be a second structure to keep in step with the fill map, and could not say
*which action* produced *which trade*.  The map is already per-action, so the
trade level goes there: both minted ids sit under the action that produced them,
at the depth the book has.

No field was added.  `ActionGroupRecord.__slots__` is unchanged:

```
    __slots__ = (
        "action_group",
        "_finalized",
        "_outcome",
        "_per_action_fill_status",
    )
```

### Why the innermost level is a dict of structures
A whole-book `UNWIND` is one action that closes every structure of every trade.
A trade holding two structures must keep both under its id; a single structural
level would silently overwrite the first with the second.  The fixture for
`test_a_whole_book_unwind_keeps_both_structures_under_the_trade` therefore opens
**two** structures — a single-structure fixture would pass even if the inner
assignment were wrong.

### `finalize` validates shape, not content — and stays that way
`finalize` checks that every `action_id` is present and that each value is a
dict; it does not care how many trades a value holds.  A "non-empty inner dict"
rule would be a behaviour change to a contract this task has no business
altering: `tests/test_actions.py::TestActionGroupRecord::test_failed_validation_leaves_the_record_unfinalized`
finalizes a `FILLED` record with `{"a1": {}}` and asserts it is accepted.  Under
the new schema that literal reads correctly as "action `a1`, no trades" — legal
by shape, unreachable in production.  `BLOCKED` stays `{}`.

### Why the scope accessors derive
A scope has two ways in: an action that names it, and a fill map that contains
it.  The fill map is written by `finalize`, i.e. **after** `append`, so an
append-time index would be silently incomplete for exactly the records this
change exists to make findable — the creating groups.  Both accessors scan
`self._records`: `by_structure` and `by_trade` return each record once, in
emission order, and cost O(records) per call.  **A cache inside the log is the
escalation path**; a second record type is not.

`by_structure` had no production caller either, and it was indexed from
`action.structure_id`, which a creating `NEW` never carries.  Leaving it indexed
while `by_trade` scanned would have left two accessors with different policies,
one of them blind to the structures it was supposed to find.  Both follow the
same rule now.

### What a signal uses instead: replay
A per-trade view is reconstructible from the log, not looked up:

- `entry_date` — the emission date of the creating group (a `NEW` action
  carrying a `TradeSpec`);
- `exit_date` / `is_open` — by replaying the commits in order and noting the
  one that emptied the trade;
- create-versus-address — from the action's own spec: `TradeSpec` creates,
  `trade_id` / `structure_id` address.

That is why the record could go: it stored a projection whose inputs are all
still on the log.

### `trade_history` inventory
`BacktestResult.trade_history` is now the only `trade_history` in the codebase
— the post-run tuple of live `Trade` objects.  `Backtester.trade_history` is its
internal accumulation list, and `Summary`'s parameter of the same name consumes
the result field.  `PositionBook.trade_history` is gone.

### `PositionBook` survives
Every one of its methods reads `self.portfolio_state` (`trades`,
`find_holding`, `_structure_index`, `resolve_structure`); the record was stored,
never read.  It is also the converter's address book — `resolve_structure` and
`structure_to_trade` are how a structure-scoped action finds its owner — so
deleting the book would delete live functionality, not history.

### Superseded from the previous round
The `TradeRecord` tag bags (`trade_tags`, `structure_tags`, `leg_tags`) and its
`is_open` / `exit_date` fields are gone with the type.  What survives is that
round's snapshot half: `entry_date` and `tags` at all three tree levels, still
normalised (never deduped) by `_tag_tuple`.  `_unique_tags` was the record's own
dedupe and went with it.

### Test impact
`712 passed` -> **`716 passed, 2 warnings`**.  Six deleted: the two
`TradeRecord` fixtures, the dedupe-within-a-bag test, the hashability test,
`test_trade_history_records_are_wrapped`, and
`TestBacktesterTradeHistorySnapshot` (it read `position_book.trade_history`);
`test_record_keeps_a_structure_that_has_fully_closed` lost its record half and
became `test_snapshot_drops_a_structure_that_has_fully_closed`, and
`test_missing_entry_date_...` lost its record half.  Ten added: six log-lookup
cases in `TestActionGroupLogLookups`, one `PositionBook` attribute case, and
four engine cases in `TestPerActionFillStatusDepth`.

### Gate 2b — where the surviving snapshot coverage lives
| assertion from the deleted record tests | now in |
|---|---|
| entry date and tags at all three levels | `TestSnapshotLifecycleAndTagBags::test_three_snapshot_levels_carry_entry_date_and_tags` |
| a fully closed structure is absent from the tree while `structure_history` keeps it | `TestSnapshotLifecycleAndTagBags::test_snapshot_drops_a_structure_that_has_fully_closed` |
| duplicate leg tags survive the snapshot | `TestSnapshotLifecycleAndTagBags::test_snapshot_preserves_duplicate_leg_tags` |
| a missing `entry_date` is `None`, never `""` | `TestSnapshotLifecycleAndTagBags::test_missing_entry_date_is_none_never_empty_string` |
| bag dedupe, bag ordering, record hashability | dropped with the code they covered (`_unique_tags`, `TradeRecord`) |

No `entry_date` or duplicate-tag coverage was dropped: both live in the four
snapshot tests above.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree pre/post copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q
        712 -> 716 passed, 2 warnings (conda not on PATH -> documented
        env-python fallback)
Gate 3  greps, scoped to backtester/ + tests/ Python sources
        TradeRecord 0 | _unique_tags 0 | _build_trade_history_snapshot 0
        _trade_ids 0 (no group-level field; __slots__ quoted above)
        _by_trade 0 as an attribute (8 name-only hits: five test names,
          summary._group_structures_by_trade x3)
        _by_structure 0 as an attribute (6 name-only hits: five test names,
          test_costs_are_keyed_by_structure_not_leg)
        _tag_tuple 4 (was 7: def + 3 snapshot calls; the other 3 calls sat
          inside _build_trade_history_snapshot and went with it)
        per_action_fill_status 47 (actions.py 18, action_group_log.py 5,
          backtest_engine.py 5, test_actions.py 7, test_backtester.py 12)
Gate 4  CR 0 before and after in snapshots.py (84 -> 49 LF),
        position_books.py (139 -> 140), actions.py (541 -> 551),
        action_group_log.py (153 -> 185), backtest_engine.py (784 -> 743);
        this file CR = LF after the append (whole-file write, no patch /
        git apply); tests/test_backtester.py stays CRLF (3201 = 3201)
```

Two rows are not greppable and were checked by inspection:

- **Every `finalize(` call passes the nested shape.**  The engine's single call
  is `action_record.finalize(execution_record.outcome, per_action)`
  (`backtest_engine.py:352`), where `per_action` is the builder's three-level
  map.  Sixteen calls sit in the tree: that one, eleven pre-existing test
  sites, and four added here — all four in `tests/test_actions.py`, in the
  log-lookup cases (one blocked group, three fill maps).  The engine cases in
  `TestPerActionFillStatusDepth` never call `finalize` themselves; they run
  `bt.run()` and the loop finalizes for them.  The test dicts are `{"a1": {}}`
  (x5, the pinned shape test included), `{}` (x4), `{"a1": {"T1": {"S1":
  ()}}}`, `{record.action_ids[0]: {}}`, three
  `{record.action_ids[0]: {"T1": {"S1": ()}}}`, and the `_finalize_filled`
  helper's `{action_id: {trade_id: {structure_id: (LegFill,)}}}`.
- **No `PositionBook(` takes a second positional argument, and no book receiver
  reads `.trade_history`.**  The one production construction is
  `PositionBook(portfolio_state)`; the 32 test constructions pass zero or one
  argument (the `(record,)` construction and its test are gone), and the two
  receivers that read `position_book.trade_history` were deleted with the
  record.

The checksum is inert by construction: the canonical signal reads only
`position_book.find_holding`, `Summary` reads live `Trade` objects from
`BacktestResult.trade_history`, and `backtester/signals` has no hit for
`trade_history` or `TradeRecord`.  No `git commit`, no push, no backups, no
in-tree scratch dirs; Gate 1 ran in out-of-tree pre/post copies; the repo's
`results/` was not written.

## 2026-11-22 – `find_holding` replaced by `holdings`; the signal states its own premise

### Prompt
`PositionBook.find_holding(ticker)` returned the first match and discarded the
rest, so the book decided which holding the caller meant.  The accessor is
replaced by `holdings(ticker) -> tuple[Holding, ...]`, `is_in_position` becomes
a boolean over it, and the singular accessor is deleted with no alias.  The
example signal takes `[0]` behind a guard that states its own assumption.  One
implementation, one diff, no decision changes: the canonical example holds each
ticker at most once, so the checksum is inert.

### What `find_holding` decided for the caller
A ticker is not a key.  Two structures can hold it, and one structure can hold
it twice (a spread in the same underlying).  The accessor answered "which
holding did you mean?" with "the first in book order" — silently.  A caller
could not tell a single holding from the first of several.  Its docstring's
"a first match is unambiguous" claimed for the book what was only true of the
run — one signal, one book — so the sentence described the book, not the
holding, and went with the method.

### What changed
- **`backtester/position_books.py`** — `holdings(ticker)` keeps the traversal
  (trades -> structures -> legs) but accumulates into a list and returns a
  tuple; `()` when flat.  `is_in_position` is `bool(self.holdings(ticker))`.
  `find_holding` is deleted, no alias.  The module docstring line that said
  `find_holding` enumerates on its own now names `holdings`.
- **`backtester/signals/sma_crossover.py`** — `held =
  position_book.holdings(ticker)`; entry gates on `not held`; the exit branch
  gates on `held`, guards `len(held) != 1`, then `holding = held[0]`.  Sizing,
  `reference_price_date`, tags and the explicit-address comment are untouched.
- **Tests** — 14 sites take `[0]`, 2 assert `== ()`; two tests renamed; the
  order test widened; two tests added (a two-leg holding, a double-held exit).
- **`design_notes.md`** — §3.7's `PositionBook` bullet states the traversal
  order, that every match is returned, and that choosing is caller policy; one
  sentence distinguishes the signal's guard from a rejection path.
- **This file** — the section and its TOC entry.

### Why the policy moved to the signal
Reporting is the book's job; choosing is not.  The book now answers "what do I
hold in this ticker?" completely, and the only caller that needs one holding
says so itself.  "One signal holds a ticker at most once" is a property of
`SMACrossoverSignal`, not of `PositionBook`: the book is shared by every signal
and the converter, and under multi-strategy runs it may hold two strategies'
positions in the same ticker.  Putting the choice in the accessor made every
caller inherit a policy none of them declared.

### The guard: an error, not a silent first match
```python
if last_short <= last_long and held:
    if len(held) != 1:
        raise RuntimeError(
            f"ticker {ticker!r} has {len(held)} holdings in the T-1 "
            f"position book; SMACrossoverSignal assumes one"
        )
    holding = held[0]
```
- `RuntimeError`, not `assert`: `assert` disappears under `-O`, and this is an
  invariant break, not a sanity check.
- The message names the ticker and the count, so a failing run says which
  ticker broke the premise and by how much.
- It lives in the exit branch because that is the only place a holding is
  dereferenced.  An up-cross day emits nothing and needs no check; hoisting it
  above both branches would fail a flat down-cross day for holding nothing.
- It is **not a rejection path**.  It makes no decision about whether to trade:
  it reports that the strategy's own premise is false.  The engine still has no
  strategy-layer check stage, and this `raise` does not become one — a signal
  that finds two holdings has a bug to fix, not an order to reject.

### Measured site counts
`grep -rn find_holding --include=*.py backtester tests` returned 22 lines
before the change:
- 18 call sites — 2 production (`sma_crossover.py:110`, and
  `position_books.py:81` inside `is_in_position`, deleted here) plus 16 in
  tests;
- 3 definitions — the method plus `test_find_holding_reports_address_and_leg`
  (`test_actions.py:748`) and `test_find_holding_uses_snapshot_order` (`:757`);
- 1 line that fits neither: the module docstring at `position_books.py:17`,
  prose rather than a call or a definition.  The code-line count is therefore
  21, and that prose line is the 22nd grep hit; it is rewritten in this diff.

The 16 test call sites split 14 / 2:
- 14 expect a holding -> `holdings(...)[0]`;
- 2 expect absence -> `holdings(...) == ()`, at `test_actions.py:745` and
  `:755`.  A blanket `[0]` would raise `IndexError` on exactly those two.

### Renamed tests
- `test_find_holding_reports_address_and_leg` ->
  `test_holdings_report_address_and_leg`.
- `test_find_holding_uses_snapshot_order` -> `test_holdings_use_snapshot_order`,
  now an order assertion over both holdings —
  `[h.trade_id for h in book.holdings("SPY")] == ["T1", "T2"]` — instead of a
  first-match assertion.  It pins a live contract (book order across trades)
  rather than the deleted first-match policy.

A surviving `def test_find_holding_*` would have failed Gate 3's
`find_holding -> 0` row, which is scoped to `tests/`.

### Widened semantic: a ticker held twice
Two structures holding the same ticker and one structure holding it twice are
the same case now: every holding is returned, in book order (trade insertion,
structure order, leg order).  New coverage:
- `test_holdings_returns_both_legs_of_one_ticker` — one structure, two SPY
  legs, `["L1", "L2"]` in leg order, `is_in_position` True;
- `test_a_ticker_held_twice_makes_the_exit_raise` — two trades holding SPY and
  a down-cross; the signal raises `RuntimeError`.

The second is the case the old accessor could not express: it returned the
first trade's holding and emitted an unwind for it, leaving the second position
silently in the book.

### `is_in_position` survives
Documented surface with **no production caller** — 4 sites before this change
(the definition plus three test calls), 5 after (the two-leg test is the fourth
call).  It survives because it answers the one question the old accessor
answered honestly: *is anything held?*  It no longer chooses a leg to do it.

### Breaking for external signals
`find_holding` was documented, so deleting it is a breaking change for any
signal outside this repo.  The migration is mechanical: `holdings(ticker)[0]`
where the caller already knew the ticker was held once, `holdings(ticker)`
where it did not.  No alias is provided — an alias would keep the silent
first-match policy alive under a new name.

### Test impact
`716 -> 718 passed, 2 warnings` (net +2: two tests added, two renamed).

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree pre/post copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q
        716 -> 718 passed, 2 warnings (conda not on PATH -> documented
        env-python fallback)
Gate 3  greps, scoped to backtester/ + tests/ Python sources
        find_holding 0 (no def test_find_holding_* either)
        holdings( 20 (1 definition + 19 calls: position_books 1,
          sma_crossover 1, test_actions 5, test_backtester 12)
        is_in_position 5 (1 definition + 4 test calls)
        Holding( 1 (the production construction; tests import it and use
          isinstance only)
Gate 3b grep -rn find_holding design_notes.md README.md -> 0
Gate 4  CR 0 before and after in position_books.py (141 -> 141 LF),
        sma_crossover.py (179 -> 185), design_notes.md (2733 -> 2743);
        this file CR = LF after the append (1656 -> 1813), whole-file copy,
        no patch / git apply; tests/test_backtester.py stays CRLF
        (3201 = 3201)
```

The checksum is inert by construction: entry requires `not held`, so the
canonical example's four tickers are each held at most once, and
`holdings(ticker)[0]` returns exactly the holding `find_holding` returned.  No
`git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree pre/post copies; the repo's `results/` was not written.

## 2026-11-22 – `PortfolioState` folded into `PositionBook`; one read-model module

### Prompt
`PortfolioState` was built to wrap **two** snapshots.  One was deleted in the
morning, so it wrapped one field behind a `None` check.  `PositionBook` now
carries the day and the trades itself, the three members with no production
caller and the cross-trade duplicate check are gone, and `snapshots.py` +
`position_books.py` collapse into `backtester/position_book.py`.  One diff, no
decision changes: `holdings` and `resolve_structure` return exactly what they
returned yesterday for every book the engine can build.

### Why the wrapper was a layer, not a type
A type is judged by what it protects.  Once the second snapshot went,
`PortfolioState` protected nothing: `PositionBook` read one attribute and
translated `None` into `()`, which is a guard clause, not an invariant.  Two
modules for one read model also cost two imports for one concept — a signal had
to know that the book and the node types it traverses lived in different files.
One module, one import, and the book's two lookups are the whole surface.

### What changed
- **`backtester/position_book.py`** (new) — `LegSnapshot`,
  `StructureSnapshot`, `TradeSnapshot`, `Holding`, `PositionBook`.  The book is
  `date: str | None = None` + `trades: tuple[TradeSnapshot, ...] = ()`, both
  fields; only `holdings` and `resolve_structure` are methods.  The module
  docstring states the read model in one paragraph: what the book holds, that
  history is the log, that it holds no live references, and that two lookups
  cover every reader.
- **`backtester/snapshots.py`, `backtester/position_books.py`** — deleted.
- **`backtester/backtest_engine.py`** — `_build_portfolio_state` →
  `_build_position_book(date) -> PositionBook`, returning
  `PositionBook(date=date, trades=...)`; the loop starts from
  `position_book = PositionBook()` and rebinds it at the end of each day, so the
  per-day `PositionBook(portfolio_state)` wrap disappears and nothing
  downstream unwraps an optional.
- **`backtester/order_conversion.py`** — import path only; `_structure_snapshot`
  loses the ambiguity sentence from its docstring, no code change.
- **`backtester/actions.py`, `backtester/signals/base_signal.py`** — import path
  only (`TYPE_CHECKING` and runtime respectively).
- **Tests** — every construction rewritten by its Phase 0 category: nested
  literals flattened, variable-then-wrap collapsed, the `_snapshot()` fixture in
  `test_actions.py` now returns a book.  Seven tests deleted, one added, three
  renamed.
- **`design_notes.md`** — seven non-§10 `PortfolioState` sites become
  `PositionBook`; §3.7's bullet names the book as one type with two lookups and
  states what `date` means; the project tree lists the merged module.  §10 is
  untouched except one word (below).
- **`README.md`** — the tree's `snapshots.py` + `position_books.py` entries
  collapse into one `position_book.py` line, described as the read model.
- **This file** — the section and its TOC entry.

### Why `date` stays
Fields and methods are judged differently.  A field is judged by whether the
data is complete, not by who reads it; a method must derive something the caller
would otherwise reimplement.  `date` is data the book legitimately has — it says
which day's closes and risk measures the snapshots carry — and it labels the
book in a traceback.  It has no production reader today; the docstring says
exactly which day it is (the loop day that built it, which the signal reads the
next morning as T-1) so the next reader cannot mistake it for "today".

### Why the three members went
`structure_to_trade` and `trade_id_for_structure` fed each other and had no
production caller once the duplicate validator was gone; `is_in_position` was
`bool(self.holdings(ticker))`, one expression over data the caller already has.
The documented-surface argument proves too much — every helper can be defended
by having been documented.  `is_in_position` went because `bool(holdings(t))`
reimplements nothing the caller could not write, and a second name for one
expression is a second thing to keep true.

### Why the duplicate check went — and where its replacement belongs
The check was the only detector of cross-trade duplicates.  Deleting it removes
detection, not correctness: the engine cannot produce the condition, because
ids are minted once, at `order_conversion._content_order`, and `StructureSpec`
carries none.  `_structure_snapshot` still rejects a resolved owner that
disagrees with the action's trade, so the addressed path stays fail-loud.  What
it does **not** catch is a duplicate whose first match happens to be the
addressed trade: that lookup passes, and the other copy stays untouched and
unreported.  If uniqueness is ever worth enforcing, the guard belongs on the
write side — `Trade.add_structure` — not in a read model that would then have to
scan the whole book on every lookup.

### The silent first-wins change
`resolve_structure` now early-returns on the first match instead of building a
book-wide index and raising when an id maps to more than one trade.  Two
consequences, both deliberate: a duplicate id across two trades resolves to the
earlier trade instead of failing the whole book, and an unrelated lookup can no
longer be dragged down by an ambiguity elsewhere.  The first is a behaviour
change with no producer; the second is the removal of a coupling that made every
lookup O(book) and every ambiguity everyone's problem.

### The file merge
`position_book.py` is the name because the file now holds the book, not just the
snapshot nodes.  A signal imports one module and gets both.  `Holding` comes
along — it is the book's return type, not a separate concept.

### Measured counts
| axis | before | after |
|---|---|---|
| `PortfolioState(` constructions | 20 (11 nested literal, 6 test variable-then-wrap, 1 engine builder, 2 standalone fixtures) | 0 |
| `PositionBook(` constructions | 35 (12 empty, 11 nested literal, 8 wrapped variable, 4 wrapped `_snapshot()`) | 29 |
| `.portfolio_state` sites | 9 (8 reads, 1 deliberate write in the frozen-field test) | 0 |
| `backtester.snapshots` / `backtester.position_books` imports | 7 + 9 | 0; 9 `backtester.position_book` imports |
| `_build_portfolio_state` sites | 1 definition + 7 test calls + 1 test name | 0 |
| tests | 718 passed | 712 passed (7 deleted, 1 added) |

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
                257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0
Gate 2  python -m pytest -q        718 -> 712 passed, 2 warnings
Gate 3  greps, scoped to backtester/ + tests/ Python sources
        \bPortfolioState\b 0
        _build_portfolio_state 0
        structure_to_trade 0 / trade_id_for_structure 0 / is_in_position 0
        _structure_index 0 / ambiguous 0 / "do not map to exactly one" 0
        backtester.snapshots 0 / backtester.position_books 0
        PositionBook( 29 (2 production, 27 tests: 13 empty, 11 one-line
          date+trades, 5 multi-line date+trades)
Gate 3b grep -n PortfolioState design_notes.md -> 13 lines, all §10, each
        naming StrategyPortfolioState or ActualPortfolioState
Gate 4  CR 0 before and after in position_book.py (new, 128 LF),
        backtest_engine.py (743 -> 742), order_conversion.py (438 -> 440),
        actions.py (551 -> 551), base_signal.py (73 -> 73), design_notes.md
        (2743 -> 2749), README.md (175 -> 174), test_actions.py
        (878 -> 829), test_order_conversion.py (1422 -> 1385),
        test_signal.py (458 -> 454), test_synthesis.py (169 -> 169);
        tests/test_backtester.py stays CRLF (3201 -> 3193 CR = 3193 LF,
        0 bare LF); this file 1813 -> 1952 lines, CR == LF after the
        append, whole-file copies only
```

The checksum is inert by construction: the canonical example never constructs a
book with a duplicate structure id, never reads `date`, and reaches positions
only through `holdings`, so the arithmetic cannot move.  No `git commit`, no
push, no backups, no in-tree scratch dirs; Gate 1 ran in out-of-tree pre/post
copies; the repo's `results/` was not written.

## 2026-11-23 – `class_ticker` vs `ticker`: typed identifiers

### Prompt
`instruments.csv` is a **class** table keyed by a symbol, and that same symbol
also names the specific instrument.  For equity spot the two coincide, so
nothing hurt; for futures the key would need one row per expiry, duplicating
multiplier and calendar.  The key was a class key wearing an instance symbol.
This change makes the class key explicit (`class_ticker`: the tradable product
code -- `ES`, `SPY`, an option root) and makes both identifiers distinct types,
so neither can be passed where the other is expected.  Arithmetic is untouched:
the canonical checksum is inert.

### What changed
- **`backtester/identifiers.py`** (new) -- `ClassTicker` and `Ticker`, each a
  frozen, orderable dataclass around one `value: str` with `__str__` returning
  it.  Not `str` subclasses and not `NewType`s, so equality with a plain string
  is false by design.
- **Reference data** -- `ticker` -> `class_ticker` in
  `market_data/instruments.csv`, `tests/test_data/instruments.csv` and the
  three inline fixtures (`test_backtester.py`, `test_csv_backend.py`,
  `test_data_view.py`).  Keys, values and row order unchanged;
  `series_meta.csv` untouched; both CSVs keep LF.  `_load_instruments` names
  the column in four places: the `required` list, the two `duplicated()`
  references, and the uniqueness message, which now says `class_ticker`.
- **`Contract`** -- `kw_only=True`; gains the required
  `class_ticker: ClassTicker`; `ticker` becomes `Ticker`.  Every other field
  keeps its type, requirement and default.  **`ContractSpec`** --
  `kw_only=True`; gains the required `class_ticker`; `ticker` becomes `Ticker`.
- **Two deliberate adaptations**, type only, not behaviour: the `underlying`
  fallback assigns `self.ticker.value`, so `underlying` stays `str`; the
  non-empty check is `isinstance`-typed and `value`-based, so `Ticker("")` is
  still refused and a bare string is refused by type.
- **`CONTRACT_SPEC_KEYS`** -- gains `class_ticker` as its first entry,
  matching `_spec_dict`'s emission order.  The constant is the reserved-key set
  `ContractSpec.params` may not use; without it a param named `class_ticker`
  passes `__post_init__` and `_spec_dict`'s params loop then overwrites the
  resolved key, yielding a contract whose class key disagrees with the row its
  multiplier, currency and calendar came from.
- **Pricer boundary** -- `_spec_dict` emits `spec.class_ticker.value` and
  `spec.ticker.value`, so a leg dict stays uniformly plain strings;
  `_build_contract` wraps both at the dict -> object boundary, direct-indexed;
  `_INFRA_KEYS` gains `class_ticker`.  `_new_order_leg` looks the reference row
  up by `spec.class_ticker`, never by the instrument symbol.
- **Reference-data signatures** -- `DataFeed.get_instrument_metadata` and
  `CsvBackend.get_instrument_metadata` take a `ClassTicker`, and
  `CalendarProvider.is_instrument_tradable` takes one too.  The backend's
  instrument dict stays string-keyed and is indexed by `.value`;
  `get_series_calendar` and the three read methods keep `str`.
- **Signal layer** -- `BaseSignal.is_tradable(date, class_tickers:
  list[ClassTicker])`.  `SMACrossoverSignal` keeps its configured `list[str]`
  and converts in one commented place (`_class_of`), the single point where
  class and instance are asserted to coincide; `_long_spec` wraps both
  identifiers.  `holdings`, the `DataView` reads and `ticker_currency` keep
  taking the configured `str`.
- **Position** -- `_build_position_book` writes `contract.ticker.value` into
  `LegSnapshot.ticker`.  `PositionBook`, `holdings(ticker: str)` and every
  `LegSnapshot` field are untouched.
- **`.value` and the wrap** -- nine data-cell sites (the `underlying` fallback,
  the spec validation, the two `_spec_dict` emits, both equity-pricer reads,
  the summary row, the snapshot build, the reference-row lookup and
  `LegState.__repr__`), plus `.value!r` in the ten message interpolations that
  print an identifier, so no object ever renders as `Ticker(value=...)`.
- **Tests** -- 60 `Contract(` and 28 existing `ContractSpec(` sites now pass
  identifiers; 21 of the spec sites were positional and became keyword.
  ~26 assertions compare against `Ticker(...)`, or read `.value` where the
  value feeds a tuple, a `sorted` or a string-keyed dict.  Stub feeds and the
  signal's calendar stub normalize at their own boundary, so their dicts and
  sets stay declared with plain symbols.
  `examples/sma_crossover_example.py` needed no edit: its ticker list is the
  configured `str`.
- **Docs** -- `design_notes.md` §2 tree, §3.1 identifier model, §3.1's
  deferred-path paragraph (now "reference lookup is a class lookup": the class
  row carries the terms for any product, and only **instance identity** for
  tickerless contracts stays deferred), §3.5 data-vs-tradable passage, the
  `_INFRA_KEYS` list and §8.1 CSV schema line; `README.md` tree;
  `docs/phase2_plan.md`'s deferred item becomes "OTC instruments (class row,
  pricer, tickerless instance identity)"; the `data_feed` /
  `calendar_provider` parameter docs name the vocabulary (product root / spot
  symbol / option root) and record that a contract code may act as its own
  class key until futures land.

### Test impact
`712 passed, 2 warnings` -> `720 passed, 2 warnings`.  The +8 are
`tests/test_identifiers.py` -- seven cases, one per property: construction,
`__str__`, inequality with a plain string (and non-`str` subclassing),
cross-type inequality, hashability as a dict key, ordering, and equal values
comparing and hashing equal -- plus one new parametrization of the reserved-key
refusal (`class_ticker`).  No test was deleted or skipped; the two warnings are the two
pre-existing execution warnings.  What moved inside the count: the 88
construction sites above, the six `test_signal.py` `is_tradable` calls, the
signal calendar stub's `(ticker, date)` set, the `_REFERENCE` / `_instruments`
reference-row lookups that now normalize a `ClassTicker`, and the ~26
assertions.  The example's ticker list did **not** move: the signal is
configured with plain `str`s.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
                257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0
Gate 2  python -m pytest -q            712 -> 720 passed, 2 warnings
Gate 3  CONTRACT_SPEC_KEYS[0] == "class_ticker" -> yes; the constant is what
          closes the `params` spoof on the reference-data key
        header sweep: `\bticker\b` on an instruments.csv header line -> 0
          (the word boundary does not match inside `class_ticker`)
        f"{...ticker!r}" on an identifier object -> 0; the three remaining
          `ticker!r` hits are str (series key, DataView price read, configured
          signal symbol)
        `class_ticker` in Contract.params -> 0 (_INFRA_KEYS)
        backtester/data/ importing actions -> 0
        backtester/__init__.py -> 0 bytes
        is_tradable(..., ["..."]) with a string list -> 0
Gate 4  line endings unchanged: every touched file LF (CR 0) except
        tests/test_backtester.py (3,193 -> 3,302, CR == LF),
        docs/phase2_plan.md (87, CR == LF, unchanged) and this file
        (1,952 -> 2,080, CR == LF after the append); both on-disk
        instruments.csv files stay LF (CR 0)
```

The checksum is inert by construction: the canonical example resolves each
ticker through the same reference row it did before, `holdings` matches on the
same string, and every value that reaches arithmetic is `.value`d at the same
boundary.  No `git commit`, no push, no backups, no in-tree scratch dirs;
Gate 1 ran in out-of-tree pre/post copies and the repo's `results/` was not
written.


## 2026-11-24 – Fill prices travel with their deltas; the commit preflight goes

### Prompt
Four changes in one diff: `apply_deltas` takes a `(delta, price)` pair per leg
so commit stops writing `current_price`; `_assert_commit_preconditions` is
deleted; `BacktestResult` gains `action_group_log`; the `Flow A` token is
removed and the docs the other three changes falsify are corrected.

### What changed

**Sections 1-2 – the mark was carrying the fill price.**  `_commit_apply`
wrote every fill's price into `leg.current_price` before calling
`apply_deltas`, and `apply_deltas` read that field back as the weight for a
growing leg.  The mark was doing two jobs: the leg's mark-to-market price, and
a one-shot channel for the execution price of its fill.  That was *inert* only
because `SimulatedExecution` fills at the loop day's close while
`_compute_pnl_for_date` has already marked the leg at that same close — fill
and mark coincided to the bit, so no test could tell them apart.  The moment
they diverge (slippage, a next-open fill, any backend that fills away from the
close) the reuse re-marks the units that were already open: `entry_price` gets
weighted with a price those units never traded at.  It also leaked into
`LegSnapshot.current_price` — the book tomorrow's signal reads would carry
a fill price disguised as a mark — and it was never rolled back, so a
mid-commit abort left the leg's mark overwritten.

The fix is one `(signed_delta, price)` pair per leg.  The price feeds only the
entry-price weighting on a leg that grows; a reduction ignores it.
`current_price` is neither read nor written, so commit writes exactly
`entry_price` and `current_size`, and `current_price` has two writers left: the
daily P&L step and structure creation.

A pair sequence rather than parallel `deltas` / `prices` arguments: two lists
that must stay index-aligned are the shape this codebase keeps deleting (the
spec/leg parallel arrays, the action→order side table, `leg_size_changes`),
and the two lengths would need checking separately.  The pair is a plain
2-tuple or 2-list, no new element type; a bare float is a `TypeError` naming
the structure and the leg, not a silent unpack.

**Section 2 – the preflight.**  `_assert_commit_preconditions` is deleted
with its call site and its `OrderSide` import; `_apply_fill_prices` becomes
`_assert_fills_match` (the same two checks, no writes).  It went *after* the
mark fix on purpose: while the fill price travelled through `current_price`,
the preflight was the last thing between a bad commit and a corrupted mark,
because it was the only code that ran before any write.  Once commit's first
write is its first useful write, each check can sit where its fact is used, and
the tripwire reduces to duplication.

| condition | successor |
|---|---|
| trade resolvable in the live book | `_commit_apply` → `ValueError` "is not in the live book" |
| structure active in that trade | `_commit_apply` → `ValueError` "is not active" |
| fill count == structure leg count | `_assert_fills_match` → `RuntimeError` "leg count does not match its fills" |
| order leg ticker == structure leg ticker | `_assert_fills_match` → `RuntimeError` "does not match" |
| fill ticker == structure leg ticker | `_assert_fills_match` → `RuntimeError` "does not match" |
| `reducing and quantity > abs(current_size)` | `apply_deltas` → `RuntimeError` "would flip" (magnitude only) |

The fourth row is implied rather than re-checked.  `_probe` builds every fill
from its own order leg's `complete_contract(...)` output, under this assertion:

```python
            if completed.ticker != leg.contract.ticker:
                raise RuntimeError(
                    "complete_contract changed the contract's ticker"
                )
```

So `fill.contract.ticker == order_leg.contract.ticker`; `_assert_fills_match`
compares `fill.contract.ticker` to `structure_leg.contract.ticker`; therefore a
fill that matches the structure leg matches the order leg too, and the
preflight's separate order-leg comparison is implied.  Position is preserved
because conversion builds order legs in structure-leg order (`_delta_legs`,
`_full_close_legs`) and `_probe` builds fills in order-leg order.  The narrow
statement stands on its own: the order-leg ↔ structure comparison is
dropped; fill ↔ structure is what remains.

`reducing` was a predicate that gated the magnitude branch, not an assertion: a
non-reducing order raised nothing in the preflight, and its only direction
statement was that an order which reduces is one whose side opposes the
position.  Direction is therefore not lost by deleting the branch —
conversion's `_delta_legs` emits only growing deltas for an add and only
reducing deltas for an unwind — and no direction guard is added at commit.

One behaviour does change, recorded here rather than hidden: an over-close
whose magnitude is inside `rel_tol=1e-9` of the position is now treated by
`apply_deltas` as an exact close and zeroes the leg instead of raising.  No
test and no production path produces one — conversion emits `-size_i`
exactly for a full close and a strictly smaller magnitude for a partial unwind
— so the tolerance branch stays book-level only.

**Section 3 – `BacktestResult.action_group_log`.**  Added as
`action_group_log: tuple = ()` immediately after `execution_log`.  Tuple, not
the live `ActionGroupLog`, and the same declared shape as `execution_log`'s
`tuple[ActionGroupRecord, ...]`: the result is a frozen snapshot, and a
consumer that walks both logs should not have to know that one is an object and
the other a tuple.  Both constructions are keyword and every field after
`last_processed_date` has a default, so the insertion is invisible to existing
callers.

The argument for the field is silent failure, not convenience.  A synthesis
rule already receives `ctx.action_group_log`, so a rule can read history today;
a rule rehydrated against a `BacktestResult` (a continuation, a replay, an OOS
aggregation) would get no log at all and emit a group that duplicates or
contradicts history with nothing raising.  Resuming a run from a result is
**not implemented** — `run()` resets its logs and book unconditionally
— and is registered under Phase 3 Task 2, whose bullet now names both logs
and the mapping as the seed.

**Section 4 – `Flow A`.**  The token is deleted from `backtest_engine.py`,
`execution.py` and §3.9.  It is a label from the archived 5b-1 review
("Persistence/authority split (Flow A)") and has no definition anywhere in the
live tree, so a reader who meets it has to leave the code to learn that it
means "the backend decides, the engine commits only on `FILLED`" — which
the sentence around it already says.  The archive is untouched.

**Docs.**  `design_notes.md`: §3.1 (`current_price` is the mark, not a
channel), §3.3 (`apply_deltas`'s argument and the no-write rule, plus
`Trade.apply_deltas`'s pass-through), §3.9 (fail-loud with no preflight;
`pnl_calculator` is not what collects valuation data; the decomposition block
marked not-built with the `__init__` gate named as the loud path; `(Flow A)`
dropped; unwind pairs; the result's field list; the "self-contained for
resuming" claim withdrawn), §3.14 (both logs and the mapping, no cost event
logs), §3.15 (the result tree).  `docs/phase3_plan.md` Task 2 gains the
continuation bullet; `docs/phase2_plan.md` Task 5's Book & Commit bullet says
the fill price travels with the delta.  `README.md` unchanged — its
pipeline diagram never names `apply_deltas`.

**Follow-up batch.**  §3.1's `current_price` bullet is reworded: creation
runs inside commit, so "written by the daily P&L step and at creation, never by
commit" contradicted itself.  A new leg is initialised to its fill price with a
0.0 entry-day P&L precisely because commit never re-prices; the field is never
rewritten when deltas hit an existing leg.  The creation-time mark convention
under a divergent-fill backend is registered in `docs/phase2_plan.md`'s
**Deferred** list rather than fixed: the gap is zero while fills land at the
close, and closing it would mean re-pricing at commit, which §3.9 forbids.
`apply_deltas` now rejects a non-numeric price: a reduction never reads the
price, so the shape check alone left that case silent.

### Test impact
`720 passed, 2 warnings` → `724 passed, 2 warnings`: net +4, being four new
`apply_deltas` tests and one new `TestCommitUsesTheFillPriceNotTheMark`, minus
`TestCommitPreconditionSuccessBranch`.  34 `apply_deltas` call sites rewritten
across five files — 15 in `test_strategy_structure.py`, 11 in
`test_trade.py`, 5 in `test_order_conversion.py` (through a new
`_leg_deltas(order, structure)` helper), 2 in `test_summary.py`, 1 in
`test_backtester.py`.  The four commit-guard tests keep their names and their
`_commit_order_group` calls; only the expected exception and match moved
downstream.  `test_unwind_applies_fills_then_applies_deltas` became
`test_unwind_passes_fill_prices_to_apply_deltas` and now asserts that the pairs
carry the fills' prices.  The new wiring test was checked against a mutant that
threads `leg.current_price` instead of the pair price: it fails with
`106.666...` where it expects `133.333...`.  No test was skipped or deleted
except the preflight's success-branch pin, which had no subject left.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
                257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q
        720 -> 724 passed, 2 warnings (the two pre-existing execution warnings)
        34 apply_deltas call sites rewritten
Gate 3  sweep, backtester/ + tests/ Python sources
        _apply_fill_prices                        0
        _assert_commit_preconditions              0
        `commit invariant violated`               0
        leg.current_price in apply_deltas         0
        Flow A (backtester/ + design_notes.md)    0
        current_price writes in backtest_engine   2  (P&L step, structure creation)
        BacktestResult( without action_group_log= 0
```

The checksum is inert by construction: `SimulatedExecution` fills at the loop
day's close, which is exactly the value the P&L step has already written into
`current_price`, so replacing the mark with the fill price changes no
arithmetic in the example.  No `git commit`, no push, no backups, no in-tree
scratch dirs; Gate 1 ran in an out-of-tree copy and the repo's `results/` was
not written.

## 2026-11-24 – Risk measures become position risk; `valuation_data` is renamed

### Prompt
One implementation, one diff: the risk step stores `measure × multiplier ×
current_size`; a structure flattened at commit is padded with `0.0`; and
`LegState.valuation_data` / `BasePricer.valuation_data` become
`risk_measures`. The design notes are corrected so `pricing_inputs` owns the
counterfactual curve valuations, and `trade_breakdown` joins `DataExtractor`
as the second deferred inspection surface.

### What changed

**Section 1 – the scaling defect.**  The risk path stored whatever the pricer
returned, undivided. That reads as a per-unit greek: `delta` was a delta per
unit, while `daily_total_pnl` beside it was money. Nothing reconciled the two.
Three facts made the gap a defect rather than a convention:

- `Contract.multiplier` is per contract, and conversion explicitly permits a
  structure to mix them: `_assert_homogeneous` compares underlying / asset_class
  / instrument / currency and deliberately **not** multiplier, so one structure
  may hold contracts with different multipliers. A structure-level sum of
  per-unit greeks is therefore meaningless in exactly the case the framework
  allows.
- `summary.py:475-476` already treats a `*_ts` series as money: it multiplies
  the converted series by the FX factor directly, with no multiplier and no
  size. That is only valid if the series is already position-level.
- `summary.py:193-195` builds `pd.Series(ts_list, index=gross.index)`, so the
  measure series is a per-date series *of the structure's P&L dates* — the same
  money axis, not a per-unit axis.

The scaling therefore happens at the recording site and nowhere else. Pricers
stay per-unit for the same reason `price()` is: the engine already owns
`multiplier × current_size` in the P&L step, and a pricer that baked the
multiplier in would make `price()` and `risk_measures()` disagree about what a
"unit" is. `compute_cost_exposure` is the counter-example and stays untouched:
`vega_per_contract` keeps the multiplier inside and divides by size, and it is
**not** the template — it answers a different question (cost per contract) for a
different consumer (the cost model), and no engine path reads it.

The scale factor is computed once per leg per day, before the append loop:

```python
                        scale = (
                            leg_state.contract.multiplier
                            * leg_state.current_size
                        )
```

`current_size` is the post-commit size because the step runs after commit — a
position opened or grown today is risk today, which is the same premise §3.9's
"post-trade portfolio" note already states. Nothing else in the method moves:
the `prior_len` backfill and the missing-key `append(float("nan"))` keep their
behaviour, so a gap is still a gap and not a zero.

**Section 2 – the closing day.**  `_commit_apply` → `Trade.apply_deltas` removes
a structure from `active_trades` the moment it goes flat. The risk step later
the same day iterates `active_trades`, so it never sees that structure again and
its series ends one value short of `daily_total_pnl`. `Summary` then raises
`ValueError: Length of values (n) does not match length of index (n+1)` from the
`pd.Series(ts_list, index=gross.index)` line above — a crash in reporting, one
day after a perfectly ordinary close.

The pad is `0.0`, not `NaN`: a closed position's risk is exactly zero, whereas
`missing_data_mode='all'` forward-fills `NaN` under the assumption that a gap is
a *missing observation*, and would carry the previous day's delta into the day
the position no longer exists — a stale exposure that never decays. The pad runs
in `_commit_apply` right after `trade.apply_deltas(...)`, guarded by
`structure.is_flat`, over every leg and every series:

```python
            if structure.is_flat:
                for leg in structure.legs:
                    for series in leg.risk_measures.values():
                        series.append(0.0)
```

That makes the series have exactly two writers — `_compute_risk_for_date`
(appends the day's scaled value, or `NaN` for a gap) and `_commit_apply` (appends
the closing zero) — and both write through the same `risk_measures` dict, so a
new measure key can never be born on the closing day. A structure created and
flattened within one day has no series yet (`risk_measures == {}`), so the pad
loop is a no-op and the series simply never starts: there is no day on which
that leg was alive at a risk step.

**Section 3 – the rename.**  `LegState.valuation_data` → `risk_measures`,
`BasePricer.valuation_data(...)` → `risk_measures(...)`, `EquityPricer` likewise;
`AssetClassConfig.risk_measures` and `LegSnapshot.risk_measures` keep their
names, so the three now agree about what the word means. 47 sites: 12 in
`backtester/`, 21 in `tests/`, 14 in `design_notes.md`; zero in `README.md`,
`examples/` and `scripts/`.

The old name was wrong once the curve quantities moved out. "Valuation data"
covered two populations that are not interchangeable — additive risk (delta,
gamma, vega) and non-additive pricing observations (implied vol, forwards, and
the counterfactual `T_price_curve_T-1`). Only the first may be summed across a
structure's legs, and the engine sums it. §3.12's `compute_component_pnl` keeps
its shape; only its two data parameters are renamed, to
`prev_risk_measures` / `current_pricing_inputs`, so the signature stops claiming
that curve data arrives through the risk series.

**Unpickling caveat.**  `LegState` is a plain dataclass, so a pickle written by
an older tree restores a `__dict__` that carries `valuation_data` and no
`risk_measures`; the first read raises `AttributeError: 'LegState' object has no
attribute 'risk_measures'`. The failure is loud but points at the read, not at
the rename. No migration is written: nothing in this repo persists `LegState`
(§3.14 describes serialization as a capability the caller may use, `results/`
holds regenerated reports, and the engine has no on-disk format), so there is no
artifact to migrate.

**Section 4 – the two deferrals.**  `trade_breakdown` (§3.10) gains a
`> **Phase status:**` block, and `DataExtractor`'s (§3.11) is extended to name
its twin; `docs/phase2_plan.md`'s Deferred list now carries all three inspection
gaps (`DataExtractor`, `cost_data_gaps`, `trade_breakdown`). Both are the
structure-level and leg-level drill-down surfaces, and neither exists. Until one
lands, answering "what did this leg do on this day" means walking
`BacktestResult.trade_history` by hand; `missing_data_mode='per_leg'` is the only
structure-level daily matrix the framework produces, and it answers a different
question (which days are missing) rather than exposing per-leg detail.

**What Phase 0's gate missed.**  Four prose spellings of the retired name were
caught on review, and the widened sweep found four more (§3.1's overlap note and
terminology block, §3.10's two `*_ts` glosses): Gate 3 tested the identifier
`valuation_data`, so prose saying the same thing in words passed. That is the
transferable lesson — a gate defined on an identifier inherits the identifier's
blind spot.

### Test impact
`724 passed, 2 warnings` → `726 passed, 2 warnings`: +2, the new
`TestRiskMeasureRecording`. `_RiskPricer` moves out of `TestSnapshotRiskMeasures`
to module level (two classes now share it) and passes
`multiplier=leg_dict["multiplier"]` into the `Contract`; without that, the
multiplier case reads 1.0 and cannot see the scaling at all. The four
`TestSnapshotRiskMeasures` assertions move from `0.5` to `50.0` — the stored
value is now `0.5 × 1.0 (TEST) × 100 units`. `test_missing_latest_value_is_omitted`
keeps its `NaN` expectation.

`test_multiplier_scales_the_stored_measure` is the only test that pins
`contract.multiplier`: open `TESTX` (50x) at size 100, expect `[2500.0] * 4` and
a snapshot of `{"delta": 2500.0}`. Delete the `contract.multiplier` factor from
`scale` and every other test still passes — which is why it exists.
`test_closing_day_is_padded_with_zero` asserts the series is non-empty **before**
it asserts `len == 3` and `[50.0, 50.0, 0.0]`, so the failure it produces when
the pad is removed is a length mismatch, not a `KeyError`; it then runs
`Summary.generate` with only `trade_summary` enabled and asserts the report is
produced, which is the crash the pad prevents.

`trading_days` drive the counts: `2024-01-02 .. 2024-01-05` is four risk steps
for a structure that stays alive, three for one that closes on `2024-01-04`.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
                257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q
        724 -> 726 passed, 2 warnings (the two pre-existing execution warnings)
Gate 3  sweep, backtester/ + tests/ + design_notes.md + README.md
        valuation_data                            0
        valuation data / -data in prose           0  (widened sweep)
        building-block data in §3.12              0  (widened sweep)
        append(val * scale)                       1
        append(float("nan")) on risk_measures     1  (no * scale)
        series.append(0.0) in _commit_apply       1  (guarded by is_flat)
        writers of risk_measures                  2  (_compute_risk_for_date,
                                                     _commit_apply)
        T_price_curve                             in §3.6 pricing_inputs only
        risk_measures definitions                 5  (AssetClassConfig, BasePricer,
                                                     EquityPricer, LegState,
                                                     LegSnapshot)
        trade_breakdown / DataExtractor           phase-status blocks present;
                                                  0 in .py
```

The checksum is inert by construction: every pricer in the example returns `{}`
for both methods, `risk_measures` is empty in the example's config, and no
structure closes with a non-empty series — so no arithmetic reaches the dump.
`compute_cost_exposure` is byte-identical. No `git commit`, no push, no backups,
no in-tree scratch dirs; Gate 1 ran in out-of-tree copies and the repo's
`results/` was not written.

## 2026-11-27 – Dataset unit and missing-data mode names

### Prompt
`Summary`'s dataset parameter was still `leg_data` although the rows have been
structures since the cost/execution restructure, and `missing_data_mode` still
accepted `'any'` / `'all'` / `'per_leg'` with `'any'` swallowing any string it
did not recognise. Rename the dataset to `structure_data` and the modes to
`allow_partial` / `all_or_nothing` / `unaggregated`, and validate the mode in
`__init__`. The modes keep their behaviour; the only behavioural change is that
an unknown mode now raises. One implementation, one diff; the checksum must stay
inert.

### What changed
- **`backtester/summary.py`** — `leg_data` → `structure_data` (27),
  `base_leg_data` → `base_structure_data` (14), `leg_currency` →
  `structure_currency` (8), `legs_key` → `structures_key` (6), `trade_legs` →
  `trade_structures` (3), `filtered_leg_data` → `filtered_structure_data` (2),
  `filtered_base_leg_data` → `filtered_base_structure_data` (2),
  `_base_leg_data` → `_base_structure_data` (1); `_convert_structure_to_base`'s
  `leg` parameter → `row` (the declaration and four body references) and
  `get_trade_totals`' `legs` local → `structures` (4 sites). The
  `#: Legacy attribute name` comment above the attribute goes — it is no
  longer a legacy name, it is the name.
- **`backtester/reports/`** — the third `build` parameter in `_base.py` and all
  seven overrides, plus every body reference: 31 `leg_data`, 2
  `_base_leg_data`, 2 `trade_legs`. `by_underlying.py` now reads
  `summary._base_structure_data`; its local `base_dataset` keeps its name
  because it *is* the base dataset, not the structure dataset.
- **`tests/`** — the two `build` stubs, the three `captured["leg_data"]` dict
  keys and the one assignment that feeds them, four mode values, one comment,
  `_base_leg_data` (4 in `test_summary.py`, 1 in `test_backtester.py`), the
  renamed `test_missing_rate_nan_gap_unaggregated_mode`, and one new
  parametrized test.
- **Docs** — `design_notes.md`'s mode list, its three mode bullets, the
  alignment-implementation and extensibility paragraphs, the dataset-unit
  paragraph, §3.10 steps 2 and 4, and the two phase-status notes;
  `docs/phase2_plan.md:83`.

### Evidence
The gate's scope, swept rather than enumerated:

```
grep -o "[A-Za-z_]*leg[A-Za-z_]*" --include=*.py -r backtester/ tests/
```

42 files, 1,370 tokens, every one classified as row-denoting or genuine-leg
before anything was edited. The files that may change carry:

| file | token | n | verdict |
|---|---|---|---|
| `summary.py` | `leg_data` | 27 | rename |
| | `base_leg_data` | 14 | rename |
| | `leg_currency` | 8 | rename |
| | `leg_series` | 7 | **preserve** |
| | `legs_key` | 6 | rename |
| | `leg_state` | 4 | **preserve** |
| | `trade_legs` | 3 | rename |
| | `filtered_leg_data` | 2 | rename |
| | `filtered_base_leg_data` | 2 | rename |
| | `per_leg` | 1 | rename |
| | `_base_leg_data` | 1 | rename |
| `reports/` | `leg_data` | 31 | rename |
| | `_base_leg_data` | 2 | rename |
| | `trade_legs` | 2 | rename |
| `tests/` | `leg_data` | 6 | rename |
| | `_base_leg_data` | 5 | rename |

Two tokens get a per-site verdict rather than a blanket one — they are the
only two where the noun is sometimes right:

| token | sites |
|---|---|
| `leg` | 150, 157 **preserve** (the two protected messages); 418, 421, 441, 444, 451, 464×2, 471, 473, 490, 493 rename |
| `legs` | 90, 140, 142, 163, 184 **preserve** (`structure.legs`, `"has no legs"`); 14 rename (comment), 391–394 rename (loop local) |

The sweep is case-sensitive, so `LegState` / `LegSnapshot` / `LegSpec` never
appear in it. That absence is not evidence: they are preserved by decision, and
so are `leg P&L series lengths differ`, `leg P&L indexes differ`,
`structure.legs`, `"has no legs"`, `leg_series`, `leg_state` and `leg_id`. A
structure still holds legs, and the message on a length mismatch is about *those*
legs, so the noun stays correct in all of them. Only the dataset-level name was
wrong.

### Two things the sweep found that a remembered list did not
`filtered_base_leg_data` is a distinct identifier, not a variant spelling of
`base_leg_data`. A rename driven by the names one remembers — `leg_data`,
`base_leg_data`, `legs_key`, `trade_legs` — leaves it behind, and it is exactly
the shape a partial rename hides in: built on one line, consumed two lines
later, never imported, never asserted on directly. Nothing fails until the
report tree is walked with a filter, which is the least-exercised path in the
file.

The second find is `tests/test_summary.py:446` and `:553`: two test-local
`BaseReport` subclasses that redeclare `build` with the old parameter name. They
cost nothing to miss and nothing to fix, which is the point — they only appear
if the sweep covers the gate's scope instead of a file list.

### Why the identifier survived the unit change
The cost/execution restructure renamed the *functions* —
`_extract_structure_data`, `_group_structures_by_trade`,
`_adjust_for_missing_structures`, `_build_base_structure_data` — because a
function name is what a reader greps for and what an error message names. A
parameter and a chain of locals are not: `leg_data` sat inside a body that
already said "structure" three times, type-checked identically under either
name, and never appeared in a traceback the way a function name does. "Leg" also
stayed *correct* one level down — a structure holds `LegState` objects and
aggregates their `daily_total_pnl` — so the word never looked out of place at
the boundary where the unit had changed. That is the general shape of a
surviving name: the vocabulary is renamed where it is read, not where it is
passed.

### Validation
`__init__` now refuses anything outside the three modes:

```python
        mode = spec.get("missing_data_mode", "allow_partial")
        if mode not in {"allow_partial", "all_or_nothing", "unaggregated"}:
            raise ValueError(
                f"unknown missing_data_mode {mode!r}; expected "
                f"'allow_partial', 'all_or_nothing' or 'unaggregated'"
            )
        self._missing_mode = mode
```

`spec.get("missing_data_mode", "any")` made every unrecognised string behave as
the default: a hyphenated `'all-or-nothing'`, a stale spec still saying `'any'`,
a typo in a report config. The three modes differ in exactly the place a user
cannot check by eye — whether a gap day is zero, absent, or `NaN` — so a silent
default converts a wrong answer into a plausible one. The new test pins the
refusal for all four spellings, including the two retired values, because the
retired values are the ones an old spec will actually contain.

### `all_or_nothing`: what the code does
§3.10 said the zeroed day is "deferred to the next valid day via
cumsum-drop-diff". Measured on one trade holding two structures, `AAA` with a
genuine gap on day 2 and `BBB` with data every day:

```
before adjust   s_AAA  [0, 10, NaN, 30]      s_BBB  [0, 5, 7, 9]
after  adjust   s_AAA  [0, 10, 0,   30]      s_BBB  [0, 5, 0, 16]
trade total      0   15   0   46             (sum 61.0 either way)
```

`_adjust_for_missing_structures` builds one trade-wide mask, drops the masked
labels from **each** structure's cumulative sum and differences back, so `BBB`'s
7.0 on the masked day reappears inside the 16.0 on the next day and the trade's
total is 61.0 before and after. The values are re-timed, not lost: the day
reports zero for the trade, and every structure's value for that day lands on
the next valid day. §3.10 step 2 now says that, and drops the "any leg / all
legs" phrasing. §1288 and §1294 already said "deferred"; they were right.

The same paragraph now also states what happens to risk series in each mode,
because the asymmetry is a defect, not a design choice: in `all_or_nothing`
`_adjust_for_missing_structures` forward-fills `*_ts` (`ffill()` then
`reindex(fill_value=0.0)`), while under `allow_partial` `get_daily_series`
zero-fills them (`fillna(0.0)`), so an unknown risk day reports as a measured
zero.

### Two registered, untouched defects
1. **`unaggregated` returns the wrong shape.** `get_daily_series` is annotated
   `-> pd.Series`; its `unaggregated` branch returns `pd.concat(...)`, a
   `DataFrame`. No report consumes a 2-D result — the branch is reachable only
   by calling the helper directly, which is what
   `test_missing_rate_nan_gap_unaggregated_mode` does. `docs/phase2_plan.md:83`
   now records this instead of the retired "`per_leg` name is legacy" note.
2. **Risk series are zero-filled under `allow_partial`.** Described in the
   paragraph above; `design_notes.md` §3.10 now names it a separate defect
   rather than leaving it implied by "left raw".

Neither is fixed here. Both are behavioural, and this diff is a rename.

### Line length
The new identifiers are two to five characters longer, which pushed five
`summary.py` lines past 80 columns (pre-image 11 lines > 80, max 90; post
16, max 95; no configured limit). Those five are wrapped and no formatter
was run, so the eleven lines that were already long keep their original
breaks. Three of those eleven lengthened by six columns with the
identifier; the longest, `get_daily_series`' `filled` comprehension at
`summary.py:369`, now ends at 95.

| pre-image line | was → now | site |
|---|---|---|
| `summary.py:356` | 76 → 82 | `pd.concat` comprehension: `axis=1` moved to its own line |
| `summary.py:418` | 77 → 83 | `_build_base_structure_data` docstring, first line |
| `summary.py:444` | 78 → 84 | `_convert_structure_to_base` docstring, first line |
| `summary.py:459` | 80 → 86 | `get_conversion_series` argument list |
| `summary.py:490` | 78 → 84 | `_cumulative_spot_convert` comment |

Nine further crossings (81–86 columns) sit in `reports/` (5) and
`tests/test_summary.py` (4). They are left alone: at 81–86 they match their
neighbours, and wrapping them would break a list comprehension mid-clause
(`by_underlying.py:24`) or split a two-argument call to save one character
(`equity_curve.py:16`). `tests/test_summary.py` already carries 57 lines
past 80.

### Test impact
`726 passed, 2 warnings` → `730 passed, 2 warnings` (net +4, the parametrized
refusal test). The two warnings are the pre-existing execution "data not
available" warnings.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
                257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q
        726 -> 730 passed, 2 warnings
Gate 3  sweep (backtester/, tests/, design_notes.md, README.md, docs/phase2_plan.md)
        leg_data / _base_leg_data / base_leg_data /
        filtered_leg_data / legs_key / trade_legs /
        leg_currency                              0 each
        leg_series                                7   unchanged
        leg_state                                 92  unchanged
        structure.legs                            66  unchanged
        leg_id                                    80  unchanged
        LegState / LegSnapshot / LegSpec          48 / 23 / 51
                                                      unchanged
        leg P&L series message                    1   preserved
        leg P&L indexes message                   1   preserved
        "per_leg"                                 1   (the parametrize list)
        unknown missing_data_mode                 2   (the raise and the match=)
        ALL_CODE = "all"                          untouched
        leg data (prose)                          0 in summary.py, 0 in design_notes.md
        by inspection (not greppable):
          def build( signatures                   10  structure_data third in all
                                                      (1 ABC + 7 overrides + 2 stubs)
          output-visible strings with "leg"         0  no row key, report cell or
                                                      sheet name
```

The checksum is inert by construction: the example's spec declares no
`missing_data_mode`, so `Summary({...})` resolves the same default it always
did, and no output-visible string changed — no column, no sheet key, no report
label ever contained "leg". No `git commit`, no push, no backups, no in-tree
scratch dirs; Gate 1 ran in out-of-tree copies and the repo's `results/` was
not written.

## 2026-11-27 – `SMACrossoverSignal` sets no advisory contract hints

### Prompt
`ticker_currency` only set `ContractSpec.currency`, and
`order_conversion._spec_dict` overwrites that field from the instrument
reference row: `actions.py:157-161` documents `underlying`, `asset_class`,
`instrument`, `multiplier` and `currency` as advisory hints the converter
ignores.  `market_data/instruments.csv` already carries HKD for `2800.HK` and
EUR for `SXRT.DE`, so the map duplicated reference data and could silently
disagree with it.  Drop the parameter, its assignment and its `currency=` hint;
drop `asset_class="equity"` from `_long_spec` for the same defect, leaving the
two identifiers only.

### What changed
- **`backtester/signals/sma_crossover.py`** — `ticker_currency` parameter,
  assignment and `currency=` hint removed; `asset_class="equity"` removed with
  it.  `_long_spec` sets `class_ticker` and `ticker` only; the remaining
  identity fields default to `None`, for conversion to resolve from reference
  data.
- **`examples/sma_crossover_example.py`** — the local `ticker_currency` dict
  and its kwarg removed.
- **`tests/test_backtester.py`** — the `sma_run` fixture's kwarg removed.
- **`tests/test_signal.py`** — the two assertions on the hint values now assert
  `is None`: the guard that the signal supplies no hints.
- **`design_notes.md`** — the signal's parameter list drops `ticker_currency`.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
                257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0
        identical after removing both hints and the example and fixture kwargs:
        the values are gone and no byte of output moved, so "advisory" is
        observed, not merely documented.
Gate 2  D:/anaconda3/envs/backtest/python.exe -m pytest -q
        730 -> 730 passed, 2 warnings
Gate 3  ticker_currency  0 in backtester/, examples/, tests/, design_notes.md;
                         worklog hits only :2010 (historical) and this entry
        asset_class="equity"  0 in backtester/signals/
        _long_spec  sets class_ticker and ticker only
```

The dry run ran on an out-of-tree copy.  The five target files' SHA-256
prefixes (`40c1c47d…`, `5483b3d1…`, `f6a3190d…`, `31e27365…`, `7bd16e6a…`) were
identical before and after the pre-flight, and reverse-applying the six hunks
rebuilt those exact digests — so nothing in the repo was written until apply.
No `git commit`, no push, no backups, no in-tree scratch dirs; the checksum run
was out-of-tree and the repo's `results/` was not written.
### Commit message
feat(task5): action-log pipeline, execution seam, structure summary

Replace the target-dict execution path with a layered, immutable
pipeline: Signal -> ActionGroup -> ActionGroupLog -> Synthesis ->
Conversion -> OrderGroup -> ExecutionGroupLog -> Book.  Signals emit
declarative specs; conversion resolves them against reference data;
execution decides; commit applies fills.  There is no strategy-layer
check stage, no disposition, and no separate backtest/live path.

Canonical output: 458a2051f7e11cf373fbec920728c39b75f10bfba667f89f5e8c45dc6a0617bb
(257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / stderr 0).  It
moved three times across this range, each for a stated reason:
  cc6b08fb -> be8d9825  sizing moved from close(T) to close(T-1),
                        removing a one-day look-ahead in the share count
  be8d9825 -> da142838  calendar-authoritative masking of prices and the
                        reference price
  da142838 -> 458a2051  a missing FX observation no longer deletes that
                        day's converted P&L; one trade recovers +32.353051
                        gross / +2.847288 cost / +29.505764 net

Signal and action layer
- Signals emit ActionGroups of ContractSpec / LegSpec / StructureSpec /
  TradeSpec.  No strategy_id, no order building, no rejection path;
  calendar gating is signal-side via is_tradable.
- ActionGroupLog mints action_group_id, emission_date and one action_id
  per action at append.  Ids live on the objects they name, never in
  parallel arrays; a log entry embeds its subject when it adds facts and
  is that type when it adds none.
- Action shape matrix validated at construction; book-dependent checks
  (partial-unwind bound, structure/trade consistency) at conversion.
- Synthesis is a separate additive-only stage between signal and
  conversion.  OrderAssembly was created for it and then deleted;
  conversion is now a module-level pure function (order_conversion.py).
- PositionBook is the single T-1 read model (snapshots.py and
  position_books.py merged into it); holdings() returns every match,
  choosing between them is caller policy.
- TradeRecord was deleted after per-action fill status gained its trade
  level: the action log is the only history surface, the live tree the
  only position surface.

Conversion and execution
- order_conversion resolves identity from the instrument reference row
  at the trade date.  T is a calendar anchor for tenor roll, never a
  licence to read T-live data; pricer.complete_contract fills T-live
  terms at execution.
- OrderMapping is the frozen ownership sidecar (order -> action, trade,
  structure, plus the action_group/order_group pair), written before
  execution decides.
- Conversion is magnitude-based: q is a positive magnitude on the anchor
  leg, every leg scales by |size| * q / |anchor|, direction is the
  action crossed with each leg's own sign, so multi-leg and short
  partial modifications are ordinary paths.
- Created structures must share underlying, asset_class, instrument and
  currency (multiplier deliberately not compared).
- SimulatedExecution probes all orders and fills or blocks the group
  atomically.  One ExecutionGroupRecord, complete at construction,
  embeds its OrderGroup and travels through the log by identity.
- _probe returns fills or None; the block reason is a group-level code,
  not a per-order field.

Book and commit
- apply_deltas replaces add_size/unwind: one executed signed delta per
  leg with the price it executed at, so commit writes entry_price and
  current_size and never re-prices the mark.
- A delta that would flip a leg's sign raises; a flat structure leaves
  active_structures and the trade settles its exit date at end of
  commit.
- Fill prices travel with their deltas as (delta, price) pairs; the
  commit preflight is gone because each check now sits where its fact is
  used.
- find_holding replaced by holdings(); PortfolioState folded into
  PositionBook.

Data layer
- CsvBackend is raw storage; DataFeed owns calendar masking and dense
  reindexing.  Point lookups use get_latest_observation (backward raw-row
  walk) instead of building a dense series.
- Calendars live in reference data behind CalendarProvider; the signal
  gates on is_instrument_tradable and a closed day is silent.
- ClassTicker vs Ticker are distinct types; instruments.csv is keyed by
  class_ticker (the tradable product), series_meta and holiday tables
  added under market_data/.

Summary and reporting
- The dataset unit is the structure: cost comes from the execution log
  keyed by structure_id through OrderMapping, so gross, cost and net
  share one unit.
- Risk measures are position-level and additive: the pricer returns a
  per-unit measure and the engine stores measure * multiplier *
  current_size, mirroring the P&L factor.  A structure flattened at
  commit is padded with 0.0 so its series stays aligned with
  daily_total_pnl.
- A missing FX observation is bridged with the last carried rate before
  conversion (factor.ffill(), never the converted product), so a gap day
  still reports the FX P&L on the running position and a gap on the last
  day of a position is no longer lost.  The raw factor stays cached, so
  the fx_<pair> column keeps showing the gap and is diagnostic only.
- all_or_nothing computes its missing-data mask once, from the local
  rows before any mutation, and applies the same masks to the converted
  rows: a local gap on a live, moving-rate day still yields a base-
  currency revaluation that must be suppressed.  The apply is a fixed
  point where rows share their Series.
- missing_data_mode values renamed to allow_partial / all_or_nothing /
  unaggregated, with validation in __init__ so a stale spec fails loudly
  instead of silently defaulting.
- by_underlying groups on Contract.underlying; an underlying spanning
  currencies is base-only.
- SMACrossoverSignal no longer sets advisory contract hints (currency,
  asset_class): the converter ignores them and reference data is
  authoritative.

Docs and tests
- design_notes.md corrected where it had drifted: vintage rule, cost
  derivation, structure dataset unit, mode names, deferral status, FX
  bridging, and the fact that an FX gap is not missing data.
- Worklog split into task1-4, 5_1 and 5_2 (archived) plus 5_3 (active);
  docs/phase3_plan.md added and supersedes the old Phase 2B section.
- Suite: 737 passing.

Deferred, recorded in docs/phase2_plan.md: roll / auto-unwind / hedge /
scaling synthesis rules, netting, OTC instruments, package-composition
cost pricing, DataExtractor, trade_breakdown, cost_data_gaps, and two
known defects: risk *_ts zero-fill under allow_partial, now scoped to
genuine local gaps only (FX gaps are bridged); and unaggregated returns
a DataFrame from a method annotated -> pd.Series.

