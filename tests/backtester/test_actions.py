"""Action schema, action-group log and position books."""

import dataclasses
import functools

import pytest

from backtester import (
    Action,
    ActionGroup,
    ActionGroupLog,
    ActionGroupRecord,
    ActionType,
    AggregationContext,
    ClassTicker,
    Contract,
    ContractSpec,
    ExecutionOutcome,
    Holding,
    LegSnapshot,
    LegSpec,
    LegState,
    PositionBook,
    PROVENANCE_SIGNAL,
    Side,
    StrategyStructure,
    StructureSnapshot,
    StructureSpec,
    Ticker,
    Trade,
    TradeSnapshot,
    TradeSpec,
)
from backtester.book.position_book import build_position_book
from backtester.pipeline.synthesis import Synthesis, SynthesisRule
from backtester.pipeline.execution_log import ExecutionGroupLog


def _spec(ticker="SPY", **kwargs):
    return ContractSpec(
        class_ticker=ClassTicker(ticker), ticker=Ticker(ticker), **kwargs
    )


def _leg(ticker="SPY", side=Side.LONG, size=1.0, tags=()):
    return LegSpec(_spec(ticker), side, size, tags)


def _structure(ticker="SPY", side=Side.LONG, size=1.0):
    return StructureSpec(legs=(_leg(ticker, side, size),))


def _action(**kwargs):
    return Action(**kwargs)


def _group(actions):
    return ActionGroup(
        actions=tuple(actions),
    )


def _unwind_group(structure_id=None, trade_id=None):
    return _group(
        (_action(type=ActionType.UNWIND, structure_id=structure_id,
                 trade_id=trade_id),),
    )


def _contract(ticker="SPY", asset_class="equity"):
    return Contract(
        class_ticker=ClassTicker(ticker),
        ticker=Ticker(ticker),
        asset_class=asset_class,
    )


def _snapshot_leg(ticker="SPY", size=100.0):
    return LegSnapshot(
        contract=_contract(ticker),
        size=size,
        entry_price=100.0,
        current_price=105.0,
        leg_id="L1",
    )


def _snapshot(trade_id="T1", structure_id="S1", ticker="SPY", size=100.0):
    leg = _snapshot_leg(ticker, size)
    structure = StructureSnapshot(legs=(leg,), structure_id=structure_id)
    trade = TradeSnapshot(trade_id=trade_id, structures=(structure,))
    return PositionBook(date="2024-01-05", trades=(trade,))


class TestActionTypeAndSide:
    def test_action_values_match_the_legacy_action_strings(self):
        assert [a.value for a in ActionType] == ["NEW", "UNWIND"]

    def test_action_accepts_its_string_value(self):
        assert ActionType("UNWIND") is ActionType.UNWIND
        assert ActionType("NEW") is ActionType.NEW

    def test_side_values(self):
        assert [s.value for s in Side] == ["LONG", "SHORT"]

    def test_provenance_is_assigned_by_the_log(self):
        # A signal owns neither the ids nor the provenance.
        assert _group((_action(type=ActionType.UNWIND),)).provenance is None

    @pytest.mark.parametrize(
        "declared", [PROVENANCE_SIGNAL, "scaling_rule", "", 123]
    )
    def test_a_signal_that_declares_provenance_raises(self, declared):
        with pytest.raises(ValueError, match="assigned by the log"):
            ActionGroup(
                provenance=declared,
                actions=(_action(type=ActionType.UNWIND),),
            )


