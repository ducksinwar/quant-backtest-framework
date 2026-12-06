"""Split out of test_summary.py; class bodies unchanged."""

from types import MappingProxyType
import numpy as np
import pandas as pd
import pytest
from backtester import (
    ClassTicker,
    Contract,
    CostModel,
    EquityCostCalculator,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    LegState,
    METRIC_CALCULATORS,
    Order,
    OrderGroup,
    OrderLeg,
    OrderMapping,
    OrderOutcome,
    OrderSide,
    StrategyStructure,
    Summary,
    Ticker,
    Trade,
    default_metric_names,
)
from backtester.analysis.metrics_registry import (
    _max_drawdown,
    compute_metrics_row,
    split_metric_label,
)
from backtester.analysis.missing_data import apply_missing_masks, missing_masks
from backtester.analysis.reports import DrawdownTableReport
from backtester.analysis.structure_dataset import extract_structure_data
from backtester.pipeline.execution_log import ExecutionGroupLog
from support import (
    _make_trade,
)


class TestStructureDatasetCalendarAlignment:
    """An off-calendar date names the owner that supplied it."""

    def test_an_off_calendar_entry_or_exit_names_its_owner(self):
        trading_days = ["2024-01-02", "2024-01-03", "2024-01-04"]

        entered_late, _ = _make_trade(
            "t1", "2024-01-06", None, "leg_001", [10.0, 5.0],
        )
        with pytest.raises(
            ValueError,
            match=r"structure s_t1 \(trade t1\) entered on 2024-01-06",
        ):
            extract_structure_data([entered_late], {}, trading_days)

        exited_late, _ = _make_trade(
            "t2", "2024-01-02", "2024-01-06", "leg_001", [10.0, 5.0],
        )
        with pytest.raises(
            ValueError,
            match=r"trade t2 exited on 2024-01-06, which is not a trading day",
        ):
            extract_structure_data([exited_late], {}, trading_days)


def _two_leg_trade(entry_date, pnl_a, pnl_b):
    """One structure, two legs, so per-leg alignment can be made to disagree."""
    legs = []
    for index, pnl in enumerate((pnl_a, pnl_b)):
        contract = Contract(
            class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
            asset_class="equity",
        )
        leg = LegState(
            contract=contract, leg_id=f"leg_{index}",
            current_size=1.0, entry_price=1.0, current_price=1.0,
        )
        leg.daily_total_pnl = list(pnl)
        legs.append(leg)
    structure = StrategyStructure(structure_id="s_multi", legs=legs)
    structure.entry_date = entry_date
    trade = Trade(trade_id="t1")
    trade.entry_date = entry_date
    trade.structure_history = [structure]
    return trade, structure


class TestStructureDatasetRefusals:
    """The refusals ``extract_structure_data`` still owns (F05).

    Each test names the structure and the trade: a report input that cannot be
    aligned must say which owner supplied the bad date or length, because the
    traceback otherwise ends inside pandas.
    """

    def test_a_structure_with_no_entry_date_is_named(self):
        trade, _ = _make_trade("t1", "2024-01-02", None, "leg_001", [10.0])
        trade.structure_history[0].entry_date = None

        with pytest.raises(
            ValueError,
            match=r"Structure s_t1 \(trade t1\) is missing entry_date",
        ):
            extract_structure_data([trade], {}, ["2024-01-02", "2024-01-03"])

    def test_pnl_past_the_end_of_the_calendar_is_named(self):
        trade, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [1.0, 2.0, 3.0],
        )

        with pytest.raises(
            ValueError,
            match=(
                r"extends beyond the simulation calendar: entry_idx=0, "
                r"pnl_length=4, len\(trading_days\)=2"
            ),
        ):
            extract_structure_data([trade], {}, ["2024-01-02", "2024-01-03"])

    def test_pnl_past_the_trade_window_is_named(self):
        trade, _ = _make_trade(
            "t1", "2024-01-02", "2024-01-03", "leg_001", [1.0, 2.0],
        )

        with pytest.raises(
            ValueError,
            match=(
                r"exceeds the trade's window: accrues 3 days from 2024-01-02 "
                r"\(ends 2024-01-04\), but trade ends 2024-01-03"
            ),
        ):
            extract_structure_data(
                [trade], {}, ["2024-01-02", "2024-01-03", "2024-01-04"],
            )

    def test_a_structure_with_no_legs_is_named(self):
        structure = StrategyStructure(structure_id="s_empty", legs=[])
        structure.entry_date = "2024-01-02"
        trade = Trade(trade_id="t1")
        trade.entry_date = "2024-01-02"
        trade.structure_history = [structure]

        with pytest.raises(ValueError, match="structure s_empty has no legs"):
            extract_structure_data([trade], {}, ["2024-01-02"])

    def test_leg_pnl_lengths_must_agree(self):
        trade, _ = _two_leg_trade(
            "2024-01-02", [0.0, 1.0], [0.0, 1.0, 2.0],
        )

        with pytest.raises(
            ValueError,
            match=r"leg P&L series lengths differ in structure s_multi",
        ):
            extract_structure_data(
                [trade], {},
                ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"],
            )

    def test_equal_length_legs_are_summed_on_one_index(self):
        # The index guard at 144 needs two legs whose lengths agree but whose
        # indexes do not.  Both indexes come from one (entry_idx, pnl_length)
        # pair, so that cannot happen; this pins what the guard would protect.
        trade, _ = _two_leg_trade(
            "2024-01-02", [0.0, 1.0], [0.0, 2.0],
        )

        rows = extract_structure_data(
            [trade], {}, ["2024-01-02", "2024-01-03"],
        )

        assert rows[0]["gross"].tolist() == [0.0, 3.0]

    def test_a_risk_measure_must_span_the_pnl(self):
        trade, structure = _two_leg_trade(
            "2024-01-02", [0.0, 1.0], [0.0, 1.0],
        )
        structure.legs[0].risk_measures = {"delta": [1.0]}

        with pytest.raises(
            ValueError,
            match=(
                r"risk measure 'delta' has 1 value\(s\) but the structure's "
                r"P&L has 2 day\(s\)"
            ),
        ):
            extract_structure_data([trade], {}, ["2024-01-02", "2024-01-03"])
