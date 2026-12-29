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
    _generate,
    _capture_rows,
    _cost_sources,
    _make_trade,
    _FakeFxProvider,
    _make_trade_currency,
    _make_multi_structure_trade,
)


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

    def test_default_metric_names_is_the_registry_with_pct_last(self):
        """Tripwire: the default view pins declaration order and count.

        A new ``_pct`` metric must update this deliberately rather than
        silently landing at the end; everything before the final two is
        un-scaled, and the last two are the ``_pct`` family in declaration
        order.
        """
        names = default_metric_names()
        assert set(names) == set(METRIC_CALCULATORS)
        assert names[-2:] == ["return_pct", "max_drawdown_pct"]
        assert not any(n.endswith("_pct") for n in names[:-2])

    def test_an_unknown_metric_name_raises_before_anything_computes(self):
        """The guard names what the caller asked for, not what survives capital.

        ``None`` stand-ins are fine here **because nothing computes**: the
        name check must run before the capital filter and before any
        calculator touches a series.
        """
        with pytest.raises(ValueError, match="unknown metric name"):
            compute_metrics_row(
                daily=None, cumulative=None, totals=None, capital=1_000_000.0,
                names=["sharpe", "nope"], annualization=252, summary=None,
                label="gross",
            )

    def test_an_explicit_include_order_survives_to_the_columns(self):
        """The report hands the user's order straight through; no sort returns.

        The checksum cannot see this: the example only runs default paths, so
        a re-added partition inside ``compute_metrics_row`` would reorder this
        frame while every other gate stayed green.
        """
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            "leg_001", [10.0, -5.0, 20.0, 15.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"metrics": {"include": [
            "max_drawdown_pct_gross", "sharpe_gross",
        ]}}}
        summary = Summary(spec)
        result = _generate(
            summary, [trade], cost_model,
            trading_days=[
                "2024-01-02", "2024-01-03", "2024-01-04",
                "2024-01-05", "2024-01-06",
            ],
            capital=1000.0,
        )

        df = result["metrics"]
        assert list(df.columns) == ["max_drawdown_pct_gross", "sharpe_gross"]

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

    def test_include_order_does_not_reorder_columns(self):
        """The fixed gross/net/total_trades order is deliberate.

        Unlike ``metrics`` and ``periodic_metrics``, this report does not carry
        the user's ``include`` order into its column order: the columns are the
        requested subset of a fixed sequence, so nobody should "fix" it to
        match the other two.  The second assertion is the reason the body and
        the total row must be built from one predicate -- if they drifted,
        pandas would write NaN into the total row and nothing would raise.
        """
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, 20.0, -10.0, 5.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"hit_ratio": {"include": ["total_trades", "net"]}}}
        summary = Summary(spec)
        result = _generate(
            summary, [trade], cost_model,
            trading_days=[
                "2024-01-02", "2024-01-03", "2024-01-04",
                "2024-01-05", "2024-01-06", "2024-01-07",
            ],
        )

        df = result["hit_ratio"]
        assert list(df.columns) == ["hit_ratio_net", "total_trades"]
        assert not df.loc["total"].isna().any()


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
        silently missing the column it asked for.

        Both spellings fail at the same door now, and both must fail: the
        labelled one is a well-formed metric the report excludes, so its
        declared vocabulary omits it; the bare one is not a metric name at all.
        Either way the spec validator refuses it at construction, and the
        constructor snapshots the spec, so the config reaching ``build()`` is
        always the one that was validated.
        """
        with pytest.raises(ValueError, match="hit_ratio"):
            Summary(
                {"reports": {"periodic_metrics": {"include": ["hit_ratio_gross"]}}}
            )

        with pytest.raises(ValueError, match="hit_ratio"):
            Summary({"reports": {"periodic_metrics": {"include": ["hit_ratio"]}}})

    def test_periodic_max_drawdown_keeps_the_periods_first_day(self):
        """A losing period still reports its loss through the curve it hands over.

        Guard, not a discriminator.  The fixture seeds the trade's first day
        with ``0.0`` (``_make_trade`` prepends it), so the old rebase also
        subtracted nothing and reported the same ``-5.0``.  The assertion that
        actually separates old from new is
        ``test_every_periods_cumulative_ends_at_the_periods_sum``; this one
        fails only if the curve stops being the period's own cumulative.
        """
        trade, leg = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [-5.0, 1.0, 1.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        trading_days = [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-08", "2024-01-09",
        ]
        summary = Summary({
            "reports": {
                "periodic_metrics": {
                    "timeframe": "yearly",
                    "include": [
                        "return_gross", "max_drawdown_gross", "calmar_gross",
                    ],
                },
            },
        })
        result = _generate(
            summary, [trade], cost_model, trading_days=trading_days,
        )
        df = result["periodic_metrics"]

        assert df.loc["2024", "max_drawdown_gross"] == pytest.approx(-5.0)
        assert df.loc["2024", "return_gross"] == pytest.approx(-3.0)
        # Calmar is the numerator over that same drawdown: -3 / 6 days * 252
        # over 5, i.e. the daily mean annualized and divided by |max_dd|.
        daily_mean = sum([0.0, -5.0, 1.0, 1.0, 0.0, 0.0]) / 6
        expected_calmar = daily_mean * 252 / 5.0
        assert df.loc["2024", "calmar_gross"] == pytest.approx(expected_calmar)

    def test_period_drawdown_is_measured_from_the_opening_level(self):
        """The deepest decline is measured from the period's opening level.

        2024's daily P&L is ``[-2, -5, 8]``, so its cumulative is
        ``[-2, -7, 1]`` and the first observation is also the first running
        max.  Read from the first close the drawdown is ``-5``; read from the
        opening level -- the account's opening balance standing as a peak --
        it is ``-7``.  The first day's loss is invisible without that leading
        0, which is why the trade must be open before the period starts:
        ``_make_trade`` prepends a ``0.0`` at the entry date, so a trade
        entering on the period's first day would make that day 0 and the
        case would never fire.
        """
        trade, leg = _make_trade(
            "t1", "2023-12-28", None, "leg_001", [0.0, -2.0, -5.0, 8.0],
        )
        trading_days = [
            "2023-12-28", "2023-12-29",
            "2024-01-02", "2024-01-03", "2024-01-04",
        ]
        summary = Summary(
            {"reports": {"periodic_metrics": {"timeframe": "yearly"}}}
        )
        result = _generate(
            summary, [trade], None, trading_days=trading_days,
        )
        df = result["periodic_metrics"]

        assert df.loc["2024", "max_drawdown_gross"] == pytest.approx(-7.0)
        # 2023 holds the entry day's own 0.0 and the day after it: no decline
        # from its opening level, so the drawdown stays 0.
        assert df.loc["2023", "max_drawdown_gross"] == pytest.approx(0.0)

    def test_every_periods_cumulative_ends_at_the_periods_sum(
        self, monkeypatch
    ):
        """``period_cum.iloc[-1] == daily_period.sum()``, for every period.

        This is the assertion that discriminates: returns come from
        ``daily_period`` and were already right, so a sum-of-returns check
        passes on the broken code.  The cumulative handed to the calculators
        is observed directly, one row at a time, on a two-period fixture --
        the second period starts on a non-zero day, which is exactly where a
        curve rebased on its own first element stops ending at the sum.
        """
        from backtester.analysis.reports import periodic_metrics as pm

        trade, leg = _make_trade(
            "t1", "2023-12-27", None, "leg_001", [1.0, -5.0, 1.0, 1.0, 2.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        trading_days = [
            "2023-12-27", "2023-12-28", "2023-12-29",
            "2024-01-02", "2024-01-03", "2024-01-04",
        ]

        calls = []
        real = pm.compute_metrics_row

        def spy(daily, cumulative, *args, **kwargs):
            calls.append((daily, cumulative))
            return real(daily, cumulative, *args, **kwargs)

        monkeypatch.setattr(pm, "compute_metrics_row", spy)

        summary = Summary(
            {"reports": {"periodic_metrics": {"timeframe": "yearly"}}}
        )
        _generate(summary, [trade], cost_model, trading_days=trading_days)

        # Two periods plus the total row, once per P&L label.
        assert len(calls) == 6
        for daily, cumulative in calls:
            assert list(cumulative.index) == list(daily.index)
            assert cumulative.iloc[-1] == pytest.approx(daily.sum())
            assert cumulative.iloc[0] == pytest.approx(daily.iloc[0])

    def test_default_column_order_keeps_pct_after_its_twin(self):
        """The default periodic frame is un-scaled first, ``_pct`` second.

        ``periodic_metrics`` passes a *list* on its default path, so the
        presentation sort cannot be keyed off ``include is None``: a bad key
        reorders the sheet while the suite stays green.  Needs ``capital``,
        because the ``_pct`` metrics are dropped without it.
        """
        trade, leg = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [10.0, -5.0, 20.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        trading_days = [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-08", "2024-01-09",
        ]
        summary = Summary(
            {"reports": {"periodic_metrics": {"timeframe": "yearly"}}}
        )
        result = _generate(
            summary, [trade], cost_model, trading_days=trading_days,
            capital=1000.0,
        )
        columns = list(result["periodic_metrics"].columns)

        assert "max_drawdown_pct_gross" in columns
        assert "return_pct_gross" in columns
        assert columns.index("max_drawdown_gross") < columns.index(
            "max_drawdown_pct_gross"
        )
        assert columns.index("return_gross") < columns.index(
            "return_pct_gross"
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

    def test_the_first_episode_is_measured_from_the_opening_level(self):
        cum = pd.Series([-10.0, -15.0, 5.0], index=["d0", "d1", "d2"])

        df = DrawdownTableReport._compute_drawdown_table_from_cum(cum, 10)

        assert len(df) == 1
        row = df.iloc[0]
        assert row["peak"] == 0.0
        assert row["drawdown"] == -15.0
        assert row["trough"] == -15.0
        assert row["underwater_days"] == 3
        assert row["start"] == "d0"
        assert row["end"] == "d2"
        assert row["trough_date"] == "d1"

    def test_pre_zero_episodes_merge_into_the_opening_one(self):
        cum = pd.Series(
            [-10.0, -5.0, -15.0, -3.0, -20.0, 5.0],
            index=["d0", "d1", "d2", "d3", "d4", "d5"],
        )

        df = DrawdownTableReport._compute_drawdown_table_from_cum(cum, 10)

        assert len(df) == 1
        row = df.iloc[0]
        assert row["start"] == "d0"
        assert row["end"] == "d5"
        assert row["peak"] == 0.0
        assert row["trough"] == -20.0
        assert row["drawdown"] == -20.0
        assert row["underwater_days"] == 6
        assert row["trough_date"] == "d4"

    def test_episodes_are_ranked_and_cut_at_top_n(self):
        cum = pd.Series(
            [0.0, -10.0, -5.0, 20.0, 15.0, 40.0],
            index=["d0", "d1", "d2", "d3", "d4", "d5"],
        )

        df = DrawdownTableReport._compute_drawdown_table_from_cum(cum, 1)

        assert len(df) == 1
        row = df.iloc[0]
        assert row["drawdown"] == -10.0
        assert row["peak"] == 0.0
        assert row["underwater_days"] == 4
        assert row["start"] == "d0"
        assert row["end"] == "d3"

    def test_a_trailing_underwater_episode_is_closed_at_the_last_day(self):
        cum = pd.Series([0.0, -10.0, -2.0], index=["d0", "d1", "d2"])

        df = DrawdownTableReport._compute_drawdown_table_from_cum(cum, 10)

        assert len(df) == 1
        row = df.iloc[0]
        assert row["drawdown"] == -10.0
        assert row["peak"] == 0.0
        assert row["end"] == "d2"
        assert row["underwater_days"] == 3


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
        base, _ = _capture_rows(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(self._factor()),
        )
        # Converted per structure, but the local currency label survives so a
        # spanning group remains detectable after conversion.
        assert base[0]["underlying"] == "SXRT"
        assert base[0]["currency"] == "EUR"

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


class TestHitRatioEntryDateRefusal:
    def test_an_unparseable_entry_date_names_the_trade(self):
        trade, _ = _make_trade("t1", "2024-01-02", None, "leg_001", [1.0, 2.0])
        trade.entry_date = "not-a-date"

        cost_model = CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })
        summary = Summary({"reports": {"hit_ratio": True}})

        with pytest.raises(
            ValueError,
            match=r"hit_ratio cannot parse entry_date for trade\(s\) \['t1'\]",
        ):
            _generate(
                summary, [trade], cost_model,
                trading_days=["2024-01-02", "2024-01-03", "2024-01-04"],
            )

    def test_no_trades_means_no_report(self):
        cost_model = CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })
        summary = Summary({"reports": {"hit_ratio": True}})

        result = _generate(
            summary, [], cost_model, trading_days=["2024-01-02"],
        )

        assert "hit_ratio" not in result


class TestPeriodicMetricsLabelIsolation:
    def test_a_gross_only_include_emits_no_net_column(self):
        trade, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [10.0, -5.0, 20.0, 15.0],
        )
        cost_model = CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })
        summary = Summary({
            "reports": {"periodic_metrics": {"include": ["sharpe_gross"]}},
        })

        result = _generate(
            summary, [trade], cost_model,
            trading_days=[
                "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
                "2024-01-06",
            ],
        )

        df = result["periodic_metrics"]
        assert "sharpe_gross" in df.columns
        assert [c for c in df.columns if c.endswith("_net")] == []


class TestCapitalScaledColumns:
    CAPITAL = 100_000.0
    TRADING_DAYS = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]

    def _cost_model(self):
        return CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })

    def test_equity_curve_pct_columns_are_cumulative_over_capital(self):
        trade, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [10.0, -5.0, 20.0],
        )
        summary = Summary({"reports": {"equity_curve": True}})

        result = _generate(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS, capital=self.CAPITAL,
        )

        df = result["equity_curve"]
        for base in ("gross", "cost", "net"):
            expected = (df[base] / self.CAPITAL * 100).tolist()
            assert df[f"{base}_pct"].tolist() == pytest.approx(expected)

    def test_trade_summary_pct_columns_are_the_total_over_capital(self):
        trade, _ = _make_trade(
            "t1", "2024-01-02", "2024-01-05", "leg_001", [10.0, -5.0, 20.0],
        )
        summary = Summary({"reports": {"trade_summary": True}})

        result = _generate(
            summary, [trade], self._cost_model(),
            trading_days=self.TRADING_DAYS, capital=self.CAPITAL,
        )

        row = result["trade_summary"].iloc[0]
        assert row["gross_pnl_pct"] == pytest.approx(
            row["gross_pnl"] / self.CAPITAL * 100
        )
        assert row["cost_pct"] == pytest.approx(row["cost"] / self.CAPITAL * 100)
        assert row["net_pnl_pct"] == pytest.approx(
            row["net_pnl"] / self.CAPITAL * 100
        )

    def test_holding_days_is_inclusive_and_an_open_trade_runs_to_the_end(self):
        closed, _ = _make_trade(
            "t1", "2024-01-02", "2024-01-02", "leg_001", [],
        )
        still_open, _ = _make_trade(
            "t2", "2024-01-02", None, "leg_002", [5.0, 1.0, 1.0],
        )
        summary = Summary({"reports": {"trade_summary": True}})

        result = _generate(
            summary, [closed, still_open], self._cost_model(),
            trading_days=self.TRADING_DAYS,
        )

        rows = result["trade_summary"].set_index("trade_id")
        assert rows.loc["t1", "holding_days"] == 1
        assert rows.loc["t2", "holding_days"] == 4


class TestDrawdownPctColumn:
    TRADING_DAYS = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    CAPITAL = 100_000.0

    def _table(self, capital):
        trade, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [-10.0, -5.0, 8.0],
        )
        cost_model = CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })
        summary = Summary({"reports": {"drawdown_table": True}})
        result = _generate(
            summary, [trade], cost_model,
            trading_days=self.TRADING_DAYS, capital=capital,
        )
        return result["drawdown_table_gross"]

    def test_the_column_appears_only_when_capital_is_set(self):
        with_capital = self._table(self.CAPITAL)
        assert "drawdown_pct" in with_capital.columns
        row = with_capital.iloc[0]
        assert row["drawdown_pct"] == pytest.approx(
            row["drawdown"] / self.CAPITAL * 100
        )

        assert "drawdown_pct" not in self._table(None).columns


class TestDrawdownTableMatchesTheMetric:
    """The two modules must agree on where a drawdown starts."""

    def test_the_deepest_episode_equals_the_metric(self):
        # Starts below zero: the opening level is a peak, so the episode is
        # measured from 0 and not from the first close.  A series starting at
        # 0.0 would agree with both conventions and prove nothing.
        cum = pd.Series(
            [-2.0, -12.0, -17.0, -9.0, 0.0],
            index=["d0", "d1", "d2", "d3", "d4"],
        )

        df = DrawdownTableReport._compute_drawdown_table_from_cum(cum, 10)

        assert df.iloc[0]["drawdown"] == pytest.approx(_max_drawdown(cum))

    def test_no_drawdown_is_no_table_and_a_zero_metric(self):
        cum = pd.Series([5.0, 10.0, 20.0], index=["d0", "d1", "d2"])

        assert DrawdownTableReport._compute_drawdown_table_from_cum(cum, 10) is None
        assert _max_drawdown(cum) == 0.0
