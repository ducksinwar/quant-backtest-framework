"""ActionGroup -> order conversion.

The conversion stage between synthesis and execution: turns each day's
:class:`~backtester.pipeline.actions.ActionGroupRecord` into one
:class:`~backtester.pipeline.orders.OrderGroup` via
:func:`action_group_to_order_group`.  Conversion only; synthesis lives in
``synthesis.py``.

``build_order_groups(records, ctx, mapping_builder=None)``
returns a ``tuple[OrderGroup, ...]`` -- exactly one OrderGroup per **record**,
positionally aligned with the records it received.  The records are the
complete set for the loop day, produced by
:class:`~backtester.pipeline.synthesis.Synthesis`, which the engine runs immediately
before conversion and whose output length it asserts.

**Layering.**  Netting stays out-of-band (a future order-in / order-out module
between conversion and execution).

All scopes are representable: whole-book (``trade_id=None``), whole-trade
(``trade_id`` set), and one structure (``trade_id`` and ``structure_id`` set,
optionally with a partial ``size``).

**Resolved identity.**  A NEW leg resolves ``ContractSpec`` -> ``Contract``
at conversion, passing ``trade_date=ctx.date`` (T) so a relative tenor anchors
to the trade date rather than to the T-1 book mark; TARGET legs copy
``LegSnapshot.contract``.  ``trade_date`` is a *calendar* anchor only:
conversion may use T for settlement arithmetic, but it may not read T-live
market data.  A future pricer that needs a decision vintage (e.g. PIT
reference data) takes an explicit ``as_of`` (T-1) parameter instead of reusing
the trade date.  Conversion mints the trade/structure ids and writes the frozen
ownership edges and the group pair into an ``OrderMappingBuilder``.

**Anchor formula.**  A structure-scoped modification carries a positive
magnitude ``q`` expressed on the anchor leg; every leg's magnitude scales by
``|size_i| * q / |anchor|``, and each leg's direction is the action crossed
with that leg's own sign.  For a single-leg structure the ratio is ``1``.  The
multi-leg-modification gate is gone: a proportional modification is defined on
any structure.

**Structure rule.**  A created structure's legs must share ``underlying``,
``asset_class``, ``instrument`` and ``currency``; ``multiplier`` is
deliberately not compared.  The rule is enforced at conversion, so every
structure is one quotable, one-currency unit.  A covered call or a collar
mixes ``instrument`` (spot + option) and is therefore **two structures**,
quoted and costed separately.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from backtester.pipeline.actions import (
    Action,
    ActionGroup,
    ActionGroupRecord,
    ActionType,
    AggregationContext,
    Side,
    StructureSpec,
    TradeSpec,
)
from backtester.pipeline.orders import Order, OrderGroup, OrderLeg, OrderSide
from backtester.pipeline.order_mapping import OrderMappingBuilder

if TYPE_CHECKING:
    from backtester.book.position_book import (
        PositionBook,
        StructureSnapshot,
        TradeSnapshot,
    )


def action_group_to_order_group(
    action_group: ActionGroup,
    ctx: AggregationContext,
    mapping_builder: OrderMappingBuilder | None = None,
) -> OrderGroup:
    """Materialize one ActionGroup as an atomic :class:`OrderGroup`.

    Every action must already carry the ``action_id`` the log stamped at
    emission; an unstamped action is refused here, **before** any order is
    built or any mapping edge is written, so a refused group leaves the
    builder untouched.  Ownership edges and the group pair are appended to
    ``mapping_builder`` (a throwaway one is created when none is supplied).
    """
    action_ids = tuple(action.action_id for action in action_group.actions)
    if any(aid is None for aid in action_ids):
        raise ValueError(
            f"ActionGroup {action_group.action_group_id!r} carries an "
            f"unstamped action; ids are minted by ActionGroupLog.append"
        )
    # only now mint orders and write ownership edges
    builder = mapping_builder or OrderMappingBuilder()
    produced: list[Order] = []
    for action_id, action in zip(action_ids, action_group.actions):
        produced.extend(_action_to_orders(action, action_id, ctx, builder))
    order_group = OrderGroup(orders=tuple(produced))
    builder.add_group_pair(
        action_group.action_group_id, order_group.order_group_id
    )
    return order_group


def _action_to_orders(
    action: Action,
    action_id: str,
    ctx: AggregationContext,
    builder: OrderMappingBuilder,
) -> tuple[Order, ...]:
    """Convert one Action into its Order(s), in emission order."""
    if action.type is ActionType.NEW:
        if action.structure_id is not None:
            return (_partial_add_order(action, action_id, ctx, builder),)
        if isinstance(action.spec, TradeSpec):
            trade_id = str(uuid.uuid4())
            return tuple(
                _content_order(
                    action_id, structure, trade_id, ctx, builder
                )
                for structure in action.spec.structures
            )
        _trade_snapshot(action.trade_id, ctx.position_book)
        return (
            _content_order(
                action_id, action.spec, action.trade_id, ctx, builder
            ),
        )
    if action.type is ActionType.UNWIND:
        return _unwind_orders(action, action_id, ctx, builder)
    raise ValueError(  # pragma: no cover - ActionType is closed
        f"unsupported action {action.type!r}"
    )


# --- content (NEW) ------------------------------------------------------


def _spec_dict(spec, metadata: dict) -> dict:
    """The ``ContractSpec`` -> ``resolve_instrument`` leg-dict mapping.

    Identity fields are authoritative from **reference data**; the spec's own
    ``asset_class`` / ``instrument`` / ``currency`` / ``multiplier`` are
    advisory hints and are ignored.  Both identifiers come from the spec --
    ``class_ticker`` and ``ticker`` -- because the metadata lookup key is not
    part of the returned row.  They cross the pricer boundary as plain
    strings.  Spec ``params`` come last; their reserved keys cannot collide
    with the named fields.
    """
    out = {
        "class_ticker": spec.class_ticker.value,
        "ticker": spec.ticker.value,
        "asset_class": metadata["asset_class"],
        "instrument": metadata["instrument"],
        "underlying": metadata["underlying"],
        "currency": metadata["currency"],
        "multiplier": metadata["multiplier"],
    }
    for key, value in spec.params:
        out[key] = value
    return out


def _new_order_leg(leg, ctx: AggregationContext) -> OrderLeg:
    """Map a signed :class:`LegSpec` to a resolved, positive-magnitude leg."""
    if leg.size is None:
        raise ValueError(
            "a NEW leg requires a size; UNWIND carries no content legs"
        )
    if leg.size == 0:
        raise ValueError("a NEW leg requires a non-zero size")
    spec = leg.contract_spec
    if ctx.config is None or ctx.config.data_feed is None:
        raise ValueError(
            "order conversion requires BacktestConfig.data_feed for "
            "instrument reference lookup"
        )
    metadata = ctx.config.data_feed.get_instrument_metadata(spec.class_ticker)
    key = (metadata["asset_class"], metadata["instrument"])
    cfg = ctx.config.asset_class_configs.get(key)
    if cfg is None:
        raise ValueError(
            f"Unknown instrument: asset_class={metadata['asset_class']!r} "
            f"instrument={metadata['instrument']!r}"
        )
    enriched = _spec_dict(spec, metadata)
    contract = cfg.pricer.resolve_instrument(enriched, trade_date=ctx.date)
    if contract is None:
        raise ValueError(
            f"pricer could not resolve instrument for ticker "
            f"{spec.ticker.value!r} "
            f"at conversion"
        )
    return OrderLeg(
        side=OrderSide.BUY if leg.side is Side.LONG else OrderSide.SELL,
        quantity=abs(leg.size),
        contract=contract,
    )


def _content_order(
    action_id: str,
    structure: StructureSpec,
    trade_id: str | None,
    ctx: AggregationContext,
    builder: OrderMappingBuilder,
) -> Order:
    order_id = uuid.uuid4().hex
    structure_id = str(uuid.uuid4())
    legs = tuple(_new_order_leg(leg, ctx) for leg in structure.legs)
    if len(legs) != len(structure.legs):
        raise RuntimeError("content leg count changed during conversion")
    _assert_homogeneous(legs, structure_id)
    builder.add_order(order_id, action_id, trade_id, structure_id)
    return Order(order_id=order_id, legs=legs)


def _assert_homogeneous(legs, structure_id: str) -> None:
    """Every leg of a created structure shares the four identity fields.

    ``multiplier`` is deliberately not compared: a structure may mix contract
    sizes as long as the unit is one instrument in one currency on one
    underlying.  The check is set-based, so it needs no non-empty precondition
    and it reports **all** distinct shapes rather than first-versus-other.
    """
    keys = {
        (leg.contract.underlying, leg.contract.asset_class,
         leg.contract.instrument, leg.contract.currency)
        for leg in legs
    }
    if len(keys) > 1:
        raise ValueError(
            f"structure {structure_id!r} mixes contracts: every leg must "
            f"share underlying, asset_class, instrument and currency; got "
            f"{sorted(keys)}"
        )


def _partial_add_order(
    action: Action,
    action_id: str,
    ctx: AggregationContext,
    builder: OrderMappingBuilder,
) -> Order:
    structure = _structure_snapshot(
        action.structure_id, action.trade_id, ctx.position_book
    )
    order_id = uuid.uuid4().hex
    legs = _delta_legs(structure, float(action.size), unwind=False)
    builder.add_order(
        order_id, action_id, action.trade_id, action.structure_id
    )
    return Order(order_id=order_id, legs=legs)


# --- UNWIND -------------------------------------------------------------


def _unwind_orders(
    action: Action,
    action_id: str,
    ctx: AggregationContext,
    builder: OrderMappingBuilder,
) -> tuple[Order, ...]:
    if action.structure_id is not None:
        structure = _structure_snapshot(
            action.structure_id, action.trade_id, ctx.position_book
        )
        if action.size is not None:
            anchor = abs(_anchor_size(structure))
            if action.size >= anchor:
                raise ValueError(
                    f"partial-unwind size {action.size} must be less than "
                    f"the anchor leg's current size {anchor}"
                )
            legs = _delta_legs(structure, float(action.size), unwind=True)
        else:
            legs = _full_close_legs(structure)
        order_id = uuid.uuid4().hex
        builder.add_order(
            order_id, action_id, action.trade_id, action.structure_id
        )
        return (Order(order_id=order_id, legs=legs),)

    if action.trade_id is not None:
        trade = _trade_snapshot(action.trade_id, ctx.position_book)
        addressed = tuple(
            (structure, trade.trade_id) for structure in trade.structures
        )
    else:
        book = ctx.position_book
        addressed = tuple(
            (structure, trade.trade_id)
            for trade in book.trades
            for structure in trade.structures
        )
        if not addressed:
            raise ValueError(
                "cannot unwind the whole book: the T-1 book is empty"
            )

    return tuple(
        _unwind_order_for_structure(
            action_id, structure, trade_id, builder
        )
        for structure, trade_id in addressed
    )


def _unwind_order_for_structure(
    action_id: str,
    structure,
    trade_id: str,
    builder: OrderMappingBuilder,
) -> Order:
    order_id = uuid.uuid4().hex
    legs = _full_close_legs(structure)
    builder.add_order(order_id, action_id, trade_id, structure.structure_id)
    return Order(order_id=order_id, legs=legs)


# --- leg deltas ---------------------------------------------------------


def _snapshot_contract(leg):
    """A T-1 snapshot leg's contract; TARGET contracts are already complete."""
    if leg.contract is None:
        raise ValueError(
            f"T-1 leg snapshot {leg.leg_id!r} has no resolved contract"
        )
    return leg.contract


