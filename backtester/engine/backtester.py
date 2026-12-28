import copy
import datetime
from dataclasses import dataclass, replace

from backtester.book.position_book import PositionBook, build_position_book
from backtester.book.trade import Trade
from backtester.pipeline.action_group_log import (
    ActionGroupLog,
    ActionGroupRecord,
)
from backtester.pipeline.actions import (
    PROVENANCE_SIGNAL,
    AggregationContext,
)
from backtester.pipeline.execution import (
    ExecutionContext,
    ExecutionGroupRecord,
    ExecutionOutcome,
    SimulatedExecution,
)
from backtester.pipeline.execution_log import ExecutionGroupLog
from backtester.pipeline.order_conversion import build_order_groups
from backtester.pipeline.order_mapping import OrderMapping, OrderMappingBuilder
from backtester.pipeline.synthesis import Synthesis
from backtester.market.data_view import DataView
from backtester.engine.commit import commit_order_group
from backtester.engine.config import BacktestConfig
from backtester.engine.pnl import compute_daily_pnl
from backtester.engine.risk import compute_risk_measures


@dataclass(frozen=True, kw_only=True)
class BacktestResult:
    trade_history: tuple[Trade, ...]
    trading_days: tuple[str, ...]
    active_trades: tuple[Trade, ...]
    last_processed_date: str
    #: One write-once record per executed order group (append order).
    execution_log: tuple[ExecutionGroupRecord, ...] = ()
    #: One record per emitted action group (append order): the primary
    #: history surface, the twin of ``execution_log``.
    action_group_log: tuple[ActionGroupRecord, ...] = ()
    #: The frozen conversion sidecar (ownership edges + group pairs).  An
    #: empty run returns a frozen empty mapping, never ``None``.
    order_mapping: OrderMapping


