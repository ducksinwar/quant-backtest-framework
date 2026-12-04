"""The report registry: report name -> report class.

The registry lives outside the package's public surface so the façade
``__init__`` has one stable place to re-export from, and adding a report needs
no edit there.  It does not remove the import cycle: importing this module still
executes ``backtester.analysis.reports.__init__`` first, so a module inside the package
that needs the mapping (``by_underlying``) must import it *inside* the method
that uses it, because the package is still initialising when that module is
imported.
"""

from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports.equity_curve import EquityCurveReport
from backtester.analysis.reports.trade_summary import TradeSummaryReport
from backtester.analysis.reports.metrics import MetricsReport
from backtester.analysis.reports.periodic_metrics import PeriodicMetricsReport
from backtester.analysis.reports.hit_ratio import HitRatioReport
from backtester.analysis.reports.drawdown_table import DrawdownTableReport
from backtester.analysis.reports.by_underlying import ByUnderlyingReport

#: Report name -> class.  **Dict order is the per-underlying sheet order** for
#: every report except ``by_underlying`` itself, which derives its fan-out from
#: this mapping: inserting a report mid-literal moves the sheets below it in
#: every underlying's block.  Sorting the names instead would decouple the two
#: at the cost of a reading order nobody asked for.
REPORTS: dict[str, type[BaseReport]] = {
    "equity_curve": EquityCurveReport,
    "trade_summary": TradeSummaryReport,
    "metrics": MetricsReport,
    "periodic_metrics": PeriodicMetricsReport,
    "hit_ratio": HitRatioReport,
    "drawdown_table": DrawdownTableReport,
    "by_underlying": ByUnderlyingReport,
}

__all__ = ["BaseReport", "REPORTS", *(cls.__name__ for cls in REPORTS.values())]
