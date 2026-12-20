from __future__ import annotations

from collections import defaultdict

import pandas as pd

from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import OneOf, SubReports
from backtester.analysis.structure_dataset import FxFactor, StructureDataset


class ByUnderlyingReport(BaseReport):
    config_schema = {
        "include": SubReports(),
        "currency": OneOf({"base", "local", "both"}),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        # Deferred on purpose: a module-level import would re-enter the package
        # while __init__ is still importing this module -- ``_registry``
        # imports this module before it defines ``REPORTS``, so a module-level
        # ``from ..._registry import REPORTS`` here raises ImportError on a
        # partially initialized module.
        from backtester.analysis.reports import REPORTS

        # Registry order is the emission order: one underlying's sheets are
        # built in registration order, so a report inserted mid-literal moves
        # the sheets below it in every block.  Derived rather than listed so
        # that registration is the only act needed to join the fan-out.
        sub_reports = tuple(name for name in REPORTS if name != "by_underlying")

        cfg = summary.normalize_config(report_config, "by_underlying")
        include = cfg.get("include")          # None or a dict
        currency = cfg.get("currency", "base")

        # The one report that reads both views.  The dataset already carries
        # both lists, filtered to this report's trades, so the base side is no
        # longer re-derived from the Summary's copy.
        if currency == "local":
            views = [("local", dataset.local)]
        elif currency == "both":
            views = [("base", dataset.base), ("local", dataset.local)]
        else:  # "base" (default)
            views = [("base", dataset.base)]

        build_all = include is None

        results: dict[str, pd.DataFrame] = {}

        for view, rows in views:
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

                sub_fx = None
                if view == "base" and not spans_currencies:
                    pair_key = (
                        f"fx_{group[0]['currency']}{summary.base_currency}"
                    )
                    factor = summary.fx_factors.get(pair_key)
                    if factor is not None:
                        sub_fx = FxFactor(pair_key, factor)

                sub_trades = [
                    t for t in trades
                    if any(d["trade_id"] == t.trade_id for d in group)
                ]

                sub_results: dict[str, pd.DataFrame] = {}

                # Both fields hold the same structure dicts here: a sub-report
                # is scoped to one underlying in one view, so there is no
                # converted copy to carry.  `.base` is therefore not a
                # currency claim.
                sub_dataset = StructureDataset(
                    local=group, base=group, fx=sub_fx,
                )

                def _build_sub_report(name, sub_cfg):
                    sub_report = REPORTS[name]()
                    sub_results.update(
                        sub_report.build(
                            summary, sub_trades, sub_dataset,
                            sub_cfg, name,
                        )
                    )

                for sub_name in sub_reports:
                    if build_all or sub_name in include:
                        sub_cfg = include.get(sub_name, {}) if not build_all else {}
                        _build_sub_report(sub_name, sub_cfg)

                for sub_name, sub_df in sub_results.items():
                    key = f"{underlying}_{sub_name}"
                    if is_local_pass:
                        key = f"{underlying}_{sub_name}_local"
                    results[key] = sub_df

        return results