class TestContractSpec:
    def test_is_frozen(self):
        spec = _spec()
        with pytest.raises(dataclasses.FrozenInstanceError):
            spec.ticker = "QQQ"

    def test_requires_a_non_empty_ticker(self):
        with pytest.raises(ValueError):
            ContractSpec(
                class_ticker=ClassTicker("SPY"), ticker=Ticker("")
            )
        with pytest.raises(ValueError):
            ContractSpec(
                class_ticker=ClassTicker(""), ticker=Ticker("SPY")
            )

    def test_advisory_hints_default_to_none(self):
        spec = ContractSpec(
            class_ticker=ClassTicker("ES"), ticker=Ticker("ES")
        )
        assert spec.underlying is None
        assert spec.asset_class is None
        assert spec.instrument is None
        assert spec.multiplier is None
        assert spec.currency is None

    def test_params_preserve_insertion_order(self):
        spec = ContractSpec(
            class_ticker=ClassTicker("SPX"), ticker=Ticker("SPX"),
            params=(("strike", 5000), ("expiry", "2025-12-19")),
        )
        assert list(spec.param_dict) == ["strike", "expiry"]

    @pytest.mark.parametrize(
        "key",
        [
            "class_ticker",
            "ticker",
            "size",
            "tags",
            "asset_class",
            "structure_id",
            "underlying",
            "instrument",
            "currency",
            "multiplier",
            "leg_id",
        ],
    )
    def test_reserved_leg_dict_keys_are_rejected_in_params(self, key):
        with pytest.raises(ValueError, match="reserved leg-dict key"):
            ContractSpec(
                class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
                params=((key, 1),),
            )

    def test_params_must_be_pairs(self):
        with pytest.raises(TypeError):
            ContractSpec(
                class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
                params=[("strike", 1)],
            )


class TestLegSpecSignMapping:
    def test_long_keeps_the_size(self):
        assert LegSpec(_spec(), Side.LONG, 100).signed_size == 100

    def test_short_negates_the_size(self):
        assert LegSpec(_spec(), Side.SHORT, 100).signed_size == -100

    def test_none_size_stays_none(self):
        assert LegSpec(_spec(), Side.LONG, None).signed_size is None

    def test_side_accepts_its_string_value(self):
        assert LegSpec(_spec(), "SHORT", 1).side is Side.SHORT

    def test_negative_size_is_rejected(self):
        with pytest.raises(ValueError, match="must be non-negative"):
            LegSpec(_spec(), Side.LONG, -100)

    def test_zero_and_positive_sizes_are_accepted(self):
        assert LegSpec(_spec(), Side.LONG, 0).size == 0
        assert LegSpec(_spec(), Side.LONG, 100).size == 100

    def test_tags_are_normalised_to_a_tuple(self):
        assert LegSpec(_spec(), Side.LONG, 1, ["hedge"]).tags == ("hedge",)

    def test_non_numeric_size_is_rejected(self):
        with pytest.raises(TypeError):
            LegSpec(_spec(), Side.LONG, "100")


class TestSpecObjects:
    def test_structure_spec_is_frozen(self):
        spec = _structure()
        with pytest.raises(dataclasses.FrozenInstanceError):
            spec.legs = ()

    def test_structure_spec_legs_must_hold_leg_specs(self):
        with pytest.raises(TypeError, match="LegSpec"):
            StructureSpec(legs=({"ticker": "SPY"},))

    def test_structure_tags_normalised(self):
        assert StructureSpec(legs=(), tags=["a"]).tags == ("a",)

    def test_reference_price_date_defaults_to_none_and_is_carried(self):
        assert StructureSpec(legs=()).reference_price_date is None
        assert (
            StructureSpec(
                legs=(), reference_price_date="2024-01-03"
            ).reference_price_date
            == "2024-01-03"
        )

    def test_trade_spec_structures_must_hold_structure_specs(self):
        with pytest.raises(TypeError, match="StructureSpec"):
            TradeSpec(structures=({"legs": []},))

    def test_trade_spec_normalises_and_holds_tags(self):
        spec = TradeSpec(structures=(_structure(),), tags=["t1", "t2"])
        assert spec.tags == ("t1", "t2")
        assert len(spec.structures) == 1


