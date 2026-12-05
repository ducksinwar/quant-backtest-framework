"""The report boundary: structure rows, in both currencies, and their extraction.

A report never needs the :class:`~backtester.analysis.summary.Summary` that
built the rows, only the rows -- and the two currency views of them.  Handing
over a ``StructureDataset`` says nothing about which view a report reads: every
report reads ``base`` by default, and the one report that renders both (see
``by_underlying``) reads ``local`` / ``base`` explicitly.

``extract_structure_data`` is where those rows come from: one pass over the
trade history, turning each structure's leg series into a row of aligned
pandas Series.  ``group_structures_by_trade`` is the grouping every consumer
of the rows shares.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class FxFactor:
    """The conversion that produced a dataset's ``base`` rows.

    ``pair_key`` is the column label (``fx_EURUSD``); ``factor`` is the aligned
    series, gap-intact, exactly as it was used for the conversion.
    """

    pair_key: str
    factor: pd.Series


@dataclass(frozen=True)
class StructureDataset:
    """One report's structure rows, in both currency views.

    ``base`` is the converted view every report reads by default.  ``local``
    holds the same structures in their own currency and exists for
    ``by_underlying``, the only report that renders both at once.

    ``fx`` describes the conversion that produced ``base`` -- not the rows in
    general, since ``local`` was never converted.  It is set only when ``base``
    was converted from a single non-base currency, which is the only case in
    which an ``fx_`` column means anything.
    """

    local: list[dict]
    base: list[dict]
    fx: FxFactor | None = None


def extract_structure_data(
    trade_history: list, cost_map: dict,
    trading_days: list[str],
) -> list[dict]:
    rows = []
    for trade in trade_history:
        # Every structure the trade ever held -- closed ones included.  Its
        # P&L is history, so the report's row set is the full life of the
        # trade, not whatever is still live today.
        for structure in trade.structure_history:
            leg_series = []
            for leg_state in structure.legs:
                pnl_list = leg_state.daily_total_pnl
                if len(pnl_list) > 0:
                    entry_date = structure.entry_date
                    if not entry_date:
                        raise ValueError(
                            f"Structure {structure.structure_id} "
                            f"(trade {trade.trade_id}) is missing "
                            f"entry_date; cannot align P&L."
                        )
                    try:
                        entry_idx = trading_days.index(entry_date)
                    except ValueError:
                        raise ValueError(
                            f"structure {structure.structure_id} "
                            f"(trade {trade.trade_id}) entered on "
                            f"{entry_date}, which is not a trading day of "
                            f"this run"
                        ) from None
                    pnl_length = len(pnl_list)

                    if trade.exit_date is not None:
                        try:
                            trade_end_idx = trading_days.index(trade.exit_date)
                        except ValueError:
                            raise ValueError(
                                f"trade {trade.trade_id} exited on "
                                f"{trade.exit_date}, which is not a trading "
                                f"day of this run (structure "
                                f"{structure.structure_id}'s P&L was being "
                                f"aligned)"
                            ) from None
                    else:
                        trade_end_idx = len(trading_days) - 1

                    struct_end_idx = entry_idx + pnl_length - 1

                    # Guard before any index access — a P&L longer than
                    # the entire calendar must not raise IndexError from
                    # inside the overrun message.
                    if struct_end_idx >= len(trading_days):
                        raise ValueError(
                            f"P&L for structure {structure.structure_id} "
                            f"(trade {trade.trade_id}) extends beyond the "
                            f"simulation calendar: entry_idx={entry_idx}, "
                            f"pnl_length={pnl_length}, "
                            f"len(trading_days)={len(trading_days)}."
                        )
                    if struct_end_idx > trade_end_idx:
                        raise ValueError(
                            f"P&L for structure {structure.structure_id} "
                            f"(trade {trade.trade_id}) exceeds the trade's "
                            f"window: accrues {pnl_length} days from "
                            f"{entry_date} (ends "
                            f"{trading_days[struct_end_idx]}), but trade "
                            f"ends {trading_days[trade_end_idx]}."
                        )

                    pnl_dates = trading_days[
                        entry_idx : struct_end_idx + 1
                    ]
                    leg_series.append(
                        pd.Series(pnl_list, index=pnl_dates, dtype=float)
                    )
                else:
                    leg_series.append(pd.Series(pnl_list, dtype=float))

            if not structure.legs:
                raise ValueError(
                    f"structure {structure.structure_id} has no legs"
                )
            if not leg_series:
                gross = pd.Series(dtype=float)
            else:
                lengths = {len(series) for series in leg_series}
                if len(lengths) > 1:
                    raise ValueError(
                        f"leg P&L series lengths differ in structure "
                        f"{structure.structure_id} (trade {trade.trade_id})"
                    )
                gross = leg_series[0].copy()
                for series in leg_series[1:]:
                    if not series.index.equals(gross.index):
                        raise ValueError(
                            f"leg P&L indexes differ in structure "
                            f"{structure.structure_id} "
                            f"(trade {trade.trade_id})"
                        )
                    gross = gross + series

            first = structure.legs[0]
            cost_series = cost_map.get(
                structure.structure_id, pd.Series(dtype=float)
            )
            cost_aligned = cost_series.reindex(
                gross.index, fill_value=0.0,
            )
            # Ids, not live objects: a row is a report input, and a report
            # that needs a trade's dates reads them here instead of walking
            # back into the trade graph.  The trade's entry date, not the
            # structure's: they diverge for an extended trade, and the
            # structure's own date is the first label of its P&L series.
            row = {
                "trade_id": trade.trade_id,
                "trade_entry_date": trade.entry_date,
                "structure_id": structure.structure_id,
                "ticker": first.contract.ticker.value,
                "currency": first.contract.currency,
                "underlying": first.contract.underlying,
                "tags": structure.tags,
                "gross": gross,
                "cost": cost_aligned,
                "net": gross - cost_aligned,
            }
            measures: dict[str, list] = {}
            for leg_state in structure.legs:
                # Position-level and additive by contract, which is what
                # makes the structure-level sum below valid.
                for measure, ts_list in leg_state.risk_measures.items():
                    measures.setdefault(measure, []).append(ts_list)
            for measure, lists in measures.items():
                key = f"{measure}_ts"
                series_list = []
                for ts_list in lists:
                    if len(ts_list) > 0:
                        # A measure series is one value per trading day of the
                        # structure, like the P&L.  A different length would
                        # either raise from inside pandas or silently
                        # mis-align, so check it here and name the three facts
                        # needed to debug it.
                        if len(ts_list) != len(gross.index):
                            raise ValueError(
                                f"structure {structure.structure_id} "
                                f"(trade {trade.trade_id}): risk measure "
                                f"{measure!r} has {len(ts_list)} value(s) but "
                                f"the structure's P&L has "
                                f"{len(gross.index)} day(s)"
                            )
                        series_list.append(
                            pd.Series(
                                ts_list, index=gross.index, dtype=float
                            )
                        )
                    else:
                        series_list.append(
                            pd.Series(ts_list, dtype=float)
                        )
                total = series_list[0]
                for series in series_list[1:]:
                    total = total + series
                row[key] = total
            rows.append(row)
    return rows


def group_structures_by_trade(structure_data: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for d in structure_data:
        tid = d["trade_id"]
        if tid not in groups:
            groups[tid] = []
        groups[tid].append(d)
    return groups
