from __future__ import annotations

import pandas as pd

from backtester.analysis.metrics_registry import (
    METRIC_CALCULATORS,
    compute_metrics_row,
    default_metric_names,
    split_metric_label,
)
from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import Int, Tokens


class MetricsReport(BaseReport):
    config_schema = {
        "include": Tokens(
            lambda: frozenset(
                f"{metric}_{label}"
                for metric in METRIC_CALCULATORS
                for label in ("gross", "net")
            ) | {"capital"}
        ),
        # Trading days per year: 252 for equities, 365 for a 24/7 calendar.
        # The bounds keep ``np.sqrt(annualization)`` (Sharpe) and the
        # annualised-return divisor away from zero.
        "annualization": Int(minimum=1, maximum=365),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        rows = dataset.base
        cfg = summary.normalize_config(report_config, "metrics")
        include = cfg.get("include")
        annualization = cfg.get("annualization", 252)

        want_all = include is None
        has_capital = summary.capital is not None and summary.capital > 0

        metrics = {}
        for label in ("gross", "net"):
            if want_all:
                names = default_metric_names()
            else:
                wanted = [split_metric_label(item) for item in (include or [])]
                # A list, not a set: with an explicit ``include`` the user's
                # order is the column order, so it must survive the hand-off.
                names = [
                    base_name for base_name, item_label in wanted
                    if item_label == label and base_name in METRIC_CALCULATORS
                ]
                if not names:
                    continue

            daily = summary.get_daily_series(rows, label)
            cumulative = summary.get_cumulative_series(rows, label)
            totals = summary.get_trade_totals(rows)

            row = compute_metrics_row(
                daily, cumulative, totals, summary.capital,
                names, annualization, summary, label,
            )
            for base_name, value in row.items():
                metrics[f"{base_name}_{label}"] = value
        if has_capital and (want_all or "capital" in (include or [])):
            metrics["capital"] = summary.capital
        if metrics:
            return {output_name: pd.DataFrame([metrics])}
        return {}