def _delta_legs(structure, q: float, *, unwind: bool) -> tuple[OrderLeg, ...]:
    """Per-leg order legs for a proportional modification.

    ``q`` is a positive magnitude expressed on the anchor leg.  Every leg's
    magnitude scales by ``q / |anchor|``; direction is the action crossed with
    that leg's own sign, so an unwind buys on a short and sells on a long.
    """
    anchor = abs(_anchor_size(structure))
    if anchor == 0:
        raise ValueError("a modification requires a non-zero anchor size")
    ratio = q / anchor
    legs = []
    for leg in structure.legs:
        if leg.size == 0:
            raise ValueError(
                f"structure {structure.structure_id!r} holds a zero-size leg; "
                f"a modification cannot address it"
            )
        step = abs(leg.size) * ratio
        if unwind:
            step = -step
        delta = (1.0 if leg.size > 0 else -1.0) * step
        legs.append(
            OrderLeg(
                side=OrderSide.BUY if delta > 0 else OrderSide.SELL,
                quantity=abs(delta),
                contract=_snapshot_contract(leg),
            )
        )
    return tuple(legs)


def _full_close_legs(structure) -> tuple[OrderLeg, ...]:
    """A full close: side opposite each leg's own sign, quantity ``|size_i|``."""
    legs = []
    for leg in structure.legs:
        if leg.size == 0:
            raise ValueError(
                f"structure {structure.structure_id!r} leg {leg.leg_id!r} is "
                f"flat; a full close cannot address it"
            )
        legs.append(
            OrderLeg(
                side=OrderSide.SELL if leg.size > 0 else OrderSide.BUY,
                quantity=abs(leg.size),
                contract=_snapshot_contract(leg),
            )
        )
    return tuple(legs)


