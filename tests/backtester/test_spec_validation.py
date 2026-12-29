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
)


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

        REPORTS["no_schema"] = NoSchemaReport
        with pytest.raises(ValueError, match="include"):
            Summary({
                "reports": {"no_schema": {"include": ["anything"]}},
            })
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
    def test_a_metric_registered_later_is_accepted(self):
        from backtester import BaseMetricCalculator

        class DummyCalculator(BaseMetricCalculator):
            def compute(self, summary, label, context, annualization):
                return 0.0

        METRIC_CALCULATORS["dummy_metric"] = DummyCalculator()
        # The vocabulary is computed on access, so it includes a metric
        # registered after the class body ran.
        Summary({
            "reports": {"metrics": {"include": ["dummy_metric_gross"]}},
        })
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


class TestSummaryConstructionGuards:
    def test_a_non_dict_spec_names_the_type(self):
        with pytest.raises(TypeError, match="must be a dict, got str"):
            Summary("x")

    def test_a_list_reports_value_is_refused(self):
        with pytest.raises(TypeError, match="'reports' must be a dict, got list"):
            Summary({"reports": []})
