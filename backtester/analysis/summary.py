from __future__ import annotations

from functools import partial

import pandas as pd

from backtester.analysis.base_currency import build_base_structure_data
from backtester.analysis.missing_data import apply_missing_masks, missing_masks
from backtester.analysis.report_writer import write_results
from backtester.analysis.reports._registry import REPORTS
from backtester.analysis.structure_dataset import (
    StructureDataset,
    extract_structure_data,
    group_structures_by_trade,
)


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

        structure_data = extract_structure_data(
            trade_history, cost_map, trading_days
        )

        masks = None
        if self._missing_mode == "all_or_nothing":
            masks = missing_masks(structure_data, trading_days)
            apply_missing_masks(structure_data, trading_days, masks)

        base_structure_data = list(structure_data)
        if fx_provider is not None:
            base_structure_data = build_base_structure_data(
                structure_data, base_currency, fx_provider, trading_days,
                self._aligned_fx_factors,
            )
            if masks is not None:
                apply_missing_masks(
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

        groups = group_structures_by_trade(structure_data)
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
