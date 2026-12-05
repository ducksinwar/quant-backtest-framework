from __future__ import annotations

import pandas as pd

from backtester.analysis.metrics_registry import (
    METRIC_CALCULATORS,
    compute_metrics_row,
    default_metric_names,
    split_metric_label,
)
from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import Int, OneOf, Tokens

_EXCLUDED_METRICS = {"hit_ratio"}


class PeriodicMetricsReport(BaseReport):
    config_schema = {
        "include": Tokens(
            lambda: frozenset(
                f"{metric}_{label}"
                for metric in METRIC_CALCULATORS
                if metric not in _EXCLUDED_METRICS
                for label in ("gross", "net")
            )
        ),
        "timeframe": OneOf({"yearly", "monthly"}),
        # Trading days per year: 252 for equities, 365 for a 24/7 calendar.
        # The bounds keep ``np.sqrt(annualization)`` (Sharpe) and the
        # annualised-return divisor away from zero.
        "annualization": Int(minimum=1, maximum=365),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        rows = dataset.base
        cfg = summary.normalize_config(report_config, "periodic_metrics")
        include = cfg.get("include")
        timeframe = cfg.get("timeframe", "yearly")
        annualization = cfg.get("annualization", 252)

        want_all = include is None

        reportable = tuple(
            name for name in METRIC_CALCULATORS if name not in _EXCLUDED_METRICS
        )
        # Not ``list(reportable)``: ``default_metric_names`` moves the ``_pct``
        # family last, and that order is the sheet's column order.
        default_names = [n for n in default_metric_names() if n in reportable]

        # The names each label computes, in the user's column order -- exactly
        # what ``compute_metrics_row`` receives.  ``labels_needed`` is derived: a
        # non-empty list is the only reason to fetch a label's series.
        if want_all:
            metrics_by_label = {
                pnl_label: list(default_names) for pnl_label in ("gross", "net")
            }
        else:
            parsed = [split_metric_label(item) for item in include]
            metrics_by_label = {
                pnl_label: [
                    base for base, item_label in parsed
                    if item_label == pnl_label and base in reportable
                ]
                for pnl_label in ("gross", "net")
            }
        labels_needed = {
            pnl_label: bool(names) for pnl_label, names in metrics_by_label.items()
        }

        if not summary.trading_days:
            return {}

        td_dates = pd.to_datetime(pd.Index(summary.trading_days), errors="coerce")
        if timeframe == "monthly":
            period_of_day = td_dates.strftime("%Y-%m")
        else:
            period_of_day = td_dates.year.astype(str)

        unique_periods = list(dict.fromkeys(period_of_day))

        daily_cache: dict[str, pd.Series] = {}
        cum_cache: dict[str, pd.Series] = {}
        for pnl_label in ("gross", "net"):
            if labels_needed[pnl_label]:
                daily_cache[pnl_label] = summary.get_daily_series(rows, pnl_label)
                cum_cache[pnl_label] = summary.get_cumulative_series(rows, pnl_label)

        def _metrics_for(pnl_label, daily, cumulative):
            """One labelled metric dict for *pnl_label* over the series given."""
            metrics_row = compute_metrics_row(
                daily=daily,
                cumulative=cumulative,
                totals=summary.get_trade_totals(rows),
                capital=summary.capital,
                names=metrics_by_label[pnl_label],
                annualization=annualization,
                summary=summary,
                label=pnl_label,
            )
            return {
                f"{base_name}_{pnl_label}": value
                for base_name, value in metrics_row.items()
            }

        rows_out = []
        for period in unique_periods:
            period_mask = period_of_day == period
            period_dates_arr = [
                d for d, m in zip(summary.trading_days, period_mask) if m
            ]
            period_idx = pd.Index(period_dates_arr)

            row = {}
            for pnl_label in ("gross", "net"):
                if not labels_needed[pnl_label]:
                    continue

                daily_full = daily_cache.get(pnl_label)
                if daily_full is None or daily_full.empty:
                    continue

                daily_period = daily_full.reindex(period_idx, fill_value=0.0)
                # The period's own cumulative: its last value is the period's
                # sum and it covers the same days as ``daily_period``; a rebase
                # would describe days 2..n and contradict the row.
                cum_period = daily_period.cumsum()
                row.update(_metrics_for(pnl_label, daily_period, cum_period))

            if row:
                rows_out.append((period, row))

        if not rows_out:
            return {}

        total_row = {}
        for pnl_label in ("gross", "net"):
            if not labels_needed[pnl_label]:
                continue
            daily_full = daily_cache.get(pnl_label)
            cum_full = cum_cache.get(pnl_label)
            if daily_full is None or daily_full.empty:
                continue
            total_row.update(_metrics_for(pnl_label, daily_full, cum_full))

        df = pd.DataFrame([r for _, r in rows_out], index=[p for p, _ in rows_out])
        df.loc["total"] = total_row
        return {output_name: df}
