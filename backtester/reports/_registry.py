"""The report registry: report name -> report class.

The registry lives outside the package's public surface so the façade
``__init__`` has one stable place to re-export from, and adding a report needs
no edit there.  It does not remove the import cycle: importing this module still
executes ``backtester.reports.__init__`` first, so a module inside the package
that needs the mapping (``by_underlying``) must import it *inside* the method
that uses it, because the package is still initialising when that module is
imported.
"""

from backtester.reports._base import BaseReport
from backtester.reports.equity_curve import EquityCurveReport
from backtester.reports.trade_summary import TradeSummaryReport
from backtester.reports.metrics import MetricsReport
from backtester.reports.periodic_metrics import PeriodicMetricsReport
from backtester.reports.hit_ratio import HitRatioReport
from backtester.reports.drawdown_table import DrawdownTableReport
from backtester.reports.by_underlying import ByUnderlyingReport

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
