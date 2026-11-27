"""The synthesis stage: additive rules over a day's action-group records.

Synthesis may only **add**.  A rule receives the day-scoped records and returns
newly created ActionGroups, which the log stamps; removal is inexpressible
rather than checked.
"""

import dataclasses

import pytest

from backtester.action_group_log import ActionGroupLog
from backtester.actions import (
    Action,
    ActionGroup,
    ActionType,
    AggregationContext,
    ContractSpec,
    LegSpec,
    PROVENANCE_AUTO_UNWIND_RULE,
    PROVENANCE_SIGNAL,
    Side,
    StructureSpec,
    TradeSpec,
)
from backtester.identifiers import ClassTicker, Ticker
from backtester.position_book import PositionBook
from backtester.synthesis import Synthesis


def _group(ticker="SPY", size=100, *, provenance=PROVENANCE_SIGNAL):
    spec = ContractSpec(
        class_ticker=ClassTicker(ticker), ticker=Ticker(ticker)
    )
    structure = StructureSpec(
        legs=(LegSpec(spec, Side.LONG, size),)
    )
    return ActionGroup(
        provenance=provenance,
        actions=(Action(type=ActionType.NEW, spec=TradeSpec(
            structures=(structure,))),),
    )


def _rule_group(ticker="QQQ", size=50):
    """A group as a rule emits it: no stamp, mechanical provenance."""
    return _group(ticker, size, provenance=PROVENANCE_AUTO_UNWIND_RULE)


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
            [_group("SPY"), _group("QQQ")], "2024-01-08"
        )

        out = Synthesis(()).run(before, _ctx(log))

        assert [id(record) for record in out] == [
            id(record) for record in before
        ]
        assert len(log) == 2

    def test_one_rule_adds_a_stamped_group(self):
        log = ActionGroupLog()
        seeded = log.append_many([_group("SPY")], "2024-01-08")
        added = _rule_group("QQQ", 50)

        def rule(records, ctx):
            assert records == seeded
            return [added]

        out = Synthesis((rule,)).run(seeded, _ctx(log))

        assert out[:1] == seeded
        (new_record,) = out[1:]
        assert new_record.action_group is not added
        assert new_record.action_group.action_group_id
        assert new_record.action_group.emission_date == "2024-01-08"
        assert len(new_record.action_ids) == len(added.actions)
        assert log.records[-1] is new_record

    def test_two_rules_compose_in_order_and_see_the_earlier_record(self):
        log = ActionGroupLog()
        seeded = log.append_many([_group("SPY")], "2024-01-08")
        seen = []

        def first(records, ctx):
            seen.append(("first", len(records), len(ctx.action_group_log)))
            return [_rule_group("QQQ", 50)]

        def second(records, ctx):
            seen.append(("second", len(records), len(ctx.action_group_log)))
            assert records[-1].action_group.emission_date == "2024-01-08"
            return []

        out = Synthesis((first, second)).run(seeded, _ctx(log))

        assert seen == [("first", 1, 1), ("second", 2, 2)]
        assert len(out) == 2
        assert len(log) == 2

    def test_a_rule_may_not_stamp_its_group(self):
        log = ActionGroupLog()
        seeded = log.append_many([_group("SPY")], "2024-01-08")
        with_id = dataclasses.replace(_rule_group(), action_group_id="abc")
        with_date = dataclasses.replace(
            _rule_group(), emission_date="2024-01-08"
        )

        with pytest.raises(ValueError, match="action_group_id is assigned"):
            Synthesis((lambda records, ctx: [with_id],)).run(
                seeded, _ctx(log)
            )
        with pytest.raises(ValueError, match="emission_date is assigned"):
            Synthesis((lambda records, ctx: [with_date],)).run(
                seeded, _ctx(log)
            )
        assert len(log) == 1

    def test_a_non_callable_rule_is_rejected_at_construction(self):
        with pytest.raises(TypeError, match="not callable"):
            Synthesis(("scaling",))

    def test_no_rules_runs_nothing(self):
        log = ActionGroupLog()
        seeded = log.append_many([_group("SPY")], "2024-01-08")

        out = Synthesis().run(seeded, _ctx(log))

        assert out == seeded
        assert len(log) == 1

    def test_records_are_day_scoped_while_the_log_is_run_cumulative(self):
        log = ActionGroupLog()
        log.append_many([_group("SPY")], "2024-01-05")
        today = log.append_many(
            [_group("SPY"), _group("QQQ")], "2024-01-08"
        )
        seen = []

        def rule(records, ctx):
            seen.append(
                [record.action_group.emission_date for record in records]
            )
            return []

        Synthesis((rule,)).run(today, _ctx(log, "2024-01-08"))

        assert seen == [["2024-01-08", "2024-01-08"]]
        assert [
            record.action_group.emission_date for record in log.records
        ] == ["2024-01-05", "2024-01-08", "2024-01-08"]

    def test_a_rule_that_returns_nothing_changes_nothing(self):
        log = ActionGroupLog()
        seeded = log.append_many([_group("SPY")], "2024-01-08")

        out = Synthesis((lambda records, ctx: [],)).run(seeded, _ctx(log))

        assert out == seeded
        assert len(log) == 1
