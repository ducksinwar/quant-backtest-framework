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


class TestSplitMetricLabel:
    def test_the_label_is_the_last_underscore_segment(self):
        assert split_metric_label("sharpe_gross") == ("sharpe", "gross")
        assert split_metric_label("max_drawdown_pct_gross") == (
            "max_drawdown_pct", "gross",
        )

    def test_an_unlabelled_name_has_no_label(self):
        assert split_metric_label("sharpe") == ("sharpe", None)
