"""Transaction cost: execution-log driven, per structure and per day.

The cost model reads the **execution log** and the **order mapping**: for every
filled record, every order's fills carry the completed contract, the signed
size and the execution price.  That is everything a cost calculator needs, so
the backtester no longer computes or stores cost exposures.

Costs are aggregated per ``structure_id`` (``OrderMapping`` owns the edge) and
returned as daily local-currency series; ``Summary`` subtracts them from the
structure's gross P&L.

Calculators are keyed by ``(asset_class, instrument)`` -- the same key shape
the dispatcher uses (design_notes §3.13).
"""

from abc import ABC, abstractmethod

import pandas as pd

from backtester.pipeline.execution import ExecutionOutcome
from backtester.pipeline.order_mapping import OrderMapping


class BaseCostCalculator(ABC):
    @abstractmethod
    def compute_cost(
        self,
        order_id: str,
        fills: tuple,
        data_feed=None,
    ) -> float:
        ...


class CostModel:
    def __init__(
        self,
        calculators: dict[tuple[str, str], BaseCostCalculator],
        data_feed=None,
    ):
        self._calculators = calculators
        self._data_feed = data_feed

    def compute_costs(
        self,
        records: tuple,
        mapping: OrderMapping,
    ) -> dict[str, pd.Series]:
        """Aggregate filled-order costs into per-structure daily series.

        Every filled order's ``(asset_class, instrument)`` must have a
        calculator; the first uncovered pair raises ``ValueError``.  §3.13
        sanctions a partial costing, but a missing calculator is not a partial
        costing -- it makes ``net == gross`` and the workbook shows no sign of
        it, so the report cannot be read honestly.  This is a configuration
        error, the same class as an unknown instrument with no pricer, which
        ``engine/pnl.py`` already raises for.  A calculator returning ``0.0`` is
        the explicit way to say an instrument is free.

        The same rule governs the three order-level gaps: an order with no
        legs, a ``FILLED`` record that carries no fills for the order, and an
        ownership edge with an explicit ``None`` structure id each raise
        ``ValueError`` naming the ``order_id`` instead of costing zero.  A
        ``BLOCKED`` group is still skipped -- it has no costs by definition.

        ``CostModel(...)`` not being configured at all stays legal: "no cost
        model" is a different statement from "a configured model that does not
        cover this pair".
        """
        structure_costs: dict[str, dict[str, float]] = {}

        for record in records:
            if record.outcome is not ExecutionOutcome.FILLED:
                continue
            for order in record.order_group.orders:
                if not order.legs:
                    # Tripwire: ``Order.__post_init__`` rejects an empty
                    # order, so nothing public reaches this.  It stays a
                    # refusal rather than a skip so a future Order that
                    # relaxes that rule cannot cost an order at zero.
                    raise ValueError(
                        f"order {order.order_id!r} cannot be costed: it has "
                        f"no legs"
                    )
                asset_class = order.legs[0].contract.asset_class
                instrument = order.legs[0].contract.instrument
                calculator = self._calculators.get((asset_class, instrument))
                if calculator is None:
                    raise ValueError(
                        f"No cost calculator for (asset_class={asset_class!r}, "
                        f"instrument={instrument!r}); register one for this "
                        f"pair.  A calculator that returns 0.0 is the explicit "
                        f"way to say the instrument is free."
                    )
                fills = record.fills.get(order.order_id, ())
                if not fills:
                    # Reachable: a FILLED record that names no fills for an
                    # order it says executed.
                    raise ValueError(
                        f"order {order.order_id!r} cannot be costed: the "
                        f"FILLED record carries no fills for it"
                    )
                structure_id = mapping.structure_for_order(order.order_id)
                if structure_id is None:
                    # Tripwire: a *missing* edge raises ``KeyError`` from the
                    # line above, so only an edge that exists with an explicit
                    # ``None`` structure id reaches here -- a shape the
                    # ``OrderMapping`` type permits and nothing produces.
                    raise ValueError(
                        f"order {order.order_id!r} cannot be costed: its "
                        f"ownership edge has no structure_id"
                    )
                cost = calculator.compute_cost(
                    order.order_id, fills, self._data_feed
                )
                bucket = structure_costs.setdefault(structure_id, {})
                bucket[record.date] = bucket.get(record.date, 0.0) + cost

        result: dict[str, pd.Series] = {}
        for structure_id, date_costs in structure_costs.items():
            series = pd.Series(date_costs)
            series.index.name = "date"
            series.name = "cost"
            result[structure_id] = series.sort_index()
        return result


class EquityCostCalculator(BaseCostCalculator):
    """Charges a constant bps fee on transacted notional."""

    def __init__(self, bps: float):
        self._bps = bps

    def compute_cost(
        self,
        order_id: str,
        fills: tuple,
        data_feed=None,
    ) -> float:
        notional = sum(abs(fill.price * fill.signed_size) for fill in fills)
        return notional * self._bps / 10000.0
