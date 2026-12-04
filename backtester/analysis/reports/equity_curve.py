from __future__ import annotations

import pandas as pd

from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import Tokens


class EquityCurveReport(BaseReport):
    config_schema = {
        "include": Tokens({
            "gross", "cost", "net", "gross_pct", "cost_pct", "net_pct",
        }),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        rows = dataset.base
        cfg = summary.normalize_config(report_config, "equity_curve")
        include = cfg.get("include")

        cols = {}
        if include is None or "gross" in include:
            cols["gross"] = summary.get_cumulative_series(rows, "gross")
        if include is None or "cost" in include:
            cols["cost"] = summary.get_cumulative_series(rows, "cost")
        if include is None or "net" in include:
            cols["net"] = summary.get_cumulative_series(rows, "net")

        if dataset.fx is not None:
            cols[dataset.fx.pair_key] = dataset.fx.factor

        if summary.capital is not None and summary.capital > 0:
            if include is None or "gross_pct" in include:
                cols["gross_pct"] = (
                    summary.get_cumulative_series(rows, "gross")
                    / summary.capital * 100
                )
            if include is None or "cost_pct" in include:
                cols["cost_pct"] = (
                    summary.get_cumulative_series(rows, "cost")
                    / summary.capital * 100
                )
            if include is None or "net_pct" in include:
                cols["net_pct"] = (
                    summary.get_cumulative_series(rows, "net")
                    / summary.capital * 100
                )

        df = pd.DataFrame(cols)
        if df.empty:
            return {}
        return {output_name: df}
