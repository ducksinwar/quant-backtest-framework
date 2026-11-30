"""The execution seam: the backtest/live parity boundary.

``signal -> ActionGroup -> synthesis -> OrderGroup`` reaches its terminus
here.  :meth:`ExecutionBackend.execute_group` decides the whole group's outcome
against the loop day's market and returns one :class:`ExecutionGroupRecord`;
the engine appends that record to the execution-group log and commits to the
book **only on a fill**.  The backend never mutates engine state.

**Group atomicity.**  Every order is probed first.  If any probe fails, the
whole group is ``BLOCKED`` and no fills are recorded.  If every probe passes,
every order fills at the loop day's close.

**Vintage.**  Order-side resolution (T-1 data) already happened at conversion.
Here the backend completes any T-live contract field via
:meth:`~backtester.market.pricers.base_pricer.BasePricer.complete_contract`, prices the
completed contract at the loop day ``T``, and builds a :class:`LegFill` carrying
that completed contract.

**All-or-nothing (as-built).**  There are no partial fills in the backtest.
"""

from __future__ import annotations

import warnings
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum

from backtester.market.contract import Contract
from backtester.pipeline.orders import OrderGroup, OrderOutcome, OrderSide


class ExecutionOutcome(str, Enum):
    """The terminal outcome of one execution event."""

    FILLED = "FILLED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class LegFill:
    """One leg's fill: completed contract, **signed** size delta, T price.

    A fill records the change in position, not the position: opening a long is
    positive, closing a long is negative, and closing a short is positive.
    """

    contract: Contract
    signed_size: float
    price: float


@dataclass(frozen=True)
class ExecutionContext:
    """What a backend may read (never mutate): the loop day and the pricers.

    There is deliberately no book and no calendar: book targets arrive through
    ``OrderMapping`` and ``OrderLeg.contract``, and calendar gating is
    signal-side.
    """

    date: str
    asset_class_configs: dict


@dataclass(frozen=True)
class ExecutionGroupRecord:
    """One terminal group outcome, complete at construction.

    The attributes are frozen and ``probe_status`` / ``fills`` are shallow
    copies taken here, so a backend cannot mutate a record it has returned.
    The two mappings are still ordinary dicts: consumers must treat them as
    read-only, and ``Contract.params`` beneath a leg is not frozen either.

    ``blocked_code`` names the category (``"DATA_MISSING"``); which orders were
    blocked is in ``probe_status``, keyed by ``order_id``.
    """

    order_group: OrderGroup
    date: str
    outcome: ExecutionOutcome
    probe_status: dict[str, OrderOutcome]
    blocked_code: str | None = None
    fills: dict[str, tuple[LegFill, ...]] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "probe_status", dict(self.probe_status))
        object.__setattr__(self, "fills", dict(self.fills))


class ExecutionBackend(ABC):
    """The backtest/live parity boundary.

    ``execute_group`` decides a whole group's outcome and returns one
    :class:`ExecutionGroupRecord`; it must not mutate engine state.
    Persistence is the engine's and is gated on ``FILLED``, so a
    built-but-blocked structure is discarded before it is ever added to a
    trade.
    """

    @abstractmethod
    def execute_group(
        self, order_group: OrderGroup, ctx: ExecutionContext
    ) -> ExecutionGroupRecord:
        ...


class SimulatedExecution(ExecutionBackend):
    """Historical fills at the loop day's close.

    Single owner of the data-availability predicate and therefore the single
    warning emitter.  **Stateless:** every input arrives through the
    ``OrderGroup`` and ``ExecutionContext``.
    """

    def execute_group(self, order_group, ctx):
        fills_per_order = [
            self._probe(order, ctx) for order in order_group.orders
        ]
        probe_status = {
            order.order_id: (
                OrderOutcome.FILLED if fills is not None
                else OrderOutcome.BLOCKED
            )
            for order, fills in zip(order_group.orders, fills_per_order)
        }
        if any(fills is None for fills in fills_per_order):
            warnings.warn(
                f"Order rejected on {ctx.date}: data not available "
                f"for all instruments."
            )
            return ExecutionGroupRecord(
                order_group=order_group,
                date=ctx.date,
                outcome=ExecutionOutcome.BLOCKED,
                probe_status=probe_status,
                blocked_code="DATA_MISSING",
            )
        return ExecutionGroupRecord(
            order_group=order_group,
            date=ctx.date,
            outcome=ExecutionOutcome.FILLED,
            probe_status=probe_status,
            fills={
                order.order_id: fills
                for order, fills in zip(
                    order_group.orders, fills_per_order
                )
            },
        )

    @staticmethod
    def _probe(order, ctx) -> tuple[LegFill, ...] | None:
        """Complete (if needed), price, and build fills for one order.

        Returns the order's fills, or ``None`` when a leg's price is
        unavailable.  The single path is *complete -> price -> fill*; no
        separate NEW/TARGET branches.  The block *reason* is not a probe
        result: a group carries one ``blocked_code`` -- a literal today
        because exactly one code exists -- and which orders blocked is
        ``probe_status``.
        """
        fills = []
        for leg in order.legs:
            asset_class = leg.contract.asset_class
            instrument = leg.contract.instrument
            cfg = ctx.asset_class_configs.get((asset_class, instrument))
            if cfg is None:
                raise ValueError(
                    f"Unknown instrument: asset_class={asset_class!r} "
                    f"instrument={instrument!r}"
                )
            pricer = cfg.pricer
            completed = pricer.complete_contract(leg.contract, ctx.date)
            if completed.ticker != leg.contract.ticker:
                raise RuntimeError(
                    "complete_contract changed the contract's ticker"
                )
            price = pricer.price(completed, ctx.date)
            if price is None:
                return None
            fills.append(
                LegFill(
                    contract=completed,
                    signed_size=signed_order_quantity(leg),
                    price=price,
                )
            )
        if len(fills) != len(order.legs):
            raise RuntimeError(
                f"order {order.order_id!r} fill count does not match its legs"
            )
        return tuple(fills)


def signed_order_quantity(leg) -> float:
    """The leg's signed delta: ``+quantity`` for BUY, ``-quantity`` for SELL."""
    return leg.quantity if leg.side is OrderSide.BUY else -leg.quantity
