"""The commit phase: applying a fully filled order group to the live book.

Commit-only: availability was decided by the execution backend and only an
all-``FILLED`` group reaches here.  Every fill comes from the action record's
``per_action_fill_status``; nothing is reconstructed from a spec quantity.
"""

import uuid

from backtester.book.leg_state import LegState
from backtester.book.strategy_structure import StrategyStructure
from backtester.book.trade import Trade
from backtester.pipeline.actions import (
    ActionType,
    StructureSpec,
    TradeSpec,
)


def commit_order_group(active_trades, trade_history, mapping_builder,
                       asset_class_configs, order_group, record, date) -> None:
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
        action_id = mapping_builder.action_for_order(
            order.order_id
        )
        grouped.setdefault(action_id, []).append(order)

    for action_id, items in grouped.items():
        action = action_by_id[action_id]
        if action.type is ActionType.NEW and isinstance(action.spec, TradeSpec):
            _commit_open(
                items, action, date, record, active_trades, trade_history,
                mapping_builder, asset_class_configs,
            )
        elif action.type is ActionType.NEW and isinstance(action.spec, StructureSpec):
            _commit_extend(
                items, action, date, record, active_trades,
                mapping_builder, asset_class_configs,
            )
        else:
            _commit_apply(items, record, date, active_trades, mapping_builder)

    _settle_exits(active_trades, date)


def _settle_exits(active_trades, date) -> None:
    """Clear a same-commit stale exit_date on a non-empty trade, then prune.

    A trade emptied by an UNWIND and re-populated by a later action in the
    same group is alive; its exit_date must not stand. A trade legitimately
    exited in this commit has no active_structures and keeps its exit_date.
    """
    for trade in active_trades:
        if trade.active_structures and trade.exit_date == date:
            trade.exit_date = None
    active_trades[:] = [
        trade for trade in active_trades if trade.active_structures
    ]


def _commit_open(items, action, date, record, active_trades, trade_history,
                 mapping_builder, asset_class_configs) -> None:
    trade_id = mapping_builder.trade_for_order(
        items[0].order_id
    )
    structures = [
        _build_structure_from_order(
            order, date, _structure_tags(action, index), record,
            _structure_leg_specs(action, index), mapping_builder,
            asset_class_configs,
        )
        for index, order in enumerate(items)
    ]
    trade = Trade(trade_id=trade_id, tags=_trade_tags(action))
    for structure in structures:
        trade.add_structure(structure, date)
    active_trades.append(trade)
    trade_history.append(trade)


def _commit_extend(items, action, date, record, active_trades,
                   mapping_builder, asset_class_configs) -> None:
    trade = _find_active_trade(active_trades, action.trade_id)
    if trade is None:
        raise ValueError(
            f"cannot extend trade {action.trade_id!r}: it is not in the "
            f"live book"
        )
    for index, order in enumerate(items):
        structure = _build_structure_from_order(
            order, date, _structure_tags(action, index), record,
            _structure_leg_specs(action, index), mapping_builder,
            asset_class_configs,
        )
        trade.add_structure(structure, date)


def _commit_apply(items, record, date, active_trades, mapping_builder) -> None:
    """Apply one order's executed per-leg fills to its structure.

    There is no reconstruction: sizes come from the fills' own
    ``signed_size``, one per leg, never from a spec quantity, a summed fill
    or a fraction.  A structure left flat is removed from the trade.
    """
    for order in items:
        trade_id = mapping_builder.trade_for_order(order.order_id)
        structure_id = mapping_builder.structure_for_order(order.order_id)
        trade = _find_active_trade(active_trades, trade_id)
        if trade is None:
            raise ValueError(
                f"cannot apply order: trade {trade_id!r} is not in the live book"
            )
        structure = _find_structure_in_trade(trade, structure_id)
        if structure is None:
            raise ValueError(
                f"cannot apply order: structure {structure_id!r} is not active"
            )
        fills = _fills_for_order(record, order, mapping_builder)
        _assert_fills_match(structure, fills)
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


def _trade_tags(action):
    if isinstance(action.spec, TradeSpec) and action.spec.tags:
        return list(action.spec.tags)
    return None


def _structure_tags(action, content_index):
    if isinstance(action.spec, TradeSpec):
        tags = action.spec.structures[content_index].tags
    elif isinstance(action.spec, StructureSpec):
        tags = action.spec.tags
    else:
        tags = ()
    return list(tags) if tags else None


def _structure_leg_specs(action, content_index):
    if isinstance(action.spec, TradeSpec):
        return action.spec.structures[content_index].legs
    if isinstance(action.spec, StructureSpec):
        return action.spec.legs
    return ()


def _build_structure_from_order(order, date, tags, record, leg_specs,
                                mapping_builder, asset_class_configs):
    fills = _fills_for_order(record, order, mapping_builder)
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
        cfg = asset_class_configs.get(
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
        structure_id=mapping_builder.structure_for_order(
            order.order_id
        ),
        legs=leg_states,
        tags=tags,
    )


def _fills_for_order(action_record, order, mapping_builder):
    """The action record's fills for one order (the commit phase's only source).

    A ``KeyError`` is fail-loud and correct: a ``FILLED`` record keys every
    ``action_id``, every order's ``trade_id`` and its ``structure_id``, so a
    missing entry is an invariant break, never a legitimate absence.
    """
    action_id = mapping_builder.action_for_order(
        order.order_id
    )
    trade_id = mapping_builder.trade_for_order(order.order_id)
    structure_id = mapping_builder.structure_for_order(
        order.order_id
    )
    return action_record.per_action_fill_status[action_id][trade_id][
        structure_id
    ]


def _find_active_trade(active_trades, trade_id):
    for trade in active_trades:
        if trade.trade_id == trade_id:
            return trade
    return None


def _find_structure_in_trade(trade, structure_id):
    for structure in trade.active_structures:
        if structure.structure_id == structure_id:
            return structure
    return None
