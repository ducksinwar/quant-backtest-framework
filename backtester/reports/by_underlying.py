from __future__ import annotations

from collections import defaultdict

import pandas as pd

from backtester.reports._base import BaseReport


class ByUnderlyingReport(BaseReport):
    requires_local_currency = True

    def build(self, summary, trades, structure_data, report_config, output_name,
              fx_series):
        from backtester.reports import REPORTS

        cfg = summary._normalize_config(report_config)
        include = cfg.get("include") or {}
        currency = cfg.get("currency", "base")

        if summary._base_structure_data:
            trade_ids = {t.trade_id for t in trades}
            base_dataset = [
                d for d in summary._base_structure_data if d["trade_id"] in trade_ids
            ]
        else:
            base_dataset = structure_data
        if currency == "local":
            datasets = [(None, structure_data)]
        elif currency == "both":
            datasets = [(fx_series, base_dataset), (None, structure_data)]
        else:  # "base" (default)
            datasets = [(fx_series, base_dataset)]

        build_all = not bool(include)

        results: dict[str, pd.DataFrame] = {}

        for sub_fx, dataset in datasets:
            by_underlying: dict[str, list[dict]] = defaultdict(list)
            for d in dataset:
                by_underlying[d["underlying"]].append(d)

            is_secondary_local_pass = dataset is structure_data and currency == "both"
            for underlying, group in by_underlying.items():
                # An underlying that spans currencies is base-only: the base
                # dataset is already converted per structure, so no single fx_
                # column applies and no local report is produced.
                currencies = {d["currency"] for d in group}
                spans_currencies = len(currencies) > 1

                if spans_currencies and currency == "local":
                    raise ValueError(
                        f"underlying {underlying!r} spans currencies "
                        f"{sorted(currencies)}; local-currency reports need a "
                        f"single currency -- use currency='base'"
                    )
                if is_secondary_local_pass and (
                    spans_currencies
                    or group[0]["currency"] == summary._base_currency
                ):
                    continue

                underlying_fx = None
                if (
                    not is_secondary_local_pass
                    and sub_fx is not None
                    and not spans_currencies
                ):
                    pair_key = (
                        f"fx_{group[0]['currency']}{summary._base_currency}"
                    )
                    if pair_key in sub_fx:
                        underlying_fx = {pair_key: sub_fx[pair_key]}

                sub_trades = [
                    t for t in trades
                    if any(d["trade_id"] == t.trade_id for d in group)
                ]

                sub_results: dict[str, pd.DataFrame] = {}

                def _build_sub_report(name, sub_cfg):
                    report_cls = REPORTS.get(name)
                    if report_cls is None:
                        return
                    sub_report = report_cls()
                    sub_results.update(
                        sub_report.build(
                            summary, sub_trades, group,
                            sub_cfg, name, underlying_fx,
                        )
                    )

                sub_names = [
                    ("equity_curve", "equity_curve"),
                    ("trade_summary", "trade_summary"),
                    ("metrics", "metrics"),
                    ("drawdown_table", "drawdown_table"),
                    ("hit_ratio", "hit_ratio"),
                    ("periodic_metrics", "periodic_metrics"),
                ]
                for sub_req, sub_name in sub_names:
                    if build_all or sub_req in include:
                        sub_cfg = include.get(sub_req, {}) if not build_all else {}
                        _build_sub_report(sub_name, sub_cfg)

                for sub_name, sub_df in sub_results.items():
                    key = f"{underlying}_{sub_name}"
                    if is_secondary_local_pass:
                        key = f"{underlying}_{sub_name}_local"
                    results[key] = sub_df

        return results
