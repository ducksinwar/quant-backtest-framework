"""Order schema: the strategy-side market instruction.

The pipeline is::

    signal -> list[ActionGroup] -> ActionGroupLog
           -> Synthesis.run(records, ctx)   (rules may only add groups)
           -> build_order_groups(records, ctx)
           -> tuple[OrderGroup, ...] -> execution -> book commit

An :class:`OrderGroup` is the atomic execution unit: conversion produces one per
record, and execution fills the whole group or blocks the whole group.

**Resolved identity.**  :class:`OrderLeg` carries the already-resolved
:class:`~backtester.market.contract.Contract`; lineage and book targets live on the
frozen :class:`~backtester.pipeline.order_mapping.OrderMapping` sidecar, written once at
conversion, never on the order itself.

**Signed by side.**  ``OrderLeg.quantity`` is a positive magnitude and
``side`` carries direction; the sign is applied when the instruction reaches
the book.  This is the opposite convention to
:class:`~backtester.pipeline.actions.LegSpec`, whose ``size`` is signed by ``Side``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum

from backtester.market.contract import Contract


class OrderSide(str, Enum):
    """The direction of one market instruction."""

    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class OrderLeg:
    """One leg of a market instruction: side, magnitude, resolved contract.

    ``quantity`` is a positive magnitude; direction is carried by ``side``.
    ``contract`` is resolved at conversion (possibly partial for a NEW order)
    and completed at execution.
    """

    side: OrderSide
    quantity: float
    contract: Contract

    def __post_init__(self):
        object.__setattr__(self, "side", OrderSide(self.side))
        if not isinstance(self.contract, Contract):
            raise TypeError("OrderLeg.contract must be a Contract")
        if self.quantity <= 0:
            raise ValueError(
                f"OrderLeg.quantity must be a positive magnitude, got "
                f"{self.quantity!r}"
            )


@dataclass(frozen=True)
class Order:
    """One structure operation as a market instruction.

    ``legs`` is non-empty, positional, and holds only :class:`OrderLeg`
    objects.  Ownership (action / trade / structure) is on ``OrderMapping``.
    """

    order_id: str
    legs: tuple[OrderLeg, ...]

    def __post_init__(self):
        object.__setattr__(self, "legs", tuple(self.legs or ()))
        if not self.legs:
            raise ValueError("an Order must contain at least one leg")
        for leg in self.legs:
            if not isinstance(leg, OrderLeg):
                raise TypeError("Order.legs must hold OrderLeg objects")


class OrderOutcome(str, Enum):
    """Whether one order produced a position change."""

    FILLED = "FILLED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class OrderGroup:
    """One ActionGroup's orders, executed atomically.

    ``order_group_id`` is minted unconditionally at construction.  ``orders``
    is non-empty and holds only :class:`Order` objects.
    """

    order_group_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    orders: tuple[Order, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "orders", tuple(self.orders or ()))
        if not self.orders:
            raise ValueError("an OrderGroup must contain at least one order")
        for order in self.orders:
            if not isinstance(order, Order):
                raise TypeError("OrderGroup.orders must hold Order objects")
