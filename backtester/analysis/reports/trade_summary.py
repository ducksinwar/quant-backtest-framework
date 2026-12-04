from __future__ import annotations

import pandas as pd

from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import Tokens


class TradeSummaryReport(BaseReport):
    config_schema = {
        "include": Tokens({
            "holding_days", "tags", "underlying", "gross_pnl", "cost",
            "net_pnl", "gross_pnl_pct", "cost_pct", "net_pnl_pct",
        }),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        rows = dataset.base
        cfg = summary.normalize_config(report_config, "trade_summary")
        include = cfg.get("include")

        totals = summary.get_trade_totals(rows)

        trade_rows = []
        for trade in trades:
            tt = totals.get(trade.trade_id, {"gross": 0.0, "cost": 0.0, "net": 0.0})
            gross_total = tt["gross"]
            cost_total = tt["cost"]
            net_total = tt["net"]

            trade_structures = [d for d in rows if d["trade_id"] == trade.trade_id]

            row = {}
            row["trade_id"] = trade.trade_id
            row["entry_date"] = trade.entry_date
            row["exit_date"] = trade.exit_date
            if include is None or "holding_days" in include:
                td = summary.trading_days
                if td and trade.entry_date and trade.entry_date in td:
                    end = (
                        trade.exit_date
                        if trade.exit_date and trade.exit_date in td
                        else td[-1]
                    )
                    holding = td.index(end) - td.index(trade.entry_date) + 1
                    row["holding_days"] = holding
                else:
                    row["holding_days"] = 0
            if include is None or "tags" in include:
                row["tags"] = ",".join(trade.tags) if trade.tags else ""
            if include is None or "underlying" in include:
                underlyings = sorted({d["underlying"] for d in trade_structures})
                row["underlying"] = ",".join(underlyings)
            if include is None or "gross_pnl" in include:
                row["gross_pnl"] = gross_total
            if include is None or "cost" in include:
                row["cost"] = cost_total
            if include is None or "net_pnl" in include:
                row["net_pnl"] = net_total
            if summary.capital is not None and summary.capital > 0:
                if include is None or "gross_pnl_pct" in include:
                    row["gross_pnl_pct"] = gross_total / summary.capital * 100
                if include is None or "cost_pct" in include:
                    row["cost_pct"] = cost_total / summary.capital * 100
                if include is None or "net_pnl_pct" in include:
                    row["net_pnl_pct"] = net_total / summary.capital * 100
            trade_rows.append(row)

        if trade_rows:
            return {output_name: pd.DataFrame(trade_rows)}
        return {}
