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


def _max_drawdown(cumulative) -> float:
    """The deepest decline from a running peak, opening balance included.

    ``cumulative`` starts at the first day's own value, so read alone its
    first observation is also its first running max and the first day's
    move can never be a drawdown.  A drawdown is measured from a peak, and
    the account's opening level is one, so the series is read with a
    leading 0.  That is the difference between "fell from where the period
    started" and "fell from its first close".

    Empty input returns NaN, matching ``Series.min()`` on an empty
    drawdown.  NaN *inside* a non-empty series propagates here, where
    ``Series.min()`` would skip it; unreachable today, because both series
    builders ``fillna(0.0)`` before cumulating.
    """
    values = np.asarray(cumulative, dtype=float)
    if values.size == 0:
        return float("nan")
    values = np.concatenate(([0.0], values))
    return float((values - np.maximum.accumulate(values)).min())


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
        return _max_drawdown(context["cumulative"])


class MaxDrawdownPctCalculator(BaseMetricCalculator):
    def compute(self, summary, label, context, annualization):
        capital = summary.capital
        if capital is None or capital == 0:
            raise ValueError(
                f"MaxDrawdownPctCalculator requires capital to be set; got {capital!r}"
            )
        return _max_drawdown(context["cumulative"]) / capital * 100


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
        mdd = _max_drawdown(context["cumulative"])
        if mdd == 0:
            return 0.0
        return float(context["daily"].mean() * annualization / abs(mdd))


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


def default_metric_names() -> list[str]:
    """The registry's default view: every metric, the ``_pct`` family last.

    A report may hand :func:`compute_metrics_row` any order it likes; this is
    the one it uses when the spec did not ask for a specific order.  It is a
    function rather than module state because the registry is also the natural
    home for "what exists", and both reports need the same answer.
    """
    return sorted(METRIC_CALCULATORS, key=lambda name: name.endswith("_pct"))


def compute_metrics_row(
    daily,
    cumulative,
    totals,
    capital,
    names,
    annualization,
    summary,
    label,
) -> dict[str, float]:
    """One row of metrics, keyed by base metric name, in the order given.

    ``names`` is the caller's resolved column order; this function applies no
    ordering of its own.  Insertion order here *is* column order -- the callers
    read this dict in order and hand a one-row frame to ``pd.DataFrame``.

    Ordering is the only thing delegated.  Capital eligibility is still decided
    here, because every caller would otherwise have to duplicate
    ``CAPITAL_DEPENDENT_METRICS``.

    ``context`` is **read-only for every calculator**: it carries the three
    series a metric may need (``daily`` / ``cumulative`` / ``totals``) and
    nothing else.  No calculator writes a value another one reads, so the order
    of ``names`` cannot change a result -- each computes what it needs from the
    series, including its own drawdown.
    """
    names = list(names)
    unknown = [name for name in names if name not in METRIC_CALCULATORS]
    if unknown:
        raise ValueError(
            f"unknown metric name(s) {unknown!r} requested for the {label!r} row"
        )
    if capital is None or capital == 0:
        names = [
            name for name in names if name not in CAPITAL_DEPENDENT_METRICS
        ]
    context = {"daily": daily, "cumulative": cumulative, "totals": totals}
    results = {}
    for base_name in names:
        results[base_name] = METRIC_CALCULATORS[base_name].compute(
            summary, label, context, annualization
        )
    return results
