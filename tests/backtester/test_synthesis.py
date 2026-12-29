"""The synthesis stage: additive rules over a day's action-group records.

Synthesis may only **add**.  A rule receives the day-scoped records and returns
newly created ActionGroups, which the log stamps; removal is inexpressible
rather than checked.
"""

import dataclasses
import functools

import pytest

from backtester.pipeline.synthesis import Synthesis, SynthesisRule
from backtester import (
    Action,
    ActionGroup,
    ActionGroupLog,
    ActionType,
    AggregationContext,
    ClassTicker,
    ContractSpec,
    LegSpec,
    PositionBook,
    PROVENANCE_SIGNAL,
    Side,
    StructureSpec,
    Ticker,
    TradeSpec,
)


def _group(ticker="SPY", size=100):
    spec = ContractSpec(
        class_ticker=ClassTicker(ticker), ticker=Ticker(ticker)
    )
    structure = StructureSpec(
        legs=(LegSpec(spec, Side.LONG, size),)
    )
    return ActionGroup(
        actions=(Action(type=ActionType.NEW, spec=TradeSpec(
            structures=(structure,))),),
    )


def _rule_group(ticker="QQQ", size=50):
    """A group as a rule emits it: no stamp, no declared provenance."""
    return _group(ticker, size)


def _ctx(log, date="2024-01-08"):
    return AggregationContext(
        date=date,
        action_group_log=log,
        execution_log=None,
        position_book=PositionBook(),
        calendar=None,
        config=None,
    )


class TestSynthesisRun:
    def test_no_rules_returns_the_input_records(self):
        log = ActionGroupLog()
        before = log.append_many(
            [_group("SPY"), _group("QQQ")],
            "2024-01-08",
            provenance=PROVENANCE_SIGNAL,
        )

        out = Synthesis(()).run(before, _ctx(log))

        assert [id(record) for record in out] == [
            id(record) for record in before
        ]
        assert len(log) == 2
        # The signal's own emissions are stamped "signal".
        assert {r.action_group.provenance for r in before} == {
            PROVENANCE_SIGNAL
        }

    def test_one_rule_adds_a_stamped_group(self):
        log = ActionGroupLog()
        seeded = log.append_many(
            [_group("SPY")], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )
        added = _rule_group("QQQ", 50)

        def scaling(records, ctx):
            assert records == seeded
            return [added]

        out = Synthesis((SynthesisRule("scaling", scaling),)).run(
            seeded, _ctx(log)
        )

        assert out[:1] == seeded
        (new_record,) = out[1:]
        assert new_record.action_group is not added
        assert new_record.action_group.action_group_id
        assert new_record.action_group.emission_date == "2024-01-08"
        assert len(new_record.action_ids) == len(added.actions)
        assert log.records[-1] is new_record
        # Stamped by the log with the rule's declared name.
        assert new_record.action_group.provenance == "scaling"

    def test_two_rules_compose_in_order_and_see_the_earlier_record(self):
        log = ActionGroupLog()
        seeded = log.append_many(
            [_group("SPY")], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )
        seen = []

        def first(records, ctx):
            seen.append(("first", len(records), len(ctx.action_group_log)))
            return [_rule_group("QQQ", 50)]

        def second(records, ctx):
            seen.append(("second", len(records), len(ctx.action_group_log)))
            assert records[-1].action_group.emission_date == "2024-01-08"
            return []

        rules = (
            SynthesisRule("first", first),
            SynthesisRule("second", second),
        )
        out = Synthesis(rules).run(seeded, _ctx(log))

        assert seen == [("first", 1, 1), ("second", 2, 2)]
        assert len(out) == 2
        assert len(log) == 2

    def test_a_rule_may_not_stamp_its_group(self):
        log = ActionGroupLog()
        seeded = log.append_many(
            [_group("SPY")], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )
        with_id = dataclasses.replace(_rule_group(), action_group_id="abc")
        with_date = dataclasses.replace(
            _rule_group(), emission_date="2024-01-08"
        )
        stamping_id = SynthesisRule(
            "scaling", lambda records, ctx: [with_id]
        )
        stamping_date = SynthesisRule(
            "scaling", lambda records, ctx: [with_date]
        )

        with pytest.raises(ValueError, match="action_group_id is assigned"):
            Synthesis((stamping_id,)).run(seeded, _ctx(log))
        with pytest.raises(ValueError, match="emission_date is assigned"):
            Synthesis((stamping_date,)).run(seeded, _ctx(log))
        assert len(log) == 1

    def test_a_non_rule_element_is_rejected_at_construction(self):
        with pytest.raises(TypeError, match="not a SynthesisRule"):
            Synthesis(("scaling",))

    def test_no_rules_runs_nothing(self):
        log = ActionGroupLog()
        seeded = log.append_many(
            [_group("SPY")], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )

        out = Synthesis().run(seeded, _ctx(log))

        assert out == seeded
        assert len(log) == 1

    def test_records_are_day_scoped_while_the_log_is_run_cumulative(self):
        log = ActionGroupLog()
        log.append_many(
            [_group("SPY")], "2024-01-05", provenance=PROVENANCE_SIGNAL
        )
        today = log.append_many(
            [_group("SPY"), _group("QQQ")],
            "2024-01-08",
            provenance=PROVENANCE_SIGNAL,
        )
        seen = []

        def scaling(records, ctx):
            seen.append(
                [record.action_group.emission_date for record in records]
            )
            return []

        Synthesis((SynthesisRule("scaling", scaling),)).run(
            today, _ctx(log, "2024-01-08")
        )

        assert seen == [["2024-01-08", "2024-01-08"]]
        assert [
            record.action_group.emission_date for record in log.records
        ] == ["2024-01-05", "2024-01-08", "2024-01-08"]

    def test_a_rule_that_returns_nothing_changes_nothing(self):
        log = ActionGroupLog()
        seeded = log.append_many(
            [_group("SPY")], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )
        rule = SynthesisRule("scaling", lambda records, ctx: [])

        out = Synthesis((rule,)).run(seeded, _ctx(log))

        assert out == seeded
        assert len(log) == 1