class TestActionShapeMatrix:
    """The construction-time matrix, row by row (unlisted shapes fail loud)."""

    def test_new_create_with_trade_spec(self):
        action = Action(
            type=ActionType.NEW,
            spec=TradeSpec(structures=(_structure(),)),
        )
        assert action.trade_id is None and action.size is None

    def test_new_extend_with_structure_spec(self):
        action = Action(
            type=ActionType.NEW, spec=_structure(), trade_id="T1"
        )
        assert action.structure_id is None

    def test_new_partial_add(self):
        action = Action(
            type=ActionType.NEW, trade_id="T1", structure_id="S1", size=5
        )
        assert action.spec is None

    def test_new_create_rejects_a_trade_id(self):
        with pytest.raises(ValueError, match="carries no trade_id"):
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=(_structure(),)),
                trade_id="T1",
            )

    def test_new_create_rejects_a_size(self):
        with pytest.raises(ValueError, match="carries no size"):
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=(_structure(),)),
                size=5,
            )

    def test_new_create_requires_structures(self):
        with pytest.raises(ValueError, match="at least one structure"):
            Action(type=ActionType.NEW, spec=TradeSpec())

    def test_new_create_structure_requires_legs(self):
        with pytest.raises(ValueError, match="at least one leg"):
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=(StructureSpec(legs=()),)),
            )

    def test_new_extend_requires_a_trade_id(self):
        with pytest.raises(ValueError, match="needs a trade_id"):
            Action(type=ActionType.NEW, spec=_structure())

    def test_new_extend_requires_legs(self):
        with pytest.raises(ValueError, match="at least one leg"):
            Action(
                type=ActionType.NEW,
                spec=StructureSpec(legs=()),
                trade_id="T1",
            )

    def test_new_with_neither_spec_nor_structure(self):
        with pytest.raises(ValueError, match="needs a TradeSpec"):
            Action(type=ActionType.NEW)

    def test_partial_add_needs_a_positive_size(self):
        with pytest.raises(ValueError, match="positive size"):
            Action(
                type=ActionType.NEW, trade_id="T1", structure_id="S1",
                size=0,
            )
        with pytest.raises(ValueError, match="positive size"):
            Action(type=ActionType.NEW, trade_id="T1", structure_id="S1")

    def test_partial_add_needs_a_trade_id(self):
        with pytest.raises(ValueError, match="needs trade_id"):
            Action(
                type=ActionType.NEW, structure_id="S1", size=5
            )

    def test_partial_add_rejects_a_spec(self):
        with pytest.raises(ValueError, match="carries no spec"):
            Action(
                type=ActionType.NEW, trade_id="T1", structure_id="S1",
                size=5, spec=_structure(),
            )

    def test_unwind_full_structure(self):
        action = Action(
            type=ActionType.UNWIND, trade_id="T1", structure_id="S1"
        )
        assert action.size is None

    def test_unwind_structure_requires_a_trade_id(self):
        with pytest.raises(ValueError, match="needs trade_id"):
            Action(type=ActionType.UNWIND, structure_id="S1")

    def test_unwind_partial_structure(self):
        action = Action(
            type=ActionType.UNWIND, trade_id="T1", structure_id="S1",
            size=40,
        )
        assert action.size == 40

    def test_unwind_whole_trade(self):
        Action(type=ActionType.UNWIND, trade_id="T1")

    def test_unwind_whole_book(self):
        Action(type=ActionType.UNWIND)

    def test_unwind_size_requires_a_structure(self):
        with pytest.raises(ValueError, match="requires a structure_id"):
            Action(type=ActionType.UNWIND, trade_id="T1", size=40)

    def test_unwind_size_must_be_positive(self):
        with pytest.raises(ValueError, match="positive amount"):
            Action(
                type=ActionType.UNWIND, trade_id="T1", structure_id="S1",
                size=0,
            )

    def test_unwind_rejects_a_spec(self):
        with pytest.raises(ValueError, match="carries no spec"):
            Action(
                type=ActionType.UNWIND, structure_id="S1", spec=_structure()
            )

    def test_spec_must_be_a_known_type(self):
        with pytest.raises(TypeError, match="Action.spec"):
            Action(type=ActionType.NEW, spec={"not": "a spec"})

    def test_size_must_be_numeric(self):
        with pytest.raises(TypeError, match="Action.size"):
            Action(
                type=ActionType.UNWIND, structure_id="S1", size="40"
            )

    def test_type_accepts_its_string_value(self):
        assert Action(type="UNWIND").type is ActionType.UNWIND


class TestActionGroup:
    def test_is_frozen(self):
        group = _group((_action(type=ActionType.UNWIND),))
        with pytest.raises(dataclasses.FrozenInstanceError):
            group.provenance = "scaling_rule"

    def test_requires_at_least_one_action(self):
        with pytest.raises(ValueError, match="at least one Action"):
            ActionGroup(actions=())

    def test_actions_must_hold_action_objects(self):
        with pytest.raises(TypeError, match="Action objects"):
            ActionGroup(
                actions=({"type": "UNWIND"},),
            )

    def test_signals_own_neither_id_nor_emission_date(self):
        group = _group((_action(type=ActionType.UNWIND),))
        assert group.action_group_id is None
        assert group.emission_date is None


