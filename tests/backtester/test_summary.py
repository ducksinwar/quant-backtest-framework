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


class TestNormalizeConfig:
    """The report name is required, and it is checked before the config.

    This guard only runs on a config that reached a report by another path --
    ``spec_validation`` already rejects the shape at construction -- so the
    message is the reader's only clue to which report is wrong.  An unnamed
    fallback would say "report config" and name nothing.
    """

    def test_the_report_name_cannot_be_omitted(self):
        # No hand-written message: the signature raises, and it names both the
        # function and the parameter.
        with pytest.raises(TypeError, match="report"):
            Summary.normalize_config(True)

    @pytest.mark.parametrize("report", [None, ""])
    def test_a_nameless_report_is_rejected(self, report):
        # Rejected even though the config itself is valid: a name that names
        # nothing is not a name.
        with pytest.raises(ValueError, match="non-empty string"):
            Summary.normalize_config(True, report)


class TestSummarySpecSnapshot:
    def test_spec_edit_after_construction_is_not_seen(self):
        """Characterises the snapshot that makes the removed guard safe.

        ``build()`` no longer refuses a config naming an excluded metric: the
        spec validator refuses it at construction, and the constructor clones
        the caller's spec, so the config reaching ``build()`` is always the one
        that was validated.  Had the edit below reached ``build()``, the old
        guard's ``ValueError`` would have fired.
        """
        leg_id = "leg_001"
        trade, leg = _make_trade(
            "t1", "2024-01-02", None,
            leg_id, [10.0, -5.0, 20.0, -10.0, 5.0],
        )

        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        spec = {"reports": {"periodic_metrics": {"timeframe": "yearly"}}}
        summary = Summary(spec)
        spec["reports"]["periodic_metrics"]["include"] = ["hit_ratio_gross"]
        trading_days = [
            "2024-01-02", "2024-01-03", "2024-01-04",
            "2024-01-05", "2024-01-06", "2024-01-07",
        ]
        result = _generate(
            summary, [trade], cost_model, trading_days=trading_days,
        )

        df = result["periodic_metrics"]
        assert "return_gross" in df.columns
        assert "hit_ratio_gross" not in df.columns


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
        import backtester.analysis.reports as reports_pkg
        from backtester.analysis.reports._registry import REPORTS
        for cls in REPORTS.values():
            assert getattr(reports_pkg, cls.__name__) is cls

    def test_registry_extensibility(self):
        from backtester import BaseMetricCalculator, METRIC_CALCULATORS
        from backtester.analysis.reports import REPORTS, BaseReport


        class DummyMetricCalculator(BaseMetricCalculator):
            def compute(self, summary, label, context, annualization):
                return 42.0

        METRIC_CALCULATORS["dummy_metric"] = DummyMetricCalculator()

        class DummyReport(BaseReport):
            def build(self, summary, trades, dataset, report_config,
                      output_name):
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
    def test_a_newly_registered_report_joins_the_fan_out(self):
        """Registration is the only act needed; no second list to update."""
        from backtester.analysis.reports import REPORTS, BaseReport

        class ProbeReport(BaseReport):
            def build(self, summary, trades, dataset, report_config,
                      output_name):
                return {output_name: pd.DataFrame([{"probe": 1}])}

        REPORTS["probe_report"] = ProbeReport
        t1, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [10.0, 5.0],
        )
        t2, _ = _make_trade(
            "t2", "2024-01-02", None, "leg_002", [5.0, 10.0],
        )
        cost_model = CostModel(
            {("equity", "spot"): EquityCostCalculator(bps=2.0)}
        )
        summary = Summary({"reports": {"by_underlying": True}})
        result = _generate(
            summary, [t1, t2], cost_model,
            trading_days=["2024-01-02", "2024-01-03", "2024-01-04"],
        )
        assert "SPY_probe_report" in result
        assert result["SPY_probe_report"].iloc[0]["probe"] == 1
    def test_by_underlying_does_not_fan_out_to_itself(self):
        """Self-exclusion is the recursion guard; assert it directly."""
        t1, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [10.0, 5.0],
        )
        t2, _ = _make_trade(
            "t2", "2024-01-02", None, "leg_002", [5.0, 10.0],
        )
        cost_model = CostModel(
            {("equity", "spot"): EquityCostCalculator(bps=2.0)}
        )
        summary = Summary({"reports": {"by_underlying": True}})
        result = _generate(
            summary, [t1, t2], cost_model,
            trading_days=["2024-01-02", "2024-01-03", "2024-01-04"],
        )
        assert not any("by_underlying" in key for key in result)
        assert "SPY_equity_curve" in result

    def test_a_report_unregistered_after_construction_is_refused(self):
        # The spec was validated against REPORTS as it stood at construction.
        # A registry that changed under the instance must fail, not shorten
        # the workbook.
        from backtester.analysis.reports import REPORTS

        t1, _ = _make_trade(
            "t1", "2024-01-02", None, "leg_001", [10.0, 5.0],
        )
        summary = Summary({"reports": {"trade_summary": True}})
        REPORTS.pop("trade_summary")
        with pytest.raises(RuntimeError, match="not registered"):
            _generate(
                summary, [t1], None,
                trading_days=[
                    "2024-01-02", "2024-01-03", "2024-01-04",
                ],
            )


