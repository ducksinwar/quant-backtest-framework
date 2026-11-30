import datetime
import math
import uuid
from dataclasses import dataclass, field, replace
from typing import Tuple

from backtester.actions import (
    ActionType,
    AggregationContext,
    StructureSpec,
    TradeSpec,
)
from backtester.calendar_provider import CalendarProvider
from backtester.data_view import DataView
from backtester.execution import (
    ExecutionContext,
    ExecutionOutcome,
    SimulatedExecution,
)
from backtester.execution_log import ExecutionGroupLog
from backtester.instruments import LegState
from backtester.action_group_log import ActionGroupLog
from backtester.order_conversion import build_order_groups
from backtester.order_mapping import OrderMappingBuilder
from backtester.position_book import (
    LegSnapshot,
    PositionBook,
    StructureSnapshot,
    TradeSnapshot,
)
from backtester.strategy_structure import StrategyStructure
from backtester.synthesis import Synthesis
from backtester.trade import Trade


def _tag_tuple(value) -> tuple[str, ...]:
    """Normalise a live tag list to a tuple; ``None`` becomes ``()``.

    Normalisation only: duplicates are preserved, so a snapshot's tags are
    exactly the tags the ``Trade`` / ``StrategyStructure`` / ``LegState``
    holds.  Dedupe must not be folded in here -- it would make
    ``LegSnapshot.tags`` disagree with ``LegState.tags``.
    """
    return tuple(value or ())


def _append_day(
    store: dict[str, list[float]], today: dict[str, float], prior_len: int
) -> None:
    """Append one day's values to a per-leg series store, keeping it aligned.

    A key first seen today is padded with ``prior_len`` NaNs so every series in
    the store stays index-aligned with ``daily_total_pnl``; a key the store
    already holds but ``today`` omits gets a NaN, so an absent observation is a
    hole in the series rather than a silent carry-forward of yesterday's value.
    """
    for key, value in today.items():
        if key not in store:
            store[key] = [float("nan")] * prior_len
        store[key].append(value)
    for key in store:
        if key not in today:
            store[key].append(float("nan"))


@dataclass
class AssetClassConfig:
    pricer: object
    risk_measures: list[str] = field(default_factory=list)
    pnl_calculator: object | None = None
    record_pricing_inputs: bool = False


@dataclass
class BacktestConfig:
    signal: object
    start_date: str
    end_date: str
    asset_class_configs: dict[tuple[str, str], AssetClassConfig]
    #: Keyed by ``(asset_class, instrument)``.  The broad ``asset_class``
    #: (``equity``, ``fx``, ``rates``) and the specific ``instrument``
    #: (``spot``, ``future``, ``option``, ...) together select the config.  The
    #: key is built from the resolved ``Contract``, whose identity fields are
    #: stamped from reference data.
    #: Required: no default, so a missing provider fails loudly at construction
    #: instead of silently falling back to a no-holiday calendar.
    calendar_provider: CalendarProvider
    #: The union of markets to simulate.  Passed straight to
    #: ``CalendarProvider.trading_days``.  ``None`` means business days only.
    simulation_calendar_codes: list[str] | None = None
    #: Market-data feed the daily ``DataView`` is built from.  ``None`` leaves
    #: the view with no data to hand out, which fails loudly instead of
    #: exposing the loop day's own close.
    data_feed: object | None = None
    #: Execution backend: the backtest/live parity boundary.  ``None`` uses the
    #: default :class:`~backtester.execution.SimulatedExecution`.  Unlike the
    #: required ``calendar_provider``, a ``None`` default is honest here: a
    #: backtest cannot meaningfully run without simulated execution, so the
    #: default is the only sensible backend rather than a silent fallback.
    execution_backend: object | None = None


@dataclass(frozen=True)
class BacktestResult:
    trade_history: Tuple[Trade, ...]
    trading_days: Tuple[str, ...]
    active_trades: Tuple[Trade, ...]
    last_processed_date: str
    #: One write-once record per executed order group (append order).
    execution_log: tuple = ()
    #: One record per emitted action group (append order): the primary
    #: history surface, the twin of ``execution_log``.
    action_group_log: tuple = ()
    #: The frozen conversion sidecar (ownership edges + group pairs).
    order_mapping: object | None = None