class TestSchemaOnlyRecords:
    def test_action_group_record_wraps_a_group(self):
        group = _group((_action(type=ActionType.UNWIND, action_id="a1"),))
        record = ActionGroupRecord(action_group=group)
        assert record.outcome is None
        assert record.per_action_fill_status == {}


class TestActionGroupRecord:
    def _record(self):
        group = _group((_action(type=ActionType.UNWIND, action_id="a1"),))
        return ActionGroupRecord(action_group=group)

    def test_an_unstamped_action_is_refused(self):
        group = _group((_action(type=ActionType.UNWIND),))
        with pytest.raises(ValueError, match="unstamped action"):
            ActionGroupRecord(action_group=group)

    def test_action_ids_are_read_only(self):
        record = self._record()
        with pytest.raises(AttributeError):
            record.action_ids = ("a2",)

    def test_outcome_and_fill_status_are_read_only(self):
        record = self._record()
        with pytest.raises(AttributeError):
            record.outcome = ExecutionOutcome.FILLED
        with pytest.raises(AttributeError):
            record.per_action_fill_status = {}

    def test_finalize_is_write_once(self):
        record = self._record()
        record.finalize(ExecutionOutcome.FILLED, {"a1": {}})
        with pytest.raises(RuntimeError, match="write-once"):
            record.finalize(ExecutionOutcome.FILLED, {"a1": {}})

    def test_requires_an_execution_outcome(self):
        record = self._record()
        with pytest.raises(TypeError, match="ExecutionOutcome"):
            record.finalize("FILLED", {"a1": {}})

    def test_filled_requires_every_action_key(self):
        record = self._record()
        with pytest.raises(ValueError, match="key every action_id"):
            record.finalize(ExecutionOutcome.FILLED, {})

    def test_blocked_requires_an_empty_fill_status(self):
        record = self._record()
        with pytest.raises(ValueError, match="blocked group"):
            record.finalize(ExecutionOutcome.BLOCKED, {"a1": {}})

    def test_failed_validation_leaves_the_record_unfinalized(self):
        record = self._record()
        with pytest.raises(ValueError, match="key every action_id"):
            record.finalize(ExecutionOutcome.FILLED, {})
        # The sentinel is set only on success, so a later valid call works.
        record.finalize(ExecutionOutcome.FILLED, {"a1": {}})
        assert record.outcome is ExecutionOutcome.FILLED
        assert record.per_action_fill_status == {"a1": {}}

    def test_finalize_records_facts_for_each_outcome(self):
        filled = self._record()
        filled.finalize(ExecutionOutcome.FILLED, {"a1": {"T1": {"S1": ()}}})
        assert filled.outcome is ExecutionOutcome.FILLED
        assert filled.per_action_fill_status == {"a1": {"T1": {"S1": ()}}}

        blocked = self._record()
        blocked.finalize(ExecutionOutcome.BLOCKED, {})
        assert blocked.outcome is ExecutionOutcome.BLOCKED
        assert blocked.per_action_fill_status == {}


