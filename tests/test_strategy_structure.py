import pytest
from backtester.identifiers import ClassTicker, Ticker
from backtester.instruments import Contract, LegState
from backtester.strategy_structure import StrategyStructure


def _leg_state(ticker="SPY", size=100.0, entry=440.0, price=450.0,
               leg_id="leg_1"):
    return LegState(
        contract=Contract(
            class_ticker=ClassTicker(ticker),
            ticker=Ticker(ticker),
            asset_class="equity",
        ),
        leg_id=leg_id,
        current_size=size,
        entry_price=entry,
        current_price=price,
    )


def _structure(*legs, structure_id="struct_1"):
    return StrategyStructure(structure_id=structure_id, legs=list(legs))


class TestStrategyStructure:
    @pytest.fixture
    def leg(self):
        return _leg_state()

    @pytest.fixture
    def structure(self, leg):
        return _structure(leg)

    def test_open_sets_entry_date(self, structure):
        assert structure.entry_date is None
        structure.open("2024-02-01")
        assert structure.entry_date == "2024-02-01"

    def test_open_does_not_overwrite_entry_date(self, structure):
        structure.entry_date = "2024-01-01"
        structure.open("2024-02-01")
        assert structure.entry_date == "2024-01-01"

    def test_open_records_no_event_log(self, structure):
        structure.open("2024-01-15")
        assert not hasattr(structure, "event_log")

    def test_tags_stored(self, leg):
        structure = StrategyStructure(
            structure_id="struct_1", legs=[leg], tags=["alpha", "momentum"]
        )
        assert structure.tags == ["alpha", "momentum"]

    def test_tags_default_none(self, leg):
        assert _structure(leg).tags is None