class Backtester:
    def __init__(self, config: BacktestConfig):
        for key, asset_config in config.asset_class_configs.items():
            if asset_config.pnl_calculator is not None:
                raise NotImplementedError(
                    f"AssetClassConfig.pnl_calculator is not yet supported "
                    f"for {key!r}; P&L decomposition (AssetPnlCalculator) is "
                    f"a Phase 2 feature (design_notes §3.12).  Leave it None "
                    f"until the decomposition path lands."
                )
        # Shallow copy on purpose: the per-asset-class mapping is copied so a
        # caller still holding its dict cannot reach into the engine, while the
        # ``AssetClassConfig`` values stay shared.  It has to be ``_config``
        # itself, not a side attribute: order conversion reads
        # ``ctx.config.asset_class_configs`` and every ``ExecutionContext`` is
        # built from it.
        self._config = replace(
            config, asset_class_configs=dict(config.asset_class_configs)
        )
        self._active_trades: list[Trade] = []
        self._trade_history: list[Trade] = []
        self._trading_days: list[str] = []
        #: Append-only action-group log for the most recent run (see
        #: ``backtester.action_group_log``); reset at the start of every run.
        self._action_group_log = ActionGroupLog()
        #: Write-once execution-group log for the most recent run (see
        #: ``backtester.execution_log``); reset at the start of every run.
        self._execution_log = ExecutionGroupLog()
        #: Mutable conversion sidecar; frozen into ``_order_mapping`` at run end.
        self._order_mapping_builder = OrderMappingBuilder()
        self._order_mapping = None

    # --- read-only surface ----------------------------------------------
    # The run owns this state; outside callers read it.  Read-only properties
    # keep the published names (``bt.active_trades``) true without offering a
    # setter that could desynchronise the engine mid-run.

    @property
    def active_trades(self) -> list[Trade]:
        """Trades open right now, in open order (live list, do not mutate)."""
        return self._active_trades

    @property
    def trade_history(self) -> list[Trade]:
        """Every trade the run opened, including closed ones."""
        return self._trade_history

    @property
    def trading_days(self) -> list[str]:
        """The calendar the most recent run simulated."""
        return self._trading_days

    @property
    def action_group_log(self):
        """The append-only action-group log of the most recent run."""
        return self._action_group_log

    @property
    def execution_log(self):
        """The write-once execution-group log of the most recent run."""
        return self._execution_log

    @property
    def order_mapping_builder(self):
        """The live conversion sidecar (frozen into ``order_mapping``)."""
        return self._order_mapping_builder

    @property
    def order_mapping(self):
        """The frozen conversion mapping, or ``None`` before the run ends."""
        return self._order_mapping

    def run(self) -> BacktestResult:
        # Reset run-scoped state unconditionally — a prior run (or a prior
        # empty run that early-returned) must not leak into this one.
        self._action_group_log = ActionGroupLog()
        self._execution_log = ExecutionGroupLog()
        self._order_mapping_builder = OrderMappingBuilder()
        self._order_mapping = None
        self._active_trades = []
        self._trade_history = []

        self._trading_days = self._config.calendar_provider.trading_days(
            self._config.simulation_calendar_codes,
            self._config.start_date,
            self._config.end_date,
        )

        if not self._trading_days:
            return BacktestResult(
                trade_history=(),
                trading_days=(),
                active_trades=(),
                last_processed_date="",
                execution_log=(),
                action_group_log=(),
                order_mapping=None,
            )

        position_book = PositionBook()
        synthesis = Synthesis(self._config.signal.synthesis_rules)
        execution_backend = (
            self._config.execution_backend or SimulatedExecution()
        )

        for T in self._trading_days:
            # 1. Mark to market T-1 -> T first: the signal below sees the
            #    T-1 position book, never today's prices.
            self._compute_pnl_for_date(T)

            # 2. Signal -> action groups -> log -> synthesis -> conversion
            #    -> orders.  The book is yesterday's: it was built at the end
            #    of the previous iteration.
            ctx = AggregationContext(
                date=T,
                action_group_log=self._action_group_log,
                execution_log=self._execution_log,
                position_book=position_book,
                calendar=self._config.calendar_provider,
                config=self._config,
            )
            data_view = self._build_data_view(T)

            action_groups = self._config.signal.generate_action_groups(
                data_view,
                self._action_group_log,
                position_book,
            )

            # The log owns action_group_id and emission_date; the loop stamps
            # the context's date and asserts it is this loop day.
            emission_date = ctx.date
            assert emission_date == T, "emission_date must be the loop day"
            records = self._action_group_log.append_many(
                action_groups, emission_date
            )
            records = synthesis.run(records, ctx)

            order_groups = build_order_groups(
                records, ctx, self._order_mapping_builder
            )
            if len(order_groups) != len(records):
                raise RuntimeError(
                    f"conversion must produce one order group per record: "
                    f"{len(records)} records, {len(order_groups)} order groups"
                )
            self._validate_no_duplicate_structure_mods(order_groups)
            for record, order_group in zip(records, order_groups):
                self._dispatch_synthesized_order(
                    record, order_group, T, execution_backend
                )

            # 3. Risk for T, then the snapshot tomorrow's signal will read.
            self._compute_risk_for_date(T)

            position_book = self._build_position_book(T)

        self._order_mapping = self._order_mapping_builder.freeze()
        return BacktestResult(
            trade_history=tuple(self._trade_history),
            trading_days=tuple(self._trading_days),
            active_trades=tuple(self._active_trades),
            last_processed_date=self._trading_days[-1],
            execution_log=tuple(self._execution_log.records),
            action_group_log=tuple(self._action_group_log.records),
            order_mapping=self._order_mapping,
        )

    def _compute_pnl_for_date(self, date: str):
        for trade in self._active_trades:
            for structure in trade.active_structures:
                for leg_state in structure.legs:
                    asset_class = leg_state.contract.asset_class
                    instrument = leg_state.contract.instrument
                    key = (asset_class, instrument)
                    if key not in self._config.asset_class_configs:
                        raise ValueError(
                            f"Unknown instrument: asset_class={asset_class!r} "
                            f"instrument={instrument!r}"
                        )
                    cfg = self._config.asset_class_configs[key]
                    pricer = cfg.pricer

                    price_today = pricer.price(leg_state.contract, date)
                    if price_today is None:
                        leg_state.daily_total_pnl.append(float("nan"))
                    else:
                        daily_pnl = (
                            (price_today - leg_state.current_price)
                            * leg_state.contract.multiplier
                            * leg_state.current_size
                        )
                        leg_state.daily_total_pnl.append(daily_pnl)
                        leg_state.current_price = price_today

                    if cfg.record_pricing_inputs:
                        today = (
                            pricer.pricing_inputs(leg_state.contract, date) or {}
                        )
                        prior_len = max(0, len(leg_state.daily_total_pnl) - 1)
                        _append_day(leg_state.pricing_inputs, today, prior_len)

    def _compute_risk_for_date(self, date: str):
        for trade in self._active_trades:
            for structure in trade.active_structures:
                for leg_state in structure.legs:
                    key = (
                        leg_state.contract.asset_class,
                        leg_state.contract.instrument,
                    )
                    cfg = self._config.asset_class_configs.get(key)
                    if cfg is None:
                        continue
                    pricer = cfg.pricer
                    risk_measures = cfg.risk_measures

                    if risk_measures:
                        vd = pricer.risk_measures(leg_state.contract, date, risk_measures) or {}
                        # Position-level, local currency.  The pricer returns
                        # a per-unit measure -- the same convention price()
                        # uses -- and the engine applies the same multiplier
                        # and size the P&L step does.  current_size is the
                        # post-commit size: this step runs after the day's
                        # trades, so the value is the end-of-day position.
                        scale = (
                            leg_state.contract.multiplier
                            * leg_state.current_size
                        )
                        prior_len = max(0, len(leg_state.daily_total_pnl) - 1)
                        _append_day(
                            leg_state.risk_measures,
                            {key: val * scale for key, val in vd.items()},
                            prior_len,
                        )

    # --- action-group pipeline -------------------------------------------

    def _build_data_view(self, date: str) -> DataView:
        """The T-1-clamped view the signal may read on loop day *date*."""
        cutoff = (
            datetime.date.fromisoformat(date) - datetime.timedelta(days=1)
        ).isoformat()
        return DataView(
            self._config.data_feed,
            date=date,
            cutoff=cutoff,
        )

    def _validate_no_duplicate_structure_mods(self, order_groups) -> None:
        """Reject two orders in one day's patch targeting the same structure.

        Iterates every order in every group, resolving the structure via the
        mapping builder. A NEW-create order mints a fresh structure_id and never
        conflicts. Two UNWINDs, or an UNWIND and a partial add, on the same
        structure fail loudly.
        """
        seen: set[str] = set()
        for order_group in order_groups:
            for order in order_group.orders:
                structure_id = self._order_mapping_builder.structure_for_order(
                    order.order_id
                )
                if structure_id is None:
                    continue
                if structure_id in seen:
                    raise ValueError(
                        f"structure {structure_id!r} is targeted by multiple "
                        f"actions in one day's patch; merge them into one action "
                        f"before emitting"
                    )
                seen.add(structure_id)

    def _dispatch_synthesized_order(
        self, action_record, order_group, date: str, execution_backend
    ) -> None:
        """Execute the group atomically, then commit.

        There is no rejection path: a signal emits only what it is willing to
        dispatch, and the engine has no check stage.  Ordering guarantee,
        visible in one function: **execute -> append -> finalize -> commit**.

        The backend decides the group's outcome and returns one execution
        record; this method appends it, writes the action group's
        facts, and commits to the book **only on ``FILLED``**.  A
        built-but-blocked structure is therefore never added to a trade and
        never appears in ``trade_history`` -- nothing is added then removed.

        The commit phase reads ``action_record.per_action_fill_status`` only;
        the execution record is not consulted again once it has been appended
        and the action record finalized.
        """
        ctx = ExecutionContext(
            date=date,
            asset_class_configs=self._config.asset_class_configs,
        )
        execution_record = execution_backend.execute_group(order_group, ctx)
        self._execution_log.append(execution_record)
        per_action = self._per_action_fill_status(
            action_record, execution_record
        )
        action_record.finalize(execution_record.outcome, per_action)
        if execution_record.outcome is ExecutionOutcome.FILLED:
            self._commit_order_group(order_group, action_record, date)

    def _per_action_fill_status(self, action_record, execution_record):
        """Map ``{action_id: {trade_id: {structure_id: LegFill tuple}}}``.

        Both ids sit under the action that produced them, at the book's depth:
        a whole-book ``UNWIND`` fans one action out over many trades and
        structures, and a trade keeps every structure it closed.
        """
        if execution_record.outcome is not ExecutionOutcome.FILLED:
            return {}
        status: dict[str, dict] = {
            aid: {} for aid in action_record.action_ids
        }
        for order in execution_record.order_group.orders:
            action_id = self._order_mapping_builder.action_for_order(
                order.order_id
            )
            trade_id = self._order_mapping_builder.trade_for_order(
                order.order_id
            )
            structure_id = self._order_mapping_builder.structure_for_order(
                order.order_id
            )
            status[action_id].setdefault(trade_id, {})[structure_id] = (
                execution_record.fills[order.order_id]
            )
        return status

    def _fills_for_order(self, action_record, order):
        """The action record's fills for one order (the commit phase's only source).

        A ``KeyError`` is fail-loud and correct: a ``FILLED`` record keys every
        ``action_id``, every order's ``trade_id`` and its ``structure_id``, so a
        missing entry is an invariant break, never a legitimate absence.
        """
        action_id = self._order_mapping_builder.action_for_order(
            order.order_id
        )
        trade_id = self._order_mapping_builder.trade_for_order(order.order_id)
        structure_id = self._order_mapping_builder.structure_for_order(
            order.order_id
        )
        return action_record.per_action_fill_status[action_id][trade_id][
            structure_id
        ]

    def _build_position_book(self, date: str) -> PositionBook:
        """The book at *date*: always built (nothing gates it now)."""
        trade_snapshots = []
        for trade in self._active_trades:
            structure_snapshots = []
            for structure in trade.active_structures:
                leg_snapshots = []
                for leg_state in structure.legs:
                    leg_snap = LegSnapshot(
                        ticker=leg_state.contract.ticker.value,
                        asset_class=leg_state.contract.asset_class,
                        size=leg_state.current_size,
                        entry_price=leg_state.entry_price,
                        current_price=leg_state.current_price,
                        leg_id=leg_state.leg_id,
                        daily_total_pnl=tuple(leg_state.daily_total_pnl),
                        risk_measures=self._snapshot_risk_measures(leg_state),
                        contract=leg_state.contract,
                        tags=_tag_tuple(leg_state.tags),
                    )
                    leg_snapshots.append(leg_snap)
                structure_snapshots.append(
                    StructureSnapshot(
                        legs=tuple(leg_snapshots),
                        structure_id=structure.structure_id,
                        entry_date=structure.entry_date,
                        tags=_tag_tuple(structure.tags),
                    )
                )
            trade_snapshots.append(
                TradeSnapshot(
                    trade_id=trade.trade_id,
                    structures=tuple(structure_snapshots),
                    entry_date=trade.entry_date,
                    tags=_tag_tuple(trade.tags),
                )
            )

        return PositionBook(date=date, trades=tuple(trade_snapshots))

    @staticmethod
    def _snapshot_risk_measures(leg_state: LegState) -> dict[str, float]:
        """The leg's risk measures as of the snapshot date, one scalar each.

        ``LegState.risk_measures`` holds a per-measure time series aligned to
        the daily P&L series, and ``_compute_risk_for_date`` has already
        appended this date's value, so the last element is the one the snapshot
        carries.  Each stored value is position-level risk (money), not a
        per-unit greek.  A fresh dict is built (never the mutable series), and a
        measure whose latest value is missing (``NaN``) is omitted rather than
        handing the signal a ``NaN``.
        """
        measures: dict[str, float] = {}
        for name, series in leg_state.risk_measures.items():
            if not series:
                continue
            value = series[-1]
            if value is None or math.isnan(value):
                continue
            measures[name] = value
        return measures

    # --- order commit (fill application) --------------------------------

    def _settle_exits(self, date: str):
        """Clear a same-commit stale exit_date on a non-empty trade, then prune.

        A trade emptied by an UNWIND and re-populated by a later action in the
        same group is alive; its exit_date must not stand. A trade legitimately
        exited in this commit has no active_structures and keeps its exit_date.
        """
        for trade in self._active_trades:
            if trade.active_structures and trade.exit_date == date:
                trade.exit_date = None
        self._active_trades = [
            trade for trade in self._active_trades if trade.active_structures
        ]

    def _commit_order_group(self, order_group, record, date: str):
        """Apply a **fully filled** group to the book (the commit phase).

        Commit-only: availability was decided by the execution backend and only
        an all-``FILLED`` group reaches here.  Filled orders are grouped by
        their owning ``action_id`` (via ``OrderMapping``) and every action is
        applied in emission order; a group may therefore mix action kinds.

        All fills come from ``record.per_action_fill_status``.  After the actions
        run, ``_settle_exits`` settles same-day exit_dates and prunes emptied
        trades.
        """
        action_by_id = dict(
            zip(record.action_ids, record.action_group.actions)
        )
        grouped: dict[str, list] = {}
        for order in order_group.orders:
            action_id = self._order_mapping_builder.action_for_order(
                order.order_id
            )
            grouped.setdefault(action_id, []).append(order)

        for action_id, items in grouped.items():
            action = action_by_id[action_id]
            if action.type is ActionType.NEW and isinstance(action.spec, TradeSpec):
                self._commit_open(items, action, date, record)
            elif action.type is ActionType.NEW and isinstance(action.spec, StructureSpec):
                self._commit_extend(items, action, date, record)
            else:
                self._commit_apply(items, record, date)

        self._settle_exits(date)

    def _commit_open(self, items, action, date, record):
        trade_id = self._order_mapping_builder.trade_for_order(
            items[0].order_id
        )
        structures = [
            self._build_structure_from_order(
                order, date, self._structure_tags(action, index), record,
                self._structure_leg_specs(action, index),
            )
            for index, order in enumerate(items)
        ]
        trade = Trade(trade_id=trade_id, tags=self._trade_tags(action))
        for structure in structures:
            trade.add_structure(structure, date)
        self._active_trades.append(trade)
        self._trade_history.append(trade)

    def _commit_extend(self, items, action, date, record):
        trade = self._find_active_trade(action.trade_id)
        if trade is None:
            raise ValueError(
                f"cannot extend trade {action.trade_id!r}: it is not in the "
                f"live book"
            )
        for index, order in enumerate(items):
            structure = self._build_structure_from_order(
                order, date, self._structure_tags(action, index), record,
                self._structure_leg_specs(action, index),
            )
            trade.add_structure(structure, date)

    def _commit_apply(self, items, record, date):
        """Apply one order's executed per-leg fills to its structure.

        There is no reconstruction: sizes come from the fills' own
        ``signed_size``, one per leg, never from a spec quantity, a summed fill
        or a fraction.  A structure left flat is removed from the trade.
        """
        for order in items:
            trade_id = self._order_mapping_builder.trade_for_order(order.order_id)
            structure_id = self._order_mapping_builder.structure_for_order(order.order_id)
            trade = self._find_active_trade(trade_id)
            if trade is None:
                raise ValueError(
                    f"cannot apply order: trade {trade_id!r} is not in the live book"
                )
            structure = self._find_structure_in_trade(trade, structure_id)
            if structure is None:
                raise ValueError(
                    f"cannot apply order: structure {structure_id!r} is not active"
                )
            fills = self._fills_for_order(record, order)
            self._assert_fills_match(structure, fills)
            trade.apply_deltas(
                structure,
                date,
                tuple((f.signed_size, f.price) for f in fills),
            )
            if structure.is_flat:
                # The structure leaves active_structures here, so today's risk
                # step will never see it.  Pad its series to keep it aligned
                # with daily_total_pnl; a closed position's risk is exactly
                # zero, and NaN would be forward-filled into a stale delta.
                for leg in structure.legs:
                    for series in leg.risk_measures.values():
                        series.append(0.0)

    @staticmethod
    def _assert_fills_match(structure, fills):
        """One fill per leg, same tickers, same order.  Writes nothing."""
        if len(structure.legs) != len(fills):
            raise RuntimeError(
                f"structure {structure.structure_id!r} leg count does not "
                f"match its fills"
            )
        for leg_state, fill in zip(structure.legs, fills):
            if leg_state.contract.ticker != fill.contract.ticker:
                raise RuntimeError(
                    f"fill ticker {fill.contract.ticker.value!r} does not "
                    f"match "
                    f"structure leg "
                    f"{leg_state.contract.ticker.value!r}"
                )

    @staticmethod
    def _trade_tags(action):
        if isinstance(action.spec, TradeSpec) and action.spec.tags:
            return list(action.spec.tags)
        return None

    @staticmethod
    def _structure_tags(action, content_index):
        if isinstance(action.spec, TradeSpec):
            tags = action.spec.structures[content_index].tags
        elif isinstance(action.spec, StructureSpec):
            tags = action.spec.tags
        else:
            tags = ()
        return list(tags) if tags else None

    @staticmethod
    def _structure_leg_specs(action, content_index):
        if isinstance(action.spec, TradeSpec):
            return action.spec.structures[content_index].legs
        if isinstance(action.spec, StructureSpec):
            return action.spec.legs
        return ()

    # --- structure / leg construction -----------------------------------

    def _build_structure_from_order(
        self, order, date: str, tags, record, leg_specs
    ):
        fills = self._fills_for_order(record, order)
        if len(fills) != len(order.legs):
            raise RuntimeError(
                f"filled order {order.order_id!r} fill count does not match "
                f"its legs"
            )
        if len(leg_specs) != len(order.legs):
            raise RuntimeError(
                f"filled order {order.order_id!r} leg-spec count does not "
                f"match its legs"
            )
        leg_states = []
        for leg, leg_spec, fill in zip(order.legs, leg_specs, fills):
            if fill.contract.ticker != leg.contract.ticker:
                raise RuntimeError(
                    f"filled order {order.order_id!r} fill ticker "
                    f"{fill.contract.ticker.value!r} does not match its "
                    f"order leg"
                )
            leg_state = LegState(
                contract=fill.contract,
                leg_id=str(uuid.uuid4()),
                current_size=fill.signed_size,
                entry_price=fill.price,
                current_price=fill.price,
                tags=list(leg_spec.tags) if leg_spec.tags else None,
            )
            leg_state.daily_total_pnl.append(0.0)
            cfg = self._config.asset_class_configs.get(
                (fill.contract.asset_class, fill.contract.instrument)
            )
            if cfg is not None and cfg.record_pricing_inputs:
                inputs = (
                    cfg.pricer.pricing_inputs(fill.contract, date) or {}
                )
                for key, value in inputs.items():
                    leg_state.pricing_inputs.setdefault(key, []).append(value)
            leg_states.append(leg_state)
        return StrategyStructure(
            structure_id=self._order_mapping_builder.structure_for_order(
                order.order_id
            ),
            legs=leg_states,
            tags=tags,
        )

    # --- lookups --------------------------------------------------------

    def _find_active_trade(self, trade_id: str) -> Trade | None:
        for trade in self._active_trades:
            if trade.trade_id == trade_id:
                return trade
        return None

    def _find_structure_in_trade(
        self, trade: Trade, structure_id: str
    ) -> StrategyStructure | None:
        for structure in trade.active_structures:
            if structure.structure_id == structure_id:
                return structure
        return None
