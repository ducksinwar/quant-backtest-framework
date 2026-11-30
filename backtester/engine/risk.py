"""Risk measures: the end-of-day greeks each leg carries into the snapshot."""

from backtester.book.leg_state import append_day


def compute_risk_measures(active_trades, asset_class_configs, date):
    for trade in active_trades:
        for structure in trade.active_structures:
            for leg_state in structure.legs:
                key = (
                    leg_state.contract.asset_class,
                    leg_state.contract.instrument,
                )
                cfg = asset_class_configs.get(key)
                if cfg is None:
                    continue
                pricer = cfg.pricer
                risk_measures = cfg.risk_measures

                if risk_measures:
                    vd = pricer.risk_measures(leg_state.contract, date, risk_measures) or {}
                    # Position-level, local currency.  The pricer returns
                    # a per-unit measure -- the same convention price()
                    # uses -- and the engine applies the same multiplier
                    # and size the P&L step does.  current_size is the
                    # post-commit size: this step runs after the day's
                    # trades, so the value is the end-of-day position.
                    scale = (
                        leg_state.contract.multiplier
                        * leg_state.current_size
                    )
                    prior_len = max(0, len(leg_state.daily_total_pnl) - 1)
                    append_day(
                        leg_state.risk_measures,
                        {key: val * scale for key, val in vd.items()},
                        prior_len,
                    )
