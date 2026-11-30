"""Converting structure rows to the base currency, cumulative-spot method.

The series being converted are daily P&L; converting them day by day would
drop the FX P&L on the running position, so the cumulative local series is
converted and differenced back.  The aligned FX factor cache is owned by the
caller (``Summary._aligned_fx_factors``) and populated here **in place** --
reports read the same dict, and a copy would break that identity.
"""

import warnings

import pandas as pd


def build_base_structure_data(
    structure_data: list[dict], base_currency: str,
    fx_provider, trading_days: list[str], aligned_fx_factors: dict,
) -> list[dict]:
    """Convert every non-base structure to the base currency
    (post-processing).

    Runs after missing-data handling and cost application have already
    been applied to the local-currency structure data (design_notes.md 3.10
    step 4). Structures already in the base currency are copied through.
    """
    td_index = pd.Index(trading_days, dtype=object)
    base_structure_data: list[dict] = []

    # Both copy sites below build a new row mapping over the *same* Series
    # objects.  That sharing is intended: conversion only rebinds keys on
    # the copy, and no consumer mutates a series in place -- reports read,
    # reindex and sum them -- so a deep copy would buy nothing but memory.
    for d in structure_data:
        structure_currency = d.get("currency", "USD")
        if structure_currency == base_currency:
            base_structure_data.append(dict(d))
            continue

        converted = _convert_structure_to_base(
            d, structure_currency, base_currency, fx_provider, td_index,
            aligned_fx_factors,
        )
        base_structure_data.append(converted if converted is not None else dict(d))

    return base_structure_data


def _convert_structure_to_base(
    row: dict, structure_currency: str, base_currency: str,
    fx_provider, td_index: pd.Index, aligned_fx_factors: dict,
) -> dict | None:
    """Convert one structure's P&L / cost / component-PnL / risk series
    to base.

    P&L and cost series use the cumulative-spot method (convert the
    cumulative local series to base, then difference back to daily).
    Risk measures (``*_ts``) are multiplied by the spot factor directly.

    A missing observation is bridged with the last known rate before
    conversion: the rate is carried, never the converted P&L, so a gap day
    still reports the FX P&L on the running position.  The raw factor is
    what stays cached, so the gap remains visible in the ``fx_<pair>``
    column; there is no staleness bound, consistent with
    ``reference_price``.

    Returns ``None`` when the FX provider has no series for the pair, or
    when the series has no usable observation at all, so the caller keeps
    the structure unconverted (with a warning) rather than producing an
    all-zeros series.
    """
    pair_key = f"fx_{structure_currency}{base_currency}"
    if pair_key in aligned_fx_factors:
        factor_aligned = aligned_fx_factors[pair_key]
    else:
        factor = fx_provider.get_conversion_series(
            structure_currency, base_currency,
            str(td_index[0]), str(td_index[-1]),
        )
        if factor is None:
            warnings.warn(
                f"No FX series for {structure_currency}{base_currency}; "
                f"structure {row['structure_id']} ({row['ticker']}) left "
                f"in {structure_currency}."
            )
            return None
        factor_aligned = factor.reindex(td_index)
        aligned_fx_factors[pair_key] = factor_aligned

    factor_used = factor_aligned.ffill()
    if factor_used.isna().all():
        warnings.warn(
            f"No usable FX observation for {structure_currency}{base_currency}; "
            f"structure {row['structure_id']} ({row['ticker']}) left in "
            f"{structure_currency}."
        )
        return None

    out = dict(row)
    for key in ("gross", "cost", "net"):
        out[key] = _cumulative_spot_convert(row[key], factor_used)
    for key in list(out.keys()):
        if key.endswith("_pnl"):
            out[key] = _cumulative_spot_convert(out[key], factor_used)
        elif key.endswith("_ts"):
            out[key] = out[key].reindex(td_index) * factor_used

    return out


def _cumulative_spot_convert(
    series: pd.Series, factor: pd.Series
) -> pd.Series:
    """Convert one local-currency daily series to base.

    Cumulative conversion, then difference: the second term
    ``cum_local(d-1) * (f(d) - f(d-1))`` is the FX P&L on the running
    position, which a plain daily multiplication would drop.

    ``factor`` must already carry the last known rate across missing
    observations (the caller forward-fills it): a gap is bridged, not
    propagated, so it stays visible in the ``fx_`` column -- which reports
    the raw factor -- but never opens a hole in a total.
    """
    cum_local = series.fillna(0.0).cumsum()
    cum_base = cum_local * factor
    daily_base = cum_base.diff()
    # cum_base is aligned to td_index, so it is NaN before the
    # structure's entry date; diff() therefore yields NaN at the entry date
    # as well. Anchor the first converted increment on the first VALID label
    # (the entry date), not on position 0 (which may precede the structure).
    # A leading rate gap is the same case: the first day with an
    # observation anchors the cumulative.
    first_valid = cum_base.first_valid_index()
    if first_valid is not None:
        daily_base.loc[first_valid] = cum_base.loc[first_valid]
    daily_base = daily_base.fillna(0.0)
    return daily_base.reindex(series.index)