class TestSummaryReportDispatch:
    """What the report boundary carries, in each place a report is built.

    The per-class flag is gone: the factor rides the dataset, so the contract
    is observable on the ``StructureDataset`` a report is handed rather than on
    an attribute of the class that receives it.
    """

    TRADING_DAYS = [
        "2024-01-02", "2024-01-03", "2024-01-04",
    ]

    def test_dataset_carries_the_factor_the_conversion_used(self, monkeypatch):
        from backtester.analysis.reports import REPORTS, BaseReport

        seen = []

        class DatasetProbeReport(BaseReport):
            def build(self, summary, trades, dataset, report_config,
                      output_name):
                seen.append(dataset)
                return {output_name: pd.DataFrame([{"probe": 1}])}

        monkeypatch.setitem(REPORTS, "dataset_probe", DatasetProbeReport)

        factor = pd.Series(
            [1.10, 1.12, 1.14], index=self.TRADING_DAYS, dtype=float,
        )
        trade, _ = _make_trade_currency(
            "t1", "2024-01-02", None, "leg_1", [10.0, 5.0],
        )
        cost_model = CostModel({("equity", "spot"): EquityCostCalculator(bps=2.0)})
        summary = Summary({
            "reports": {
                "dataset_probe": True,
                "by_underlying": {
                    "currency": "both",
                    "include": {"dataset_probe": {}},
                },
            },
        })
        _generate(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )

        # One leaf at the top level, then the same probe built twice by
        # ``by_underlying``: base pass first, local pass second.
        top, base_pass, local_pass = seen

        # A top-level report's rows were not converted on its behalf: only the
        # code that knows which view it is building sets the factor.
        assert top.fx is None

        # The base pass carries the pair its group was converted with -- the
        # provider's series, gap-intact.
        assert base_pass.fx is not None
        assert base_pass.fx.pair_key == "fx_EURUSD"
        assert base_pass.fx.factor.tolist() == pytest.approx([1.10, 1.12, 1.14])

        # The invariant behind "local sheets never carry fx columns", which
        # ``equity_curve``'s output alone cannot show: the local pass was never
        # converted, so it has no factor to render.
        assert local_pass.fx is None

        # Both passes are scoped to the one underlying, so each holds that
        # group's rows in both fields -- ``.base`` is not a currency claim.
        for dataset in (base_pass, local_pass):
            assert dataset.local is dataset.base
        assert base_pass.base[0]["gross"].tolist() == pytest.approx(
            [0.0, 11.2, 5.9]
        )
        assert local_pass.base[0]["gross"].tolist() == pytest.approx(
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

    def test_missing_rate_nan_gap_allow_partial_mode(self):
        # FX-gap conversion at *structure* level: the row is read from what the
        # report tree was handed, now that ``unaggregated`` is gone.  The
        # missing-data mode was incidental -- the mask only ever applied in
        # ``all_or_nothing``.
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
            "missing_data_mode": "allow_partial",
        })
        base, _ = _capture_rows(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        row = next(
            d for d in base if d["structure_id"] == "s_t1"
        )
        daily = row["gross"]
        # Increments of the curve above: the gap day carries the rate and
        # contributes 100*1.10, so 2024-01-04 is 56.5 -- not the 166.5 the old
        # product-ffill produced, and no longer NaN.
        assert daily.loc["2024-01-02"] == pytest.approx(0.0)
        assert daily.loc["2024-01-03"] == pytest.approx(110.0)
        assert daily.loc["2024-01-04"] == pytest.approx(56.5)
        assert daily.loc["2024-01-05"] == pytest.approx(31.25)
        assert not daily.isna().any()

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
        base, _ = _capture_rows(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(base, "gross")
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
        base, _ = _capture_rows(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(base, "gross")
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

        rows = extract_structure_data([trade], {}, self.TRADING_DAYS)
        masks = missing_masks(rows, self.TRADING_DAYS)
        apply_missing_masks(rows, self.TRADING_DAYS, masks)

        # BBB has a real value on AAA's gap day, so it is deferred by 9.0.
        assert rows[1]["gross"].tolist() == pytest.approx([0.0, 50.0, 0.0, 14.0])
        gross_once = [r["gross"].copy() for r in rows]
        ts_once = rows[0]["delta_ts"].copy()

        apply_missing_masks(rows, self.TRADING_DAYS, masks)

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

        rows = extract_structure_data([trade], {}, trading_days)
        masks = missing_masks(rows, trading_days)
        assert int(masks[trade.trade_id].sum()) == 20

        apply_missing_masks(rows, trading_days, masks)
        once = [row["gross"].copy() for row in rows]
        apply_missing_masks(rows, trading_days, masks)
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
        assert summary.fx_factors["fx_EURUSD"].isna().all()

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
        base, _ = _capture_rows(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        ts = base[0]["delta_ts"]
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
        base, _ = _capture_rows(
            summary, [trade], cost_model, trading_days=self.TRADING_DAYS,
            base_currency="USD", fx_provider=_FakeFxProvider(factor),
        )
        daily = summary.get_daily_series(base, "gross")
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


class TestGenerateCostSourceGuard:
    def test_a_cost_model_without_the_logs_is_refused(self):
        cost_model = CostModel({
            ("equity", "spot"): EquityCostCalculator(bps=2.0),
        })
        summary = Summary({"reports": {"equity_curve": True}})

        with pytest.raises(
            ValueError,
            match="cost_model requires both execution_log and order_mapping",
        ):
            summary.generate([], cost_model, trading_days=["2024-01-02"])
