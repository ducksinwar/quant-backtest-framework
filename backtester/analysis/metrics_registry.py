"""Metric calculators, the registry they populate, and row dispatch.

A calculator is a pure function of (summary, label, context, annualization)
that returns one scalar; it must not write to ``context``, because the same
mapping is handed to every calculator in a row.

``split_metric_label`` parses the report-config vocabulary
``"<metric>_<label>"`` -- e.g. ``"sharpe_gross"`` -- which is the string form
of the ``include`` list in a metrics report config.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from backtester.analysis.summary import Summary

CAPITAL_DEPENDENT_METRICS = {"annualized_return", "return_pct", "max_drawdown_pct"}


def split_metric_label(item: str) -> tuple[str, str | None]:
    """`'sharpe_gross'` -> `('sharpe', 'gross')`; an unlabelled name -> `(item, None)`.

    The label convention is ``<metric>_<label>``, where the label names the
    P&L series the metric was computed on (``gross`` / ``net``).  Splitting on
    the *last* underscore is what makes ``max_drawdown_pct_gross`` resolve to
    ``('max_drawdown_pct', 'gross')`` instead of swallowing ``_pct`` as a
    label.  Suffix *validation* stays with the caller: a name the caller does
    not recognise is simply not wanted there.
    """
    base, sep, suffix = item.rpartition("_")
    if not sep:
        return item, None
    return base, suffix


class BaseMetricCalculator(ABC):
    @abstractmethod
    def compute(
        self,
        summary: Summary,
        label: str,
        context: dict,
        annualization: int,
    ) -> float:
        ...


class ReturnCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        return float(context["daily"].sum())


class ReturnPctCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        capital = summary.capital
        if capital is None or capital == 0:
            raise ValueError(
                f"ReturnPctCalculator requires capital to be set; got {capital!r}"
            )
        return float(context["daily"].sum()) / capital * 100


class SharpeCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        daily = context["daily"]
        ann_vol = daily.std() * np.sqrt(annualization)
        if ann_vol == 0:
            return 0.0
        return float(daily.mean() * annualization / ann_vol)


class MaxDrawdownCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        cumulative = context["cumulative"]
        running_max = cumulative.cummax()
        drawdown = cumulative - running_max
        return float(drawdown.min())


class MaxDrawdownPctCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        capital = summary.capital
        if capital is None or capital == 0:
            raise ValueError(
                f"MaxDrawdownPctCalculator requires capital to be set; got {capital!r}"
            )
        cumulative = context["cumulative"]
        running_max = cumulative.cummax()
        drawdown = cumulative - running_max
        mdd = float(drawdown.min())
        return mdd / capital * 100


class AnnualizedReturnCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        capital = summary.capital
        if capital is None or capital == 0:
            raise ValueError(
                f"AnnualizedReturnCalculator requires capital to be set; got {capital!r}"
            )
        daily = context["daily"]
        return float(daily.mean() * annualization / capital * 100)


class CalmarCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        daily = context["daily"]
        cumulative = context["cumulative"]
        running_max = cumulative.cummax()
        drawdown = cumulative - running_max
        mdd = float(drawdown.min())
        if mdd == 0:
            return 0.0
        return float(daily.mean() * annualization / abs(mdd))


class HitRatioCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        totals = context["totals"]
        tlist = list(totals.values())
        if not tlist:
            return 0.0
        return sum(1 for t in tlist if t[label] > 0) / len(tlist)


METRIC_CALCULATORS: dict[str, BaseMetricCalculator] = {
    "return": ReturnCalculator(),
    "return_pct": ReturnPctCalculator(),
    "sharpe": SharpeCalculator(),
    "max_drawdown": MaxDrawdownCalculator(),
    "max_drawdown_pct": MaxDrawdownPctCalculator(),
    "annualized_return": AnnualizedReturnCalculator(),
    "calmar": CalmarCalculator(),
    "hit_ratio": HitRatioCalculator(),
}


def compute_metrics_row(
    daily,
    cumulative,
    totals,
    capital,
    include,
    annualization,
    summary,
    label,
) -> dict[str, float]:
    """One row of metrics, keyed by base metric name (no P&L label).

    ``context`` is **read-only for every calculator**: it carries the three
    series a metric may need (``daily`` / ``cumulative`` / ``totals``) and
    nothing else.  No calculator writes a value another one reads, so the order
    of ``include`` cannot change a result -- each computes what it needs from
    the series, including its own drawdown.
    """
    if include is None:
        names = [n for n in METRIC_CALCULATORS]
    else:
        names = list(include)
    if capital is None or capital == 0:
        names = [n for n in names if n not in CAPITAL_DEPENDENT_METRICS]
    # Presentation order, not a dependency order: the ``_pct`` family sorts
    # after its un-scaled twin so a report's columns read ``max_drawdown`` then
    # ``max_drawdown_pct``.  Insertion order here *is* column order -- the
    # callers build ``metrics[f"{base_name}_{label}"]`` from this dict in order
    # and hand a one-row frame to ``pd.DataFrame`` -- so the sort stays.
    names = sorted(names, key=lambda m: m.endswith("_pct"))
    context = {"daily": daily, "cumulative": cumulative, "totals": totals}
    results = {}
    for base_name in names:
        calc = METRIC_CALCULATORS.get(base_name)
        if calc is not None:
            results[base_name] = calc.compute(summary, label, context, annualization)
    return results
