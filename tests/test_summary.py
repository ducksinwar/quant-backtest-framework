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
from backtester.analysis.metrics_registry import compute_metrics_row
from backtester.analysis.missing_data import apply_missing_masks, missing_masks
from backtester.analysis.reports import DrawdownTableReport
from backtester.analysis.structure_dataset import extract_structure_data
from backtester.pipeline.execution_log import ExecutionGroupLog


def _generate(summary, trades, cost_model, **kwargs):
    """``Summary.generate`` with empty execution sources unless supplied."""
    if cost_model is not None:
        kwargs.setdefault("execution_log", ())
        kwargs.setdefault("order_mapping", OrderMapping())
    return summary.generate(trades, cost_model, **kwargs)


def _capture_rows(summary, trades, cost_model, **kwargs):
    """Run once with a probe report and return ``(base, local)`` rows.

    The two lists the report tree is handed -- the same objects the reports
    read.

    The probe is injected *after* construction on purpose: it lives for one
    run, the spec has already passed validation, and the name is in ``REPORTS``
    when the tree looks it up.  A second ``Summary`` would lose the run state
    (``_trading_days``, ``_missing_mode``) the caller's own ``get_daily_series``
    reads, so the given instance is the one that runs.
    """
    from backtester.analysis.reports import REPORTS, BaseReport

    captured = {}

    class RowProbeReport(BaseReport):
        def build(self, summary, trades, dataset, report_config,
                  output_name):
            captured["base"] = dataset.base
            captured["local"] = dataset.local
            return {output_name: pd.DataFrame([{"probe": True}])}

    reports_spec = summary._reports_spec
    REPORTS["row_probe"] = RowProbeReport
    try:
        summary._reports_spec = {**reports_spec, "row_probe": True}
        _generate(summary, trades, cost_model, **kwargs)
    finally:
        summary._reports_spec = reports_spec
        del REPORTS["row_probe"]
    return captured["base"], captured["local"]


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