class TestRuleNames:
    """A rule declares the label the log stamps; nothing is resolved."""

    def test_a_plain_function_is_not_a_rule(self):
        def auto_unwind(records, ctx):
            return []

        with pytest.raises(TypeError, match="not a SynthesisRule"):
            Synthesis((auto_unwind,))

    def test_a_name_attribute_is_ignored(self):
        class Rule:
            name = "scaling"

            def __call__(self, records, ctx):
                return []

        with pytest.raises(TypeError, match="not a SynthesisRule"):
            Synthesis((Rule(),))
        # Wrapped, the declared name is the identity; the attribute is never
        # read.
        assert SynthesisRule("declared", Rule()).name == "declared"

    def test_a_partials_function_name_has_no_effect(self):
        def auto_unwind(records, ctx, *, threshold):
            return []

        fn = functools.partial(auto_unwind, threshold=1.0)

        assert SynthesisRule("roll", fn).name == "roll"

    def test_a_bare_callable_instance_is_not_a_rule(self):
        class Unnamed:
            def __call__(self, records, ctx):
                return []

        with pytest.raises(TypeError, match="not a SynthesisRule"):
            Synthesis((Unnamed(),))

    def test_the_declared_name_is_what_gets_stamped(self):
        log = ActionGroupLog()
        seeded = log.append_many(
            [_group("SPY")], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )

        class ScalingRule:
            name = "ignored"

            def __call__(self, records, ctx):
                return [_rule_group("QQQ", 50)]

        rule = SynthesisRule("scaling_rule", ScalingRule())
        out = Synthesis((rule,)).run(seeded, _ctx(log))

        assert out[-1].action_group.provenance == "scaling_rule"

    def test_duplicate_names_are_rejected(self):
        def auto_unwind(records, ctx):
            return []

        def other(records, ctx):
            return []

        first = SynthesisRule("auto_unwind", auto_unwind)
        second = SynthesisRule("auto_unwind", other)
        with pytest.raises(ValueError, match="distinct"):
            Synthesis((first, second))


class TestSynthesisRule:
    """Identity is constructed, so it is validated at construction."""

    @staticmethod
    def _fn(records, ctx):
        return []

    @pytest.mark.parametrize("name", ["", None])
    def test_a_missing_name_is_rejected(self, name):
        with pytest.raises(ValueError, match="non-empty string"):
            SynthesisRule(name, self._fn)

    def test_a_non_callable_fn_is_rejected(self):
        with pytest.raises(TypeError, match="must be callable"):
            SynthesisRule("roll", 42)

    def test_one_class_may_back_two_named_rules(self):
        class Scaling:
            def __call__(self, records, ctx):
                return []

        first = SynthesisRule("scaling_a", Scaling())
        second = SynthesisRule("scaling_b", Scaling())

        assert len(Synthesis((first, second))._rules) == 2