class Backtester:
    def __init__(self, config: BacktestConfig):
        for key, asset_config in config.asset_class_configs.items():
            if asset_config.pnl_calculator is not None:
                raise NotImplementedError(
                    f"AssetClassConfig.pnl_calculator is not yet supported "
                    f"for {key!r}; P&L decomposition (AssetPnlCalculator) is "
                    f"not implemented.  Leave it None."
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
        #: ``backtester.pipeline.action_group_log``); reset at the start of every run.
        self._action_group_log = ActionGroupLog()
        #: Write-once execution-group log for the most recent run (see
        #: ``backtester.pipeline.execution_log``); reset at the start of every run.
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
        """The action-group log of the most recent run; sealed once it ends."""
        return self._action_group_log

    @property
    def execution_log(self):
        """The execution-group log of the most recent run; sealed once it ends."""
        return self._execution_log

    @property
    def order_mapping(self):
        """The frozen conversion mapping, or ``None`` before the run ends."""
        return self._order_mapping

    def run(
        self, initial_state: BacktestResult | None = None
    ) -> BacktestResult:
        if initial_state is not None and not isinstance(
            initial_state, BacktestResult
        ):
            raise TypeError(
                f"initial_state must be a BacktestResult or None, got "
                f"{type(initial_state).__name__}"
            )
        continuation = (
            initial_state is not None
            and not self._is_wholly_empty(initial_state)
        )
        if continuation:
            self._validate_initial_state(initial_state)
            window = self._calendar_days()
            self._validate_forward_window(initial_state, window)
            self._restore_state(initial_state)
        else:
            # Reset run-scoped state unconditionally — a prior run (or a prior
            # empty run that early-returned) must not leak into this one.
            self._reset_state()
            window = self._calendar_days()
            self._trading_days = list(window)

        if not window:
            # Cold empty start, or a valid empty forward window on a
            # continuation: seal the logs/mapping before building the result.
            self._action_group_log.freeze()
            self._execution_log.freeze()
            self._order_mapping = self._order_mapping_builder.freeze()
            return BacktestResult(
                trade_history=tuple(self._trade_history),
                trading_days=tuple(self._trading_days),
                active_trades=tuple(self._active_trades),
                last_processed_date=(
                    initial_state.last_processed_date
                    if continuation
                    else ""
                ),
                execution_log=tuple(self._execution_log.records),
                action_group_log=tuple(self._action_group_log.records),
                order_mapping=self._order_mapping,
            )

        if continuation:
            # Day 1 reads the restored book as of the last processed day.
            position_book = build_position_book(
                self._active_trades, initial_state.last_processed_date
            )
        else:
            position_book = PositionBook()
        synthesis = Synthesis(self._config.signal.synthesis_rules)
        execution_backend = (
            self._config.execution_backend or SimulatedExecution()
        )

        for T in window:
            # 1. Mark to market T-1 -> T first: the signal below sees the
            #    T-1 position book, never today's prices.
            compute_daily_pnl(
                self._active_trades, self._config.asset_class_configs, T
            )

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
                action_groups, emission_date, provenance=PROVENANCE_SIGNAL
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
                self._dispatch_order_group(
                    record, order_group, T, execution_backend
                )

            # 3. Risk for T, then the snapshot tomorrow's signal will read.
            compute_risk_measures(
                self._active_trades, self._config.asset_class_configs, T
            )

            position_book = build_position_book(self._active_trades, T)

        if continuation:
            self._trading_days.extend(window)
        self._order_mapping = self._order_mapping_builder.freeze()
        self._action_group_log.freeze()
        self._execution_log.freeze()
        return BacktestResult(
            trade_history=tuple(self._trade_history),
            trading_days=tuple(self._trading_days),
            active_trades=tuple(self._active_trades),
            last_processed_date=self._trading_days[-1],
            execution_log=tuple(self._execution_log.records),
            action_group_log=tuple(self._action_group_log.records),
            order_mapping=self._order_mapping,
        )

    # --- state setup and continuation ------------------------------------

    def _reset_state(self) -> None:
        self._action_group_log = ActionGroupLog()
        self._execution_log = ExecutionGroupLog()
        self._order_mapping_builder = OrderMappingBuilder()
        self._order_mapping = None
        self._active_trades = []
        self._trade_history = []
        self._trading_days = []

    def _calendar_days(self) -> list[str]:
        return self._config.calendar_provider.trading_days(
            self._config.simulation_calendar_codes,
            self._config.start_date,
            self._config.end_date,
        )

    def _restore_state(self, initial: BacktestResult) -> None:
        # ONE deepcopy over the shared graph: the memo keeps an open Trade the
        # same copied object in active_trades and trade_history, and keeps a
        # structure's active entries the same copied objects as its history.
        (
            copied_active,
            copied_history,
            copied_actions,
            copied_executions,
        ) = copy.deepcopy(
            (
                list(initial.active_trades),
                list(initial.trade_history),
                list(initial.action_group_log),
                list(initial.execution_log),
            )
        )
        # Build every restored object before touching ``self`` so a rejected
        # hand-built input cannot leave the engine partially mutated.
        action_log = ActionGroupLog.from_records(copied_actions)
        execution_log = ExecutionGroupLog.from_records(copied_executions)
        mapping_builder = OrderMappingBuilder.from_mapping(
            initial.order_mapping
        )
        trading_days = list(initial.trading_days)
        self._active_trades = copied_active
        self._trade_history = copied_history
        self._action_group_log = action_log
        self._execution_log = execution_log
        self._order_mapping_builder = mapping_builder
        self._order_mapping = None
        self._trading_days = trading_days

    @staticmethod
    def _is_wholly_empty(state: BacktestResult) -> bool:
        return (
            not state.trading_days
            and not state.trade_history
            and not state.active_trades
            and not state.execution_log
            and not state.action_group_log
            and not state.order_mapping.ownership
            and not state.order_mapping.group_pairs
            and state.last_processed_date == ""
        )

    @staticmethod
    def _validate_initial_state(initial: BacktestResult) -> None:
        if not initial.trading_days:
            raise ValueError(
                "initial_state must have a non-empty trading_days tuple"
            )
        if initial.last_processed_date != initial.trading_days[-1]:
            raise ValueError(
                f"initial_state.last_processed_date "
                f"{initial.last_processed_date!r} must equal the last "
                f"trading day {initial.trading_days[-1]!r}"
            )
        history_ids = {id(trade) for trade in initial.trade_history}
        for trade in initial.active_trades:
            if id(trade) not in history_ids:
                raise ValueError(
                    f"active trade {trade.trade_id!r} is not the same object "
                    f"as any trade in trade_history"
                )
            if not trade.active_structures:
                raise ValueError(
                    f"active trade {trade.trade_id!r} has no active structures"
                )
            structure_ids = {
                id(structure) for structure in trade.structure_history
            }
            for structure in trade.active_structures:
                if id(structure) not in structure_ids:
                    raise ValueError(
                        f"active structure {structure.structure_id!r} of "
                        f"trade {trade.trade_id!r} is not the same object as "
                        f"any structure in its structure_history"
                    )
        for record in initial.action_group_log:
            if record.outcome is None:
                raise ValueError(
                    "initial_state action_group_log contains an unfinalized "
                    "record"
                )

    def _validate_forward_window(
        self, initial: BacktestResult, window: list[str]
    ) -> None:
        last = initial.last_processed_date
        start = self._config.start_date
        end = self._config.end_date
        if not window:
            if not (start <= end and start > last):
                raise ValueError(
                    f"empty continuation window requires start_date <= "
                    f"end_date and start_date > last_processed_date "
                    f"({last!r}); got start_date={start!r}, "
                    f"end_date={end!r}"
                )
            return
        if not window[0] > last:
            raise ValueError(
                f"continuation window overlaps the initial state: first day "
                f"{window[0]!r} must be after last_processed_date {last!r}"
            )
        span = self._config.calendar_provider.trading_days(
            self._config.simulation_calendar_codes, last, window[0]
        )
        if span != [last, window[0]]:
            raise ValueError(
                f"continuation window is not contiguous with "
                f"last_processed_date {last!r}: union calendar span is "
                f"{span!r}, expected [{last!r}, {window[0]!r}]"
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

    def _dispatch_order_group(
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
            commit_order_group(
                self._active_trades,
                self._trade_history,
                self._order_mapping_builder,
                self._config.asset_class_configs,
                order_group,
                action_record,
                date,
            )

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
