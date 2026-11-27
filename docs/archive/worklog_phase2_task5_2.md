# Phase 2 Work Log — Task 5, Part 2: refactor and review

**Start:** 2026-10-21 &nbsp;|&nbsp; **End:** — &nbsp;|&nbsp; **Status:** In progress

> This document continues from `worklog_phase2_task5_1.md` (archived).

## Table of Contents

| Step | Date | Topic | Section |
|------|------|-------|---------|
| 1 | 10‑21 | Phase A: unwired order layer (`Order` / `OrderLeg` / `OrderSide`) | [§ Phase A](#2026-10-21--phase-a-unwired-order-layer) |
| 2 | 10‑22 | Phase B: wire `Order` through conversion, execution and book commit | [§ Phase B](#2026-10-22--phase-b-wire-order-through-conversion-execution-and-book-commit) |
| 3 | 10‑22 | Phase C: SMA T‑1 fractional sizing, `is_tradable`, remove check rules + disposition taxonomy | [§ Phase C](#2026-10-22--phase-c-sma-t1-fractional-sizing-is_tradable-remove-check-rules--disposition-taxonomy) |
| 4 | 10‑22 | Task 5d-1a: B1 NEW-extend trade validation + `LegSpec.size` positivity | [§ 5d-1a](#2026-10-22--task-5d-1a-b1-new-extend-trade-validation--legspecsize-positivity) |
| 5 | 10‑22 | Task 5d-1b: bounded sizing staleness (B2) + duplicate structure mods (B3a) + commit tripwire (B3b) | [§ 5d-1b](#2026-10-22--task-5d-1b-bounded-sizing-staleness-b2--duplicate-structure-mods-b3a--commit-tripwire-b3b) |
| 6 | 10‑23 | Strategy-layer cleanup: remove preemptive `strategy_id`, rename `OrderSynthesis` → `OrderAssembly` | [§ Strategy-layer cleanup](#2026-10-23--strategy-layer-cleanup-remove-preemptive-strategy_id-rename-ordersynthesis--orderassembly) |
| 7 | 10‑23 | Remove the local DeepSeek-harness `tmp_path` workaround | [§ Harness cleanup](#2026-10-23--remove-the-local-deepseek-harness-tmp_path-workaround) |
| 8 | 10‑30 | Cost & execution restructure: `ContractSpec`/`Contract`, `OrderMapping`, group execution log, log-driven costs | [§ Cost & execution](#2026-10-30--cost--execution-restructure-contractspeccontract-ordermapping-group-execution-log-log-driven-costs) |
| 9 | 10‑30 | Lift the multi-action gate + settle same-commit `exit_date` | [§ Multi-action gate](#2026-10-30--lift-the-multi-action-gate--settle-same-commit-exit_date) |
| 10 | 10‑30 | Remove the ROLL-action vestige (stubs + misleading field name) | [§ ROLL vestige](#2026-10-30--remove-the-roll-action-vestige-stubs--misleading-field-name) |
| 11 | 10‑31 | Remove `Contract.strike` (T-live terms live in `params`) | [§ Contract.strike](#2026-10-31--remove-contractstrike-t-live-terms-live-in-params) |
| 12 | 10‑31 | Batch A: legacy-only field cleanup + DataView ISO normalization | [§ Batch A](#2026-10-31--batch-a-legacy-only-field-cleanup--dataview-iso-normalization) |
| 13 | 11‑01 | Internalized calendars + identity fields + dispatch/cost keyed by `(asset_class, instrument)` | [§ Internalized calendars](#2026-11-01--internalized-calendars--identity-fields--dispatchcost-keyed-by-asset_class-instrument) |
| 14 | 11‑03 | Calendar-authoritative backend + masked reference price + `sizing_price_date` | [§ Calendar-authoritative backend](#2026-11-03--calendar-authoritative-backend--masked-reference-price--sizing_price_date) |
| 15 | 11‑03 | SHA capture reconciliation + empty-raw guard (methodology closure) | [§ SHA reconciliation](#2026-11-03---sha-capture-reconciliation--empty-raw-guard-methodology-closure) |
| 16 | 11‑03 | Corrective: multi-leg close, staggered Summary, run re-entrancy, pnl_calculator | [§ Corrective fixes](#2026-11-03---corrective-multi-leg-close-staggered-summary-run-re-entrancy-pnl_calculator) |
| 17 | 11‑15 | Housekeeping: `ContractSpec.instrument` default | [§ Housekeeping](#2026-11-15---housekeeping-contractspecinstrument-default) |
| 18 | 11‑15 | Move `sizing_price_date` to `StructureSpec.reference_price_date` | [§ Sizing price move](#2026-11-15---move-sizing_price_date-to-structurespecreference_price_date) |
| 19 | 11‑16 | Simplify `DataView`: drop calendar artifacts | [§ DataView simplification](#2026-11-16--simplify-dataview-drop-calendar-artifacts) |
| 20 | 11‑16 | Remove `last_valid_day`; unify `get_price` default | [§ Last-valid-day removal](#2026-11-16--remove-last_valid_day-unify-get_price-default) |
| 21 | 11‑16 | Decouple `get_price` from `reference_price_date` | [§ get_price decouple](#decouple-get_price-from-reference_price_date) |
---

## 2026-10-21 – Phase A: unwired order layer

### Prompt
Phase A of a five-phase (A → B1 → B2 → C1 → C2) flattening of the strategy-side
order layer: add the new order classes only, wired to nothing, so no behaviour
change is possible by construction.

### Ruling (deviation from the prompt)
- The prompt's premise that `OrderGroup` is new is wrong: `actions.OrderGroup`
  already exists (`backtester/actions.py:617`) with a different shape
  (`orders: tuple[dict, ...]`, plus `order_ids` / `modification_notes` /
  `transfers`) and is imported by `order_synthesis.py` and
  `backtest_engine.py`.
- **User ruling: `OrderGroup` is deferred to Phase B1**, where the existing
  class is retired at the conversion/dispatch boundary.  Phase A adds only
  `OrderSide`, `OrderLeg` and `Order`.
- **File location: new `backtester/orders.py`** (not `actions.py`).  It
  separates the order layer from the action layer by file and keeps
  `actions.py` free of any reference to the new module.
- No name collision for `Order` / `OrderLeg` / `OrderSide`; nothing imports the
  new module.

### Invariants
- `OrderSide` is a `str` enum: `BUY` / `SELL`.
- `OrderLeg.side` coerces via `OrderSide(side)`; `tags` and `params` normalise
  to tuples; `quantity` is a positive magnitude (`<= 0` raises `ValueError`).
  The reserved-key check stays in `ContractSpec`.
- `Order.legs` is non-empty (`ValueError`) and holds only `OrderLeg`
  (`TypeError`); `structure_id` / `trade_id` default to `None`.
- All three classes are `frozen=True`.  No `to_dict()`, no `OrderOutcome`, no
  `notional` / `tenor`.

### Files
- New: `backtester/orders.py`, `tests/test_orders.py`.
- Amended: `docs/worklog_phase2.md` (this entry + ToC row 12).
- No existing source or test file touched.

### Test count (baseline 567 → 583, +16)
| Test file | Before | After | Delta |
|---|---:|---:|---:|
| `tests/test_orders.py` | 0 | 16 | **+16** |
| all existing files | 567 | 567 | 0 |
| **total** | **567** | **583** | **+16** |

### Gates (applied tree)
```
Gate A  SMA baseline (scratch)   SHA 9273de83… (re-confirmed)
Gate B  SMA applied              SHA identical to baseline
Gate C  full suite               python -m pytest -q -> 583 passed
Gate D  greps                    Order / OrderLeg / OrderSide only in
                                 orders.py + test_orders.py; no `orders`
                                 import anywhere else
```
Byte-identity holds trivially: the new module is imported by nothing, so the
SMA example's UUID-normalised stdout is unchanged.

### Scope
- Phase A of five.  `OrderGroup`, `to_dict()`, conversion/execution rewiring,
  SMA sizing, `is_tradable`, `CalendarValidationRule` removal and the
  disposition-taxonomy removal belong to B1/B2/C1/C2.

## 2026-10-22 – Phase B: wire `Order` through conversion, execution and book commit

### Prompt
Phase B of the A → B1 → B2 → C1 → C2 flattening: retire the compound
`TargetTrade` dict pipeline and wire `actions.Order` / `OrderLeg` / `OrderSide`
through conversion, dispatch, execution and book commit.  Byte-identity of the
SMA example's stdout is the hard gate.  The multi-action gate stays.

### Ruling checkpoint (before edits)
Baseline re-captured in a scratch copy (`Temp/opencode/phaseb_baseline`; repo
`results/` never written):
```
SMA baseline  SHA 9273de8341cc93f5982809df7ccb33b79b63bcd81c21ae0cbf438695aa57bcbe
              258 lines / 39,981 normalized bytes / 230 UUIDs / 0 stderr
```
Confirmed at the checkpoint with `file:line`: `Action.quantity` (`actions.py:272`),
`ActionOutcome` (`:411`), the four-fact record (`:490-594`), `TransferEvent`
(`:598`), the dict `OrderGroup` (`:617-660`), `_modify_order`
(`order_synthesis.py:106`), `ExecutionRequest` (`execution.py:52`), and the
compound `_execute_*` commit (`backtest_engine.py:450-617`).

**Dispositions.**  `TransferEvent` and `ActionOutcome` were referenced only by
the retired classes/tests, so both were **deleted**; `OrderOutcome` takes over.

**Corpus size correction:** the prompt says 12 cases; the corpus had **11**.

**Book-commit equivalence (stated).**  Old: one compound order per ActionGroup →
one `Trade` per create.  New: filled orders are grouped by `action_id`; with one
action per group (the gate) and one `action_id` per action (always), this is the
same one-trade-per-ActionGroup commit.  A structure-scoped single-leg
modification uses the anchor delta, and `delta / anchor` is exactly the old
share-of-total fraction (ratio `1`); multi-leg modification stays gated.

**Rulings (user-approved).**
- **C1 check chain** — kept via a temporary private `Order` → check-view adapter
  in `_dispatch_synthesized_order`; deleted in Phase C.  Preserves the four
  calendar rejects, stderr = 0 and every calendar test.
- **C2 `finalize`** — `finalize(disposition, order_ids, order_outcomes,
  group_note=None)`: the disposition stays first so `REJECTED` / `REPLACED`
  survive until Phase C.
- **C3 tags** — `TradeSpec` / `StructureSpec` tags are not on `Order`; the commit
  phase derives them from the record's action (needed for the SMA's
  `short_ma` / `long_ma` trade tags).
- **C4 test bridge** — `tests/order_shim.py` deleted; `test_backtester.py` now
  builds `ActionGroup`s via local `_new_trade` / `_unwind` helpers.
- **C5 execution lineage** — `ExecutionContext` gains
  `date` / `action_group_id` / `strategy_id`; `ExecutionReport` / `Record` gain
  `action_id` / `order_group_id` / `probe_status` / `blocked_by` and drop
  `action: ActionType`.  The ROLL test was deleted with the dict path.

### Source changes
- `orders.py`: added `OrderOutcome` (`FILLED` / `BLOCKED`) and `OrderGroup`
  (`order_group_id` minted, non-empty, holds only `Order`).
- `actions.py`: `Action.quantity` → `size`; `ActionGroupRecord` stores
  `order_ids` / `order_outcomes` (parallel, write-once) and drops
  `modification_notes`; `ActionOutcome`, `TransferEvent`, `actions.OrderGroup`
  removed; `OrderOutcome` imported from `orders.py`.
- `order_synthesis.py`: rewritten for `Order` conversion
  (`action_group_to_order_group(action_group, action_ids, ctx)`), with
  `_delta_legs` (anchor formula), `_full_close_legs`, T-1 `_trade_state`, and
  fail-loud unresolvable scopes / empty-book whole-book unwind / zero-anchor
  partial add.  `_modify_order` and the dict producers are gone.
  `synthesize(action_groups, ctx, action_ids)` threads the log's ids.
- `execution.py`: `ExecutionRequest` deleted; `execute_group(order_group, ctx)`
  probes every order, blocks all N on any failure (`probe_status` per order,
  `blocked_by = DATA_MISSING` or `GROUP_ATOMICITY:<trigger>`), else fills all at
  T close.  `leg_dict_from_order_leg` is the inverse leg mapping.
- `execution_log.py`: `ExecutionRecord` carries `action_id`, `order_group_id`,
  `probe_status`, `blocked_by`.
- `backtest_engine.py`: `synthesize(..., action_ids)`; dispatch runs the check
  adapter, calls `execute_group`, writes one execution record per report,
  finalizes the record with `order_ids` / `order_outcomes`, and commits only on
  an all-`FILLED` group.  New `_commit_order_group` / `_commit_open` /
  `_commit_extend` / `_commit_structure` group by `action_id`, raise on a mixed
  open/target action, and derive tags from the action spec.  The compound
  `_execute_*` methods are deleted.

### Tests
- `tests/test_order_synthesis.py` rewritten: `BOOK_CORPUS` (11 cases) is applied
  through `_apply_orders_to_stub_book` and compared as book state, plus direct
  `Order` assertions (`action_id`, 32-hex `order_id`, target ids, leg side /
  quantity / contract extras).  New fail-loud cases: unknown trade, empty-book
  unwind, zero-anchor add, mismatched `action_ids`.
- `tests/test_execution.py` rebuilt on `OrderGroup`; adds group atomicity and
  lineage tests.  `tests/test_execution_log.py` adds the new fields.
- `tests/test_actions.py` / `test_orders.py` migrated to `size` / `OrderOutcome`
  and the moved `OrderGroup` tests.  `tests/test_signal.py` reads `action.size`.
- `tests/order_shim.py` deleted; `test_backtester.py` rewritten to emit
  `ActionGroup`s and to drive unwind equivalence through the real dispatch path.

### Test-count reconciliation (baseline 583 → applied 595, +12)
| Test file | Before | After | Delta |
|---|---:|---:|---:|
| `tests/test_actions.py` | 110 | 108 | **−2** |
| `tests/test_backtester.py` | 38 | 37 | **−1** |
| `tests/test_execution.py` | 18 | 21 | **+3** |
| `tests/test_execution_log.py` | 9 | 10 | **+1** |
| `tests/test_order_synthesis.py` | 64 | 68 | **+4** |
| `tests/test_orders.py` | 16 | 23 | **+7** |
| all other files | 328 | 328 | 0 |
| **total** | **583** | **595** | **+12** |

### Gates (applied tree)
```
Gate A  SMA baseline (scratch, pre-edit)   SHA 9273de83…; 258 lines / 39,981 bytes / 230 UUIDs / 0 stderr
Gate B  SMA applied  (scratch)             SHA 9273de83… -> IDENTICAL (canonical diff empty)
Gate C  full suite                         python -m pytest -q -> 595 passed, 2 warnings
Gate D  greps                              no actions.OrderGroup / _modify_order /
                                           Action.quantity / ExecutionRequest / TransferEvent /
                                           ActionOutcome / modification_notes / action_outcomes /
                                           order_shim / TargetTrade / compound-dict prose
Gate E  untouched                          sma_crossover.py 1c45240a…, data_view.py 906c4e45…
                                           (sizing_price at data_view.py:169)
```

Environment: Python 3.12 (`conda run -n backtest`).  `results/` not written by
the gates (both scratch copies).

### Scope
- Phase B of five.  The check-chain adapter, `Disposition` /
  `DispositionKind` / `REPLACED`, `check_rules.py`, SMA sizing and
  `data_view.sizing_price` are untouched by design and belong to C1/C2.

## 2026-10-22 – Phase C: SMA T‑1 fractional sizing, `is_tradable`, remove check rules + disposition taxonomy

### Prompt
Final phase of the flattening.  Intentional **break** of SMA stdout
byte-identity (the only phase that does), **stderr stays 0**.  Signals emit only
tradable actions via `BaseSignal.is_tradable`; no check rules; no disposition
taxonomy; SMA sizes fractional at the T-1 reference close.

### Merged-scope note (C1 + C2)
Disposition-taxonomy removal is bundled with the SMA sizing change rather than
split out.  Consequence: the disposition removal is **not protected by a
byte-identity gate** (stdout breaks anyway).  It is protected only by invariant
tests on `ActionGroupRecord.finalize` and by the fact that it is dead-code
removal — post-B the `Disposition` field was only ever *written*, never read by
consumer-visible behaviour.

### Ruling checkpoint (verified before edits)
```
SMA baseline (scratch, canonical)  SHA cc6b08fbfa7466dca4f9084a37998775db9100b5af09a13409b1a2118ed62560
                                  257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
SMA predicted (staged)             SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
Baseline collected tests           595
```
- SMA signature `generate_action_groups(self, data_view, action_group_log,
  position_book)`; T is `data_view.date`.
- `CalendarProvider.is_valid_day(holiday_code, date) -> bool`.
  Calendar codes: `BacktestConfig.simulation_calendar_codes` (union) and the
  existing per-ticker `BacktestConfig.ticker_to_calendar_code` (reused, not
  duplicated).
- Unmapped-ticker policy: **fail-closed** with a configured provider
  (`ValueError`); calendar-blind when no provider.
- Price guard `price is None or price <= 0` preserved.  The old
  `shares <= 0` early return is **retained**: under fractional sizing it is
  unreachable for a positive notional/price, but reachable for a non-positive
  `notional`, so it stays as a cheap config guard.

### Calendar-gating equivalence (the four HK-closed days)
| date | pre-C | post-C | eventual exit |
|---|---|---|---|
| 2009-01-26 | UNWIND emitted, rejected downstream | no emission / no record | — |
| 2009-01-27 | UNWIND emitted, rejected downstream | no emission / no record | — |
| 2009-01-28 | UNWIND emitted, rejected downstream | no emission / no record | — |
| 2009-01-29 | UNWIND fills | UNWIND fills | **2009-01-29** |
| 2012-04-04 | UNWIND emitted, rejected downstream | no emission / no record | — |
| 2012-04-05 | UNWIND fills | UNWIND fills | **2012-04-05** |

Demonstrated, not asserted: the signal is stateless and re-emits the cross on
the next open day, so the eventual close is identical.  Only the four closed-day
records disappear (461 → 457 action-group records).  The same mechanism removed
four would-be NEWs that pre-C silently vanished on union-open/US-closed dates
(2002-09-02, 2015-02-16 ×2, 2016-05-30) because the loop-day close was missing;
post-C they vanish by an explicit gate.  stdout unchanged by (b).

### Two-source stdout diff attribution
| run | trades | cost | return_gross |
|---|---:|---:|---:|
| baseline (int, T) | 230 | 7,889.76 | 334,940.587755 |
| fractional only (T) | 230 | 7,895.27 | 335,308.737370 |
| T-1 only (int) | 230 | 7,899.90 | 335,514.885533 |
| post-C (fractional + T-1 + gate) | 230 | **7,905.31** | **335,882.529559** |

- **(a) sizing** — fractional shares ≈ +$5.51 cost; T-1 reference ≈ +$10.14;
  combined +$15.55 / +$942 gross (non-additive: per-trade rounding and the T-1
  reference interact).
- **(b) calendar handling** — **0 stdout magnitude**.  Pre-C already executed
  nothing on those days (rejected downstream) or emitted nothing (missing T
  close); post-C simply does not create the records.  It is the source of the
  **record-count** change (461 → 457), not of any metric change.

### Applied byte record
```
SMA applied (canonical)  SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                         (== the staged prediction; a mismatch would STOP, not re-baseline)
                        257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
```
Canonical method: UUID tokens (`8-4-4-4-12` or 32-hex) → `UUID_0001…` in
first-encounter order, then SHA-256 over the raw stdout bytes.  **New
baseline.**  The byte-identity failure protocol is deliberately *not* used.

### stderr
**0 warnings** on the four HK-closed days (the whole run emits 0).  Closed
markets produce no order, so `SimulatedExecution` never warns.

### Source changes
- `signals/base_signal.py`: `calendar_provider` / `ticker_to_calendar_code`
  constructor deps (copied); `is_tradable` (fail-closed, documented).
- `signals/sma_crossover.py`: forwards deps; gates per ticker before any read;
  sizes `notional / reference_price`; both guards preserved.
- `data_view.py`: `reference_price(ticker) == get_price(ticker)` (T-1, no
  look-ahead, no fill limit); `sizing_price` deleted.
- `check_rules.py` deleted; `backtest_engine.py` loses the check view, the
  rule-chain types, chain threading and the config seam that selected them;
  dispatch is execute → finalize → commit.
- `actions.py`: the disposition taxonomy and
  `ActionGroup.original_action_group_id` deleted;
  `ActionGroupRecord.finalize(order_ids, order_outcomes, group_note=None)`
  with a private `_finalized` write-once sentinel set only on success.
- `action_group_log.py`: the disposition import and the replacement transition
  removed.
- `execution.py`: docstring no longer references the removed rule context.
- `examples/sma_crossover_example.py`: provider built before the signal and
  passed to it.

### Calendar-reject test rewrite
`TestBacktesterCalendarRule` → `TestCalendarGating` + `TestSmaCalendarGating`.
The mock-signal tests now pin the *engine* truth (no engine gate; a union-closed
day with a price row fills; a consistent-closed day blocks at execution and
warns).  The SMA tests pin signal-side gating on the real fixtures: **no
`ActionGroupRecord` exists** on 2009-01-26/27/28 and 2012-04-04; the trades
close on 2009-01-29 and 2012-04-05 (equivalence demonstrated in the
checkpoint), 457 records all finalized, and **zero warnings**.

### Naming decision — portfolio-layer `ExecutionStatus.REJECTED` → `DECLINED`
The planned portfolio-layer enum (§10) used `REJECTED`.  Renamed to `DECLINED`
to disambiguate it from the **removed** action-layer `DispositionKind.REJECTED`:
same word, different layer, different semantics.  The rename prevents future
readers from conflating portfolio gate outcomes with the deleted action-layer
taxonomy.  *Not* done for grep satisfaction.  §10 semantics are unchanged and
those notes are planned-only, never live code.

### Deferred `REPLACED` readd
Registered in `docs/phase2_plan.md`: the replacement-lineage field on
`ActionGroup` and the log transition are re-added with the **scaling rule**
(the only consumer — scaling supersedes a signal action with derived actions).

### Tests (595 → 573)
| file | before | after | delta | reason |
|---|---:|---:|---:|---|
| `tests/test_check_rules.py` | 25 | 0 | −25 | deleted with the check chain |
| `tests/test_actions.py` | 108 | 98 | −10 | −7 disposition, −3 replacement lineage |
| `tests/test_backtester.py` | 37 | 40 | +3 | −4 rule tests, +7 gating/equivalence tests |
| `tests/test_data_view.py` | 29 | 30 | +1 | −4 sizing, +5 reference (no-look-ahead A/B/C + mapped + feed) |
| `tests/test_signal.py` | 20 | 29 | +9 | +6 `is_tradable`, +3 SMA gating |
| all other files | 376 | 376 | 0 | untouched |
| **total** | **595** | **573** | **−22** | |

### Gates (applied tree)
```
Gate A  SMA staged prediction   be8d9825…  (hard gate — applied must equal this)
Gate B  SMA applied             be8d9825…  -> MATCH; new baseline
Gate C  stderr                  0 on the four HK-closed days
Gate D  full suite              python -m pytest -q -> 573 passed, 2 warnings
Gate E  greps (live code + design prose; historical worklog exempt)
        sizing_price / CalendarValidationRule / RuleChain / RuleContext /
        _check_view / Disposition / REPLACED / original_action_group_id /
        check_rules / order_rules / DEFAULT_CHECK_RULES / REJECTED /
        DISPATCHED -> zero hits, except the single deferred-`REPLACED`
        registration (phase2_plan + this entry) and §10's planned
        DECLINED naming note
```
Multi-action guard ordering in `_dispatch_synthesized_order` confirmed:
the `len(...actions) != 1` guard precedes `actions[0]`.

### Scope / process
No git operations.  `results/` not written by the gates (scratch copies only).

## 2026-10-22 – Task 5d-1a: B1 NEW-extend trade validation + `LegSpec.size` positivity

### Prompt
Post-implementation review found two clear-cut defects.  Both fix without a
behaviour change to the SMA example (neither path is triggered by current
signals), so output byte-identity is preserved.  **B2 (`reference_price` fallback)
and B3 (same-day modification handling) are held pending design rulings and are
not touched here.**

### Ruling checkpoint (verified before edits)
```
SMA baseline (scratch, canonical)  SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                                   257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Collected tests (actual)           573
```
- `_trade_state(trade_id, ctx, strategy_id)` returns the T-1 `TradeSnapshot` or
  raises `ValueError("no active trade ...")`; already used by whole-trade UNWIND
  (`order_synthesis.py:210`).
- B1 site: the NEW + `StructureSpec` + `trade_id` branch of `_action_to_orders`.
- `LegSpec.size` validation site: `LegSpec.__post_init__`, after the numeric check.
- Zero stays legal (schema-level non-traded/edge content; a NEW leg's zero is
  refused later by `_order_leg`), `None` stays legal (guarded by `_order_leg`).

### B1 — NEW-extend now validates the target trade
**Layer-mismatch fix.**  The extend path emitted `Order(structure_id=None,
trade_id=X)` for any `X`, so an unknown trade surfaced only downstream as
`DATA_MISSING` at execution.  Conversion now calls
`_trade_state(action.trade_id, ctx, strategy_id)` before materialising extend
orders, so an unknown trade raises `ValueError` at conversion -- consistent with
partial-add structure/trade validation and whole-trade UNWIND.

Create-NEW (`TradeSpec`) is deliberately unaffected: it opens a trade and has no
T-1 target to resolve.

### `LegSpec.size` positivity
`__post_init__` now rejects a negative size:
`"LegSpec.size must be non-negative; direction is carried by side"`.
Previously `abs(leg.size)` in conversion turned `LegSpec(size=-100, side=LONG)`
into BUY 100, contradicting `signed_size`.  Zero and positive sizes remain
accepted.

### Tests (573 → 577, +4)
| file | change | delta |
|---|---|---:|
| `tests/test_order_synthesis.py` | +extend unknown trade raises, +extend known trade succeeds | +2 |
| `tests/test_actions.py` | +negative size rejected, +zero/positive accepted | +2 |

### Gates (applied tree)
```
Gate A  SMA applied (scratch, canonical)  SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                                          -> IDENTICAL to pre-edit baseline; 257 lines / 46,189 raw /
                                             39,979 normalized / 230 UUIDs
Gate B  stderr                            0
Gate C  full suite                        python -m pytest -q -> 577 passed, 2 warnings
```
Canonical method is unchanged from the Phase C baseline (UUID tokens -> `UUID_0001…`
in first-encounter order, then SHA-256 over raw stdout).

### Held for design rulings (not fixed here)
- **B2** — `DataView.reference_price` fallback behaviour.
- **B3** — same-day modification handling.
SMA signal, `DataView.reference_price`, `SimulatedExecution._probe_target` and the
`execution.py:157` warning text are untouched.

### Scope / process
No git operations.  `results/` not written by the gates (scratch copies only).

## 2026-10-22 – Task 5d-1b: bounded sizing staleness (B2) + duplicate structure mods (B3a) + commit tripwire (B3b)

### Prompt
Three post-review fixes.  B2 replaces Phase C's unbounded forward-fill with a
bounded-staleness model (default 7 days) applied identically to mapped and
unmapped tickers; the SMA baseline is re-captured (behaviour may move in either
direction).  B3a rejects two same-day actions targeting one structure.  B3b
adds a defensive commit precondition tripwire.  No git operations.

### `get_price` verification (pre-apply item 1)
`get_price(ticker, as_of=None)` **does** call `last_valid_day` internally
(`data_view.py:135`), so the naive B2 patch would have widened `get_price`
(mapped ticker, calendar-valid day with no row: `None` -> fallback row).  The
reviewer's split was adopted: `last_valid_day` and `get_price` keep their
pre-B2 shape; the mapped-gap fallback lives **only** in `reference_price`.
Verified by extracting both functions from the pre-edit and post-edit trees:
`get_price` **IDENTICAL**, `last_valid_day` **IDENTICAL**.  Case A, split path.

### B2 — bounded `reference_price`
- `DataView(max_staleness_days=7)` keyword; negative rejected with `ValueError`.
- `reference_price`: resolve `last_valid_day`; if that day has no data row, scan
  back for the last data row at/before the cutoff regardless of calendar; then
  bound the landing day by `max_staleness_days` and return its value.  A gap
  beyond the bound -> `None`.  `None` now has two causes: no observation, or
  stale beyond the bound (Phase C's "no fill limit" wording removed).
- `get_price` / `last_valid_day` unchanged (see above), so other price readers
  see no semantic widening.

### B2 attribution (two-stage)
```
SMA baseline (scratch, canonical)  SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                                   257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Post-B2 SMA (scratch, canonical)   SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                                   IDENTICAL to baseline; 230 trades / 457 records
entries added  (None -> price)     0
entries skipped (price -> None)    0
reference_price calls during run   230 (all unchanged)
```
Counted by wrapping `DataView.reference_price` during the real SMA run and
comparing the pre-B2 read (`get_price(ticker)`) with the post-B2 result.  The
SMA's mapped tickers never hit the two changed paths: their calendar-valid day
always has a row, and their gaps are within 7 days.

### B3a — reject duplicate structure modifications per day
`_validate_no_duplicate_structure_mods` runs after `synthesize` and before the
dispatch loop.  Two orders in one day's patch naming the same `structure_id`
raise `ValueError("... targeted by multiple actions ...")`; this is a fail-loud
abort, not a `REJECTED` record (the no-reject-path invariant holds).  Covers
two groups, whole-trade UNWIND overlapping a structure action, and whole-book
UNWIND overlapping a structure action.

### B3b — commit precondition tripwire
`_assert_commit_preconditions` runs at the top of `_commit_order_group`, before
any mutation, raising `RuntimeError("commit invariant violated: ...")` when a
targeted trade or structure is absent, an order leg's ticker is not in the
target structure, or a reducing leg exceeds the structure's current size.  It
is a **tripwire, not a transaction/rollback**: execution records and
`finalize` are already written, so a fire aborts loudly with no undo.  Under
the current invariants it cannot fire.

### Attribution result (B3)
```
Post-B3 SMA (scratch, canonical)   SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
Assertion  post-B3 == post-B2      PASS (canonical diff empty)
                                   230 trades / 457 records; 0 stderr
```
B3 is behaviour-inert for the SMA, as designed.

### Tests (577 -> 591, +14)
| file | change | delta |
|---|---|---:|
| `tests/test_data_view.py` | +6 staleness tests; `_view` pass-through; Test C comment updated | +6 |
| `tests/test_backtester.py` | +4 duplicate-mod tests, +4 commit-tripwire tests (incl. unmatched leg) | +8 |
| `tests/test_signal.py` | fixture dates moved to end at the cutoff (no count change) | 0 |

### Deviation — `tests/test_signal.py` fixture dates
The file is not in the original change list.  Its mocked price series started
`2024-01-01`, ending ~4 months before the view's `2024-06-14` cutoff; under the
new bound that is correctly *stale* and five signal tests failed.  The fixtures
now end at the cutoff (`make_price_series(..., end_date="2024-06-14")`), which
tests the intended signal behaviour instead of asserting a stale price.  No
production semantics were relaxed for this.

### Gates (applied tree)
```
Stage 1 (B2)       python -m pytest -q -> 583 passed
Stage 2 (B3a+B3b)  python -m pytest -q -> 591 passed
SMA canonical      pre-edit == post-B2 == post-B3 (be8d9825…); 0 stderr
```

### Scope / process
No git operations.  Gates run in scratch copies; repo `results/` not written.

## 2026-10-23 – Strategy-layer cleanup: remove preemptive `strategy_id`, rename `OrderSynthesis` → `OrderAssembly`

### Prompt
Two behavior-preserving cleanups.  (1) `strategy_id` was preemptive
multi-strategy scoping: the framework is one-signal-per-run, every record carried
the same value, and the supporting scoping machinery (`ActionGroupLogView`,
`_by_strategy`, `PositionBooks.for_strategy`, per-record copies on execution)
would *fail* if two strategies ever ran in one loop.  `Trade` already omitted it;
this extends that design to the whole pipeline and re-adds `strategy_id` at the
§10 ingestion boundary, where it has a real consumer.  (2) `OrderSynthesis` was a
misleading name — the class runs the synthesis rule chain *and* the order
conversion — so it is renamed `OrderAssembly`, matching design-notes §3.8 "Order
assembly".  No git operations.

### Ruling checkpoint (verified before edits)
```
Grep hit counts (live code), before:
  strategy_id      backtester 38 / tests 47 / examples 1
  OrderSynthesis   backtester 8  / tests 20 / design 3 / phase2 2
  .synthesize(     engine 1 / module 1 / docstrings 2 / tests 16
  for_strategy     backtester 7  / tests 15
  ActionGroupLogView backtester 6 / tests 2 / design 2
  by_strategy      backtester 10 / tests 11
  last_action_group backtester 3 / tests 7
PositionBooks.find_holding directly reachable:
  tests/test_actions.py::TestPositionBooks::test_find_holding_reports_address_and_leg
  and ::test_find_holding_uses_snapshot_order already call
  PositionBooks(...).full().find_holding(...); the SMA uses only
  position_book.find_holding (sma_crossover.py:112).
Behaviour-inert: the SMA never branches on strategy_id; for_strategy returned the
  same global book and the view filtered the single run id (i.e. all records);
  the converter used for_strategy only to fetch that same book.
SMA baseline (scratch, canonical)  SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                                   257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr
Collected tests (actual)           591
```

### `OrderSynthesis` → `OrderAssembly`
- Class `OrderSynthesis` → `OrderAssembly`; method `.synthesize(...)` →
  `.build_order_groups(...)`; module `order_synthesis.py` →
  `order_assembly.py`; `BacktestConfig.order_synthesis` → `.order_assembly`.
- Class docstring rewritten to describe the stage (synthesis rule chain, empty
  today, then `action_group_to_order_group` per surviving group), not one of its
  two operations.
- Test module renamed `tests/test_order_synthesis.py` →
  `tests/test_order_assembly.py` (count-neutral).

### `strategy_id` removal (strategy layer)
Fields removed: `ActionGroup.strategy_id` (and its `__post_init__` validation),
`ExecutionContext.strategy_id`, `ExecutionReport.strategy_id`,
`ExecutionRecord.strategy_id`, and `BaseSignal.__init__(strategy_id=...)` plus
`self.strategy_id`.  Machinery removed: `ActionGroupLog._by_strategy`,
`.by_strategy(...)`, `.last_action_group(strategy_id)`, `.for_strategy(...)`,
the whole `ActionGroupLogView` class, and `PositionBooks.for_strategy(...)`.

The engine now calls
`signal.generate_action_groups(data_view, self.action_group_log, position_books.full())`
and `assembly.build_order_groups(...)`.  `position_books.full()` is used rather
than passing the `PositionBooks` wrapper because the signal needs the
`PositionBook` (`find_holding`); `full()` returns the same object `for_strategy`
did, so this is behavior-identical.  The converter's four book lookups likewise
use `ctx.position_books.full()`.

**Read-only guarantee trade-off (explicit).**  `ActionGroupLogView` enforced
"signals can read but not append."  After removal the signal receives the
`ActionGroupLog` directly and **signals can now call `log.append()`**.  This is a
conscious swap of a structural guarantee for a convention in a one-signal layer;
re-introduction is deferred to a real multi-strategy need.

### Test-removal audit
Removed outright (10) — each subject is either a deleted field/API or a
guarantee consciously traded away, never the sole coverage of surviving
behaviour:

| removed test | subject |
|---|---|
| `TestActionGroup::test_requires_a_strategy_id` | deleted field validation |
| `...LogIndices::test_by_strategy` | deleted strategy index |
| `...::test_by_strategy_last_n_days_keeps_whole_days` | deleted recent-tail API |
| `...::test_last_action_group` | deleted per-strategy last-record API |
| `...::test_for_strategy_view_is_scoped` | deleted view |
| `...::test_for_strategy_view_does_not_expose_other_strategies` | deleted view isolation |
| `...::test_for_strategy_requires_an_id` (view) | deleted view arg validation |
| `...::test_view_has_no_append` | the structural read-only guarantee (traded away) |
| `TestPositionBooks::test_for_strategy_requires_an_id` | deleted book arg validation |
| `TestSMACrossoverSignal::test_strategy_id_is_required` | deleted constructor requirement |

Rewritten in place (count preserved, orthogonal coverage kept):
- `test_is_frozen` (provenance instead of strategy_id);
  `test_by_structure` (asserts emission_date, not strategy_id);
  `test_record_for` / `test_records_are_live_references` / `test_records_are_append_only`
  (direct log API; live-reference coverage uses `log.records[-1]` + `record_for`);
  `test_for_strategy_returns_the_full_book_identity` → `test_full_returns_the_book_identity`;
  `test_requires_a_non_empty_strategy_id` → `test_identity_is_the_instance`;
  `test_book_and_log_view_are_always_passed` → `test_book_and_log_are_always_passed`;
  `test_action_group_log_view_grows_with_this_strategy` → `test_action_group_log_grows_across_the_run`.

Orphan check: append/id stamping + `action_ids` minting remain covered by the
untouched `TestActionGroupLogAppend` suite; live references and append-only by
the rewritten tests above; `find_holding` direct by the existing `.full()` tests.
No surviving orthogonal behaviour lost coverage.

Count: **591 → 581 (−10)**; the test-module rename is count-neutral.

### Deferred (registered in `docs/phase2_plan.md`)
- **`strategy_id` at §10 ingestion.** Each saved `BacktestResult` came from one
  strategy; at load time wrap with `StrategyRun(strategy_id, result)` and tag
  `Trade` / `ExecutionRecord` if flattened.  `strategy_id` is not a
  strategy-layer field.  Design notes carry the same statement in the §10
  reconciliation note.
- **Split `OrderAssembly` when rules land.** One class holds the synthesis rule
  chain (empty) and order conversion; split into `SynthesisChain` +
  `OrderConverter` when the first concrete rule (roll / auto-unwind / hedge /
  scaling) lands.

### Gates (applied tree)
```
Gate A  SMA applied (scratch, canonical)  SHA be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
                                          -> IDENTICAL to pre-edit baseline; 257 lines / 46,189 raw /
                                             39,979 normalized / 230 UUIDs; 0 stderr
Gate B  full suite                        python -m pytest -q -> 581 passed, 2 warnings
Gate C  greps (live code + design live prose; historical worklog exempt)
        strategy_id -> backtester/ tests/ examples/: zero hits
        OrderSynthesis / .synthesize( / for_strategy / ActionGroupLogView /
        by_strategy / last_action_group / order_synthesis -> zero hits
        (design_notes.md + phase2_plan.md live sections also zero)
```
`strategy_id` survives only in the §10 planned prose (`PortfolioAllocator` /
`StrategyContribution` / `ExecutionRecord` planning), the new §10-ingestion
statements, the deferred phase2 registrations, and historical worklog entries.

### Scope / process
No git operations.  Gates run in scratch copies; repo `results/` not written.
`Trade`, `StrategyStructure`, `LegState`, `Contract`, `Order*`, B2 staleness,
B3a duplicate check and B3b commit tripwire untouched; SMA signal behavior,
sizing and calendar gating untouched.

## 2026-10-23 – Remove the local DeepSeek-harness `tmp_path` workaround

### Prompt
The local `tests/conftest.py` existed only to work around the restricted-token
sandbox shipped with the DeepSeek harness (dsh); that harness is no longer in
use.  Delete the workaround, its scratch base `tests/.tmp/`, and every live
reference to it.  No git operations.

### Why the sandbox kept asking to delete files
`pytest_sessionstart` in the local conftest swept `tests/.tmp/*` with
`shutil.rmtree` **at every pytest invocation, including `--collect-only`** (the
hook runs, fixtures do not).  Each `tmp_path` consumer created its own
`tests/.tmp/<test_name>_<uuid8>/` directory, removed by a per-test `finally`.
When the sandbox's bulk-delete guard rejected the sweep, the pytest process was
killed before those `finally` blocks ran, leaving the directories behind — which
made the next session start with a larger sweep, i.e. a self-sustaining loop:

    stale dirs -> sessionstart sweep blocked -> run killed -> teardown skipped
               -> more stale dirs

At the time of removal `tests/.tmp/` held **16 directories / 42 files**, all
created 2026-10-23 23:01:47–23:02:15 by the two blocked runs.

### Removal
- `tests/conftest.py` — deleted.  Was local-only, never committed
  (`git ls-files tests/conftest.py` -> empty), so no untracking was needed.
  Verbatim backup kept at
  `%TEMP%\qbt_tests_conftest_backup_20261023.py` for one-session rollback.
- `tests/.tmp/` — deleted recursively (16 dirs / 42 files).
- The per-test teardown path is gone with the file; nothing writes inside the
  repo tree during tests any more.

### Documentation updates
- **`AGENT.md`** — `## Testing Infrastructure (environment-specific)` (the dsh
  recipe, incl. the upstream discussion #81 link) replaced by a section stating
  the built-in `tmp_path` works as-is, recording the verification
  (581 passed, 0 errors, no `WinError 5`), and carrying forward the standing
  rules: no `--basetemp`, no probe/diagnostic directories, no elevated or
  full-access permission requests, stop-and-report on recurrence.
- **`.gitignore`** — dropped the now-orphaned `tests/.tmp/`, the
  `# local-only sandbox workaround; never commit` comment and the
  `tests/conftest.py` entry.  `.workbuddy/` stays.
- **`docs/phase2_plan.md`** (Testing & hardening) — the
  "Revisit the local conftest workaround ... once the DSH sandbox tmp_path bug
  is confirmed fixed upstream" checkbox is now `- [x]` with its resolution,
  per the file's convention of marking completed items rather than deleting
  them.
- **`docs/worklog_phase2.md`** — historical entries (2026-09-19 / 2026-09-20,
  and today's strategy-layer entry) left untouched; they are records of what
  was true when written.

### Gates (applied tree)
```
Gate A  full suite (conftest deleted)   python -m pytest -q -> 581 passed, 2 warnings in 19.70s
Gate B  full suite (after doc edits)    python -m pytest -q -> 581 passed, 2 warnings in 19.26s
        0 failures, 0 errors, 0 PermissionError [WinError 5]
Gate C  tests/.tmp recreated?           -> absent after both runs
Gate D  grep -rn "tests/.tmp|tests/conftest" AGENT.md .gitignore
        -> AGENT.md:53,55 only (the deliberate "do not recreate" warning)
        -> .gitignore: zero hits
Gate E  git ls-files tests/conftest.py  -> empty (never tracked)
```

### Scope / process
No git operations; nothing committed or staged.  Files changed: `AGENT.md`,
`.gitignore`, `docs/phase2_plan.md` (content) and `tests/conftest.py`,
`tests/.tmp/` (deleted).  No production code, no tests under `tests/*.py`, and
no other project files were touched; the 581-test count is unchanged by this
cleanup — it is the same suite as before, now running on pytest's own
`tmp_path`.

## 2026-10-30 – Cost & execution restructure: `ContractSpec`/`Contract`, `OrderMapping`, group execution log, log-driven costs

### Prompt
Restructure the cost and execution pipeline around three separations: **intent**
(`ContractSpec`, frozen, human language), **resolved identity** (`Contract`,
frozen, resolved-only), and **live state** (`LegState`, mutable).  The order
now carries its resolved `Contract`; ownership and the action/order group pair
live on a new frozen `OrderMapping` sidecar; execution logs one record per
**order group**; and the cost model reads the execution log rather than a
per-structure event log.  Settled design; no redesign.

### Ruling checkpoint (verified before edits)
All 16 Phase 0 items confirmed against the tree.  Four named stop conditions
did not trigger: `LegSnapshot` had no `contract`; `AggregationContext` did not
expose `active_trades`; `Action.spec` was already `TradeSpec | StructureSpec |
None`; `Contract` had no `strike`.  Three material questions were ruled by the
reviewers before applying: cost notional is `Σ abs(price × signed_size)` (A2),
`BacktestResult.execution_log` is a tuple of records and is passed straight to
`CostModel` (B3), and `Backtester` accumulates edges in a mutable builder that
freezes once at the end of `run()` (C2).

### What changed
- **Contract** gained `strike: float | None = None`; `LegState.cost_leg` removed.
- **`ContractSpec`** lost `cost_leg`; `CONTRACT_SPEC_KEYS` lost `"cost_leg"`.
- **`OrderLeg`** is `(side, quantity, contract)` — no ticker/asset_class/
  multiplier/currency/tags/params/cost_leg.  **`Order`** is `(order_id, legs)` —
  no `action_id`/`trade_id`/`structure_id`.
- **`OrderMapping`** (new `backtester/order_mapping.py`): frozen ownership edges,
  group pairs, and reverse indexes; `OrderMappingBuilder` accumulates during a
  run and `freeze()`s at the end.
- **Conversion** reads T-1 data: `resolve_instrument(_spec_dict(spec), T-1)`
  returns a possibly-partial `Contract`; TARGET legs copy `LegSnapshot.contract`.
  It mints `trade_id`/`structure_id`, writes ownership edges + the group pair,
  and fails loudly on a missing `asset_class` or a `None` resolution.
- **Execution** is one path: `complete_contract` → `price` → `LegFill(contract,
  signed_size, price)`.  `ExecutionContext` is `(date, asset_class_configs)`.
  `ExecutionGroupReport` is group-level; `LegFill.size` → `signed_size`,
  `ticker` → `contract`.
- **`ExecutionGroupLog`/`ExecutionGroupRecord`** replace `ExecutionLog`/
  `ExecutionRecord`: one write-once record per group, keyed by `order_group_id`,
  carrying orders + per-order fills.  Removed `execution_id`, `fill_id`,
  `fees`, `fill_time`, `internal_transfer`, `action_id`, `action_group_id`,
  `order_id`, flat `fills`, and the string `status` (now `outcome` enum).
- **`ActionGroupRecord`** now carries `outcome` (an `ExecutionOutcome`) and
  `per_action_fill_status` (`{action_id: {structure_id: LegFill tuple}}`, `{}`
  for `BLOCKED`); `order_ids`/`order_outcomes`/`group_note` removed.
  `finalize(outcome, per_action_fill_status)`.
- **Commit reads the record**, not the live report: `_fills_for_order` indexes
  `record.per_action_fill_status`; `_build_structure_from_order` and every
  `_commit_*` build `LegState` from `fill.contract` and use `fill.price`.
  No re-resolve, no fresh `price()`.
- **`StrategyStructure`** lost `event_log` and all `cost_exposures` parameters;
  `Trade` lost `order_id`/`fill_id`/`execution_marker` and `cost_exposures`
  pass-throughs.
- **`BasePricer.complete_contract`** default no-op added; `compute_cost_exposure`
  kept as a pricer capability but no longer called by the framework.
  `_INFRA_KEYS` lost `tags` and `cost_leg`.
- **CostModel** is log-driven: `compute_costs(records, mapping) ->
  dict[structure_id, pd.Series]`; `BaseCostCalculator.compute_cost(order_id,
  fills, data_feed=None)`; `EquityCostCalculator` charges `bps/10000 ×
  Σ abs(price × signed_size)`.
- **Summary** is structure-level: `_extract_structure_data`, one row per
  structure with `trade`, `trade_id`, `structure`, `structure_id`, `ticker`,
  `currency`, `tags`, `gross`, `cost`, `net`, `*_ts`.  `generate()` takes
  `execution_log=` and `order_mapping=` and fails loud if `cost_model` is set
  without both.  `_base_leg_data` is retained as a legacy attribute name.
- **Example** passes `execution_log=result.execution_log,
  order_mapping=result.order_mapping`.

### Reports — zero file changes
All seven report classes (`equity_curve`, `trade_summary`, `metrics`,
`periodic_metrics`, `hit_ratio`, `drawdown_table`, `by_underlying`) were left
untouched: they read only `get_daily_series` / `get_cumulative_series` /
`get_trade_totals` and the keys `trade`, `trade_id`, `ticker`, `currency`.

### Vintage split
- `resolve_instrument` runs order-side at conversion using T-1 data; every
  T-1-resolvable field is resolved there.
- `complete_contract` runs execution-side at T, only for pricers that declare
  T-live fields; equity/futures/FX-forward inherit the no-op.
- `price()` and fills stay execution-side at T.
- Commit reads fills from the finalized record; it never resolves or prices.

### Deviations / notes
- **`trade_id` / `structure_id` keep hyphenated UUIDs** (`str(uuid.uuid4())`),
  matching the pre-change engine, so the example's canonical stdout is
  byte-identical.  Order ids and action-group ids stay `uuid4().hex`.  This is
  a deliberate Gate-1-preserving choice, not a semantic distinction.
- **`_commit_unwind` resolves each order through the mapping**, so whole-trade
  and whole-book fan-out commit one structure per addressed order.
- **`Contract` is not literally hashable** (`params` is a `dict`); "hashable
  identity" is conceptual.  A follow-up may convert `params` to an immutable
  mapping if hashing is ever needed — not in scope here.
- **First-day resolution date**: conversion uses
  `position_books.full().portfolio_state.date` when a snapshot exists and
  falls back to `ctx.date` on the first loop day (no in-window T-1 data).
  Documented in design_notes §3.9.
- **`resolve_instrument` returning `None`** is a conversion-time `ValueError`;
  execution blocks only on `price()` returning `None` (`DATA_MISSING`).
- **`LegSnapshot.contract`** is `Contract | None = None` so hand-built snapshot
  fixtures need not construct a `Contract`; conversion asserts it for TARGET.
- **`LegState.tags` / `LegSpec.tags`** are now unread: the dataset carries
  structure tags, and `OrderLeg` no longer carries tags.  Decision (carry on
  the structure or drop) deferred to Phase 4.
- **`ExecutionGroupRecord` frozen is structural, not deep**: `probe_status` /
  `fills` are dicts of immutable values; consumers treat them read-only.
- **`_commit_unwind` fraction is single-leg-only** (`abs(Σ signed) / |anchor|`);
  multi-leg partial unwind is gated upstream, so it is correct on every
  reachable path.  Revisit when multi-leg modification lands.
- **`StrategyStructure.roll` / `Trade.roll_structure`** are dead stubs that no
  longer accept `cost_exposures`.

### Gates (applied tree)
```
Gate 1  canonical stdout SHA (UUID-normalized, SHA-256)
        before: be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        after : be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        diff of canonical output: empty; stderr: empty.  Long-only example, so
        abs() notional is numerically identical to the previous cost model.
Gate 2  python -m pytest -q -> 579 passed, 1 warning in 20.74s
        (was 581 collected before the restructure; count below)
Gate 3  greps (backtester/ tests/ examples/) -> see report below
```

### Tests
Changed files and why:
- `tests/test_instrument.py` — dropped `LegState.cost_leg` assertions; added
  `Contract.strike` default/carry tests.
- `tests/test_orders.py` — rebuilt around `OrderLeg(side, quantity, contract)`
  and `Order(order_id, legs)`; added explicit "no removed field" assertions.
- `tests/test_actions.py` — `ActionGroupRecord` tests rewritten for
  `outcome`/`per_action_fill_status`; `ExecutionLog` -> `ExecutionGroupLog`.
- `tests/test_order_assembly.py` — conversion now resolves contracts (stub
  pricer/config), snapshots carry `contract`, `_convert` returns the builder,
  corpus expectations keyed through `OrderMapping`; added mapping assertions.
- `tests/test_execution.py` — rewritten for `LegFill(contract, signed_size,
  price)`, `ExecutionContext(date, asset_class_configs)`,
  `ExecutionGroupReport`; removed `leg_dict`/`write_cost_exposures` tests; added
  `complete_contract` no-op test.
- `tests/test_execution_log.py` — rewritten for group records, `_by_group`,
  write-once, no fill ids.
- `tests/test_cost_model.py` — rewritten: records + `OrderMapping`, `abs()`
  notional for long/short/close, structure-keyed series, same-day aggregation.
- `tests/test_strategy_structure.py` — removed event-log tests; kept size,
  entry-price, `original_entry_date`, and fraction guards.
- `tests/test_trade.py` — removed `event_log` and execution-linkage assertions.
- `tests/test_summary.py` — cost tests now supply `execution_log` +
  `order_mapping`; removed `event_log` injections; `per_leg` columns keyed by
  `structure_id`.
- `tests/test_backtester.py` — duck-typed pricers gained `complete_contract`;
  assertions moved to `outcome`/`per_action_fill_status`; cost-exposure and
  unwind-equivalence tests rewritten around fills and records; commit-tripwire
  tests pass records and register mapping edges.
- `tests/test_pricers.py` — added default `complete_contract` and the
  `tags`/`cost_leg` no-longer-infra-key checks.
- `tests/test_order_mapping.py` — **new**: builder/freeze, ownership lookups,
  reverse indexes, group pairs, duplicate rejection.

Test count: **581 collected before -> 579 passing after**.  The net -2 is
`test_execution.py`'s removed `TestLegDictMapping` (2 tests) and
`TestWriteCostExposures` (3 tests), minus the new `complete_contract` and
mapping coverage; the exact per-file movement is the list above.

### Gate 3 (greps, backtester/ tests/ examples/)
Zero live hits for: `leg_size_changes`, `cost_exposures`,
`write_cost_exposures`, `execution_id`, `ExecutionRecord`, `ExecutionLog`,
`_extract_leg_data`, `_adjust_for_missing_legs`, `_convert_leg_to_base`,
`_build_base_leg_data`, `_match_leg`, `leg_dict_from_order_leg`,
`ExecutionContext.active_trades`, `order_outcomes`, `group_note`, and for
`Order.action_id` / `.trade_id` / `.structure_id` attribute access, `.ticker`
on a `LegFill`, and `.ticker`/`.asset_class`/`.currency`/`.params` on an
`OrderLeg`.

Remaining hits are deliberate negative assertions or docstring text:
- `event_log` — `tests/test_strategy_structure.py` and `tests/test_backtester.py`
  assert `not hasattr(..., "event_log")` (removal pins).
- `cost_leg` — `tests/test_orders.py`, `tests/test_pricers.py` assert absence;
  `backtester/order_assembly.py` docstring explains the spec emits none.
- `fill_id` — `tests/test_trade.py`, `tests/test_backtester.py` assert absence.
- `order_ids` — `tests/test_order_assembly.py` method name
  `test_order_ids_are_minted_on_the_orders` (refers to `Order.order_id`).

### Scope / process
One diff.  No git commit, no push, no backups, no scratch dirs in-tree.  The
temporary baseline harness and a read-only `git worktree` lived outside the
repo (`%TEMP%\opencode\qbt`); the worktree is removed after this entry.

## 2026-10-30 – Lift the multi-action gate + settle same-commit `exit_date`

### Prompt
Lift the single-action pipeline gate and fix the same-commit `exit_date`
staleness it exposed: a group may now carry several actions; a trade emptied by
an `UNWIND` and re-populated by a later action in the *same* group must stay
open with `exit_date is None`.  Settled design; no redesign, no rollback
machinery.

### Ruling checkpoint (verified before edits)
Phase 0 verified items 1–8 against the working tree.  Two findings:
- **Item 2 differed from the prompt.**  `_validate_no_duplicate_structure_mods`
  was already order-based (mapping-builder lookup), not `actions[0]`-based; the
  call site already passed `records`.  Amendment approved: keep the body, drop
  the now-unused `records` parameter (single-argument signature), rewrite the
  docstring.
- **Item 5 confirmed the non-firing reading, verbatim:** *"`Trade.unwind_structure`
  only mutates `Trade.active_structures` (via `_remove_from_active`); the emptied
  trade remains in `Backtester.active_trades` until the end-of-`_commit_order_group`
  prune.  `_find_active_trade` scans `self.active_trades` only; the only prune of
  `self.active_trades` is the end-of-`_commit_order_group` list-comprehension.
  Therefore `_commit_extend` in the same group still finds the emptied trade."*
  Consequently the **§Conditional re-open mechanism was NOT applied** — no
  `_find_trade_in_history`, no `_commit_extend` change, no
  `test_reopen_emptied_trade_same_day`.  The `_settle_exits` pass alone suffices.

Baseline SHA captured on the pre-task working tree:
`be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c`
(257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr), matching the
pinned baseline.  Baseline suite: **579 passed, 1 warning**.

### What changed
- **`backtest_engine.py::_commit_order_group`** ends with `self._settle_exits(date)`
  instead of an inline prune.
- **`backtest_engine.py::_settle_exits` (new)** — after all actions in a group
  apply, clears `exit_date` on any trade that is non-empty again and whose
  `exit_date == date`, then prunes trades with no active structures.  A trade
  legitimately exited this commit has no active structures and keeps its
  `exit_date`.
- **`backtest_engine.py::_validate_no_duplicate_structure_mods`** — order-based
  body kept; `records` parameter dropped (signature `(self, order_groups)`);
  docstring rewritten.  The `if structure_id is None: continue` guard is
  retained.  The `run()` call site reverts to
  `self._validate_no_duplicate_structure_mods(order_groups)`.
- **`order_assembly.py::build_order_groups`** — the `len(group.actions) > 1`
  rejection block is deleted.  The `len(ids_by_group[gid]) != len(group.actions)`
  parallelism check is retained.  The module-docstring **Multi-action gate**
  paragraph is deleted.
- **`backtest_engine.py::_dispatch_synthesized_order`** — the
  `len(record.action_group.actions) != 1` rejection block is deleted.
- **`_commit_order_group` docstring** — the "one action per group … never a mix"
  wording is replaced; a group may mix action kinds and `_settle_exits` runs
  after the actions.
- **`actions.py::ActionGroup` docstring** — the single-action-subset sentence is
  removed; the schema imposes no single-action cap.

### Invariant: commit is fail-loud, not transactional
`_assert_commit_preconditions` runs first; a tripwire firing mid-commit aborts
the run with **no rollback and no validate-then-apply**.  Multi-action groups do
not change this — a tripwire fire remains a programmer error, not a data
condition.  There is no `Transaction` and no rollback machinery.

### Cross-group behaviour (recorded, correct by design)
`_settle_exits` fixes only the **within-one-group** emptied-then-repopulated
case.  Across two same-day groups (`Group1 = [UNWIND T1]`, `Group2 = [NEW-extend
T1]`) the first group prunes T1 before Group2 runs, so Group2 fails loudly at
`_commit_extend` (`cannot extend trade … not in the live book`).  This is two
atomic decisions, not one: a user wanting both must put them in **one** group
(now possible).  No code path joins groups.

### Tests (579 -> 582, +3: delete 1, add 4)
| file | change | delta |
|---|---|---:|
| `tests/test_order_assembly.py` | deleted `TestGates::test_multi_action_group_is_rejected_before_conversion` (the only gate-raise test; no test asserted the dispatch gate) | −1 |
| `tests/test_backtester.py` | added `_group_of` helper + `TestMultiActionGroups` (4 tests, all through `Backtester.run()`) | +4 |

New tests: `test_multi_action_group_roll_commits`,
`test_multi_action_group_partial_unwind_then_add`,
`test_multi_action_group_flip_commits`,
`test_duplicate_structure_targets_across_actions_rejected`.
`tests/test_trade.py::test_unwind_full_sets_exit_date` is unchanged — it pins
that `Trade.unwind_structure` still sets `exit_date` outside commit, the
invariant `_settle_exits` depends on.

### Gates (applied tree)
```
Gate 1  canonical stdout SHA (UUID-normalized, SHA-256)
        before: be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        after : be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        canonical diff vs baseline: empty; 257 lines / 39,979 normalized / 230 UUIDs;
        stderr: 0.  (SMA emits only single-action groups; `_settle_exits` is a
        no-op there.)
Gate 2  python -m pytest -q -> 582 passed, 1 warning
Gate 3  greps (backtester/ tests/ examples/)
        multi-action        -> only tests/test_actions.py:528 (comment describing
                               the per-action log index; not a gate)
        actions[0]          -> zero in `_validate_no_duplicate_structure_mods`
                               and `_dispatch_synthesized_order`
        len(group.actions) > 1 / len(actions) != 1 -> zero in order_assembly.py
                               and backtest_engine.py
```

### Doc sync
- `design_notes.md` §3.7.1 — **"multi-action groups" removed** from the named
  gate list (not softened; remaining gates: multi-leg modifications,
  short-structure partial modifications).
- `design_notes.md` §3.7.2 — empty-trade/`exit_date` deferral replaced with the
  implemented `_settle_exits` semantics (same-day re-open now real).
- `design_notes.md` §3.8 — "Multi-action gate" replaced with "Multi-action
  groups" (supported; commit fail-loud, not transactional); "multi-action
  groups" removed from the future-extension list.
- `design_notes.md` §3.9 — UNWIND commit bullet gains the same-day settle
  semantics and the cross-group note.
- `actions.py::ActionGroup` docstring — single-action-subset sentence removed.
- `README.md` — untouched (no gate mention).

### Scope / process
One diff scoped to this task's files/hunks; baseline = post-cost-restructure
working tree (uncommitted).  Prior-task hunks (OrderMapping,
`ExecutionGroupRecord`, summary rewrite) belong to the prior review trail and
are not part of this change.  No git commit, no push, no backups, no scratch
dirs in-tree.  Gates run in an out-of-tree scratch copy (`%TEMP%\opencode\…`);
repo `results/` not written.

## 2026-10-30 – Remove the ROLL-action vestige (stubs + misleading field name)

### Prompt
Remove the residue of the dead ROLL-action design: two stub methods and one
misleading field name.  Record the *future* roll design (group-level `intent`,
roll as a synthesis rule + commit special case) as documentation only.  No
schema change, no new code paths.

### Ruling checkpoint (verified before edits)
Phase 0 verified items 1–10.  Findings:
- **Item 1/2 confirmed** — `StrategyStructure.roll` (`strategy_structure.py:41`)
  and `Trade.roll_structure` (`trade.py:33`) exist; the latter delegates to the
  former.
- **Items 3/4/5: no production caller.**  The only production hit for
  `roll_structure` / `.roll(` was the delegation itself; the only test callers
  were `test_strategy_structure.py::test_roll_raises_not_implemented` and
  `test_trade.py::test_roll_structure_calls_roll`, both asserting
  `NotImplementedError`.  No test asserted anything beyond the stub.
  `test_backtester.py::test_multi_action_group_roll_commits` only has "roll" in
  its name — it exercises `UNWIND` + `NEW-extend`, not the roll API.
- **Item 6/7 confirmed** — the only entry-date-shaped field on
  `StrategyStructure` was `original_entry_date`, set once in `open()`.
- **Item 8: one production reader** — `summary.py::_extract_structure_data`
  (plus an error-message string).  Test readers: `test_strategy_structure.py`,
  `test_trade.py`, `test_summary.py` (two fixtures).
- **Item 9 confirmed** — `DEFAULT_RULE_ORDER` retains `"roll"`; left untouched.
- **Item 10** — doc surface to update: §3.2, §3.3, §3.7.1, §3.8, §3.9; plus
  §5's Phase-1 stub wording (amendment A1) and the `summary.py` error string
  (amendment A2, required by Gate 3).  `README.md` had zero hits.
- **No STOP.**

### What changed
- **`strategy_structure.py`** — deleted `roll()` (no replacement); renamed
  `original_entry_date` → `entry_date` (`__init__` and `open`); added the class
  docstring (structure vs trade entry date; roll lineage is a planned synthesis
  rule + commit special case); expanded the `open()` docstring (entry date is
  once-only; the planned roll special case is the sole way it may differ from
  the actual open date).
- **`trade.py`** — deleted `roll_structure()` (no replacement).
- **`summary.py::_extract_structure_data`** — `structure.original_entry_date`
  → `structure.entry_date`; the fail-loud message now says `entry_date`.  No
  other change in the method.
- **Tests** — deleted `test_roll_raises_not_implemented`
  (`test_strategy_structure.py`) and `test_roll_structure_calls_roll`
  (`test_trade.py`); renamed the entry-date tests.  `test_trade.py` gained an
  explicit distinction because two tests were both momentarily named
  `test_add_structure_sets_entry_date`: the `Trade.entry_date` test keeps the
  name, the `StrategyStructure.entry_date` assertion test is
  `test_add_structure_sets_structure_entry_date`.

### Tests (582 → 580; both collected and passing)
| file | change | delta |
|---|---|---:|
| `tests/test_strategy_structure.py` | `test_open_sets_original_entry_date` → `..._entry_date`; `test_open_does_not_overwrite_original_entry_date` → `..._entry_date`; `test_original_entry_date_unchanged_by_add_unwind` → `test_entry_date_...`; **deleted** `test_roll_raises_not_implemented` | −1 |
| `tests/test_trade.py` | `test_add_structure_sets_original_entry_date` → `test_add_structure_sets_structure_entry_date`; **deleted** `test_roll_structure_calls_roll` | −1 |
| `tests/test_summary.py` | two fixtures: `structure.original_entry_date = ...` → `structure.entry_date = ...` | 0 |
| all other files | untouched | 0 |
| **total** | | **−2** |

Before: `python -m pytest -q` → 582 passed, 1 warning.
After: `python -m pytest -q` → 580 passed, 1 warning.

### Gates (applied tree)
```
Gate 1  canonical stdout SHA (UUID-normalized, SHA-256)
        before: be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        after : be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs /
        stderr 0.  SMA never calls roll; `entry_date` is read only by
        `_extract_structure_data`, with the same values (rename only).
Gate 2  python -m pytest -q -> 580 passed, 1 warning
Gate 3  greps (backtester/ tests/ examples/, *.py)
        roll_structure     -> zero
        \.roll(            -> zero
        original_entry_date-> zero
        NotImplementedError in strategy_structure.py / trade.py -> zero
        DEFAULT_RULE_ORDER retains "roll" (expected, untouched)
```

### Doc sync (`design_notes.md`; `README.md` untouched — no hits)
- **§3.2** — removed the `roll` lifecycle method and the "FIFO ordering and roll
  continuity" / `original_entry_date`-inheritance paragraph; replaced with
  "Entry date and roll (planned)" (roll is a synthesis rule emitting
  `[UNWIND(old), NEW-extend(new)]` with `intent='roll'`, §3.8).  Renamed the
  remaining `original_entry_date` references to `entry_date`; dropped the
  "rolled" wording from the opening description and lockstep parenthetical.
- **§3.3** — removed the `roll_structure` lifecycle bullet; `unwind_structure`
  now carries the one-line pointer to §3.8.
- **§3.7.1** — appended "(planned) Intent vs. tag vs. provenance" (who emitted
  vs. what the event economically is vs. what the position is; roll needs
  `intent`; hedge belongs in `tags`).
- **§3.8** — removed **Roll** from the future-extension list; replaced the roll
  future-extension entry with the corrected "(planned) Roll — synthesis rule +
  commit special case (not an action type)" subsection (three commit writes;
  double-count prevention in `_extract_structure_data`; stubs removed); added
  the "(planned)" scaling-rule statelessness sentence.
- **§3.9** — **both** `ROLL`-orders subsections removed (there were two
  duplicates), replaced by one pointer to §3.8; the risk-computation note no
  longer lists `ROLL`; dropped "rolling of structures" from the capability
  summary.
- **§5 (Phase 1)** — items 4/5/8 updated: no `roll(new_structure, date)` stub,
  no `roll_structure` stub, no "`ROLL` handling can be stubbed"; each now
  points to §3.8.
- Left untouched (reviewed, not the ROLL-action design): §3.10's `lot_id`
  grouping, §9's future-OMS `lot_id` roll continuity, §3.13's conceptual
  "rolls" cost sentence, `next_valid_day`'s "futures rolls" comment, and the
  tenor "date-rolling" prose.

### Deviations / notes
- **A2 applied** — the `_extract_structure_data` error string was renamed to
  `entry_date` (the prompt said "no other change in the method", but Gate 3
  requires zero `original_entry_date` under `backtester/`).
- **A1 applied** — §3.2/§3.9 capability wording that still presented rolling as
  a current lifecycle fact was corrected, so the new §3.8 pointer is not
  contradicted within the same section.
- **A3 applied** — `docs/phase2_plan.md:93` listed "`ROLL` execution" as
  remaining future work; replaced with "roll synthesis rule + commit special
  case (§3.8)".  Docs-only; no other line in that file touched.
- **A4** — appended without a ToC row, matching the two preceding entries.

### Scope / process
One diff scoped to this task's files/hunks; baseline = post-multi-action-gate-
lift working tree (uncommitted).  Prior-task hunks are not touched.  No git
commit, no push, no backups, no scratch dirs in-tree.  Gates ran in an
out-of-tree scratch copy (`%TEMP%\opencode\qbt-roll`); repo `results/` not
written.

## 2026-10-31 – Remove `Contract.strike` (T-live terms live in `params`)

### Prompt
`strike` was added as a base `Contract` field on the argument that it is the
sole T-live field `complete_contract` sets.  That argument is weak: `params`
already holds resolved identity terms (`maturity`, etc.), and keeping `strike`
outside `params` puts it outside the pricer cache key (§3.6 defines the key as
ticker, asset class, plus the contents of `params`), risking collisions between
contracts that differ only by strike.  Pure removal; **no `params["strike"]`
key is added** (no producer exists).  The field is deleted and the future
convention is recorded in the two docstrings and in §3.1/§3.6.

### Ruling checkpoint (Phase 0, verified before edits)
Items 1, 5, 7, 8, 11 confirmed:
- **Item 1** — the field and its "T-live resolved strike" comment existed at
  `instruments.py:26-30`.
- **Item 5** — pricers are only `base_pricer.py` + `equity_pricer.py`; no FX/OTC
  option pricer exists.
- **Item 7** — no `hash(contract`, `{contract}`, `Contract` dict-key/set-member,
  and no `__hash__`/`__eq__` anywhere.
- **Item 8** — `"strike"` was not in `BasePricer._INFRA_KEYS` and was not added.
- **Item 11** — `ContractSpec` (`actions.py:136-148`) has no `strike`, and none
  was added.

Items that were materially **zero in production** (the task's core claim):
- **Item 2 – writers: zero.**  No `strike=` in any production `Contract(...)`
  construction and no `.strike =` assignment anywhere.  One test-only writer
  existed (`tests/test_instrument.py:32`) and was deleted with its tests.
- **Item 3 – readers: zero.**  No production `contract.strike`, no
  `getattr(..., "strike")`, and no `params["strike"]` / `params.get("strike")`.
  Two test-only readers existed (`tests/test_instrument.py:29,33`) and were
  deleted.
- **Item 4 – `complete_contract` overrides: default only.**  The only production
  definition is `BasePricer.complete_contract` (`base_pricer.py:57`), body
  `return contract`.  The five test-local overrides (`test_execution.py:27`;
  `test_backtester.py:546,838,898,1737`) return `contract` unchanged and write
  no `strike`; left untouched, so scope did not change.
- **Item 6 – cache key: none exists yet.**  No pricer implements caching and no
  key construction exists in `BasePricer`/`EquityPricer`.  The cache-key
  argument is forward-looking only; the rule is recorded in §3.6.

Items 9/10 triggered STOP conditions (test assertions at `:27-33`; four doc
lines beyond the §3.1 field listing described `strike` as a base field at
`:152`, `:443`, `:917`, `:1625`).  Amendments A1 (delete the two tests) and A2
(sync those four doc lines) were approved before applying.

### What changed
- **`instruments.py`** — deleted `strike: float | None = None` and its
  T-live-resolved-strike comment block; the class docstring now states identity
  lives in `ticker`/`asset_class`/`multiplier`/`currency`/`params`, and that
  T-live terms (e.g. a future FX/OTC option's `strike`) are written into
  `params` by `pricer.complete_contract` so they stay inside the cache key.
- **`pricers/base_pricer.py`** — docstring only; records the future convention
  `dataclasses.replace(contract, params={**contract.params, "strike": value})`
  and why the term belongs in `params`.  Body unchanged.
- **`tests/test_instrument.py`** — deleted `test_strike_defaults_none` and
  `test_strike_is_carried` (asserted only the removed field).
- **No `params["strike"]` placeholder, no `complete_contract` override, no
  `ContractSpec` change, no `_INFRA_KEYS` change, no pricer change.**

### Tests (580 → 578; both collected and passing)
| file | change | delta |
|---|---|---:|
| `tests/test_instrument.py` | deleted the two `strike` field tests | −2 |
| all other files | untouched | 0 |
| **total** | | **−2** |

Before: `python -m pytest -q` → 580 passed, 1 warning.
After: `python -m pytest -q` → 578 passed, 1 warning.

### Gates (applied tree)
```
Gate 1  canonical stdout SHA (UUID-normalized, SHA-256)
        before: be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        after : be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs /
        stderr 0.  No instrument in the example sets `strike`; the field had
        no reader, so the change is inert.
Gate 2  python -m pytest -q -> 578 passed, 1 warning
Gate 3  greps (backtester/ tests/ examples/, *.py)
        contract.strike         -> zero
        \.strike                -> zero
        strike= in Contract(    -> zero
        strike: float | None    -> zero
        "strike" in _INFRA_KEYS -> zero
        (the `params["strike"]` reference in the BasePricer docstring is
        expected)
```

### Doc sync (`design_notes.md`)
- **§3.1** — removed `strike` from the `Contract` field list; added the forward
  convention sentence (`params` + `complete_contract`, hence inside the cache
  key); rewrote the "first T-live field" sentence so T-live terms live in
  `params`, never in a separate base field.
- **§3.6** — the `complete_contract` incompleteness-predicate example is now
  `if "strike" in contract.params`; added the sentence that terms written into
  `params` are automatically part of the cache key.
- **§3.9** — the partial-contract note now says T-live terms are "not yet
  written into `params`".
- **§3.15** — dropped `strike` from the `Contract` diagram line.
- Left untouched (reviewed, already `params`/`leg_dict`-framed): §3.1 `params`
  examples, §3.6 `leg_dict` prose, §3.11's derived `'strike'` field,
  `docs/phase2_plan.md`'s future netting-key note, and `actions.py:139`'s
  `ContractSpec` docstring.

### Scope / process
One diff scoped to this task's files/hunks; baseline = post-roll-vestige-
removal working tree (uncommitted).  Prior-task hunks are not touched.  No git
commit, no push, no backups, no scratch dirs in-tree.  Gates ran in an
out-of-tree scratch copy (`%TEMP%\opencode\qbt_strike\repo2`); repo `results/`
not written.  Appended without a ToC row, matching the preceding entries.


## 2026-10-31 – Batch A: legacy-only field cleanup + DataView ISO normalization

### Principle (recorded for future additions)
**Legacy-only fields are removed; reserved-for-future and invariant fields stay.**
A field is legacy-only only when it has **no function reader + no human-analysis
purpose + is not reserved-for-future**.  "No function reader" alone is not
sufficient: it would strip the per-leg analysis surface (`LegState` /
`LegSnapshot` / `TradeRecord` fields) that is the point of the system.  Every
new field must be checked against this principle before it is added.

### Prompt / scope
Three confirmed removals plus a repository-wide field scan.  The owner ruled on
every `uncertain` row; the scan's "test-only reader ⇒ remove" shortcut was
overruled for the analysis surface.

### Phase 0 – verified facts (before edits)
- `DataView` normalized **no** date on entry.  `last_valid_day` takes **no**
  date argument (it resolves from `_date`/`_cutoff`), so there are **3**
  normalization sites, not 4.
- `CalendarProvider._calendar_day` = `date.fromisoformat(str(value)[:10])`
  (the style mirrored).
- Pricer `ticker_to_calendar_code` existed on `BasePricer.__init__` /
  `EquityPricer.__init__`; its only use was `_build_contract` stamping
  `trading_calendar_code` / `settlement_calendar_codes`.
- `BaseSignal.ticker_to_calendar_code` is separate and live (`is_tradable`);
  untouched.
- `Contract.trading_calendar_code` / `.settlement_calendar_codes` had **zero**
  production readers (test-only), and `settlement_calendar_codes` was never
  populated non-empty.
- `PositionBooks.for_strategy` was already gone (the 2026-10-23 worklog was
  right); only the thin `PositionBooks` wrapper remained.

### Rulings applied
- **Remove:** `Contract.trading_calendar_code`, `Contract.settlement_calendar_codes`,
  both `_INFRA_KEYS` entries, the `PositionBooks` wrapper.
- **Keep (analysis surface, overruled):** `LegState.leg_id` / `.tags`,
  `LegSpec.tags`, `LegSnapshot.leg_id` / `.asset_class` / `.entry_price` /
  `.current_price` / `.daily_total_pnl` / `.component_pnls` / `.risk_measures`,
  `Holding.leg`, all `TradeRecord` fields, `PositionBook.trade_history`,
  `LegState.pricing_inputs`, `Contract.params`, `AggregationContext.execution_log`
  / `.calendar` / `.action_group_log`.

### What changed
- **`data_view.py`** — added module-level `_iso_day` (mirrors
  `_calendar_day`) and applied it at 3 sites: `get_price.as_of`,
  `get_series.start`, `get_series.end`.  `last_valid_day` / `reference_price`
  untouched; `_cutoff` is already ISO.
- **`pricers/base_pricer.py`** — deleted `__init__` and both calendar entries
  from `_INFRA_KEYS`; `_build_contract` is now key-filter + `Contract(**kwargs)`.
- **`pricers/equity_pricer.py`** — `__init__(self, provider)`;
  `super().__init__()`.
- **`instruments.py`** — deleted both calendar fields and their comments.
- **`position_books.py`** — deleted the `PositionBooks` wrapper (`Holding` /
  `PositionBook` stay).
- **`actions.py`** — `AggregationContext.position_books: PositionBooks` →
  `position_book: PositionBook`.
- **`backtest_engine.py`** — constructs `PositionBook` directly; passes it to
  the signal and the context; `_build_structure_from_order` now sets
  `LegState.tags` from the corresponding `LegSpec.tags` via
  `_structure_leg_specs`, with a leg-spec/leg count guard.
- **`order_assembly.py`** — 5 `ctx.position_books.full()` → `ctx.position_book`.
- **Call sites** — `examples/sma_crossover_example.py:60` and
  `tests/test_backtester.py:1897` dropped the pricer `ticker_to_calendar_code=`
  argument.  `BacktestConfig` / `SMACrossoverSignal` / `DataView` sites stay.
- **Tests** — deleted `test_instrument.py::TestContract::test_calendar_fields_*`
  and `test_pricers.py`'s four calendar tests; renamed
  `TestPositionBooks` → `TestPositionBook` and dropped the wrapper-identity
  test (all `.full()` call sites removed); updated
  `test_actions` / `test_backtester` / `test_order_assembly` / `test_signal`
  to `PositionBook`; added `TestIsoNormalization` (4 tests) to `test_data_view.py`.
- **Docs** — §3.1 (both fields gone, `_INFRA_KEYS` list), §3.5 (calendars are
  facts, `ticker_to_calendar_code` interim), §3.6 (cache key = identity, no
  calendar fields), init sequence (no pricer mapping), §3.9 (PositionBook,
  resolution date, no stamping bullet), the Phase-2 summary note,
  `docs/phase2_plan.md`, `README.md:126`, and the example comment.

### Note on `_structure_leg_specs(action, content_index)`
For a `TradeSpec`, it indexes `action.spec.structures[content_index]`.  That is
correct only because order assembly produces one order per structure on the
`_commit_open` path (`len(items) == len(action.spec.structures)`).  No
assertion is added; the upstream positional invariant is the guard.

### Tests (578 → 575; both collected and passing)
| file | change | delta |
|---|---|---:|
| `tests/test_instrument.py` | deleted 2 calendar-field tests | −2 |
| `tests/test_pricers.py` | deleted 4 calendar-stamping/filter tests | −4 |
| `tests/test_actions.py` | renamed `TestPositionBooks` → `TestPositionBook`; deleted the wrapper-identity test | −1 |
| `tests/test_data_view.py` | added `TestIsoNormalization` (4 tests) | +4 |
| other touched test files | `PositionBooks` → `PositionBook` mechanical | 0 |
| **total** | | **−3** |

Before: `python -m pytest --collect-only -q` → **578** collected; `pytest -q` →
578 passed.
After: `pytest -q` → **575 passed**, 1 warning (pre-existing missing-data
warning in `test_execution.py`).

### Gates (applied tree)
```
Gate 1  canonical stdout SHA (UUID-normalized, SHA-256; piped, not redirected)
        before: be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        after : be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        identical: 257 lines / 39,979 normalized bytes / stderr empty.
        The example's fixtures are strict ISO, no removed field was read, and
        SMA leg tags are empty -> LegState.tags stays None.  Change is inert.
Gate 2  python -m pytest -q -> 575 passed, 1 warning
Gate 3  greps (backtester/ tests/ examples/, *.py)
        ticker_to_calendar_code in pricers/ -> zero
        trading_calendar_code                -> zero
        settlement_calendar_codes            -> zero
        PositionBooks                        -> zero
        for_strategy                         -> zero
        _iso_day                             -> helper + 3 call sites
```

### Scope / process
One diff scoped to this task; baseline = post-`Contract.strike`-removal working
tree (uncommitted).  Prior-task hunks untouched.  No git commit, no push, no
backups, no scratch dirs in-tree.  Gate 1 ran in an out-of-tree copy
(`%TEMP%\opencode\batchA`); repo `results/` not written.

## 2026-11-01 – Internalized calendars + identity fields + dispatch/cost keyed by `(asset_class, instrument)`

### Prompt
Three coupled changes, no behaviour change for spot equity: (1) `Contract` /
`ContractSpec` gain `underlying` and `instrument`, with reference data
authoritative; (2) calendars split into a per-series **data** calendar and a
per-instrument **tradable** calendar, both internalized in reference CSVs, and
`BacktestConfig` loses **only** `ticker_to_calendar_code` (`calendar_provider`
and `simulation_calendar_codes` unchanged); (3) `is_tradable(date, tickers)`
keeps its signature and `BaseSignal.__init__` loses only
`ticker_to_calendar_code`.  All config-keyed lookups use
`(asset_class, instrument)`.  One diff; no git operations.

### Phase 0 findings that shaped the diff
- `asset_class_configs` lookups were exactly five (order dispatch, PnL, risk,
  commit pricing inputs, execution probe); `CostModel` had one bare-string
  lookup.  No scope growth.
- `BacktestConfig.data_feed` was optional but 33/34 test construction sites
  omitted it; because order conversion now needs the reference row, the tested
  sites gained `data_feed=data_feed` (mechanical).
- `CONTRACT_SPEC_KEYS` had to gain `underlying`/`instrument` too (not just
  `_INFRA_KEYS`), or a spec `params` entry could shadow a named identity field.
- Reference data is authoritative, so the spec's `multiplier` hint is ignored;
  `test_pnl_with_multiplier` was retargeted to a `TESTX` instrument (50× in the
  fixture reference CSV) rather than deleted, and metadata-over-hints is pinned
  by dedicated tests.
- `market_data/*.csv` is gitignored; `.gitignore` gained two negations so the
  new reference CSVs are tracked (same pattern as the four example `*_eod.csv`).

### Production changes
- **Identity.** `Contract` gains `underlying: str | None = None` and
  `instrument: str = "spot"`, with `__post_init__` self-healing `underlying` to
  `ticker`. `ContractSpec` gains the same fields as advisory hints;
  `CONTRACT_SPEC_KEYS` includes both so they are reserved in `params`.
  `BasePricer._INFRA_KEYS` includes `underlying`/`instrument`, and
  `_build_contract` passes both into `Contract(...)`.
- **Reference data.** `CsvBackend` gains `_load_instruments` / `_load_series_meta`
  (cached once per instance, required columns, null cells and duplicate tickers
  rejected) plus `get_series_calendar` / `get_instrument_metadata`
  (ticker is the lookup key, not part of the returned dict; missing file/row
  raises `FileNotFoundError`). `DataFeed` delegates both.
- **Calendars.** `CalendarProvider.is_instrument_tradable(ticker, date)` resolves
  the tradable calendar code from the feed and delegates to `is_valid_day`; no
  `is_tradable_series` was added. `DataView` drops `ticker_to_calendar_code` /
  `calendar_code_for`; `last_valid_day` (and the `get_price` calendar check) now
  resolves the series' data calendar via `get_series_calendar` and fails loudly
  on a missing row; a view with no calendar is calendar-blind (data presence).
- **Dispatch / cost.** `order_assembly._spec_dict(spec, metadata)` takes identity
  from metadata and ticker from the spec; `_new_order_leg` (replacing
  `_pricer_for`) requires `config.data_feed`, looks up metadata, builds the tuple
  key, and raises `Unknown instrument` on a missing config entry. PnL, risk,
  commit pricing-inputs and the execution probe all key on
  `(contract.asset_class, contract.instrument)`. `CostModel` calculators are
  keyed by the same tuple.
- **Signal.** `BaseSignal.__init__` drops `ticker_to_calendar_code`;
  `is_tradable` iterates `is_instrument_tradable` and preserves the
  `calendar_provider is None → True` branch. `SMACrossoverSignal` drops only the
  constructor argument; its `is_tradable(date, [ticker])` call is unchanged.
- **Example / data.** `market_data/{instruments,series_meta}.csv` added;
  `examples/sma_crossover_example.py` uses `("equity", "spot")` keys and no
  mapping.

### Tests
- Fixtures: new `tests/test_data/instruments.csv` (SPY) and `series_meta.csv`
  (SPY + VIX); `test_data_view.env` and `test_backtester.simple_csv` now write
  reference CSVs (plus a `TESTX` 50× series) into their temp base dirs.
- Migration: every `asset_class_configs={"equity": …}` and
  `CostModel({"equity": …})` became the tuple key; `data_feed=` added to the
  `BacktestConfig` sites; `test_signal`'s stub calendar gained
  `is_instrument_tradable`; `test_order_assembly`'s stub config gained a feed,
  reference rows, and metadata-authority assertions.
- New: `TestTupleKeyedDispatch` (PnL/risk/commit pricing-inputs tuple keys, plus
  bare-key non-match), `TestReferenceData` (loading, caching, missing
  file/row, duplicates, data-only VIX), `TestIsInstrumentTradable`,
  `TestDataFeedReference`, `CostModel` tuple-key tests, calendar-blind-preserved
  and metadata-over-hints tests, `Contract` underlying/instrument tests.

### Test-count reconciliation (575 → 608, +33)
| Test file | Before | After | Delta | Explained by |
|---|---:|---:|---:|---|
| `tests/test_calendar_provider.py` | 95 | 98 | +3 | `TestIsInstrumentTradable` (3) |
| `tests/test_actions.py` | 89 | 91 | +2 | reserved-key param adds `underlying`/`instrument` (2) |
| `tests/test_order_assembly.py` | 62 | 65 | +3 | +4 (missing row, feed guard, metadata-over-hints, unknown instrument) −1 (`test_missing_asset_class_fails_at_conversion`) |
| `tests/test_backtester.py` | 52 | 57 | +5 | `TestTupleKeyedDispatch` (5) |
| `tests/test_data_view.py` | 40 | 41 | +1 | +1 missing-series-row, +1 `calendar_code_for` gone, −1 `test_mapping_is_copied` |
| `tests/test_csv_backend.py` | 21 | 30 | +9 | `TestReferenceData` (9) |
| `tests/test_signal.py` | 28 | 28 | 0 | −2 mapping tests, +2 (missing-row fail-loud, calendar-blind preserved); stubs/closed-day cases retargeted |
| `tests/test_instrument.py` | 17 | 19 | +2 | underlying self-heal + explicit identity |
| `tests/test_pricers.py` | 14 | 15 | +1 | `underlying`/`instrument` infra keys |
| `tests/test_execution.py` | 13 | 15 | +2 | probe tuple key + bare-key non-match |
| `tests/test_cost_model.py` | 12 | 14 | +2 | tuple key + bare-key non-match |
| `tests/test_data_feed.py` | 8 | 11 | +3 | `TestDataFeedReference` (3) |
| all other files (summary, orders, trade, fx/provider, order_mapping, strategy_structure, execution_log, equity_price) | 124 | 124 | 0 | no edits |
| **total** | **575** | **608** | **+33** | |

Arithmetic check: changed-file deltas 3+2+3+5+1+9+0+2+1+2+2+3 = 33; unchanged 124 on both sides; 451+124 = 575 and 484+124 = 608.

### Gates (applied tree)
```
Gate 1  canonical SMA SHA (UUID-normalized, SHA-256)
        before: be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        after : be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c
        identical: 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr;
        canonical diff empty; raw diff is UUID tokens only.
Gate 2  python -m pytest -q -> 608 passed, 1 warning (baseline 575)
Gate 3  greps (backtester/ tests/ examples/)
        ticker_to_calendar_code            0
        asset_class_configs[contract.asset_class] / ["equity"]   0
        _calculators.get(asset_class)      0
        is_tradable_series                 0
        holding.structure                  0
        underlying/instrument on Contract + ContractSpec + _INFRA_KEYS +
          _spec_dict + _build_contract     present
        get_series_calendar                CsvBackend, DataFeed; DataView.last_valid_day
        get_instrument_metadata            CsvBackend, DataFeed; is_instrument_tradable, _new_order_leg
        is_instrument_tradable             CalendarProvider; BaseSignal.is_tradable
        is_tradable(date, tickers)         signature unchanged
```

### Doc-sync
`design_notes.md` §3.1 (reference-authoritative identity, deferred full-identity
path, identity `_INFRA_KEYS`), §3.4 (pricer takes no calendar arg; steps 3/7),
§3.5 (data vs tradable calendars as reference data, new provider method,
removed per-run map), §3.6 (cache key `(ticker, asset_class, params)`;
`instrument` is dispatch identity, omitted only because `ticker` uniquely
determines it through reference data), §3.7 (tradability gate reads reference
data; calendar-blind preserved), §3.9 (`BacktestConfig` loses only
`ticker_to_calendar_code`; key type), §3.13 (`CostModel` keyed by the tuple),
§7 (vintage rule reads reference data), §8.1 (new DataFeed methods, reference
CSVs). `README.md` updated for the tuple keys, reference CSVs and the 608 count.

### Scope / process
Baseline = current uncommitted working tree.  No `git commit`, no push, no
backups, no in-tree scratch dirs.  Gate 1 ran in out-of-tree copies
(`%TEMP%/opencode/refbase_ref`, `refapplied`); repo `results/` not written.

## 2026-11-03 – Calendar-authoritative backend + masked reference price + `sizing_price_date`

### Scope
One diff.  Settles data masking, reindexing and forward-fill in the data layer:
the backend is now **calendar-authoritative** for data reads, `DataView.reference_price`
is a masked-series read with no staleness bound, and signals persist the sizing
observation date.  No SQL migration, HI→HIX6 lookup, new pricer, calendar-code
rename, or base-code composition — all out of scope.

### What changed
- **`calendar_provider.py`** — new module-level `is_valid_calendar_day(date,
  holidays)` (Mon-Fri minus holidays; stateless).  `CalendarProvider.is_valid_day`
  refactors to call it, preserving the `"all"` short-circuit *before* the helper.
- **`CsvBackend`** (`get_value` / `get_series`) — now **calendar-aware**:
  - `get_value` resolves `get_series_calendar(ticker)` **first** (so an unmapped
    ticker raises `FileNotFoundError` from `series_meta.csv`, not a raw-loader
    miss), masks a calendar-invalid day to `None`, and early-returns on
    `raw is None or len(raw) == 0` before `.loc[date]`.
  - `get_series` resolves the calendar first, early-returns on empty raw before
    any index access, supports **one-sided** bounds anchored to `raw.index[0]` /
    `raw.index[-1]` (never wall-clock), and reindexes to the calendar-valid days
    in range (`NaN` where no observation).  `"all"` uses a full calendar-day
    range; other codes filter with `is_valid_calendar_day`.  `_is_calendar_valid`
    short-circuits `ALL_CODE`.
  - Note: `pd.date_range(...).isoformat()` yields a `T00:00:00` suffix that never
    matches the `YYYY-MM-DD` raw index; the implementation uses
    `strftime("%Y-%m-%d")` (the literal spec form would have produced all-NaN).
- **`DataView`** — deleted `max_staleness_days` (parameter, validation, storage)
  and `_last_data_day_at_or_before_cutoff`; added `_reference_observation`
  (`get_series(None, cutoff)` → `dropna()` → last), `reference_price`, and
  `reference_price_date`, all sharing the helper.  Module docstring rewritten.
- **`actions.py`** — `ActionGroup.sizing_price_date: str | None = None`;
  `ActionGroupRecord` gains a `sizing_price_date` slot/property copied from the
  group in `__init__`.
- **`action_group_log.py`** — docstring records that the emitted record carries
  `sizing_price_date`.
- **`sma_crossover.py`** — entry path reads `reference_price_date` alongside
  `reference_price`; skips emission if the date is `None`; passes
  `sizing_price_date=<date>` on the `NEW` group.  Unwind groups carry `None`.
- **`data_feed.py`** — docstring: unmapped tickers now raise; known tickers with
  missing CSVs still degrade.
- **Data:** `market_data/series_meta.csv` gains `0005.HK,HK`, `0700.HK,HK`,
  `EURUSD,WEEKDAY`, `USDHKD,WEEKDAY`, `HKDUSD,WEEKDAY`.
  `market_data/holidays/WEEKDAY.csv` added (header only) and allow-listed in
  `.gitignore`.  `tests/test_data/series_meta.csv` mirrors the FX rows;
  `tests/test_data/holidays/WEEKDAY.csv` added.
- **FX mapping note:** `FxRateProvider` probes the direct `{from}{to}` pair
  (e.g. `HKDUSD`) before the inverse fallback.  `HKDUSD` has no CSV, so it is
  mapped to `WEEKDAY`; `get_series` returns an empty series (mapped ticker,
  missing file) and the inverse `USDHKD` path runs unchanged.  This is why the
  mapping includes a direction with no file.

### B2 reversal (recorded, not net-new)
Task 5d-1b (B2) added `DataView(max_staleness_days=7)`: a gap longer than the
bound resolved `reference_price` to `None` and the signal silently skipped.
**That bound is removed.**  Rationale: a market closed for a week should size on
its first re-open day, not be blocked; the silent skip is replaced by explicit
post-hoc visibility via `sizing_price_date` (on `ActionGroup` and
`ActionGroupRecord`).  A signal that cannot obtain a reference price must not
emit, and never emits with `sizing_price_date=None` as a substitute.
`_last_data_day_at_or_before_cutoff` is gone; `_reference_observation` is the
single read.

### `"all"` vs `WEEKDAY`
- `"all"` (`ALL_CODE`) is **in-code, 24/7** — every calendar day valid, no file,
  never reaches `is_valid_calendar_day`.
- `WEEKDAY` is a **file-backed framework placeholder** (`market_data/holidays/WEEKDAY.csv`,
  header only; Mon-Fri, no holidays) and is **committed/tracked**, unlike the
  untracked collected holiday files (`US.csv`, `HK.csv`, `DE.csv`).  It exists so
  a ticker without a real market calendar (an FX pair) has an explicit
  business-day calendar instead of borrowing a market's holidays.

### Backend-calendar-awareness revision
§8.1 previously read as if the backend were storage-only.  It is now explicitly
calendar-aware for `get_value` / `get_series`: masking and reindexing happen in
the backend against each series' `series_meta.csv` calendar, independent of any
`CalendarProvider` on the `DataView`.  A calendar-blind `DataView` therefore
still receives masked series; "blind" now means only "no `prev_valid_day` for
`last_valid_day`".  `reference_price` (data-based) can legitimately diverge from
`last_valid_day` (calendar-based) when the last calendar-valid day has no
observation.

### Data-quality enumeration (the 15 root events)
**(a) Anomalous rows** (CSV row on a calendar-invalid day) — 12 confirmed:
- 2800.HK (HK, 7): 2013-08-14, 2016-08-02, 2016-10-21, 2017-08-23,
  2017-12-27, 2018-09-17, 2023-12-27.
- SXRT.DE (DE, 5): 2015-12-25, 2017-06-05, 2017-10-03, 2017-10-31, 2018-05-21.

**(b) Valid-day gaps** (calendar-valid day with no CSV row) — 3 in the
2000-01-01…2025-12-31 window:
- 2800.HK: 2012-03-19, 2025-10-24.
- SXRT.DE: 2025-10-24.
(Outside-window gaps — pre-2000 holidays absent from the 2000-start holiday
files, and post-2025 rows — are not root events: they are fixture-range
artefacts, not data faults.)

### Tests
Baseline 608 → **621** (+13).  Changed/new files:
- `tests/test_csv_backend.py`: `test_get_value_ticker_not_found` and
  `test_get_series_unmapped_ticker_raises` now expect `FileNotFoundError`
  from `series_meta` (calendar lookup precedes raw load); added
  `TestCalendarMasking` (8: holiday mask, series exclude, gap→NaN, `all`
  weekends, `WEEKDAY` weekends, unmapped-raise-before-raw, one-sided bounds,
  empty-raw guard); `test_price_and_holiday_caches...` gained a `series_meta`
  row; `test_empty_raw...` seeds the price cache (a header-only CSV fails
  earlier in `_load_csv`'s date parsing, unrelated to the guard).
- `tests/test_calendar_provider.py`: added `TestSharedCalendarPrimitive` (3:
  helper unit, provider `all` short-circuit, backend `all` short-circuit).
- `tests/test_data_view.py`: docstring; `_view` drops `max_staleness_days`;
  `TestReferencePriceStaleness` replaced by `TestReferencePriceMaskedSeries`
  (3: masked freshest + date, full-outage `(None, None)`, no staleness bound);
  masking assertions invert series/holiday expectations; blind-view tests
  re-pointed ("blind" = no `prev_valid_day`); clamps test uses `dropna()` (the
  code is correct; the original assertion assumed the holiday row survived).
- `tests/test_signal.py`: `make_view` separates alpha vs sizing series reads
  (`get_series.side_effect`); sizing test asserts `sizing_price_date`; added
  `test_unwind_has_no_sizing_price_date`; missing-price test uses an all-NaN
  price series.
- `tests/test_actions.py`: `sizing_price_date` default/carried on
  `ActionGroup`, copied on `ActionGroupRecord`, preserved through
  `ActionGroupLog.append` (3 new).
- `tests/test_equity_price_provider.py`: missing ticker now raises.
- `tests/test_backtester.py`: the two mock-signal-on-holiday tests now block at
  execution (backend masks) instead of filling; the integration assertion is
  `2024-01-04 not in series.index`.

### Gate 1 — before/after (scratch copies, out-of-tree; repo `results/` untouched)
Both SHAs are UUID-normalized SHA-256 over a canonical dump (trades + per-leg
P&L + equity curve):
```
before SHA b2a6cbcb92ed11ffab64f010bac090c47d24692762a7c0a1833c60ec9a9db87f   (git HEAD 367fe56, uncommitted tree)
after  SHA c059b1e8a5dc6698736e8c8e75936b671c4fc5c819c0c2bd611490b74b9b30e7
```
| Metric | Before | After | Delta |
|---|---:|---:|---:|
| trades | 230 | 230 | 0 |
| action-group records | 457 | 457 | 0 |
| total cost | 7905.314928 | 7904.879937 | -0.435 |
| return_gross | 335882.529559 | 332973.379393 | -2909.150 |
| return_net | 327977.214632 | 325068.499456 | -2908.715 |
| equity first (net) | -40.542959 | -40.542959 | 0 |
| equity last (net) | 327977.214632 | 325068.499456 | -2908.715 |

### Gate 1 attribution - every changed trade traced
Exactly **3** trades change (all exit date +1 day; entry, ticker unchanged);
no trade appears or disappears; no change is untraceable.

| # | Ticker | Entry | Exit before -> after | Root event(s) in trade window | Mechanism |
|---|---|---|---|---|---|
| 1 | 2800.HK | 2016-06-20 | 2016-11-03 -> 2016-11-04 | 2016-08-02, 2016-10-21 | (a) masking |
| 2 | SXRT.DE | 2017-09-22 | 2017-11-30 -> 2017-12-01 | 2017-10-03, 2017-10-31 | (a) masking |
| 3 | SXRT.DE | 2018-04-23 | 2018-06-20 -> 2018-06-21 | 2018-05-21 | (a) masking |

Mechanism isolation (run against the applied tree, out-of-tree):
- **base** (neither mechanism) vs **a_only** (mask holiday rows, keep sparse):
  the same 3 trades shift - all changes are (a).
- **base** vs **pure b_only** (keep every raw row, insert `NaN` only at the 3
  in-window valid-day gap dates): **identical** trade set - pure (b) has
  **zero** trade-level effect.
- Reason (b) is inert here: both the SMA window (`sma_crossover.py`, `dropna()`)
  and `reference_price` (`_reference_observation`, `dropna()`) discard inserted
  `NaN`s, so a valid-day gap only enlarges the dense index without changing the
  observation set.  (b) is still a real correctness change for the *data
  contract* (dense, explicit `NaN`); it just does not move this example.
- Cascade: masking each holiday row removes one point from the 50-day SMA window,
  shifting the rolling mean for up to 50 subsequent days - the exit-date shift by
  one day is that cascade resolving at the next crossing.  All three windows
  contain the listed anomalous rows; no other trade's SMA window contains an
  anomalous row or an in-window gap, and none changed.

Rebaseline note: the after-numbers are the **calendar-authoritative + reindexing
correction** (holiday rows masked, valid-day gaps made explicit), justified by
the trace above - not a regression.  Gate 1 accepts any delta traceable to (a) or
(b); here all observed deltas are (a), (b) is inert for this dataset.

### Gate 2 - tests
`python -m pytest -q` -> **621 passed, 2 warnings** (baseline 608 passed, 1
warning).  The +13 and the two changed-file expectations are itemised above.  The
new warning is the pre-existing "Order rejected ... data not available" from the
two retargeted mock-signal tests (backend masking blocks the holiday-row order).

### Gate 3 - greps
- `max_forward_fill_days` - 0 (design_notes section 3.4 bullet removed).
- `max_staleness_days` - 0 in `backtester/`; remaining hits are the two
  intentional assertions in `test_data_view.py` (negative: `not hasattr` /
  `pytest.raises(TypeError)`) and historical worklog prose.
- `_last_data_day_at_or_before_cutoff` - 0.
- `is_valid_calendar_day` - defined in `calendar_provider.py`; called by
  `is_valid_day` and `CsvBackend._is_calendar_valid`, both `"all"` short-circuit.
- `_reference_observation` - on `DataView`; called by `reference_price` and
  `reference_price_date`.
- `sizing_price_date` - on `ActionGroup`, `ActionGroupRecord`,
  `ActionGroupLog.append` (via the record copy), `SMACrossoverSignal`.
- `reference_price_date` - on `DataView`; called by `SMACrossoverSignal`.
- `_raw_series` - 0 (actual loader is `_load_csv`).
- `ALL_CODE` - imported and short-circuited in `CsvBackend`.
- `WEEKDAY` - `market_data/holidays/WEEKDAY.csv` exists and is tracked (allow-listed
  in `.gitignore`); `market_data/series_meta.csv` maps `EURUSD`, `USDHKD`,
  `HKDUSD` to it.

### Housekeeping / follow-up
- `.gitignore` WEEKDAY allow-list is a **framework-placeholder** exception, not
  collected data - recorded here as the follow-up note so the distinction is not
  lost.
- No `git commit`, no push, no backups, no in-tree scratch dirs.  Gate 1 ran in
  out-of-tree copies (`%TEMP%/opencode/cal_pre`, `cal_post`); repo `results/` not
  written.


## 2026-11-03 - SHA capture reconciliation + empty-raw guard (methodology closure)

### Scope
No behavioural change expected.  Reconciled the canonical-SHA capture method
against the pinned literal, and closed the present-but-empty CSV semantics.  One
small guard in `_load_csv`; otherwise documentation only.

### Canonical-SHA capture reconciliation
The pinned baseline `be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c`
was produced by **Method A**:

> Run `python examples/sma_crossover_example.py` in a scratch tree (with
> `results/` present so the Excel write succeeds), capture **stdout**; normalize
> line endings to CRLF (`

|
|
` -> `

`); replace every UUID token
> (dashed `8-4-4-4-12` **or** 32-hex) with `UUID_0001...` in first-encounter
> order; SHA-256 over the normalized bytes; require stderr empty.

The prior task's `b2a6cbcb...` (pre) / `c059b1e8...` (post) were produced by
**Method B**, a different capture:

| Axis | Method A (historical, correct) | Method B (prior task, erroneous) |
|---|---|---|
| Source | example stdout | custom in-memory dump |
| Newline | CRLF (Windows redirect) | LF |
| UUID regex | dashed **or** 32-hex | 32-hex only |
| UUID replacement | `UUID_0001...` first-encounter | `<UUID>` constant |
| Content/format | printed tables + metrics | joined custom rows, floats rounded to 10 dp |

**Reproduction:** Method A on the pre-apply tree reproduces `be8d9825...`
exactly - 257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr.
The discriminator is CRLF: LF alone gives `f224c690...` (45,932 raw, 257 bytes
short); CRLF-normalized gives the pinned literal.  **No prior task drifted the
canonical output**; `be8d9825...` was correct all along, and `b2a6cbcb...` /
`c059b1e8...` are retired as capture-method errors.

**New canonical literal (Method A, post-apply):**
`da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2`
(257 lines / 46,189 raw / 39,979 normalized / 230 UUIDs / 0 stderr), superseding
`c059b1e8...`.  Deterministic across two runs.

### Empty-raw guard semantics
`_load_csv` previously caught only `FileNotFoundError`, so:
- a **header-only** CSV parsed to a 0-row object-dtype frame and then raised
  `AttributeError: Can only use .dt accessor with datetimelike values` at the
  date-normalization step;
- a **0-byte** file raised `pd.errors.EmptyDataError` from `read_csv`.

Neither reached the `raw is None or len(raw) == 0` guards, so a present-but-empty
file failed loud with an unhelpful traceback - unlike a fileless ticker
(`HKDUSD`), which degrades.  Inconsistent for no principled reason.

**Decision: (A) degrade.**  A config-valid ticker (`series_meta.csv` row) with no
observations is a data condition, not a configuration error.  One guard was added
in `_load_csv`: catch `pd.errors.EmptyDataError` and short-circuit a 0-row frame
(`df.empty`) **before** the `.dt` accessor, caching `None` exactly like a missing
file.  `get_value` -> `None`, `get_series` -> empty follow from the existing
guards.  **Code changed: yes, `_load_csv` only.**

### Prior report - three fixture-gap failures by name
During the calendar-authoritative task the first full run had three failures,
all fixture gaps, fixed at the fixture level:
- `tests/test_csv_backend.py::TestCalendarMasking::test_weekday_code_excludes_weekends`
  - the temp fixture lacked `holidays/WEEKDAY.csv`; fixed by writing the file.
- `tests/test_csv_backend.py::TestCsvBackendHolidays::test_price_and_holiday_caches_are_separate_namespaces`
  - the pre-existing test had no `series_meta.csv`, now required by every read;
  fixed by adding a `US,US` row.
- `tests/test_csv_backend.py::TestCalendarMasking::test_empty_raw_returns_empty_before_index_access`
  - a header-only CSV failed inside `_load_csv` before the guard; was worked
  around by seeding `_price_cache`.  This task's item-2 guard supersedes the
  workaround; the test now writes a real header-only file.

### Tests
`python -m pytest -q` -> **622 passed, 2 warnings** (was 621).  Net +1:
`test_empty_raw_returns_empty_before_index_access` rewritten to use a real
header-only file (no count change) plus new
`tests/test_csv_backend.py::TestCalendarMasking::test_zero_byte_csv_degrades`
(+1, `EmptyDataError`).

### Gate 1 (Method A, out-of-tree scratch copies)
```
before  be8d98254dce3c937a4effba0202a1e09b56b7b1d4115f80d24334ded981572c   (pre-apply, reproduced)
after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2   (post-apply)
```
The `_load_csv` guard is inert on the real example path (the sweep uses full
CSVs), so the post-apply SHA is unchanged by this task from the calendar task's
correct Method A value; only the retired Method B literals (`c059b1e8...`) are
replaced.

### Prompt-template correction note
The prior report's "(Task instruction asked for 'fake-before SHA')" parenthetical
was the prompt's unclear wording, not the agent's error.  The next task template
should state: *"Capture the pre-apply canonical SHA using the same method that
produced the pinned literal, then confirm it matches before proceeding."*  Method
A is now documented above so future Gate 1 captures have one reference.

### Scope / process
No `git commit`, no push, no backups, no in-tree scratch dirs.  Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/cal_pre`, `cal_post2`); repo `results/` not
written.

## 2026-11-03 - Corrective: multi-leg close, staggered Summary, run re-entrancy, pnl_calculator

### Four bug fixes
- **B1 `_commit_unwind`** (`backtest_engine.py`): a full close
  (`action.size is None`) uses `fraction = 1.0` by definition; the
  signed-fill / anchor reconstruction now applies only to partial unwinds.
  Multi-leg full close no longer raises (`+10/+5` -> `1.5`) or half-closes
  (`+10/-5` -> `0.5`).  Multi-leg creation and its atomic close are unchanged
  capabilities; no conversion-time gate was added.
- **B2 `Summary._extract_structure_data`** (`summary.py`): each structure's
  P&L window is derived from its own accrual length (`len(pnl_list)`), then
  validated as a subset of the trade window.  The calendar-overrun check runs
  *before* the trade-window check, so an over-long P&L cannot raise
  `IndexError` from inside the error message.  No zero-padding to the trade
  window: the per-structure dataset remains a real series over its own life.
- **B3 `Backtester.run`** (`backtest_engine.py`): run-scoped state is reset
  unconditionally *above* the empty-calendar early return, and the reset now
  includes `active_trades` / `trade_history`.  `self.trading_days` remains the
  instance attribute consumed by `BacktestResult`.  Second and empty-then-valid
  runs no longer inherit state.
- **B4 `AssetClassConfig.pnl_calculator`** (`backtest_engine.py`):
  `Backtester.__init__` raises `NotImplementedError` for any non-`None` value.
  Grep confirmed **zero** production/test/example construction sites set it, so
  no site was modified.  The field stays for forward shape.

### New regression tests (+11)
- `TestMultiLegFullClose::test_same_sign_multi_leg_full_close` (T1a)
- `TestMultiLegFullClose::test_opposing_sign_multi_leg_full_close` (T1b)
- `TestStaggeredStructureCloseSummary::test_staggered_close_summary_aligns_each_structure` (T2)
- `TestCommitPreconditionSuccessBranch::test_commit_preconditions_hold_for_aligned_fills` (T3)
- `TestRunReentrancy::test_run_is_reentrant_and_empty_run_resets_state` (T4)
- `TestWholeBookUnwindCommit::test_whole_book_unwind_closes_all_trades_and_structures`
- `TestLegSpecTagsWiring::test_leg_spec_tags_reach_leg_state`
- `TestTupleKeyedDispatch::test_risk_bare_key_silently_skips_pin`
- `test_reserved_leg_dict_keys_are_rejected_in_params` parametrize +3
  (`currency`, `multiplier`, `leg_id` -> +3 cases)

The P&L tuple-key pair already existed (`test_pnl_uses_the_tuple_key`,
`test_pnl_rejects_a_bare_asset_class_key`); no duplicate was added.
T2's expected values are fixture-derived (TESTX carries a 50x multiplier),
with a comment recording the derivation rather than weakening any assertion.

### Docs
Three `design_notes.md` additions: §3.8 ownership-at-conversion / BLOCKED edges;
§3.8 `action_group_id <-> order_group_id` reserved group pair; §3.9
`pnl_calculator` must stay `None` with the `NotImplementedError`.

### B2 x 'all' missing-data mode - no interaction
`_adjust_for_missing_structures` runs on the **raw** per-structure Series
immediately after `_extract_structure_data`, before `get_daily_series`
reindexes to `trading_days`.  A closed structure's post-close days are absent
(not genuine NaN), so `combined_mask` never flags them and no whole-trade
deferral is triggered.  No interaction observed.

### Phase 4 registered divergence (no behaviour change here)
`_compute_risk_for_date` silently skips an unknown `(asset_class, instrument)`
while `_compute_pnl_for_date` raises `ValueError`.  The bare-key risk behaviour
is pinned intentionally by `test_risk_bare_key_silently_skips_pin`; unify to
fail-loud when risk measures land for real.

### Gates
```
Gate 1  Method A canonical SMA SHA
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
Gate 2  python -m pytest -q        622 -> 633 passed
```
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/phase0_sha`).


## 2026-11-15 - Housekeeping: `ContractSpec.instrument` default

`ContractSpec.instrument` default aligned to `None` for consistency with the
other four advisory hints (`underlying`, `asset_class`, `multiplier`,
`currency`).  A bare `ContractSpec(ticker="ES")` no longer claims
`instrument="spot"`; the converter still stamps identity from the reference row
(`order_assembly._spec_dict` reads `metadata["instrument"]`), so behaviour is
unchanged.  `Contract.instrument` keeps its concrete `"spot"` default.

- **`backtester/actions.py`** - field changed to
  `instrument: str | None = None`; docstring states all five hints default to
  `None` and are resolved by the converter from reference data.
- **`tests/test_actions.py`** - new
  `TestContractSpec::test_advisory_hints_default_to_none` pins all five
  defaults (`+1`).
- **Docs** - `design_notes.md` has no `ContractSpec` field listing with a
  `spot` default (its §3.1 `"spot"` default is on `Contract`, which is
  correct); no change needed.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree pre/post copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
Gate 2  python -m pytest -q        633 -> 634 passed
Gate 3  ContractSpec.instrument = None ; Contract.instrument = "spot"
```
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/spec_pre`, `spec_post`).


## 2026-11-15 - Move `sizing_price_date` to `StructureSpec.reference_price_date`

### Scope
Pure metadata move plus a design-note correction.  A single `ActionGroup` can
hold multiple structures (e.g. SPY and HSI legs) sized on different days because
of different market holidays, so a group-level date was conceptually wrong; the
name "sizing" was also misleading (it records the observation used for lot/
quantity calculation, not risk allocation).  The audit field now lives on
`StructureSpec` as `reference_price_date`.  No calculation changed.

### Changes
- **`backtester/actions.py`** - removed `ActionGroup.sizing_price_date`; added
  `StructureSpec.reference_price_date: str | None = None` with the docstring
  "observation date of the reference price used to calculate the quantity
  (lots/shares) for this structure's legs; None if sized by other means".
  Removed the `ActionGroupRecord` slot and its copy from the group -- the date
  is permanently preserved inside `action_group.actions` specs, so the record
  need not duplicate it.
- **`backtester/action_group_log.py`** - dropped the `append()` docstring
  sentence describing the copied date.
- **`backtester/signals/sma_crossover.py`** - the entry path now passes
  `reference_price_date` into the `StructureSpec` rather than the `ActionGroup`;
  local/comment wording moved from "sizing" to "reference price".
- **`design_notes.md`** - §3.7 DataView, B2-reversal, SMACrossover and Sizing
  bullets updated to the structure-scoped field (basket structures each carry
  their own observation); §3.7.1 `StructureSpec` field listing now names
  `reference_price_date`.  The lot-math sentence now reads: lot rounding and
  multiplier math will be extracted into a shared `BaseSignal` helper, keeping
  the calculation in the signal layer to avoid target-vs-actual reconciliation
  mismatches that conversion-side lot rounding would cause.
- **Tests** - removed the three obsolete `ActionGroup` / `ActionGroupRecord`
  duplication pins (`test_sizing_price_date_is_carried`,
  `test_copies_sizing_price_date_from_the_group`,
  `test_append_preserves_sizing_price_date`) and the stale assert in
  `test_signals_own_neither_id_nor_emission_date`; added
  `test_reference_price_date_defaults_to_none_and_is_carried` on
  `StructureSpec`.  `test_signal.py` now pins the date on
  `StructureSpec.reference_price_date`; the unwind test asserts no structure
  spec is carried.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
Gate 2  python -m pytest -q        634 -> 632 passed, 2 warnings
Gate 3  grep sizing_price_date -> 0 hits in backtester/ tests/ examples/
        design_notes.md ; reference_price_date on StructureSpec ;
        "Moving it into synthesis is future work" removed
```
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/spec_pre`, `refdate_post`).

## 2026-11-16 – Simplify `DataView`: drop calendar artifacts

### Principle
The backend is now calendar-clean (`get_value` masks calendar-invalid days;
`get_series` reindexes to valid days). `DataView`'s calendar logic is therefore
redundant. `DataView`'s **only** jobs are enforcing the T-1 cutoff (no
look-ahead) and resolving dates; the backend owns all calendar truth.

### Phase 0 – verified facts (before edits)
- `CsvBackend.get_value` returns `None` on a calendar-invalid day
  (`backtester/data/csv_backend.py:118-120`); `get_series` reindexes to valid
  days with `NaN` padding (`:161-173`).
- `get_series` / `reference_price` / `_reference_observation` never read
  `self._calendar`; only `last_valid_day` and `get_price` did.
- `_iso_day` normalization existed in `get_price` (`data_view.py:153`).
- Real `DataView(calendar=...)` callers: `backtest_engine._build_data_view`
  and `tests/test_data_view.py` `_view` helper + `TestRealAnomalousDay`
  fixture. `tests/test_signal.py` already built a calendar-free view. The
  remaining `calendar=` hits were `AggregationContext`, not `DataView`.
- Test mocks use a real `DataFeed`/`CsvBackend` (masking); no mock relied on
  `DataView` to block holidays. `test_signal.py` uses a `MagicMock` feed but
  only for `get_series`/`reference_price`, not masking.
- Baseline: `632 passed, 2 warnings`; Method A SHA
  `da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2`.

### What changed
- **`backtester/data_view.py`** — removed `calendar=None` from `__init__` and
  `self._calendar`; rewrote `last_valid_day` to return the backend series' last
  index at or before the cutoff (no `.dropna()`, no `prev_valid_day`); removed
  the calendar-validity branch in `get_price` while preserving `as_of=None`
  resolution, `_iso_day` normalization and the cutoff guard.  Replaced the
  module docstring's "Per-series calendar scoping" block with a short
  "Calendar masking" section stating the backend owns masking.
- **`backtester/backtest_engine.py`** — dropped
  `calendar=self._config.calendar_provider` from `_build_data_view`.
- **`tests/test_data_view.py`** — removed `calendar=` from `_view` and all
  constructions; deleted the `CalendarProvider` import; merged scoped/blind
  duplicates into single backend-masked assertions; added
  `test_calendar_parameter_is_gone` (signature check) and a new
  `TestTrailingGap` (trailing `NaN` on a valid day: `last_valid_day` returns
  that day, `get_price` returns `None`, `reference_price` bridges to the prior
  actual observation).
- **Docs** — `design_notes.md` §3.4 (masking bullet, init sequence unchanged),
  §3.5 (provider header, data/tradable calendar paragraph, `prev_valid_day`
  note, call-time semantics, "Signal data scoping"), §3.7 (`DataView` bullet);
  example comment in `examples/sma_crossover_example.py`.  README carried no
  `DataView` scoping text to remove.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
Gate 2  python -m pytest -q        632 -> 632 passed, 2 warnings
Gate 3  grep _calendar in data_view.py                      -> 0 hits
        grep calendar= at DataView(...)/_view(...) sites    -> 0 hits
        .dropna() inside last_valid_day                     -> 0 hits
```
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/dv_pre`, `dv_post`); repo `results/` not
written.

## 2026-11-16 – Remove `last_valid_day`; unify `get_price` default

### Principle
`DataView.last_valid_day` returned the last *calendar-valid* index of the
backend's masked series even when that day carried no observation (a trailing
`NaN`).  That made `get_price(ticker)` (no explicit `as_of`) return `None`
whenever the freshest calendar-valid day was a `NaN`, silently skipping a trade
even though older data existed.  `reference_price_date` already resolves to the
last *actual observation* (it drops `NaN`s).  `last_valid_day` was redundant;
`get_price(as_of=None)` now resolves through `reference_price_date`.

### What changed
- **`backtester/data_view.py`** — deleted `last_valid_day`; `get_price` with
  `as_of=None` now calls `reference_price_date` (returning `None` only when
  there is no observation at or before the cutoff).  Explicit-`as_of` behaviour
  (`_iso_day` normalization, cutoff guard, backend `None` on calendar-invalid
  days) is unchanged.  Module docstring: removed the `last_valid_day` /
  "previous observable day" distinction and rewrote the calendar-masking block to
  state that `get_price(as_of=None)` resolves via `reference_price_date` and that
  strict lookups require an explicit `as_of`.
- **`tests/test_data_view.py`** — deleted `TestNoFeed.test_last_valid_day_requires_a_feed`;
  replaced `TestLastValidDay` with `TestGetPriceDefault` (`get_price("TEST")`
  reads the last actual observation; explicit holiday day still `None`; unmapped
  ticker still fails loud via `reference_price_date`); deleted
  `TestTrailingGap.test_last_valid_day_keeps_the_trailing_nan_day` and rewrote
  the remaining test to prove `get_price("TEST") == 20.0` skips the trailing
  `NaN`; rewrote `TestRealAnomalousDay.test_last_valid_day_is_the_previous_observable_day`
  as a `get_price` default check; extended
  `test_get_price_at_the_cutoff_is_allowed` with `get_price("TEST") == 102.0`.
- **`design_notes.md`** §3.7 — removed the `last_valid_day` sentences; documented
  that `get_price(as_of=None)` resolves through `reference_price_date`.
- **`docs/worklog_phase2.md`** — historical entries retained (append-only audit
  trail); only this entry records the removal.

### Gates
```
Gate 1  Method A canonical SMA SHA (out-of-tree copies)
        before  da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
        after   da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2
Gate 2  python -m pytest -q        632 -> 629 passed, 2 warnings
Gate 3  rg last_valid_day backtester/ tests/ examples/ design_notes.md -> 0 hits
```
Net −3 tests: deleted `test_last_valid_day_requires_a_feed`,
`test_last_valid_day_is_clamped_to_the_cutoff`,
`test_last_valid_day_keeps_the_trailing_nan_day`; the other `last_valid_day`
tests were converted to `get_price(as_of=None)` assertions.
No `git commit`, no push, no backups, no in-tree scratch dirs; Gate 1 ran in
out-of-tree copies (`%TEMP%/opencode/lvd_pre`, `lvd_post`); repo `results/` not
written.

## Decouple `get_price` from `reference_price_date`
Renamed `DataView._reference_observation` to `_latest_observation` and pointed `get_price(as_of=None)` at it directly (sizing methods keep using it); pytest 629 passed, canonical SMA SHA unchanged `da142838fa1b3ee7e8234084ccdeb71c5fb9b7af610232bbcca5685ba0cc53b2`.

---

Task 5 review continues in docs/worklog_phase2_task5_3.md.
