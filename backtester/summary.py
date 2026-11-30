from __future__ import annotations

import warnings
from functools import partial

import pandas as pd

from backtester.report_writer import write_results
from backtester.reports._registry import REPORTS
from backtester.structure_dataset import StructureDataset


def _conjunction(first, second, trade) -> bool:
    """``first(trade) and second(trade)`` as a two-place predicate.

    ``partial(_conjunction, outer, inner)`` is how nested report filters
    compose: both filters stay ordinary one-argument callables, and the
    short-circuit is preserved -- ``second`` is not called when ``first``
    rejects the trade.
    """
    return first(trade) and second(trade)


class Summary:
    def __init__(self, spec: dict):
        self._spec = spec
        self._reports_spec = spec.get("reports", {})
        mode = spec.get("missing_data_mode", "allow_partial")
        if mode not in {"allow_partial", "all_or_nothing", "unaggregated"}:
            raise ValueError(
                f"unknown missing_data_mode {mode!r}; expected "
                f"'allow_partial', 'all_or_nothing' or 'unaggregated'"
            )
        self._missing_mode = mode
        # Cached per generate() run, keyed by f"fx_{local}{base}": the
        # trading-day-aligned FX factor is reused across structures during
        # conversion and exposed for reporting (e.g. the fx_<pair> column).
        self._aligned_fx_factors: dict[str, pd.Series] = {}
        self._capital = None
        self._output = spec.get("output")
        # Run-scoped state, declared here so a Summary is constructible -- and
        # inspectable -- before its first generate().  generate() reassigns
        # every one of them; that assignment is the per-run reset, not the
        # declaration.
        self._trading_days: list[str] = []
        self._agg_cache: dict = {}
        self._cache: dict = {}
        self._base_structure_data: list = []
        # Optional: widened so construction needs no currency.  The one reader
        # (``by_underlying``) compares it against a row's currency, and
        # ``None != "USD"`` is a safe miss before the first run.
        self._base_currency: str | None = None

    @property
    def capital(self):
        return self._capital

    @property
    def trading_days(self) -> list[str]:
        """The calendar of the most recent ``generate()`` run."""
        return self._trading_days

    @property
    def base_currency(self) -> str | None:
        """The base currency of the most recent ``generate()`` run."""
        return self._base_currency

    def generate(
        self,
        trade_history: list,
        cost_model,
        trading_days: list[str],
        base_currency: str = "USD",
        fx_provider=None,
        capital: float | None = None,
        execution_log=None,
        order_mapping=None,
    ) -> dict | None:
        self._trading_days = trading_days
        self._agg_cache: dict[tuple, pd.Series] = {}
        self._cache: dict[tuple, object] = {}
        self._aligned_fx_factors = {}
        self._base_currency = base_currency
        self._capital = capital
        if cost_model is not None and (
            execution_log is None or order_mapping is None
        ):
            raise ValueError(
                "cost_model requires both execution_log and order_mapping"
            )
        cost_map = (
            cost_model.compute_costs(execution_log, order_mapping)
            if cost_model else {}
        )

        structure_data = self._extract_structure_data(
            trade_history, cost_map, trading_days
        )

        masks = None
        if self._missing_mode == "all_or_nothing":
            masks = self._missing_masks(structure_data, trading_days)
            self._apply_missing_masks(structure_data, trading_days, masks)

        base_structure_data = list(structure_data)
        if fx_provider is not None:
            base_structure_data = self._build_base_structure_data(
                structure_data, base_currency, fx_provider, trading_days
            )
            if masks is not None:
                self._apply_missing_masks(
                    base_structure_data, trading_days, masks
                )
        self._base_structure_data = base_structure_data

        results: dict[str, pd.DataFrame] = {}
        self._generate_report_tree(
            self._reports_spec, trade_history, structure_data, cost_map,
            base_structure_data, [], results,
        )

        if self._output:
            write_results(results, self._output)

        return results

    def _extract_structure_data(
        self, trade_history: list, cost_map: dict,
        trading_days: list[str],
    ) -> list[dict]:
        rows = []
        for trade in trade_history:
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
                        entry_idx = trading_days.index(entry_date)
                        pnl_length = len(pnl_list)

                        if trade.exit_date is not None:
                            trade_end_idx = trading_days.index(trade.exit_date)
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

    @staticmethod
    def _group_structures_by_trade(structure_data: list[dict]) -> dict[str, list[dict]]:
        groups: dict[str, list[dict]] = {}
        for d in structure_data:
            tid = d["trade_id"]
            if tid not in groups:
                groups[tid] = []
            groups[tid].append(d)
        return groups

    def _missing_masks(
        self, structure_data: list[dict], trading_days: list[str]
    ) -> dict[str, pd.Series]:
        """Per-trade mask of the days where any structure has genuine
        missing data.

        Computed once from the local-currency rows, before any mutation, and
        reused for the converted rows: the mask describes the local data, not
        the currency it is expressed in.
        """
        td_index = pd.Index(trading_days, dtype=object)

        masks: dict[str, pd.Series] = {}
        for trade_id, trade_structures in self._group_structures_by_trade(
            structure_data
        ).items():
            combined_mask = pd.Series(False, index=td_index)
            for d in trade_structures:
                mask = d["gross"].isna().reindex(td_index, fill_value=False)
                combined_mask = combined_mask | mask
            masks[trade_id] = combined_mask
        return masks

    def _apply_missing_masks(
        self, structure_data: list[dict], trading_days: list[str],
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

        groups = self._group_structures_by_trade(structure_data)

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

    def _generate_report_tree(
        self, reports_spec: dict, trade_history: list,
        structure_data: list[dict], cost_map: dict,
        base_structure_data: list[dict], path: list[str],
        results: dict[str, pd.DataFrame],
        parent_filter=None,
    ):
        root_filter = reports_spec.get("filter") if "filter" in reports_spec else None

        effective_filter = None
        if parent_filter is not None and root_filter is not None:
            effective_filter = partial(_conjunction, parent_filter, root_filter)
        elif parent_filter is not None:
            effective_filter = parent_filter
        elif root_filter is not None:
            effective_filter = root_filter

        for key, value in reports_spec.items():
            if key == "filter":
                continue

            if isinstance(value, dict) and "reports" in value:
                group_filter = value.get("filter")
                combined = effective_filter
                if group_filter is not None:
                    if combined is not None:
                        combined = partial(_conjunction, combined, group_filter)
                    else:
                        combined = group_filter

                self._generate_report_tree(
                    value["reports"], trade_history, structure_data, cost_map,
                    base_structure_data, path + [key], results, combined,
                )
            else:
                filtered_trades = self._filter_trades(trade_history, effective_filter)
                trade_ids = {t.trade_id for t in filtered_trades}
                filtered_structure_data = [
                    d for d in structure_data if d["trade_id"] in trade_ids
                ]
                filtered_base_structure_data = [
                    d for d in base_structure_data if d["trade_id"] in trade_ids
                ]

                report_name = "_".join(path + [key])
                self._build_report(
                    key, value, filtered_trades, filtered_structure_data,
                    filtered_base_structure_data, report_name, results,
                )

    def _filter_trades(self, trades: list, filter_fn) -> list:
        if filter_fn is None:
            return list(trades)
        return [t for t in trades if filter_fn(t)]

    def _build_report(
        self, report_name: str, config, trades: list,
        structure_data: list[dict], base_structure_data: list[dict],
        output_name: str, results: dict,
    ):
        report_cls = REPORTS.get(report_name)
        if report_cls is None:
            return
        # One boundary object: the rows in both currencies, so no report needs
        # the Summary's own copies.
        dataset = StructureDataset(
            local=structure_data,
            base=base_structure_data,
        )
        report = report_cls()
        fx_series = (
            self._aligned_fx_factors
            if report_cls.requires_local_currency
            else None
        )
        dfs = report.build(
            self, trades, dataset, config, output_name, fx_series,
        )
        results.update(dfs)

    def get_daily_series(
        self, structure_data: list[dict], key: str,
    ) -> pd.Series | pd.DataFrame:
        if not structure_data:
            return pd.Series(dtype=float)

        structures_key = tuple(sorted(id(d) for d in structure_data))
        cache_key = (structures_key, key, self._missing_mode)
        cached = self._agg_cache.get(cache_key)
        if cached is not None:
            return cached

        td_index = pd.Index(self._trading_days, dtype=object)

        if self._missing_mode == "unaggregated":
            result = pd.concat(
                [d[key].rename(d["structure_id"]) for d in structure_data],
                axis=1,
            )
            self._agg_cache[cache_key] = result
            return result

        filled = [d[key].fillna(0.0).reindex(td_index, fill_value=0.0) for d in structure_data]
        result = sum(filled)

        self._agg_cache[cache_key] = result
        return result

    def get_cumulative_series(
        self, structure_data: list[dict], key: str
    ) -> pd.Series:
        structures_key = tuple(sorted(id(d) for d in structure_data))
        cache_key = ("cum", structures_key, key)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        daily = self.get_daily_series(structure_data, key)
        result = daily.fillna(0.0).cumsum()
        self._cache[cache_key] = result
        return result

    def get_trade_totals(
        self, structure_data: list[dict]
    ) -> dict[str, dict[str, float]]:
        structures_key = tuple(sorted(id(d) for d in structure_data))
        cache_key = ("trade_totals", structures_key)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        groups = self._group_structures_by_trade(structure_data)
        result: dict[str, dict[str, float]] = {}
        for trade_id, structures in groups.items():
            gross_total = sum(d["gross"].fillna(0.0).sum() for d in structures)
            cost_total = sum(d["cost"].fillna(0.0).sum() for d in structures)
            net_total = sum(d["net"].fillna(0.0).sum() for d in structures)
            result[trade_id] = {
                "gross": gross_total,
                "cost": cost_total,
                "net": net_total,
            }

        self._cache[cache_key] = result
        return result

    @staticmethod
    def normalize_config(config) -> dict:
        if config is True:
            return {}
        if config is None:
            return {}
        if isinstance(config, dict):
            return config
        return {}

    def _build_base_structure_data(
        self, structure_data: list[dict], base_currency: str,
        fx_provider, trading_days: list[str],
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

            converted = self._convert_structure_to_base(
                d, structure_currency, base_currency, fx_provider, td_index
            )
            base_structure_data.append(converted if converted is not None else dict(d))

        return base_structure_data

    def _convert_structure_to_base(
        self, row: dict, structure_currency: str, base_currency: str,
        fx_provider, td_index: pd.Index,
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
        if pair_key in self._aligned_fx_factors:
            factor_aligned = self._aligned_fx_factors[pair_key]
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
            self._aligned_fx_factors[pair_key] = factor_aligned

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
            out[key] = self._cumulative_spot_convert(row[key], factor_used)
        for key in list(out.keys()):
            if key.endswith("_pnl"):
                out[key] = self._cumulative_spot_convert(out[key], factor_used)
            elif key.endswith("_ts"):
                out[key] = out[key].reindex(td_index) * factor_used

        return out

    @staticmethod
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
