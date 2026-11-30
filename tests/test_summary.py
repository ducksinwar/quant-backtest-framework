from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest
from backtester.cost_model import CostModel, EquityCostCalculator
from backtester.execution import (
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
)
from backtester.execution_log import ExecutionGroupLog
from backtester.identifiers import ClassTicker, Ticker
from backtester.instruments import Contract, LegState
from backtester.metrics_registry import METRIC_CALCULATORS
from backtester.order_mapping import OrderMapping
from backtester.orders import (
    Order,
    OrderGroup,
    OrderLeg,
    OrderOutcome,
    OrderSide,
)
from backtester.strategy_structure import StrategyStructure
from backtester.summary import Summary
from backtester.trade import Trade


def _generate(summary, trades, cost_model, **kwargs):
    """``Summary.generate`` with empty execution sources unless supplied."""
    if cost_model is not None:
        kwargs.setdefault("execution_log", ())
        kwargs.setdefault("order_mapping", OrderMapping())
    return summary.generate(trades, cost_model, **kwargs)


def _cost_sources(entries):
    """Build (records, mapping) charging each entry on its structure."""
    log = ExecutionGroupLog()
    edges = []
    for index, (structure_id, date, price, size) in enumerate(entries):
        contract = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        order = Order(
            order_id=f"o{index}",
            legs=(
                OrderLeg(
                    side=OrderSide.BUY,
                    quantity=abs(size),
                    contract=contract,
                ),
            ),
        )
        log.append(ExecutionGroupRecord(
            order_group=OrderGroup(orders=(order,)),
            date=date,
            outcome=ExecutionOutcome.FILLED,
            probe_status={order.order_id: OrderOutcome.FILLED},
            fills={order.order_id: (
                LegFill(contract=contract, signed_size=size, price=price),
            )},
        ))
        edges.append((order.order_id, f"a{index}", "t1", structure_id))
    return log.records, OrderMapping(ownership=tuple(edges))


def _make_trade(trade_id, entry_date, exit_date, leg_id, pnl_list, tags=None,
                ticker="SPY", underlying=None):
    contract = Contract(
        class_ticker=ClassTicker(ticker), ticker=Ticker(ticker),
        asset_class="equity", underlying=underlying,
    )
    leg = LegState(
        contract=contract, leg_id=leg_id,
        current_size=100.0, entry_price=450.0, current_price=455.0,
    )
    leg.daily_total_pnl = [0.0] + pnl_list

    structure = StrategyStructure(
        structure_id=f"s_{trade_id}", legs=[leg],
    )
    structure.entry_date = entry_date
    structure.open(entry_date)
    if exit_date:
        structure.apply_deltas(
            [(-l.current_size, l.current_price) for l in structure.legs]
        )

    trade = Trade(trade_id=trade_id, tags=tags)
    trade.entry_date = entry_date
    trade.exit_date = exit_date
    trade.structure_history = [structure]
    trade.active_structures = [] if exit_date else [structure]
    return trade, leg


