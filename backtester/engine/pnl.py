"""Mark to market: one P&L increment per leg, per loop day, before the signal."""

from backtester.book.leg_state import append_day


def compute_daily_pnl(active_trades, asset_class_configs, date):
    for trade in active_trades:
        for structure in trade.active_structures:
            for leg_state in structure.legs:
                asset_class = leg_state.contract.asset_class
                instrument = leg_state.contract.instrument
                key = (asset_class, instrument)
                if key not in asset_class_configs:
                    raise ValueError(
                        f"Unknown instrument: asset_class={asset_class!r} "
                        f"instrument={instrument!r}"
                    )
                cfg = asset_class_configs[key]
                pricer = cfg.pricer

                price_today = pricer.price(leg_state.contract, date)
                if price_today is None:
                    leg_state.daily_total_pnl.append(float("nan"))
                else:
                    daily_pnl = (
                        (price_today - leg_state.current_price)
                        * leg_state.contract.multiplier
                        * leg_state.current_size
                    )
                    leg_state.daily_total_pnl.append(daily_pnl)
                    leg_state.current_price = price_today

                if cfg.record_pricing_inputs:
                    today = (
                        pricer.pricing_inputs(leg_state.contract, date) or {}
                    )
                    prior_len = max(0, len(leg_state.daily_total_pnl) - 1)
                    append_day(leg_state.pricing_inputs, today, prior_len)
