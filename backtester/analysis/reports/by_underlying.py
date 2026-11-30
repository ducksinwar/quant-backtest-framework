from __future__ import annotations

from collections import defaultdict

import pandas as pd

from backtester.analysis.reports._base import BaseReport
from backtester.analysis.structure_dataset import StructureDataset


class ByUnderlyingReport(BaseReport):
    requires_local_currency = True

    def build(self, summary, trades, dataset, report_config, output_name,
              fx_series):
        # Deferred on purpose: a module-level import would re-enter the package
        # while __init__ is still importing this module.
        from backtester.analysis.reports import REPORTS

        cfg = summary.normalize_config(report_config)
        include = cfg.get("include") or {}
        currency = cfg.get("currency", "base")

        # The one report that reads both views.  The dataset already carries
        # both lists, filtered to this report's trades, so the base side is no
        # longer re-derived from the Summary's copy.
        if currency == "local":
            views = [("local", None, dataset.local)]
        elif currency == "both":
            views = [
                ("base", fx_series, dataset.base),
                ("local", None, dataset.local),
            ]
        else:  # "base" (default)
            views = [("base", fx_series, dataset.base)]

        build_all = not bool(include)

        results: dict[str, pd.DataFrame] = {}

        for view, sub_fx, rows in views:
            by_underlying: dict[str, list[dict]] = defaultdict(list)
            for d in rows:
                by_underlying[d["underlying"]].append(d)

            # Only the second pass of a `both` run is a *local pass*: it is the
            # one that meets each underlying twice, so it is the one that needs
            # the base-currency skip and the `_local` output suffix.
            is_local_pass = view == "local" and currency == "both"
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
                if is_local_pass and (
                    spans_currencies
                    or group[0]["currency"] == summary.base_currency
                ):
                    continue

                underlying_fx = None
                if (
                    not is_local_pass
                    and sub_fx is not None
                    and not spans_currencies
                ):
                    pair_key = (
                        f"fx_{group[0]['currency']}{summary.base_currency}"
                    )
                    if pair_key in sub_fx:
                        underlying_fx = {pair_key: sub_fx[pair_key]}

                sub_trades = [
                    t for t in trades
                    if any(d["trade_id"] == t.trade_id for d in group)
                ]

                sub_results: dict[str, pd.DataFrame] = {}

                # Both fields are the same rows here: a sub-report is scoped to
                # one underlying in one view, so there is no converted copy to
                # carry.  `.base` is therefore not a currency claim.
                sub_dataset = StructureDataset(
                    local=group, base=group,
                )

                def _build_sub_report(name, sub_cfg):
                    report_cls = REPORTS.get(name)
                    if report_cls is None:
                        return
                    sub_report = report_cls()
                    sub_results.update(
                        sub_report.build(
                            summary, sub_trades, sub_dataset,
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
                    if is_local_pass:
                        key = f"{underlying}_{sub_name}_local"
                    results[key] = sub_df

        return results
