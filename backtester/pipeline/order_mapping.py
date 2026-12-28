"""Frozen ownership edges and group pairs, written once at conversion.

``Order`` deliberately carries no lineage and no book target.  The converter
records both on this sidecar instead:

* an **ownership edge** ``order_id -> (action_id, trade_id, structure_id)``;
* a **group pair** ``action_group_id <-> order_group_id``.

Reverse indexes are derived once.  The frozen :class:`OrderMapping` is the
frozen result; a run accumulates edges through :class:`OrderMappingBuilder`
and calls :meth:`OrderMappingBuilder.freeze` once at the end.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OrderMapping:
    """The conversion sidecar: ownership edges and the group pair registry."""

    ownership: tuple[tuple[str, str, str | None, str | None], ...] = ()
    group_pairs: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        by_order: dict[str, tuple[str, str | None, str | None]] = {}
        orders_for_action: dict[str, list[str]] = {}
        orders_for_structure: dict[str, list[str]] = {}
        orders_for_trade: dict[str, list[str]] = {}
        for order_id, action_id, trade_id, structure_id in self.ownership:
            if order_id in by_order:
                raise ValueError(
                    f"duplicate order_id in OrderMapping: {order_id!r}"
                )
            by_order[order_id] = (action_id, trade_id, structure_id)
            orders_for_action.setdefault(action_id, []).append(order_id)
            if structure_id is not None:
                orders_for_structure.setdefault(structure_id, []).append(
                    order_id
                )
            if trade_id is not None:
                orders_for_trade.setdefault(trade_id, []).append(order_id)

        ag_by_og: dict[str, str] = {}
        og_by_ag: dict[str, str] = {}
        for action_group_id, order_group_id in self.group_pairs:
            if order_group_id in ag_by_og:
                raise ValueError(
                    f"duplicate order_group_id in OrderMapping: "
                    f"{order_group_id!r}"
                )
            if action_group_id in og_by_ag:
                raise ValueError(
                    f"duplicate action_group_id in OrderMapping: "
                    f"{action_group_id!r}"
                )
            ag_by_og[order_group_id] = action_group_id
            og_by_ag[action_group_id] = order_group_id

        object.__setattr__(self, "_by_order", by_order)
        object.__setattr__(self, "_orders_for_action", orders_for_action)
        object.__setattr__(self, "_orders_for_structure", orders_for_structure)
        object.__setattr__(self, "_orders_for_trade", orders_for_trade)
        object.__setattr__(self, "_ag_by_og", ag_by_og)
        object.__setattr__(self, "_og_by_ag", og_by_ag)

    def action_for_order(self, order_id: str) -> str:
        return self._by_order[order_id][0]

    def trade_for_order(self, order_id: str) -> str | None:
        return self._by_order[order_id][1]

    def structure_for_order(self, order_id: str) -> str | None:
        return self._by_order[order_id][2]

    def action_group_for_order_group(self, order_group_id: str) -> str:
        return self._ag_by_og[order_group_id]

    def order_group_for_action_group(self, action_group_id: str) -> str:
        return self._og_by_ag[action_group_id]

    def orders_for_action(self, action_id: str) -> tuple[str, ...]:
        return tuple(self._orders_for_action.get(action_id, ()))

    def orders_for_structure(self, structure_id: str) -> tuple[str, ...]:
        return tuple(self._orders_for_structure.get(structure_id, ()))

    def orders_for_trade(self, trade_id: str) -> tuple[str, ...]:
        return tuple(self._orders_for_trade.get(trade_id, ()))


class OrderMappingBuilder:
    """Mutable accumulator used during a run; ``freeze()`` is write-once.

    An order edge or group pair is appended once and never overwritten; a
    duplicate is a programming error and fails loudly.
    """

    def __init__(self):
        self._ownership: list[tuple[str, str, str | None, str | None]] = []
        self._group_pairs: list[tuple[str, str]] = []
        self._by_order: dict[str, tuple[str, str | None, str | None]] = {}
        self._ag_by_og: dict[str, str] = {}
        self._og_by_ag: dict[str, str] = {}

    @classmethod
    def from_mapping(cls, mapping: OrderMapping) -> "OrderMappingBuilder":
        """Seed a builder from a frozen mapping, preserving edge/pair order."""
        builder = cls()
        for order_id, action_id, trade_id, structure_id in mapping.ownership:
            builder.add_order(order_id, action_id, trade_id, structure_id)
        for action_group_id, order_group_id in mapping.group_pairs:
            builder.add_group_pair(action_group_id, order_group_id)
        return builder

    def add_order(
        self,
        order_id: str,
        action_id: str,
        trade_id: str | None,
        structure_id: str | None,
    ) -> None:
        if order_id in self._by_order:
            raise ValueError(
                f"order {order_id!r} already has an ownership edge"
            )
        self._ownership.append(
            (order_id, action_id, trade_id, structure_id)
        )
        self._by_order[order_id] = (action_id, trade_id, structure_id)

    def add_group_pair(
        self, action_group_id: str, order_group_id: str
    ) -> None:
        if order_group_id in self._ag_by_og:
            raise ValueError(
                f"order group {order_group_id!r} already has a group pair"
            )
        if action_group_id in self._og_by_ag:
            raise ValueError(
                f"action group {action_group_id!r} already has a group pair"
            )
        self._group_pairs.append((action_group_id, order_group_id))
        self._ag_by_og[order_group_id] = action_group_id
        self._og_by_ag[action_group_id] = order_group_id

    def action_for_order(self, order_id: str) -> str:
        return self._by_order[order_id][0]

    def trade_for_order(self, order_id: str) -> str | None:
        return self._by_order[order_id][1]

    def structure_for_order(self, order_id: str) -> str | None:
        return self._by_order[order_id][2]

    def action_group_for_order_group(self, order_group_id: str) -> str:
        return self._ag_by_og[order_group_id]

    def order_group_for_action_group(self, action_group_id: str) -> str:
        return self._og_by_ag[action_group_id]

    def freeze(self) -> OrderMapping:
        return OrderMapping(
            ownership=tuple(self._ownership),
            group_pairs=tuple(self._group_pairs),
        )
