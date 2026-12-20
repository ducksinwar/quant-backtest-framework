"""Missing-data handling: the per-trade mask, and applying it in place."""

import pandas as pd

from backtester.analysis.structure_dataset import group_structures_by_trade


def missing_masks(
    structure_data: list[dict], trading_days: list[str]
) -> dict[str, pd.Series]:
    """Per-trade mask of the days where any structure has genuine
    missing data.

    Computed once from the local-currency structure data, before any mutation,
    and reused for the converted structure data: the mask describes the local
    data, not the currency it is expressed in.
    """
    td_index = pd.Index(trading_days, dtype=object)

    masks: dict[str, pd.Series] = {}
    for trade_id, trade_structures in group_structures_by_trade(
        structure_data
    ).items():
        combined_mask = pd.Series(False, index=td_index)
        for d in trade_structures:
            mask = d["gross"].isna().reindex(td_index, fill_value=False)
            combined_mask = combined_mask | mask
        masks[trade_id] = combined_mask
    return masks


def apply_missing_masks(
    rows: list[dict], trading_days: list[str],
    masks: dict[str, pd.Series],
) -> None:
    """Apply the precomputed per-trade masks in place.

    P&L series are re-derived from the masked cumulative sum so a masked
    day's P&L lands on the next valid day; ``*_ts`` series are forward
    filled and then reindexed.  Re-applying a mask is a no-op: the ``*_ts``
    branch is idempotent by nature (forward-fill of a filled series,
    reindex of an aligned one), and the P&L branch short-circuits once no
    masked day carries a value.
    """
    td_index = pd.Index(trading_days, dtype=object)

    groups = group_structures_by_trade(rows)

    for trade_id, trade_structures in groups.items():
        combined_mask = masks[trade_id]

        for d in trade_structures:
            series_keys = [k for k, v in d.items() if isinstance(v, pd.Series)]

            for key in series_keys:
                s = d[key]

                if key.endswith("_ts"):
                    s_filled_original = s.ffill()
                    d[key] = s_filled_original.reindex(td_index, fill_value=0.0)
                    continue

                is_pnl = (
                    key in {"gross", "cost", "net"}
                    or key.endswith("_pnl")
                )
                if not is_pnl:
                    continue

                s_aligned = s.reindex(td_index, fill_value=0.0)

                s_work = s_aligned.fillna(0.0)
                if not (s_work[combined_mask] != 0.0).any():
                    # Nothing to defer: every masked day is already zero,
                    # either because it has no value of its own or because
                    # an earlier pass deferred it.  The cumsum-drop-diff
                    # below is then the identity up to float
                    # re-association, so assigning the aligned series
                    # keeps a repeated pass bit-identical.
                    d[key] = s_work
                    continue

                cs = s_work.cumsum()
                cs_valid = cs[~combined_mask]
                adjusted_daily = cs_valid.diff()
                if len(adjusted_daily) > 0:
                    adjusted_daily.iloc[0] = cs_valid.iloc[0]
                new_s = pd.Series(0.0, index=td_index)
                new_s[adjusted_daily.index] = adjusted_daily
                d[key] = new_s
