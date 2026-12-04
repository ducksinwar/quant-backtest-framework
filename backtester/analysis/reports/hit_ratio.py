from __future__ import annotations

import pandas as pd

from backtester.analysis.reports._base import BaseReport
from backtester.analysis.reports._schema import OneOf, Tokens


class HitRatioReport(BaseReport):
    config_schema = {
        "include": Tokens({"gross", "net", "total_trades"}),
        "timeframe": OneOf({"yearly", "monthly"}),
    }

    def build(self, summary, trades, dataset, report_config, output_name):
        rows = dataset.base
        cfg = summary.normalize_config(report_config, "hit_ratio")
        timeframe = cfg.get("timeframe", "yearly")
        include = cfg.get("include")

        totals = summary.get_trade_totals(rows)
        if not totals:
            return {}

        seen: set[str] = set()
        trade_rows = []
        for d in rows:
            tid = d["trade_id"]
            if tid in seen:
                continue
            seen.add(tid)
            trade_rows.append({
                "trade_id": tid,
                "entry_date": d["trade_entry_date"] or "",
                "gross_total": totals[tid]["gross"],
                "net_total": totals[tid]["net"],
            })

        tdf = pd.DataFrame(trade_rows)
        if tdf.empty:
            return {}

        want_all = include is None

        # A bad ``entry_date`` is a data error, not a reason to emit a
        # bucket-less single row: name the trades whose date did not parse.
        dates = pd.to_datetime(tdf["entry_date"], errors="coerce")
        unparsed = dates.isna()
        if unparsed.any():
            bad_ids = tdf.loc[unparsed, "trade_id"].tolist()
            raise ValueError(
                f"hit_ratio cannot parse entry_date for trade(s) {bad_ids}; "
                f"the dates were {tdf.loc[unparsed, 'entry_date'].tolist()}"
            )
        if timeframe == "monthly":
            tdf["group"] = dates.dt.strftime("%Y-%m")
        else:
            tdf["group"] = dates.dt.year.astype(str)

        cols = {}
        if want_all or "gross" in include:
            cols["hit_ratio_gross"] = (
                tdf.groupby("group")["gross_total"].apply(lambda x: (x > 0).sum() / len(x))
            )
        if want_all or "net" in include:
            cols["hit_ratio_net"] = (
                tdf.groupby("group")["net_total"].apply(lambda x: (x > 0).sum() / len(x))
            )
        if want_all or "total_trades" in include:
            cols["total_trades"] = tdf.groupby("group").size()

        df = pd.DataFrame(cols)

        total_row = {}
        n = len(tdf)
        if want_all or "gross" in include:
            total_row["hit_ratio_gross"] = (tdf["gross_total"] > 0).mean()
        if want_all or "net" in include:
            total_row["hit_ratio_net"] = (tdf["net_total"] > 0).mean()
        if want_all or "total_trades" in include:
            total_row["total_trades"] = n

        df.loc["total"] = total_row

        if df.empty:
            return {}
        return {output_name: df}
