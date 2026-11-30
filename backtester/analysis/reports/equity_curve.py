from __future__ import annotations

import pandas as pd

from backtester.analysis.reports._base import BaseReport


class EquityCurveReport(BaseReport):
    def build(self, summary, trades, dataset, report_config, output_name,
              fx_series):
        rows = dataset.base
        cfg = summary.normalize_config(report_config)
        include = cfg.get("include")

        cols = {}
        if include is None or "gross" in include:
            cols["gross"] = summary.get_cumulative_series(rows, "gross")
        if include is None or "cost" in include:
            cols["cost"] = summary.get_cumulative_series(rows, "cost")
        if include is None or "net" in include:
            cols["net"] = summary.get_cumulative_series(rows, "net")

        if fx_series:
            # After per-ticker filtering in ByUnderlyingReport, fx_series
            # contains exactly one pair for this underlying's currency.
            for pair_key, factor in fx_series.items():
                cols[pair_key] = factor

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
