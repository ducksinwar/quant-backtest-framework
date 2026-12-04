from __future__ import annotations

import pandas as pd

from backtester.analysis.metrics_registry import (
    METRIC_CALCULATORS,
    compute_metrics_row,
    default_metric_names,
    split_metric_label,
)
from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import OneOf, Tokens, Unchecked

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
        "annualization": Unchecked(),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        rows = dataset.base
        cfg = summary.normalize_config(report_config, "periodic_metrics")
        include = cfg.get("include")
        timeframe = cfg.get("timeframe", "yearly")
        annualization = cfg.get("annualization", 252)
        if isinstance(annualization, bool):
            annualization = 252

        want_all = include is None

        _eligible = tuple(n for n in METRIC_CALCULATORS if n not in _EXCLUDED_METRICS)

        # A requested metric this report cannot compute must fail loud.  Left
        # alone it is dropped silently -- ``want[key]`` stays ``False`` and the
        # report comes back without the column the config asked for.  Only a
        # registry metric that ``_EXCLUDED_METRICS`` removes is refused here:
        # capital-dependent metrics are filtered later, per row, inside
        # ``compute_metrics_row``, so ``return_pct`` and ``max_drawdown_pct``
        # stay legitimate requests.
        for item in (include or []):
            base_name, _ = split_metric_label(item)
            # An unlabelled metric name splits into two words ("hit" /
            # "ratio"), so the raw item is checked as well: both forms of the
            # request have to fail loud.
            metric = base_name if base_name in METRIC_CALCULATORS else item
            if metric in METRIC_CALCULATORS and metric not in _eligible:
                raise ValueError(
                    f"periodic_metrics cannot report {metric!r} "
                    f"(requested as {item!r}): it is excluded from periodic "
                    f"reporting"
                )

        want: dict[str, bool] = {}
        needs: dict[str, bool] = {}
        for label in ("gross", "net"):
            for base_name in _eligible:
                key = f"{base_name}_{label}"
                want[key] = want_all or key in (include or [])
            needs[label] = any(
                want.get(f"{base_name}_{label}", False)
                for base_name in _eligible
            )

        for label in ("gross", "net"):
            if want_all:
                want[f"{label}_label_include"] = [
                    name for name in default_metric_names() if name in _eligible
                ]
            else:
                wanted = [split_metric_label(item) for item in (include or [])]
                # A list, not a set: an explicit ``include`` carries the
                # user's column order through to ``compute_metrics_row``.
                li = [
                    base_name for base_name, item_label in wanted
                    if item_label == label and base_name in _eligible
                ]
                want[f"{label}_label_include"] = li

        if not summary.trading_days:
            return {}

        td_dates = pd.to_datetime(pd.Index(summary.trading_days), errors="coerce")
        if timeframe == "monthly":
            labels = td_dates.strftime("%Y-%m")
        else:
            labels = td_dates.year.astype(str)

        unique_periods = list(dict.fromkeys(labels))

        daily_cache: dict[str, pd.Series] = {}
        cum_cache: dict[str, pd.Series] = {}
        for label in ("gross", "net"):
            if needs[label]:
                daily_cache[label] = summary.get_daily_series(rows, label)
                cum_cache[label] = summary.get_cumulative_series(rows, label)

        rows_out = []
        for period in unique_periods:
            period_mask = labels == period
            period_dates_arr = [
                d for d, m in zip(summary.trading_days, period_mask) if m
            ]
            period_idx = pd.Index(period_dates_arr)

            row = {}
            for label in ("gross", "net"):
                if not needs[label]:
                    continue

                daily_full = daily_cache.get(label)
                if daily_full is None or daily_full.empty:
                    continue

                daily_period = daily_full.reindex(period_idx, fill_value=0.0)
                # The period's own cumulative: the value at date *i* is the sum
                # of the period's P&L through *i*, so the last value equals
                # ``daily_period.sum()``.  The old rebase on ``cum_full`` (the
                # run-level curve) subtracted the *close of the first day*, so
                # the curve described days 2..n while ``daily`` described 1..n:
                # the row contradicted itself by exactly the first day's P&L.
                # No calculator observed that -- each reads ``daily`` or a
                # difference against the curve's own running max, and both are
                # invariant under a constant shift -- so this is a coherence
                # fix, not a number that moves.  A metric reading the curve's
                # level (ending equity) would have been wrong.
                cum_period = daily_period.cumsum()
                totals = summary.get_trade_totals(rows)

                label_include = want.get(f"{label}_label_include")
                metrics_row = compute_metrics_row(
                    daily_period, cum_period, totals, summary.capital,
                    label_include, annualization, summary, label,
                )
                for base_name, value in metrics_row.items():
                    row[f"{base_name}_{label}"] = value

            if row:
                rows_out.append((period, row))

        if not rows_out:
            return {}

        total_row = {}
        for label in ("gross", "net"):
            if not needs[label]:
                continue
            daily_full = daily_cache.get(label)
            cum_full = cum_cache.get(label)
            if daily_full is None or daily_full.empty:
                continue
            totals = summary.get_trade_totals(rows)
            label_include = want.get(f"{label}_label_include")
            metrics_row = compute_metrics_row(
                daily_full, cum_full, totals, summary.capital,
                label_include, annualization, summary, label,
            )
            for base_name, value in metrics_row.items():
                total_row[f"{base_name}_{label}"] = value

        df = pd.DataFrame([r for _, r in rows_out], index=[p for p, _ in rows_out])
        df.loc["total"] = total_row
        return {output_name: df}