class TestSummarySpecValidation:
    """A mistyped spec fails at construction instead of shortening a workbook.

    One test per rule.  The two acceptance cases matter as much as the
    rejections: a validator that forgot either ``filter`` exemption would make
    every filtered spec unusable.
    """

    def test_unknown_report_name_is_rejected(self):
        with pytest.raises(ValueError, match="equity_curv"):
            Summary({"reports": {"equity_curv": True}})

    def test_unlabelled_metric_is_rejected(self):
        for metric in ("sharpe", "max_drawdown"):
            with pytest.raises(ValueError, match=metric):
                Summary({"reports": {"metrics": {"include": [metric]}}})

    def test_unknown_include_key_is_rejected(self):
        with pytest.raises(ValueError, match="not_a_column"):
            Summary({
                "reports": {"trade_summary": {"include": ["not_a_column"]}},
            })

    def test_equity_curve_rejects_a_metrics_include_key(self):
        with pytest.raises(ValueError, match="sharpe_gross"):
            Summary({
                "reports": {"equity_curve": {"include": ["sharpe_gross"]}},
            })

    def test_capital_is_valid_for_metrics_only(self):
        Summary({"reports": {"metrics": {"include": ["capital"]}}})
        with pytest.raises(ValueError, match="capital"):
            Summary({
                "reports": {"periodic_metrics": {"include": ["capital"]}},
            })

    def test_by_underlying_include_must_name_a_real_report(self):
        with pytest.raises(ValueError, match="nosuch_report"):
            Summary({
                "reports": {
                    "by_underlying": {"include": {"nosuch_report": True}},
                },
            })

    def test_by_underlying_include_cannot_name_itself(self):
        with pytest.raises(ValueError, match="by_underlying"):
            Summary({
                "reports": {
                    "by_underlying": {"include": {"by_underlying": True}},
                },
            })

    def test_by_underlying_sub_config_is_validated_recursively(self):
        # The key check alone lets this through, and then ``metrics`` builds an
        # empty ``label_include`` and emits no sheet.
        with pytest.raises(ValueError, match="sharpe"):
            Summary({
                "reports": {
                    "by_underlying": {
                        "include": {"metrics": {"include": ["sharpe"]}},
                    },
                },
            })

    def test_bad_currency_is_rejected(self):
        with pytest.raises(ValueError, match="currency"):
            Summary({
                "reports": {"by_underlying": {"currency": "usd"}},
            })

    def test_a_non_callable_filter_is_rejected(self):
        with pytest.raises(ValueError, match="callable"):
            Summary({
                "reports": {"filter": "not callable", "trade_summary": True},
            })

    def test_a_non_callable_group_filter_is_rejected(self):
        with pytest.raises(ValueError, match="callable"):
            Summary({
                "reports": {
                    "grp": {
                        "filter": 42,
                        "reports": {"trade_summary": True},
                    },
                },
            })

    def test_a_root_filter_is_accepted(self):
        Summary({
            "reports": {"filter": lambda trade: True, "trade_summary": True},
        })

    def test_a_group_filter_alongside_a_report_is_accepted(self):
        Summary({
            "reports": {
                "grp": {
                    "filter": lambda trade: True,
                    "reports": {"trade_summary": True, "metrics": True},
                },
            },
        })

    def test_a_group_without_a_filter_is_rejected(self):
        with pytest.raises(ValueError, match="requires a 'filter'"):
            Summary({
                "reports": {
                    "grp": {"reports": {"trade_summary": True}},
                },
            })

    def test_a_group_with_a_none_filter_is_rejected(self):
        with pytest.raises(ValueError, match="callable"):
            Summary({
                "reports": {
                    "grp": {"filter": None, "reports": {"trade_summary": True}},
                },
            })

    def test_a_group_reports_value_must_be_a_dict(self):
        with pytest.raises(TypeError, match="must be a dict"):
            Summary({
                "reports": {
                    "grp": {
                        "filter": lambda trade: True,
                        "reports": ["trade_summary"],
                    },
                },
            })

    def test_a_non_dict_report_config_is_rejected(self):
        with pytest.raises(TypeError, match="trade_summary"):
            Summary({"reports": {"trade_summary": "yes"}})

    def test_an_output_spec_that_is_not_a_dict_is_refused(self):
        with pytest.raises(TypeError, match="output spec"):
            Summary({"output": "excel"})

    def test_an_unknown_output_spec_key_is_refused(self):
        with pytest.raises(ValueError, match="unknown output spec key"):
            Summary({"output": {"format": "csv", "fmt": "csv"}})

    def test_an_unknown_output_format_is_refused_at_construction(self):
        with pytest.raises(ValueError, match="unknown output format") as exc:
            Summary({"output": {"format": "json"}})
        assert "json" in str(exc.value)

    def test_an_empty_output_spec_is_refused(self):
        with pytest.raises(ValueError, match="output spec is empty"):
            Summary({"output": {}})

    def test_output_none_disables_output(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            "backtester.analysis.summary.write_results",
            lambda *args, **kwargs: calls.append(args),
        )
        summary = Summary({"output": None})

        _generate(summary, [], None, trading_days=[])

        assert calls == []

    def test_a_valid_nested_spec_is_accepted(self):
        Summary({
            "reports": {
                "equity_curve": {"include": ["gross", "net"]},
                "metrics": {"include": ["sharpe_gross", "capital"]},
                "periodic_metrics": {"include": ["max_drawdown_pct_net"]},
                "hit_ratio": {"include": ["gross", "total_trades"]},
                "drawdown_table": {"top_n": 3},
                "by_underlying": {
                    "currency": "both",
                    "include": {"metrics": {"include": ["calmar_net"]}},
                },
            },
        })

    def test_annualization_below_one_is_rejected(self):
        # ``np.sqrt(0)`` divides, so Sharpe came back inf/nan in a sheet.
        for report in ("metrics", "periodic_metrics"):
            with pytest.raises(ValueError, match="at least 1"):
                Summary({"reports": {report: {"annualization": 0}}})

    def test_annualization_above_a_daily_calendar_is_rejected(self):
        for report in ("metrics", "periodic_metrics"):
            with pytest.raises(ValueError, match="at most 365"):
                Summary({"reports": {report: {"annualization": 366}}})

    def test_top_n_zero_is_rejected(self):
        with pytest.raises(ValueError, match="at least 1"):
            Summary({"reports": {"drawdown_table": {"top_n": 0}}})

    def test_a_bool_is_not_an_integer(self):
        with pytest.raises(TypeError, match="must be an int"):
            Summary({"reports": {"metrics": {"annualization": True}}})

    def test_a_float_is_not_an_integer(self):
        with pytest.raises(TypeError, match="must be an int"):
            Summary({"reports": {"drawdown_table": {"top_n": 3.0}}})

    def test_a_string_annualization_is_rejected(self):
        with pytest.raises(TypeError, match="must be an int"):
            Summary({"reports": {"metrics": {"annualization": "252"}}})

    def test_the_annualization_bounds_are_accepted(self):
        for value in (1, 252, 365):
            Summary({"reports": {"metrics": {"annualization": value}}})

    def test_a_positive_top_n_is_accepted(self):
        Summary({"reports": {"drawdown_table": {"top_n": 3}}})

    def test_a_report_with_no_schema_rejects_any_key(self):
        from backtester.analysis.reports import REPORTS, BaseReport

        class NoSchemaReport(BaseReport):
            def build(self, summary, trades, dataset, report_config,
                      output_name):
                return {}

        try:
            REPORTS["no_schema"] = NoSchemaReport
            with pytest.raises(ValueError, match="include"):
                Summary({
                    "reports": {"no_schema": {"include": ["anything"]}},
                })
        finally:
            del REPORTS["no_schema"]

    def test_every_declared_include_token_is_accepted(self):
        """The cheap half of the duplication check.

        ``config_schema["include"]`` is a hand-written second expression of the
        strings ``build()`` branches on.  This pins the two together in the
        direction that matters: a vocabulary that shrank below what ``build``
        reads stops accepting a token the spec can legitimately name.
        """
        from backtester.analysis.reports import REPORTS
        from backtester.analysis.reports._schema import Tokens

        for name, report_cls in REPORTS.items():
            validator = report_cls.config_schema.get("include")
            if not isinstance(validator, Tokens):
                continue
            tokens = validator.tokens
            if callable(tokens):
                tokens = tokens()
            for token in sorted(tokens):
                Summary({"reports": {name: {"include": [token]}}})
            if tokens:
                outsider = "not_" + sorted(tokens)[0]
                with pytest.raises(ValueError, match=outsider):
                    Summary({"reports": {name: {"include": [outsider]}}})

    def test_a_cyclic_include_mapping_is_rejected(self):
        from backtester.analysis.reports import REPORTS, BaseReport
        from backtester.analysis.reports._schema import SubReports

        original = dict(REPORTS)

        class ProbeA(BaseReport):
            config_schema = {"include": SubReports()}

            def build(self, summary, trades, dataset, report_config,
                      output_name):
                return {}

        class ProbeB(BaseReport):
            config_schema = {"include": SubReports()}

            def build(self, summary, trades, dataset, report_config,
                      output_name):
                return {}

        try:
            REPORTS["probe_a"] = ProbeA
            REPORTS["probe_b"] = ProbeB
            with pytest.raises(
                ValueError, match="probe_a -> probe_b -> probe_a"
            ):
                Summary({
                    "reports": {
                        "probe_a": {
                            "include": {
                                "probe_b": {"include": {"probe_a": True}},
                            },
                        },
                    },
                })
        finally:
            REPORTS.clear()
            REPORTS.update(original)

    def test_a_metric_registered_later_is_accepted(self):
        from backtester import BaseMetricCalculator

        original = dict(METRIC_CALCULATORS)

        class DummyCalculator(BaseMetricCalculator):
            def compute(self, summary, label, context, annualization):
                return 0.0

        try:
            METRIC_CALCULATORS["dummy_metric"] = DummyCalculator()
            # The vocabulary is computed on access, so it includes a metric
            # registered after the class body ran.
            Summary({
                "reports": {"metrics": {"include": ["dummy_metric_gross"]}},
            })
        finally:
            METRIC_CALCULATORS.clear()
            METRIC_CALCULATORS.update(original)

    def test_a_none_report_config_is_rejected(self):
        with pytest.raises(TypeError, match="must be True or a dict"):
            Summary({"reports": {"equity_curve": None}})

    @pytest.mark.parametrize("report", ["equity_curve", "by_underlying"])
    def test_a_none_include_is_rejected(self, report):
        with pytest.raises(TypeError, match="include"):
            Summary({"reports": {report: {"include": None}}})

    def test_an_empty_token_include_is_rejected(self):
        with pytest.raises(ValueError, match="at least one key"):
            Summary({"reports": {"equity_curve": {"include": []}}})

    def test_an_empty_mapping_include_is_rejected(self):
        with pytest.raises(ValueError, match="at least one report"):
            Summary({"reports": {"by_underlying": {"include": {}}}})

    def test_an_unknown_config_key_is_rejected(self):
        with pytest.raises(ValueError, match="includ"):
            Summary({"reports": {"equity_curve": {"includ": ["gross"]}}})

    def test_an_unknown_group_key_is_rejected(self):
        with pytest.raises(ValueError, match="includ"):
            Summary({
                "reports": {
                    "grp": {
                        "filter": lambda trade: True,
                        "includ": [],
                        "reports": {"trade_summary": True},
                    },
                },
            })

    def test_an_unknown_spec_key_is_rejected(self):
        with pytest.raises(ValueError, match="report"):
            Summary({"report": {"equity_curve": True}})

    def test_every_schema_entry_is_a_config_value(self):
        from backtester.analysis.reports import REPORTS
        from backtester.analysis.reports._schema import ConfigValue

        for name, report_cls in REPORTS.items():
            for key, validator in report_cls.config_schema.items():
                assert isinstance(validator, ConfigValue), (name, key)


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
                None, None, None, 1_000_000.0, ["sharpe", "nope"], 252, None,
                "gross",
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

        original_calcs = dict(METRIC_CALCULATORS)
        original_reports = dict(REPORTS)

        try:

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
        finally:
            METRIC_CALCULATORS.clear()
            METRIC_CALCULATORS.update(original_calcs)
            REPORTS.clear()
            REPORTS.update(original_reports)

    def test_a_newly_registered_report_joins_the_fan_out(self):
        """Registration is the only act needed; no second list to update."""
        from backtester.analysis.reports import REPORTS, BaseReport

        original_reports = dict(REPORTS)

        class ProbeReport(BaseReport):
            def build(self, summary, trades, dataset, report_config,
                      output_name):
                return {output_name: pd.DataFrame([{"probe": 1}])}

        try:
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
        finally:
            REPORTS.clear()
            REPORTS.update(original_reports)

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
        saved = REPORTS.pop("trade_summary")
        try:
            with pytest.raises(RuntimeError, match="not registered"):
                _generate(
                    summary, [t1], None,
                    trading_days=[
                        "2024-01-02", "2024-01-03", "2024-01-04",
                    ],
                )
        finally:
            REPORTS["trade_summary"] = saved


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
