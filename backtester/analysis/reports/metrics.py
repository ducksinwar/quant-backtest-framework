from __future__ import annotations

import pandas as pd

from backtester.analysis.metrics_registry import (
    METRIC_CALCULATORS,
    compute_metrics_row,
    split_metric_label,
)
from backtester.analysis.reports._base import BaseReport


class MetricsReport(BaseReport):
    def build(self, summary, trades, dataset, report_config, output_name,
              fx_series):
        rows = dataset.base
        cfg = summary.normalize_config(report_config)
        include = cfg.get("include")
        annualization = cfg.get("annualization", 252)
        if isinstance(annualization, bool):
            annualization = 252

        want_all = include is None
        has_capital = summary.capital is not None and summary.capital > 0

        metrics = {}
        for label in ("gross", "net"):
            if want_all:
                label_include = None
            else:
                wanted = [split_metric_label(item) for item in (include or [])]
                label_include = {
                    base_name for base_name, item_label in wanted
                    if item_label == label and base_name in METRIC_CALCULATORS
                }
                if not label_include:
                    continue

            daily = summary.get_daily_series(rows, label)
            cumulative = summary.get_cumulative_series(rows, label)
            totals = summary.get_trade_totals(rows)

            row = compute_metrics_row(
                daily,
                cumulative,
                totals,
                summary.capital,
                label_include,
                annualization,
                summary,
                label,
            )
            for base_name, value in row.items():
                metrics[f"{base_name}_{label}"] = value
        if has_capital and (want_all or "capital" in (include or [])):
            metrics["capital"] = summary.capital
        if metrics:
            return {output_name: pd.DataFrame([metrics])}
        return {}