class TestActionGroupLogAppend:
    def test_append_stamps_id_and_emission_date(self):
        log = ActionGroupLog()
        record = log.append(
            _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
        )
        assert len(record.action_group.action_group_id) == 32
        int(record.action_group.action_group_id, 16)
        assert record.action_group.emission_date == "2024-01-02"
        assert record.outcome is None
        assert record.per_action_fill_status == {}
        assert len(record.action_ids) == 1

    def test_append_refuses_a_preset_action_id(self):
        log = ActionGroupLog()
        group = _group(
            (_action(type=ActionType.UNWIND, action_id="a1"),)
        )
        with pytest.raises(
            ValueError, match="action_id is assigned by the log"
        ):
            log.append(group, "2024-01-02", provenance=PROVENANCE_SIGNAL)

    def test_append_many_preserves_order(self):
        log = ActionGroupLog()
        records = log.append_many(
            [
                _group(
                    (_action(
                        type=ActionType.NEW,
                        spec=TradeSpec(structures=(_structure(),)),
                    ),)
                ),
                _unwind_group(),
            ],
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        assert [r.action_group.actions[0].type for r in records] == [
            ActionType.NEW,
            ActionType.UNWIND,
        ]
        assert len(log) == 2

    def test_signal_assigned_id_is_rejected(self):
        log = ActionGroupLog()
        stamped = ActionGroup(
            actions=(_action(type=ActionType.UNWIND),),
            action_group_id="abc",
        )
        with pytest.raises(ValueError, match="assigned by the log"):
            log.append(stamped, "2024-01-02", provenance=PROVENANCE_SIGNAL)

    def test_signal_assigned_emission_date_is_rejected(self):
        log = ActionGroupLog()
        stamped = ActionGroup(
            actions=(_action(type=ActionType.UNWIND),),
            emission_date="2024-01-02",
        )
        with pytest.raises(ValueError, match="assigned by the log"):
            log.append(stamped, "2024-01-03", provenance=PROVENANCE_SIGNAL)

    def test_empty_emission_date_is_rejected(self):
        with pytest.raises(ValueError, match="emission_date"):
            ActionGroupLog().append(
                _unwind_group(), "", provenance=PROVENANCE_SIGNAL
            )

    def test_a_signal_emission_is_stamped_signal(self):
        log = ActionGroupLog()
        record = log.append(
            _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
        )
        assert record.action_group.provenance == PROVENANCE_SIGNAL

    def test_an_emission_carries_the_emitters_name(self):
        log = ActionGroupLog()
        record = log.append(
            _unwind_group(), "2024-01-02", provenance="auto_unwind_rule"
        )
        assert record.action_group.provenance == "auto_unwind_rule"

    def test_append_many_stamps_the_callers_name_throughout(self):
        log = ActionGroupLog()
        records = log.append_many(
            [_unwind_group(), _unwind_group()],
            "2024-01-02",
            provenance="roll",
        )
        assert len(records) == 2
        assert {r.action_group.provenance for r in records} == {"roll"}

    @pytest.mark.parametrize("provenance", ["", None])
    def test_a_missing_provenance_is_rejected(self, provenance):
        """The log decides what may be written; empty is not an identity."""
        with pytest.raises(
            ValueError, match="provenance must be a non-empty string"
        ):
            ActionGroupLog().append(
                _unwind_group(), "2024-01-02", provenance=provenance
            )

    def test_omitting_provenance_is_a_typing_error(self):
        """No default: the caller states the emitter."""
        with pytest.raises(TypeError):
            ActionGroupLog().append(_unwind_group(), "2024-01-02")

    def test_append_many_omitting_provenance_is_a_typing_error(self):
        """The batch form states the emitter exactly as the single form does."""
        with pytest.raises(TypeError):
            ActionGroupLog().append_many([_unwind_group()], "2024-01-02")

    def test_provenance_is_keyword_only(self):
        """Two adjacent ``str`` parameters must not be positionally swappable."""
        with pytest.raises(TypeError):
            ActionGroupLog().append(
                _unwind_group(), "2024-01-02", PROVENANCE_SIGNAL
            )
        with pytest.raises(TypeError):
            ActionGroupLog().append_many(
                [_unwind_group()], "2024-01-02", PROVENANCE_SIGNAL
            )


class TestSynthesisRuleNames:
    """The provenance label identifies exactly one emitter."""

    def test_two_rules_with_the_same_name_are_rejected(self):
        def auto_unwind(records, ctx):
            return []

        def also_auto_unwind(records, ctx):
            return []

        first = SynthesisRule("auto_unwind", auto_unwind)
        second = SynthesisRule("auto_unwind", also_auto_unwind)
        with pytest.raises(ValueError, match="distinct"):
            Synthesis((first, second))

    def test_distinct_names_are_accepted(self):
        def one(records, ctx):
            return []

        def two(records, ctx):
            return []

        rules = (SynthesisRule("one", one), SynthesisRule("two", two))
        assert len(Synthesis(rules)._rules) == 2

    def test_a_rule_declaring_signal_is_rejected(self):
        """The signal's own label is not available to a rule."""

        def signal(records, ctx):
            return []

        with pytest.raises(ValueError, match="is reserved") as exc:
            SynthesisRule(PROVENANCE_SIGNAL, signal)
        assert repr(signal) in str(exc.value)

    def test_a_partial_is_legal_under_a_declared_name(self):
        """A partial's wrapped name is never consulted, so it needs a name."""

        def roll(records, ctx, *, days):
            return [_unwind_group()]

        rule = SynthesisRule("roll_5d", functools.partial(roll, days=5))
        log = ActionGroupLog()
        seeded = log.append_many(
            [_unwind_group()], "2024-01-08", provenance=PROVENANCE_SIGNAL
        )
        ctx = AggregationContext(
            date="2024-01-08",
            action_group_log=log,
            execution_log=None,
            position_book=PositionBook(),
            calendar=None,
            config=None,
        )

        out = Synthesis((rule,)).run(seeded, ctx)

        assert out[-1].action_group.provenance == "roll_5d"


class TestActionGroupLogLookups:
    """One id index and two scope scans: the log keeps no scope index."""

    def _log(self):
        log = ActionGroupLog()
        log.append(
            _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
        )
        log.append(
            _unwind_group(structure_id="S1", trade_id="T1"),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        log.append(
            _unwind_group(), "2024-01-03", provenance=PROVENANCE_SIGNAL
        )
        log.append(
            _unwind_group(), "2024-01-04", provenance=PROVENANCE_SIGNAL
        )
        return log

    def test_by_structure(self):
        log = self._log()
        assert len(log.by_structure("S1")) == 1
        assert log.by_structure("S1")[0].action_group.emission_date == "2024-01-02"
        assert log.by_structure("S9") == ()

    def test_by_structure_ignores_a_creation_group_until_it_is_finalized(self):
        log = ActionGroupLog()
        log.append(
            _unwind_group(structure_id="S1", trade_id="T1"),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        # A creation group names no structure, so an unfinalized one is
        # reachable by action_group_id only.
        log.append(
            _group(
                (_action(
                    type=ActionType.NEW,
                    spec=TradeSpec(structures=(_structure(),)),
                ),)
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        assert len(log.by_structure("S1")) == 1
        assert log.by_structure("new") == ()

    def test_by_structure_finds_a_creating_group_by_what_it_committed(self):
        log = ActionGroupLog()
        record = log.append(
            _group(
                (_action(
                    type=ActionType.NEW,
                    spec=TradeSpec(structures=(_structure(),)),
                ),)
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        # No action names the structure; the fill map is the only way in.
        record.finalize(
            ExecutionOutcome.FILLED,
            {record.action_ids[0]: {"T1": {"S1": ()}}},
        )
        assert log.by_structure("S1") == (record,)
        assert log.by_structure("S2") == ()

    def test_by_trade_finds_trade_level_actions(self):
        log = ActionGroupLog()
        log.append(
            _group(
                (_action(type=ActionType.UNWIND, trade_id="T1"),)
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        # unwind-all, no trade index
        log.append(
            _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
        )
        assert len(log.by_trade("T1")) == 1
        assert log.by_trade("T9") == ()

    def test_by_trade_on_an_unfinalized_record_uses_the_addressed_trade(self):
        log = ActionGroupLog()
        record = log.append(
            _unwind_group(structure_id="S1", trade_id="T1"),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        assert log.by_trade("T1") == (record,)
        assert log.by_trade("T9") == ()

    def test_by_trade_finds_a_blocked_group_by_the_trades_it_addressed(self):
        log = ActionGroupLog()
        record = log.append(
            _group(
                (
                    _action(type=ActionType.UNWIND, trade_id="T1"),
                    _action(type=ActionType.UNWIND, trade_id="T2"),
                )
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        record.finalize(ExecutionOutcome.BLOCKED, {})
        # A blocked group contributes no committed trade, yet its actions
        # still addressed two.
        assert record.per_action_fill_status == {}
        assert log.by_trade("T1") == (record,)
        assert log.by_trade("T2") == (record,)
        assert log.by_trade("T3") == ()

    def test_by_trade_finds_a_creating_group_by_the_trade_it_committed(self):
        log = ActionGroupLog()
        record = log.append(
            _group(
                (_action(
                    type=ActionType.NEW,
                    spec=TradeSpec(structures=(_structure(),)),
                ),)
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        # No action names the trade; the fill map is the only way in.
        record.finalize(
            ExecutionOutcome.FILLED,
            {record.action_ids[0]: {"T1": {"S1": ()}}},
        )
        assert log.by_trade("T1") == (record,)

    def test_by_trade_lists_a_record_reachable_by_both_paths_once(self):
        log = ActionGroupLog()
        record = log.append(
            _group(
                (_action(type=ActionType.NEW, trade_id="T1",
                          structure_id="S1", size=5),)
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        record.finalize(
            ExecutionOutcome.FILLED,
            {record.action_ids[0]: {"T1": {"S1": ()}}},
        )
        # The action addresses T1 and the fill map contains it too.
        assert log.by_trade("T1") == (record,)

    def test_by_structure_lists_a_multi_action_record_once(self):
        # A multi-action group referencing the same structure twice answers
        # with the record once (the once-per-record clause).
        log = ActionGroupLog()
        record = log.append(
            _group(
                (
                    _action(type=ActionType.UNWIND, trade_id="T1",
                            structure_id="S1"),
                    _action(type=ActionType.UNWIND, trade_id="T1",
                            structure_id="S1"),
                )
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        assert log.by_structure("S1") == (record,)
        # A group naming two different structures answers under both.
        log.append(
            _group(
                (
                    _action(type=ActionType.UNWIND, trade_id="T1",
                            structure_id="S2"),
                    _action(type=ActionType.UNWIND, trade_id="T1",
                            structure_id="S3"),
                )
            ),
            "2024-01-02",
            provenance=PROVENANCE_SIGNAL,
        )
        assert len(log.by_structure("S2")) == 1
        assert len(log.by_structure("S3")) == 1

    def test_record_for(self):
        log = self._log()
        record = log.records[1]
        assert (
            log.record_for(record.action_group.action_group_id) is record
        )
        assert log.record_for("missing") is None

    def test_records_are_live_references(self):
        log = self._log()
        record = log.records[-1]
        record.finalize(ExecutionOutcome.FILLED, {record.action_ids[0]: {}})

        assert (
            log.record_for(record.action_group.action_group_id) is record
        )
        assert log.records[-1] is record
        assert log.record_for(
            record.action_group.action_group_id
        ).outcome is ExecutionOutcome.FILLED

    def test_records_are_append_only(self):
        log = self._log()
        before = list(log.records)
        log.append(
            _unwind_group(), "2024-01-05", provenance=PROVENANCE_SIGNAL
        )
        assert list(log.records)[: len(before)] == before


class TestAggregationContext:
    def test_holds_the_loop_day_and_its_services(self):
        log = ActionGroupLog()
        book = PositionBook()
        execution_log = ExecutionGroupLog()
        ctx = AggregationContext(
            date="2024-01-02",
            action_group_log=log,
            execution_log=execution_log,
            position_book=book,
            calendar=None,
            config=None,
        )
        assert ctx.date == "2024-01-02"
        assert ctx.action_group_log is log
        assert ctx.execution_log is execution_log

    def test_is_frozen(self):
        ctx = AggregationContext(
            date="2024-01-02",
            action_group_log=ActionGroupLog(),
            execution_log=None,
            position_book=PositionBook(),
            calendar=None,
            config=None,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            ctx.date = "2024-01-03"


class TestPositionBook:
    def test_empty_book(self):
        book = PositionBook()
        assert book.trades == ()
        assert book.holdings("SPY") == ()

    def test_holdings_report_address_and_leg(self):
        book = _snapshot()
        holding = book.holdings("SPY")[0]
        assert isinstance(holding, Holding)
        assert (holding.trade_id, holding.structure_id) == ("T1", "S1")
        assert holding.leg.size == 100.0
        assert book.holdings("QQQ") == ()

    def test_holdings_use_snapshot_order(self):
        first = _snapshot(trade_id="T1", structure_id="S1", ticker="SPY")
        second = _snapshot(trade_id="T2", structure_id="S2", ticker="SPY")
        book = PositionBook(
            date="2024-01-05", trades=first.trades + second.trades
        )
        assert [h.trade_id for h in book.holdings("SPY")] == ["T1", "T2"]

    def test_holdings_returns_both_legs_of_one_ticker(self):
        """A ticker is not a key: one structure can hold it twice."""
        first = _snapshot_leg("SPY", 100.0)
        second = LegSnapshot(
            contract=_contract("SPY"),
            size=-40.0,
            entry_price=100.0,
            current_price=105.0,
            leg_id="L2",
        )
        structure = StructureSnapshot(legs=(first, second), structure_id="S1")
        trade = TradeSnapshot(trade_id="T1", structures=(structure,))
        book = PositionBook(date="2024-01-05", trades=(trade,))

        held = book.holdings("SPY")

        assert [holding.leg.leg_id for holding in held] == ["L1", "L2"]
        assert [holding.structure_id for holding in held] == ["S1", "S1"]

    def test_resolve_structure_returns_the_owner_and_the_book_snapshot(self):
        book = _snapshot()
        owner, structure = book.resolve_structure("S1")
        assert owner == "T1"
        assert structure is book.trades[0].structures[0]

    def test_resolve_structure_returns_none_for_an_absent_id(self):
        book = _snapshot()
        assert book.resolve_structure("S9") is None

    def test_repeated_structure_id_inside_one_trade_keeps_the_first(self):
        first = StructureSnapshot(
            legs=(_snapshot_leg("SPY"),), structure_id="S1"
        )
        second = StructureSnapshot(
            legs=(_snapshot_leg("QQQ"),), structure_id="S1"
        )
        trade = TradeSnapshot(trade_id="T1", structures=(first, second))
        book = PositionBook(date="2024-01-05", trades=(trade,))
        assert book.resolve_structure("S1") == ("T1", first)

    def test_duplicate_structure_id_across_two_trades_returns_the_first(self):
        """First-wins, silently: the book is a read model, not a validator."""
        first = _snapshot(trade_id="T1", structure_id="S1")
        second = _snapshot(trade_id="T2", structure_id="S1")
        book = PositionBook(
            date="2024-01-05", trades=first.trades + second.trades
        )

        resolved = book.resolve_structure("S1")

        assert resolved == ("T1", first.trades[0].structures[0])

    def test_has_no_trade_history_attribute(self):
        book = PositionBook()
        with pytest.raises(AttributeError):
            book.trade_history

    def test_book_is_frozen(self):
        book = PositionBook()
        with pytest.raises(dataclasses.FrozenInstanceError):
            book.date = "2024-01-05"

    def test_position_book_is_constructible_directly(self):
        book = PositionBook()
        assert book.date is None
        assert book.trades == ()

    def test_snapshot_copies_the_pnl_series_and_derives_identity(self):
        """The two properties the required-contract change relies on."""
        contract = _contract("SPY")
        leg_state = LegState(
            contract=contract,
            leg_id="L1",
            current_price=105.0,
            current_size=100.0,
            entry_price=100.0,
            daily_total_pnl=[1.0, 2.0, 3.0],
        )
        structure = StrategyStructure(structure_id="S1", legs=[leg_state])
        trade = Trade(trade_id="T1")
        trade.add_structure(structure, "2024-01-02")

        snapshot = (
            build_position_book([trade], "2024-01-05").trades[0]
            .structures[0].legs[0]
        )

        assert snapshot.daily_total_pnl == (1.0, 2.0, 3.0)
        assert snapshot.ticker == contract.ticker.value
        assert snapshot.asset_class == contract.asset_class

        # A later append on the live leg must not reach the snapshot.
        leg_state.daily_total_pnl.append(4.0)
        assert snapshot.daily_total_pnl == (1.0, 2.0, 3.0)


class TestActionGroupLogSealing:
    """A finished run's log is write-once."""

    def test_append_after_freeze_raises(self):
        log = ActionGroupLog()
        log.append(
            _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
        )
        log.freeze()
        with pytest.raises(RuntimeError, match="is sealed"):
            log.append(
                _unwind_group(), "2024-01-03", provenance=PROVENANCE_SIGNAL
            )
        assert len(log) == 1

    def test_freeze_twice_is_a_no_op(self):
        log = ActionGroupLog()
        log.freeze()
        log.freeze()
        with pytest.raises(RuntimeError, match="is sealed"):
            log.append(
                _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
            )

    def test_freezing_an_empty_log_is_legal(self):
        # Cold start rebuilds from restored records and then seals.
        log = ActionGroupLog()
        log.freeze()
        assert len(log) == 0

    def test_reads_still_work_after_freeze(self):
        log = ActionGroupLog()
        record = log.append(
            _unwind_group(), "2024-01-02", provenance=PROVENANCE_SIGNAL
        )
        log.freeze()
        assert log.records == (record,)
        assert log.record_for(record.action_group.action_group_id) is record
