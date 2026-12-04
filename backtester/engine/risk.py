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
                # The same refusal the P&L path makes (``engine/pnl.py``): a leg
                # whose instrument has no config is a wiring error, not a leg
                # to skip.  Skipping left the signal with no risk measure and
                # nothing said about why.
                if key not in asset_class_configs:
                    raise ValueError(
                        f"Unknown instrument: asset_class={key[0]!r} "
                        f"instrument={key[1]!r}"
                    )
                cfg = asset_class_configs[key]
                pricer = cfg.pricer
                risk_measures = cfg.risk_measures

                if risk_measures:
                    raw = pricer.risk_measures(
                        leg_state.contract, date, risk_measures
                    )
                    # ``None`` is the sanctioned data-missing signal
                    # (design_notes §3.6, §3.9 step 3): pad with NaN, do not
                    # raise.  A *dict* means the pricer answered, so an empty
                    # or partial dict is a pricer that cannot supply a
                    # requested measure -- that raises.  An ``or {}`` here
                    # would make the two cases indistinguishable.
                    if raw is None:
                        vd = {}
                    else:
                        missing = [m for m in risk_measures if m not in raw]
                        if missing:
                            raise ValueError(
                                f"{type(pricer).__name__} returned no "
                                f"{missing} for "
                                f"{leg_state.contract.ticker.value!r} on "
                                f"{date}"
                            )
                        vd = raw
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
                        {name: val * scale for name, val in vd.items()},
                        prior_len,
                    )