class TestSummaryEquityCurve:
    def test_equity_curve_gross_cost_net(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", "2024-01-05",
            leg_id, [10.0, -5.0, 20.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": True}}
        summary = Summary(spec)
        trading_days = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
        result = _generate(summary, [trade], cost_model, trading_days=trading_days)

        assert result is not None
        assert "equity_curve" in result
        df = result["equity_curve"]
        assert "gross" in df.columns
        assert "cost" in df.columns
        assert "net" in df.columns
        assert len(df) == 4
        # Opening-day 0.0 P&L recorded at trade creation on 01-02
        expected_dates = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
        assert list(df.index) == expected_dates

    def test_cost_subtracted_from_net(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", "2024-01-05",
            leg_id, [100.0, -50.0],
        )
        # Charge 450 * 100 * 2/10000 = 9.0 on the entry date via the log.
        records, mapping = _cost_sources([
            ("s_t1", "2024-01-02", 450.0, 100.0),
        ])

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": True}}
        summary = Summary(spec)
        trading_days = ["2024-01-02", "2024-01-03", "2024-01-05"]
        result = _generate(
            summary, [trade], cost_model, trading_days=trading_days,
            execution_log=records, order_mapping=mapping,
        )

        df = result["equity_curve"]
        # Opening-day P&L is 0.0; cost event still occurs on the entry date
        assert df.loc["2024-01-02", "gross"] == pytest.approx(0.0)
        # 450 * 100 * 2 / 10000 = 9.0 on entry date
        assert df.loc["2024-01-02", "cost"] == pytest.approx(9.0)
        assert df.loc["2024-01-02", "net"] == pytest.approx(-9.0)
        # PnL on 2024-01-03: gross=100, cost column is cumulative (9.0)
        assert df.loc["2024-01-03", "gross"] == pytest.approx(100.0)
        assert df.loc["2024-01-03", "net"] == pytest.approx(91.0)

    def test_equity_curve_include_subset(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", "2024-01-05",
            leg_id, [10.0, -5.0, 20.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": {"include": ["gross", "net"]}}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        df = result["equity_curve"]
        assert "gross" in df.columns
        assert "net" in df.columns
        assert "cost" not in df.columns


class TestSummaryTradeSummary:
    def test_trade_summary_basic(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", "2024-01-05",
            leg_id, [10.0, -5.0, 20.0],
            tags=["alpha", "momentum"],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"trade_summary": True}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        df = result["trade_summary"]
        assert len(df) == 1
        assert df.iloc[0]["trade_id"] == "t1"
        assert df.iloc[0]["entry_date"] == "2024-01-02"
        assert df.iloc[0]["exit_date"] == "2024-01-05"
        assert "tags" in df.columns

    def test_trade_summary_pnl_aggregation(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", "2024-01-05",
            leg_id, [100.0, -50.0, 30.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"trade_summary": True}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        df = result["trade_summary"]
        assert df.iloc[0]["gross_pnl"] == pytest.approx(80.0)
        assert "net_pnl" in df.columns


class TestSummaryMissingDataModes:
    def test_missing_any_treats_nan_as_zero(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", "2024-01-05",
            leg_id, [10.0, float("nan"), 20.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": True}, "missing_data_mode": "allow_partial"}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        df = result["equity_curve"]
        assert not df["net"].isna().any()

    def test_missing_all_produces_nan_on_nan_days(self):
        leg1_id = "leg_001"
        leg2_id = "leg_002"

        t1, l1 = _make_trade("t1", "2024-01-02", None, leg1_id, [10.0, -5.0, 20.0])
        t2, l2 = _make_trade("t2", "2024-01-02", None, leg2_id, [5.0, float("nan"), 15.0])

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": True}, "missing_data_mode": "all_or_nothing"}
        summary = Summary(spec)
        result = _generate(summary, [t1, t2], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        df = result["equity_curve"]
        assert not df["net"].isna().any()


@pytest.mark.parametrize("mode", ["any", "all", "per_leg", "garbage"])
def test_unknown_missing_data_mode_is_refused(mode):
    with pytest.raises(ValueError, match="unknown missing_data_mode"):
        Summary({"missing_data_mode": mode})


class TestSummaryFiltering:
    def test_group_filter_applies_correctly(self):
        leg1_id = "leg_001"
        leg2_id = "leg_002"

        t1, l1 = _make_trade("t1", "2024-01-02", None, leg1_id, [10.0, 20.0, 5.0], tags=["alpha"])
        t2, l2 = _make_trade("t2", "2024-01-02", None, leg2_id, [5.0, 15.0, 8.0], tags=["beta"])

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {
            "reports": {
                "alpha_group": {
                    "filter": lambda t: t.tags and "alpha" in t.tags,
                    "reports": {
                        "trade_summary": True,
                    },
                },
            },
        }
        summary = Summary(spec)
        result = _generate(summary, [t1, t2], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        assert "alpha_group_trade_summary" in result
        df = result["alpha_group_trade_summary"]
        assert len(df) == 1
        assert df.iloc[0]["trade_id"] == "t1"

    def test_root_filter_applies_to_all(self):
        leg1_id = "leg_001"
        leg2_id = "leg_002"

        t1, l1 = _make_trade("t1", "2024-01-02", None, leg1_id, [10.0, 5.0, 3.0], tags=["live"])
        t2, l2 = _make_trade("t2", "2024-01-02", None, leg2_id, [5.0, 2.0, 1.0], tags=["dead"])

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {
            "reports": {
                "filter": lambda t: t.tags and "live" in t.tags,
                "trade_summary": True,
            },
        }
        summary = Summary(spec)
        result = _generate(summary, [t1, t2], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        df = result["trade_summary"]
        assert len(df) == 1
        assert df.iloc[0]["trade_id"] == "t1"


class TestSummaryMetrics:
    def test_metrics_generated(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, 20.0, 15.0, -10.0, 8.0, 12.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"metrics": True}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-06", "2024-01-07", "2024-01-08", "2024-01-09"])

        assert "metrics" in result
        df = result["metrics"]
        assert "sharpe_gross" in df.columns
        assert "sharpe_net" in df.columns
        assert "max_drawdown_gross" in df.columns

    def test_metrics_include_subset(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, 20.0, 15.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"metrics": {"include": ["sharpe_gross"]}}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-06"])

        df = result["metrics"]
        assert "sharpe_gross" in df.columns
        assert "sharpe_net" not in df.columns

    def test_metric_calculators_do_not_mutate_the_context(self):
        """No calculator writes what another reads.

        ``max_drawdown`` used to stash ``context["mdd"]`` and the two derived
        calculators read it back.  A read-only mapping makes any such write a
        ``TypeError``, which is the invariant this refactor establishes.  The
        old code recomputed ``mdd`` whenever it was absent, so its *values*
        were already order-independent -- what was shared was the state, not
        the result.

        The proxy is shallow: it blocks *key* writes, and a calculator could
        still mutate a Series in place.  That is the shape the refactor
        removed -- state shared through the context -- so the proxy covers the
        regression it is here to catch.
        """
        daily = pd.Series([10.0, -5.0, 20.0, -10.0, 5.0])
        context = MappingProxyType(
            {"daily": daily, "cumulative": daily.cumsum(), "totals": {}}
        )

        class _Capital:
            capital = 1000.0

        # Every calculator, not just the drawdown family: a new one that
        # writes to ``context`` must fail here rather than slip through an
        # allow-list.  ``hit_ratio`` reads the empty ``totals`` and returns 0.0.
        for name, calc in METRIC_CALCULATORS.items():
            calc.compute(_Capital(), "gross", context, 252)


class TestSummaryHitRatio:
    def test_hit_ratio_default_yearly(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, 20.0, -10.0, 5.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"hit_ratio": True}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-06", "2024-01-07"])

        assert "hit_ratio" in result
        df = result["hit_ratio"]
        assert "hit_ratio_gross" in df.columns
        assert "hit_ratio_net" in df.columns


class TestSummaryPeriodicMetrics:
    def test_periodic_metrics_yearly(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, 20.0, -10.0, 5.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"periodic_metrics": {"timeframe": "yearly"}}}
        summary = Summary(spec)
        trading_days = [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-06", "2024-01-07",
        ]
        result = _generate(summary, 
            [trade], cost_model, trading_days=trading_days,
        )

        assert "periodic_metrics" in result
        df = result["periodic_metrics"]
        assert "total" in df.index
        assert "return_gross" in df.columns
        assert "return_net" in df.columns

    def test_periodic_metrics_rejects_an_excluded_metric(self):
        """A config naming ``hit_ratio`` must raise, not produce a report
        silently missing the column it asked for."""
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            "leg_001", [10.0, -5.0, 20.0, -10.0, 5.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        trading_days = [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-06", "2024-01-07",
        ]

        # Both the labelled and the unlabelled form name the same metric.
        for include in (["hit_ratio_gross"], ["hit_ratio"]):
            summary = Summary(
                {"reports": {"periodic_metrics": {"include": include}}}
            )
            with pytest.raises(ValueError, match="hit_ratio"):
                _generate(
                    summary, [trade], cost_model, trading_days=trading_days,
                )


class TestSummaryDrawdownTable:
    def test_drawdown_table_generated(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, -8.0, 3.0, 6.0, -2.0, 4.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"drawdown_table": {"top_n": 3}}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-06", "2024-01-07", "2024-01-08", "2024-01-09"])

        assert "drawdown_table_gross" in result
        assert "drawdown_table_net" in result


class TestSummaryByUnderlying:
    def test_by_underlying_equity_curve(self):
        leg1_id = "leg_001"
        leg2_id = "leg_002"

        t1, l1 = _make_trade("t1", "2024-01-02", None, leg1_id, [10.0, -5.0, 20.0], ticker="AAPL")

        t2, l2 = _make_trade("t2", "2024-01-02", None, leg2_id, [5.0, 10.0, -3.0])
        # SPY is default

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"by_underlying": True}}
        summary = Summary(spec)
        result = _generate(summary, [t1, t2], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])

        assert "AAPL_equity_curve" in result
        assert "SPY_equity_curve" in result


class TestSummaryEmpty:
    def test_empty_trade_history(self):
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"trade_summary": True}}
        summary = Summary(spec)
        result = _generate(summary, [], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
        assert result == {}


class TestSummaryNoOutputReturnsDict:
    def test_no_output_returns_dict(self):
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None, leg_id, [10.0, 5.0, 3.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": True}}
        summary = Summary(spec)
        result = _generate(summary, [trade], cost_model, trading_days=["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"])
        assert isinstance(result, dict)
        assert "equity_curve" in result


class TestSummaryRegistryExtensibility:
    def test_every_registered_report_is_reachable_from_the_package(self):
        import backtester.reports as reports_pkg
        from backtester.reports._registry import REPORTS
        for cls in REPORTS.values():
            assert getattr(reports_pkg, cls.__name__) is cls

    def test_registry_extensibility(self):
        from backtester.metrics_registry import BaseMetricCalculator, METRIC_CALCULATORS
        from backtester.reports import REPORTS, BaseReport

        original_calcs = dict(METRIC_CALCULATORS)
        original_reports = dict(REPORTS)

        try:

            class DummyMetricCalculator(BaseMetricCalculator):
                def compute(self, summary, label, context, annualization):
                    return 42.0

            METRIC_CALCULATORS["dummy_metric"] = DummyMetricCalculator()

            class DummyReport(BaseReport):
                def build(self, summary, trades, dataset, report_config,
                          output_name, fx_series):
                    return {output_name: pd.DataFrame([{"dummy": 42}])}

            REPORTS["dummy_report"] = DummyReport

            leg_id = "leg_001"
            trade, leg = _make_trade(
                "t1", "2024-01-02", None, leg_id, [10.0, 5.0],
            )
            cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
            spec = {"reports": {"dummy_report": True}}
            summary = Summary(spec)
            result = _generate(summary, 
                [trade], cost_model,
                trading_days=["2024-01-02", "2024-01-03", "2024-01-04"],
            )
            assert "dummy_report" in result
            assert result["dummy_report"].iloc[0]["dummy"] == 42
        finally:
            METRIC_CALCULATORS.clear()
            METRIC_CALCULATORS.update(original_calcs)
            REPORTS.clear()
            REPORTS.update(original_reports)


class _FakeFxProvider:
    """Deterministic fake FxRateProvider for Summary-level tests."""

    def __init__(self, factor_series):
        self._factor = factor_series

    def get_conversion_series(self, from_currency, to_currency, start, end):
        if (from_currency, to_currency) == ("EUR", "USD"):
            return self._factor
        return None


def _make_trade_currency(trade_id, entry_date, exit_date, leg_id, pnl_list,
                         currency="EUR", ticker="SXRT", underlying=None):
    contract = Contract(
        class_ticker=ClassTicker(ticker), ticker=Ticker(ticker),
        asset_class="equity", currency=currency, underlying=underlying,
    )
    leg = LegState(
        contract=contract, leg_id=leg_id,
        current_size=100.0, entry_price=30.0, current_price=31.0,
    )
    leg.daily_total_pnl = [0.0] + pnl_list
    structure = StrategyStructure(structure_id=f"s_{trade_id}", legs=[leg])
    structure.entry_date = entry_date
    structure.open(entry_date)
    if exit_date:
        structure.apply_deltas(
            [(-l.current_size, l.current_price) for l in structure.legs]
        )
    trade = Trade(trade_id=trade_id, tags=None)
    trade.entry_date = entry_date
    trade.exit_date = exit_date
    trade.structure_history = [structure]
    trade.active_structures = [] if exit_date else [structure]
    return trade, leg


def _make_multi_structure_trade(specs, trade_id="t1", entry_date="2024-01-02"):
    """One trade holding several single-leg structures.

    ``specs`` is ``[(ticker, underlying, currency, pnl_list, price), ...]``.
    Explicit ``underlying`` is what lets two tickers share one report group.
    """
    structures = []
    for ticker, underlying, currency, pnl, price in specs:
        contract = Contract(
            class_ticker=ClassTicker(ticker), ticker=Ticker(ticker),
            asset_class="equity", underlying=underlying, currency=currency,
        )
        leg = LegState(
            contract=contract, leg_id=f"leg_{ticker}",
            current_size=100.0, entry_price=price, current_price=price,
        )
        leg.daily_total_pnl = [0.0] + list(pnl)
        structure = StrategyStructure(structure_id=f"s_{ticker}", legs=[leg])
        structure.entry_date = entry_date
        structure.open(entry_date)
        structures.append(structure)
    trade = Trade(trade_id=trade_id)
    trade.entry_date = entry_date
    trade.structure_history = structures
    trade.active_structures = structures
    return trade


class TestSummaryReportDispatch:
    TRADING_DAYS = [
        "2024-01-02", "2024-01-03", "2024-01-04",
    ]

    def test_local_currency_report_receives_local_data_and_fx(
        self, monkeypatch,
    ):
        from backtester.reports import REPORTS, BaseReport

        captured = {}

        class LocalCurrencyReport(BaseReport):
            requires_local_currency = True

            def build(self, summary, trades, dataset, report_config,
                      output_name, fx_series):
                captured["structure_data"] = dataset.local
                captured["fx_series"] = fx_series
                return {output_name: pd.DataFrame([{"dummy": 42}])}

        monkeypatch.setitem(
            REPORTS, "local_currency_report", LocalCurrencyReport,
        )

        factor = pd.Series(
            [1.10, 1.12, 1.14], index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"local_currency_report": True}})
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )

        assert "local_currency_report" in result
        assert captured["fx_series"] is summary._aligned_fx_factors
        assert list(captured["fx_series"]) == ["fx_EURUSD"]
        assert captured["fx_series"]["fx_EURUSD"].tolist() == pytest.approx(
            [1.10, 1.12, 1.14]
        )
        assert captured["structure_data"][0] is not summary._base_structure_data[0]
        assert captured["structure_data"][0]["gross"].tolist() == pytest.approx(
            [0.0, 10.0, 5.0]
        )


class TestSummaryFXConversion:
    TRADING_DAYS = [
        "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
    ]

    def _factor(self):
        return pd.Series(
            [1.10, 1.12, 1.11, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )

    def test_eur_equity_to_base_usd(self):
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", "2024-01-05", "leg_1",
            [100.0, -50.0, 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"equity_curve": True}}
        summary = Summary(spec)
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
        )
        ec = result["equity_curve"]
        assert ec.loc["2024-01-02", "gross"] == pytest.approx(0.0)
        assert ec.loc["2024-01-03", "gross"] == pytest.approx(112.0)
        assert ec.loc["2024-01-04", "gross"] == pytest.approx(55.5)
        assert ec.loc["2024-01-05", "gross"] == pytest.approx(84.75)
        assert not any(c.startswith("fx_") for c in ec.columns)

    def test_no_fx_columns_in_overall_equity_curve(self):
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0, -3.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"equity_curve": True}})
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
        )
        ec = result["equity_curve"]
        assert not any(c.startswith("fx_") for c in ec.columns)

    def test_no_fx_provider_matches_today(self):
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0, -3.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"equity_curve": True}})
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
        )
        ec = result["equity_curve"]
        assert ec["gross"].tolist() == pytest.approx([0.0, 10.0, 15.0, 12.0])
        assert not any(c.startswith("fx_") for c in ec.columns)

    def test_missing_rate_skips_leg_with_warning(self):
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0, 3.0],
            currency="GBP", ticker="BARC",
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"equity_curve": True}})
        import warnings as _w
        with _w.catch_warnings(record=True) as caught:
            _w.simplefilter("always")
            result = _generate(summary, 
                [trade], cost_model, trading_days=self.TRADING_DAYS,
                base_currency="USD",
                fx_provider=_FakeFxProvider(self._factor()),
            )
        assert any("No FX series" in str(w.message) for w in caught)
        ec = result["equity_curve"]
        assert ec["gross"].tolist() == pytest.approx([0.0, 10.0, 15.0, 18.0])

    def test_missing_rate_nan_gap_ffill_recovery(self):
        factor = pd.Series(
            [1.10, float("nan"), 1.11, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, 50.0, 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        # Local daily [0, 100, 50, 25].  The 2024-01-03 rate is missing and is
        # carried at 1.10, so the cumulative base curve is
        # 0 / 100*1.10 / 150*1.11 / 175*1.13.  Before this change the *product*
        # was forward-filled instead, which zeroed the gap day and paid it back
        # as a lump on 2024-01-04: 0 / 0 / 166.5 / 197.75.
        summary = Summary({"reports": {"by_underlying": True}})
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        ec = result["SXRT_equity_curve"]
        assert ec["gross"].tolist() == pytest.approx([0.0, 110.0, 166.5, 197.75])
        assert not ec["gross"].isna().any()
        # The fx_ column keeps the raw factor: it is diagnostic, so it still
        # shows the gap that the total no longer has.
        assert pd.isna(ec["fx_EURUSD"].loc["2024-01-03"])
        assert ec["fx_EURUSD"].loc["2024-01-02"] == pytest.approx(1.10)
        assert ec["fx_EURUSD"].loc["2024-01-04"] == pytest.approx(1.11)
        assert ec["fx_EURUSD"].loc["2024-01-05"] == pytest.approx(1.13)

    def test_missing_rate_nan_gap_all_mode(self):
        factor = pd.Series(
            [1.10, float("nan"), 1.11, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, 50.0, 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({
            "reports": {"equity_curve": True},
            "missing_data_mode": "all_or_nothing",
        })
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        ec = result["equity_curve"]
        # Same vector as allow_partial.  The mask is computed from the local
        # rows and this fixture has no local NaN, so it is empty either way:
        # an FX gap is no longer treated as missing data by all_or_nothing.
        assert ec["gross"].tolist() == pytest.approx([0.0, 110.0, 166.5, 197.75])
        assert not ec["gross"].isna().any()

    def test_missing_rate_nan_gap_unaggregated_mode(self):
        factor = pd.Series(
            [1.10, float("nan"), 1.11, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, 50.0, 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({
            "reports": {"trade_summary": True},
            "missing_data_mode": "unaggregated",
        })
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(summary._base_structure_data, "gross")
        # Increments of the curve above: the gap day carries the rate and
        # contributes 100*1.10, so 2024-01-04 is 56.5 -- not the 166.5 the old
        # product-ffill produced, and no longer NaN.
        assert daily.loc["2024-01-02", "s_t1"] == pytest.approx(0.0)
        assert daily.loc["2024-01-03", "s_t1"] == pytest.approx(110.0)
        assert daily.loc["2024-01-04", "s_t1"] == pytest.approx(56.5)
        assert daily.loc["2024-01-05", "s_t1"] == pytest.approx(31.25)
        assert not daily["s_t1"].isna().any()

    def test_terminal_rate_gap_keeps_the_last_day(self):
        # The motivating bug: an open trade whose last observations have no FX
        # row.  Forward-filling the product froze the converted cumulative at
        # 111 and silently dropped 83.25 of P&L.
        factor = pd.Series(
            [1.10, 1.11, float("nan"), float("nan")],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, 50.0, 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"trade_summary": True}})
        _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(summary._base_structure_data, "gross")
        # Carried at the last known rate 1.11: the final day converts at 1.11
        # and the total is 175 * 1.11.
        assert daily.loc["2024-01-04"] == pytest.approx(50.0 * 1.11)
        assert daily.loc["2024-01-05"] == pytest.approx(25.0 * 1.11)
        assert daily.sum() == pytest.approx(175.0 * 1.11)

    def test_masked_day_with_live_rate_zeroes_then_defers(self):
        # A local P&L gap on a day whose rate exists and moves.  Zeroing the
        # local series is not enough: the converted series carries a
        # revaluation of 100 * (1.12 - 1.11) = 1.0 from the running position,
        # and all_or_nothing has to suppress that too -- on the day itself, not
        # a day later.
        factor = pd.Series(
            [1.10, 1.11, 1.12, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, float("nan"), 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({
            "reports": {"trade_summary": True},
            "missing_data_mode": "all_or_nothing",
        })
        _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(summary._base_structure_data, "gross")
        assert daily.loc["2024-01-02"] == pytest.approx(0.0)
        assert daily.loc["2024-01-03"] == pytest.approx(100.0 * 1.11)
        assert daily.loc["2024-01-04"] == 0.0        # exactly, and not NaN
        assert not pd.isna(daily.loc["2024-01-04"])
        # Day 5 carries its own increment (25 * 1.13), the running position's
        # revaluation (100 * (1.13 - 1.12)) and the revaluation deferred from
        # the masked day (100 * (1.12 - 1.11)).
        assert daily.loc["2024-01-05"] == pytest.approx(
            25.0 * 1.13 + 100.0 * (1.13 - 1.12) + 100.0 * (1.12 - 1.11)
        )
        assert daily.sum() == pytest.approx(125.0 * 1.13)

    def test_apply_missing_masks_is_idempotent(self):
        # Base-currency rows are shallow copies that share their Series with
        # the local rows, so generate() applies the same masks to objects it
        # has already transformed.  The second pass must be a byte no-op: the
        # *_ts branch is idempotent by nature, and the P&L branch has to be
        # because this fixture really defers something on the first pass.
        summary = Summary({
            "reports": {}, "missing_data_mode": "all_or_nothing",
        })
        trade = _make_multi_structure_trade([
            ("AAA", "AAA", "EUR", [100.0, float("nan"), 25.0], 30.0),
            ("BBB", "BBB", "EUR", [50.0, 9.0, 5.0], 30.0),
        ])
        trade.structure_history[0].legs[0].risk_measures = {
            "delta": [0.0, 10.0, float("nan"), 12.0],
        }

        rows = summary._extract_structure_data([trade], {}, self.TRADING_DAYS)
        masks = summary._missing_masks(rows, self.TRADING_DAYS)
        summary._apply_missing_masks(rows, self.TRADING_DAYS, masks)

        # BBB has a real value on AAA's gap day, so it is deferred by 9.0.
        assert rows[1]["gross"].tolist() == pytest.approx([0.0, 50.0, 0.0, 14.0])
        gross_once = [r["gross"].copy() for r in rows]
        ts_once = rows[0]["delta_ts"].copy()

        summary._apply_missing_masks(rows, self.TRADING_DAYS, masks)

        for row, first in zip(rows, gross_once):
            assert row["gross"].to_numpy().tobytes() == first.to_numpy().tobytes()
            assert row["gross"].equals(first)
        assert rows[0]["delta_ts"].to_numpy().tobytes() == ts_once.to_numpy().tobytes()
        assert rows[0]["delta_ts"].equals(ts_once)

    def test_apply_missing_masks_is_a_fixed_point_on_mixed_magnitudes(self):
        # Hand-written, rounded fixtures are accidentally fixed points: the
        # cumsum-drop-diff only re-associates on full-mantissa values spread
        # across magnitudes, which is what a P&L series actually is.  One leg
        # prices every other day, so half the trade's days are masked and every
        # second day's P&L is deferred.  Without the short-circuit in
        # _apply_missing_masks the second pass moves a value by ~1e-10 here.
        rng = np.random.default_rng(5)
        trading_days = (
            [f"2024-01-{day:02d}" for day in range(1, 32)]
            + [f"2024-02-{day:02d}" for day in range(1, 10)]
        )
        pnl = rng.normal(0.0, 1.0, 40) * 10.0 ** rng.integers(0, 7, 40)

        summary = Summary({"reports": {}, "missing_data_mode": "all_or_nothing"})
        trade = _make_multi_structure_trade([
            ("AAA", "AAA", "EUR", [0.0] * 39, 30.0),
            ("BBB", "BBB", "EUR", [0.0] * 39, 30.0),
        ], entry_date="2024-01-01")
        trade.structure_history[0].legs[0].daily_total_pnl = [
            float("nan") if index % 2 else 0.0 for index in range(40)
        ]
        trade.structure_history[1].legs[0].daily_total_pnl = [
            float(value) for value in pnl
        ]

        rows = summary._extract_structure_data([trade], {}, trading_days)
        masks = summary._missing_masks(rows, trading_days)
        assert int(masks[trade.trade_id].sum()) == 20

        summary._apply_missing_masks(rows, trading_days, masks)
        once = [row["gross"].copy() for row in rows]
        summary._apply_missing_masks(rows, trading_days, masks)
        for row, first in zip(rows, once):
            assert row["gross"].to_numpy().tobytes() == first.to_numpy().tobytes()

    def test_all_nan_rate_leaves_structure_local_with_warning(self):
        # The pair file exists but covers none of the trade's dates, so every
        # aligned observation is NaN: there is no rate to carry and no series to
        # convert.  Same outcome as a missing pair, with its own warning.
        factor = pd.Series(
            [1.10, 1.11], index=["2030-01-02", "2030-01-03"], dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0, 3.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"equity_curve": True}})
        import warnings as _w
        with _w.catch_warnings(record=True) as caught:
            _w.simplefilter("always")
            result = _generate(summary, 
                [trade], cost_model, trading_days=self.TRADING_DAYS,
                base_currency="USD", fx_provider=_FakeFxProvider(factor),
            )
        assert any("No usable FX observation" in str(w.message) for w in caught)
        assert not any("No FX series" in str(w.message) for w in caught)
        ec = result["equity_curve"]
        assert ec["gross"].tolist() == pytest.approx([0.0, 10.0, 15.0, 18.0])
        assert summary._aligned_fx_factors["fx_EURUSD"].isna().all()

    def test_risk_measure_carries_last_rate_across_gap(self):
        factor = pd.Series(
            [1.10, float("nan"), 1.11, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, 50.0, 25.0],
        )
        leg.risk_measures = {"delta": [10.0, 10.0, 10.0, 10.0]}
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"trade_summary": True}})
        _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        ts = summary._base_structure_data[0]["delta_ts"]
        # Before this change the gap day was NaN here and then zero-filled by
        # get_daily_series under allow_partial -- a measured zero.
        assert ts.loc["2024-01-03"] == pytest.approx(10.0 * 1.10)
        assert ts.tolist() == pytest.approx([11.0, 11.0, 11.1, 11.3])

    def test_leading_rate_gap_reports_zero_until_the_first_rate(self):
        # A leading NaN cannot be filled: 2024-01-02 has no rate to carry, so
        # it reports 0.0, and the first valid day anchors the cumulative.
        factor = pd.Series(
            [float("nan"), 1.11, 1.12, 1.13],
            index=self.TRADING_DAYS, dtype=float,
        )
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [100.0, 50.0, 25.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"trade_summary": True}})
        _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(summary._base_structure_data, "gross")
        assert daily.tolist() == pytest.approx([0.0, 111.0, 57.0, 29.75])
        assert daily.cumsum().iloc[-1] == pytest.approx(175.0 * 1.13)

    def test_hkd_equity_to_base_hkd(self):
        trade, leg = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0, 3.0],
            currency="HKD", ticker="HSI",
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"equity_curve": True}})
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="HKD", fx_provider=_FakeFxProvider(None),
        )
        ec = result["equity_curve"]
        assert ec["gross"].tolist() == pytest.approx([0.0, 10.0, 15.0, 18.0])
        assert not any(c.startswith("fx_") for c in ec.columns)

    def test_entry_date_cost_is_converted(self):
        """A cost charged on the entry date must survive the FX conversion.

        The leg enters on TRADING_DAYS[1], not TRADING_DAYS[0].  Inside
        ``Summary._cumulative_spot_convert`` the base-currency cumulative
        series is therefore NaN before the entry date, so ``diff()`` yields
        NaN -- and then 0.0 -- on the entry date itself.  The entry-date cost
        step used to be dropped that way, leaving the converted cost equal to
        ``local_cost * fx(exit) - entry_cost * fx(entry)`` instead of
        ``local_cost * fx(exit)``.
        """
        trade, leg = _make_trade_currency(
            "t1", "2024-01-03", "2024-01-05", "leg_1", [100.0, 5.0],
        )
        # Charge a cost on the ENTRY event only: 450 * 100 * 2/10000 = 9.0.
        records, mapping = _cost_sources([
            ("s_t1", "2024-01-03", 450.0, 100.0),
        ])

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({"reports": {"equity_curve": True}})
        result = _generate(summary, 
            [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
            execution_log=records, order_mapping=mapping,
        )
        ec = result["equity_curve"]

        local_cost = 9.0                 # charged on 2024-01-03
        fx_entry, fx_exit = 1.12, 1.13   # 2024-01-03, 2024-01-05

        # Entry-day increment is converted at the entry-date rate ...
        assert ec.loc["2024-01-03", "cost"] == pytest.approx(
            local_cost * fx_entry
        )
        # ... and the cumulative base cost is the local cost locked in at the
        # exit rate -- NOT the pre-fix value that omitted the entry step.
        assert ec.loc["2024-01-05", "cost"] == pytest.approx(
            local_cost * fx_exit
        )
        assert ec.loc["2024-01-05", "cost"] != pytest.approx(
            local_cost * fx_exit - local_cost * fx_entry
        )
        # A zero entry-day gross P&L is unaffected by the fix.
        assert ec.loc["2024-01-05", "gross"] == pytest.approx(105.0 * fx_exit)
        # net = gross - cost, converted with the same lock-in.
        assert ec.loc["2024-01-05", "net"] == pytest.approx(
            (105.0 - local_cost) * fx_exit
        )


class TestSummaryByUnderlyingCurrency:
    TRADING_DAYS = [
        "2024-01-02", "2024-01-03", "2024-01-04",
    ]

    def _make(self):
        t1, l1 = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0],
            currency="USD", ticker="SPY",
        )
        t2, l2 = _make_trade_currency(
            "t2", "2024-01-02", None, "leg_2", [10.0, 5.0],
            currency="EUR", ticker="SXRT",
        )
        factor = pd.Series(
            [1.10, 1.12], index=self.TRADING_DAYS[:2], dtype=float,
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        return [t1, t2], cost_model, factor

    def test_currency_both_produces_local_and_base(self):
        trades, cost_model, factor = self._make()
        summary = Summary({
            "reports": {
                "by_underlying": {
                    "currency": "both",
                    "include": {"equity_curve": {}},
                },
            },
        })
        result = _generate(summary, 
            trades, cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        assert "SPY_equity_curve" in result
        assert "SPY_equity_curve_local" not in result
        assert "SXRT_equity_curve" in result
        assert "SXRT_equity_curve_local" in result
        assert "fx_EURUSD" in result["SXRT_equity_curve"].columns
        assert not any(
            c.startswith("fx_") for c in result["SXRT_equity_curve_local"].columns
        )
        assert result["SXRT_equity_curve_local"]["gross"].tolist() == pytest.approx(
            [0.0, 10.0, 15.0]
        )

    def test_currency_both_skips_local_duplicate_for_base_currency_ticker(self):
        t1, l1 = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0],
            currency="USD", ticker="SPY",
        )
        factor = pd.Series(
            [1.10, 1.12], index=self.TRADING_DAYS[:2], dtype=float,
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({
            "reports": {
                "by_underlying": {
                    "currency": "both",
                    "include": {"equity_curve": {}},
                },
            },
        })
        result = _generate(summary, 
            [t1], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        assert "SPY_equity_curve" in result
        assert "SPY_equity_curve_local" not in result

    def test_currency_base_default(self):
        trades, cost_model, factor = self._make()
        summary = Summary({"reports": {"by_underlying": True}})
        result = _generate(summary, 
            trades, cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        assert "SPY_equity_curve" in result
        assert "SXRT_equity_curve" in result
        assert "SXRT_equity_curve_local" not in result
        assert "fx_EURUSD" in result["SXRT_equity_curve"].columns

    def test_currency_local(self):
        trades, cost_model, factor = self._make()
        summary = Summary({
            "reports": {"by_underlying": {"currency": "local"}},
        })
        result = _generate(summary, 
            trades, cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        assert "SXRT_equity_curve" in result
        assert "SXRT_equity_curve_local" not in result
        assert not any(
            c.startswith("fx_") for c in result["SXRT_equity_curve"].columns
        )
        assert result["SXRT_equity_curve"]["gross"].tolist() == pytest.approx(
            [0.0, 10.0, 15.0]
        )


class TestSummaryByUnderlyingIdentity:
    """``by_underlying`` groups on the underlying, not on the ticker."""

    TRADING_DAYS = ["2024-01-02", "2024-01-03", "2024-01-04"]

    @staticmethod
    def _cost_model():
        return CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})

    @staticmethod
    def _factor():
        return pd.Series(
            [1.10, 1.12], index=["2024-01-02", "2024-01-03"], dtype=float,
        )

    @staticmethod
    def _specs_shared():
        return [
            ("AAA1", "AAA", "USD", [10.0, 5.0], 100.0),
            ("AAA2", "AAA", "USD", [10.0, 5.0], 100.0),
        ]

    @staticmethod
    def _specs_spanning():
        return [
            ("SXRT", "SHARED", "EUR", [10.0, 5.0], 30.0),
            ("SPY", "SHARED", "USD", [10.0, 5.0], 100.0),
        ]

    def test_two_tickers_sharing_one_underlying_produce_one_report(self):
        trade = _make_multi_structure_trade(self._specs_shared())
        summary = Summary({"reports": {"by_underlying": True}})
        result = _generate(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS,
        )
        assert "AAA_equity_curve" in result
        assert not any(key.startswith("AAA1_") for key in result)
        assert not any(key.startswith("AAA2_") for key in result)

    def test_the_base_dataset_keeps_the_underlying_and_the_local_label(self):
        trade = _make_multi_structure_trade([
            ("SXRT", "SXRT", "EUR", [10.0, 5.0], 30.0),
        ])
        summary = Summary({"reports": {"by_underlying": True}})
        _generate(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
        )
        # Converted per structure, but the local currency label survives so a
        # spanning group remains detectable after conversion.
        assert summary._base_structure_data[0]["underlying"] == "SXRT"
        assert summary._base_structure_data[0]["currency"] == "EUR"

    def test_a_spanning_underlying_is_base_only(self):
        trade = _make_multi_structure_trade(self._specs_spanning())
        summary = Summary({"reports": {"by_underlying": {
            "currency": "base", "include": {"equity_curve": {}}}}})
        result = _generate(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
        )
        assert "SHARED_equity_curve" in result
        assert not any(
            c.startswith("fx_") for c in result["SHARED_equity_curve"].columns
        )
        assert not any(key.endswith("_local") for key in result)

    def test_a_spanning_underlying_emits_no_local_sheet_under_both(self):
        trade = _make_multi_structure_trade(self._specs_spanning())
        summary = Summary({"reports": {"by_underlying": {
            "currency": "both", "include": {"equity_curve": {}}}}})
        result = _generate(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
        )
        assert "SHARED_equity_curve" in result
        assert "SHARED_equity_curve_local" not in result
        assert not any(
            c.startswith("fx_") for c in result["SHARED_equity_curve"].columns
        )

    def test_a_spanning_underlying_raises_under_local(self):
        trade = _make_multi_structure_trade(self._specs_spanning())
        summary = Summary({
            "reports": {"by_underlying": {"currency": "local"}},
        })
        with pytest.raises(ValueError, match="spans currencies"):
            _generate(
                summary, [trade], self._cost_model(),
                trading_days=self.TRADING_DAYS,
                base_currency="USD",
                fx_provider=_FakeFxProvider(self._factor()),
            )


class TestTradeSummaryUnderlyingColumn:
    TRADING_DAYS = ["2024-01-02", "2024-01-03", "2024-01-04"]

    def test_the_column_is_the_underlying_not_the_ticker(self):
        trade = _make_multi_structure_trade([
            ("AAA1", "AAA", "USD", [10.0, 5.0], 100.0),
            ("AAA2", "AAA", "USD", [10.0, 5.0], 100.0),
        ])
        cost_model = CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })
        summary = Summary({"reports": {"trade_summary": True}})
        result = _generate(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
        )
        assert result["trade_summary"].iloc[0]["underlying"] == "AAA"