# --- book-dependent checks ----------------------------------------------


def _structure_snapshot(
    structure_id: str, trade_id: str | None, book: PositionBook
) -> StructureSnapshot:
    """The book's snapshot for a structure-scoped action (fail-loud).

    Resolves the target and asserts the action's ownership claim.  The book
    answers "where is it"; this helper decides what a miss means.
    """
    resolved = book.resolve_structure(structure_id)
    if resolved is None:
        raise ValueError(
            f"structure {structure_id!r} is not present in the T-1 book"
        )
    owner, structure = resolved
    if owner != trade_id:
        raise ValueError(
            f"structure {structure_id!r} belongs to trade {owner!r}, "
            f"not trade {trade_id!r}"
        )
    return structure


def _trade_snapshot(trade_id: str, book: PositionBook) -> TradeSnapshot:
    """The T-1 trade snapshot for ``trade_id`` (fail-loud).

    A trade id is itself the scope, so there is no ownership claim to check.
    """
    for trade in book.trades:
        if trade.trade_id == trade_id:
            return trade
    raise ValueError(
        f"no active trade {trade_id!r} in the T-1 position book"
    )


def _anchor_size(structure) -> float:
    """The signed size of the structure's anchor leg (``legs[0]``)."""
    return structure.legs[0].size


def build_order_groups(
    records: tuple[ActionGroupRecord, ...],
    ctx: AggregationContext,
    mapping_builder: OrderMappingBuilder | None = None,
) -> tuple[OrderGroup, ...]:
    """Convert each record's ActionGroup into one OrderGroup, in order.

    Pure conversion: exactly one order group per record, in the order
    received.  The records are the complete set for the loop day, produced by
    :class:`~backtester.pipeline.synthesis.Synthesis`.
    """
    return tuple(
        action_group_to_order_group(
            record.action_group, ctx, mapping_builder,
        )
        for record in records
    )