class TestApplyDeltas:
    def test_growth_reweights_entry_price(self):
        structure = _structure(_leg_state())
        structure.apply_deltas([(50.0, 450.0)])
        leg = structure.legs[0]
        assert leg.current_size == 150.0
        assert leg.entry_price == pytest.approx(443.3333333333333)

    def test_short_growth_reweights_entry_price(self):
        structure = _structure(_leg_state(size=-100.0))
        structure.apply_deltas([(-50.0, 450.0)])
        leg = structure.legs[0]
        assert leg.current_size == -150.0
        assert leg.entry_price == pytest.approx(443.3333333333333)

    def test_reduction_leaves_entry_price_alone(self):
        structure = _structure(_leg_state())
        structure.apply_deltas([(-30.0, 450.0)])
        leg = structure.legs[0]
        assert leg.current_size == 70.0
        assert leg.entry_price == 440.0

    def test_short_reduction_leaves_entry_price_alone(self):
        structure = _structure(_leg_state(size=-100.0))
        structure.apply_deltas([(30.0, 450.0)])
        leg = structure.legs[0]
        assert leg.current_size == -70.0
        assert leg.entry_price == 440.0

    def test_exact_close_zeroes_the_leg(self):
        structure = _structure(_leg_state())
        structure.apply_deltas([(-100.0, 450.0)])
        assert structure.legs[0].current_size == 0.0
        assert structure.is_flat

    def test_tolerance_close_zeroes_the_leg(self):
        structure = _structure(_leg_state())
        structure.apply_deltas([(-100.0 * (1 + 5e-10), 450.0)])
        assert structure.legs[0].current_size == 0.0
        assert structure.is_flat

    def test_non_proportional_deltas_are_applied_per_leg(self):
        structure = _structure(
            _leg_state("A", 100.0, leg_id="a"),
            _leg_state("B", 100.0, leg_id="b"),
        )
        structure.apply_deltas([(5.0, 450.0), (-5.0, 450.0)])
        assert [leg.current_size for leg in structure.legs] == [105.0, 95.0]

    def test_one_leg_flat_is_not_flat(self):
        """One call closes a leg and only reduces the other; both stay live."""
        structure = _structure(
            _leg_state("A", 100.0, leg_id="a"),
            _leg_state("B", 100.0, leg_id="b"),
        )
        structure.apply_deltas([(-100.0, 450.0), (-30.0, 450.0)])
        assert [leg.current_size for leg in structure.legs] == [0.0, 70.0]
        assert structure.is_flat is False

    def test_all_legs_flat_is_flat(self):
        structure = _structure(
            _leg_state("A", 100.0, leg_id="a"),
            _leg_state("B", 50.0, leg_id="b"),
        )
        structure.apply_deltas([(-100.0, 450.0), (-50.0, 450.0)])
        assert structure.is_flat is True

    def test_length_mismatch_is_rejected(self):
        structure = _structure(
            _leg_state("A", 100.0, leg_id="a"),
            _leg_state("B", 100.0, leg_id="b"),
        )
        with pytest.raises(ValueError, match="2 legs but 1 deltas"):
            structure.apply_deltas([(10.0, 450.0)])
        assert [leg.current_size for leg in structure.legs] == [100.0, 100.0]
        assert [leg.entry_price for leg in structure.legs] == [440.0, 440.0]

    def test_a_flat_leg_is_rejected(self):
        structure = _structure(_leg_state(size=0.0))
        with pytest.raises(RuntimeError, match="is flat"):
            structure.apply_deltas([(10.0, 450.0)])
        assert structure.legs[0].current_size == 0.0
        assert structure.legs[0].entry_price == 440.0

    def test_a_sign_flip_is_rejected(self):
        structure = _structure(_leg_state())
        with pytest.raises(RuntimeError, match="would flip"):
            structure.apply_deltas([(-110.0, 450.0)])
        assert structure.legs[0].current_size == 100.0
        assert structure.legs[0].entry_price == 440.0

    def test_a_flip_on_the_second_leg_leaves_both_untouched(self):
        structure = _structure(
            _leg_state("A", 100.0, leg_id="a"),
            _leg_state("B", -100.0, leg_id="b"),
        )
        with pytest.raises(RuntimeError, match="would flip"):
            structure.apply_deltas([(10.0, 450.0), (110.0, 450.0)])
        assert [leg.current_size for leg in structure.legs] == [100.0, -100.0]
        assert [leg.entry_price for leg in structure.legs] == [440.0, 440.0]

    def test_entry_date_unchanged_by_apply_deltas(self):
        structure = _structure(_leg_state())
        structure.open("2024-01-15")
        structure.apply_deltas([(50.0, 450.0)])
        assert structure.entry_date == "2024-01-15"
        structure.apply_deltas([(-30.0, 450.0)])
        assert structure.entry_date == "2024-01-15"

    def test_growth_uses_the_supplied_price_not_the_mark(self):
        structure = _structure(_leg_state())
        structure.apply_deltas([(50.0, 500.0)])
        leg = structure.legs[0]
        assert leg.current_size == 150.0
        assert leg.entry_price == pytest.approx(460.0)
        assert leg.current_price == 450.0

    def test_apply_deltas_does_not_write_current_price(self):
        structure = _structure(_leg_state())
        leg = structure.legs[0]
        assert leg.current_price == 450.0
        structure.apply_deltas([(50.0, 500.0)])
        assert leg.current_price == 450.0
        structure.apply_deltas([(-20.0, 400.0)])
        assert leg.current_price == 450.0

    def test_a_bare_delta_list_is_rejected(self):
        structure = _structure(_leg_state())
        with pytest.raises(TypeError, match=r"needs a \(delta, price\) pair"):
            structure.apply_deltas([50.0])
        assert structure.legs[0].current_size == 100.0
        assert structure.legs[0].entry_price == 440.0

    def test_a_non_numeric_price_is_rejected(self):
        structure = _structure(_leg_state())
        with pytest.raises(TypeError, match="needs a numeric price"):
            structure.apply_deltas([(50.0, None)])
        assert structure.legs[0].current_size == 100.0
        assert structure.legs[0].entry_price == 440.0
