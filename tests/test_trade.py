import pytest
from backtester.identifiers import ClassTicker, Ticker
from backtester.instruments import Contract, LegState
from backtester.strategy_structure import StrategyStructure
from backtester.trade import Trade


class TestTrade:
    @pytest.fixture
    def leg(self):
        contract = Contract(
            class_ticker=ClassTicker("SPY"),
            ticker=Ticker("SPY"),
            asset_class="equity",
        )
        return LegState(
            contract=contract, leg_id="leg_1",
            current_size=100.0, current_price=450.0, entry_price=440.0,
        )

    @pytest.fixture
    def structure(self, leg):
        return StrategyStructure(structure_id="struct_1", legs=[leg])

    @pytest.fixture
    def trade(self):
        return Trade(trade_id="trade_1", tags=["alpha"])

    def test_add_structure_sets_entry_date(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        assert trade.entry_date == "2024-01-15"

    def test_add_structure_appends_to_active(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        assert len(trade.active_structures) == 1
        assert trade.active_structures[0] is structure

    def test_add_structure_appends_to_history(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        assert len(trade.structure_history) == 1
        assert trade.structure_history[0] is structure

    def test_add_structure_sets_structure_entry_date(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        assert structure.entry_date == "2024-01-15"

    def test_entry_date_not_overwritten(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        s2 = StrategyStructure(
            structure_id="struct_2",
            legs=[LegState(
                contract=Contract(
                    class_ticker=ClassTicker("SPY"),
                    ticker=Ticker("SPY"),
                    asset_class="equity",
                ),
                leg_id="leg_2", current_size=50.0,
            )],
        )
        trade.add_structure(s2, "2024-02-01")
        assert trade.entry_date == "2024-01-15"

    def test_full_close_sets_exit_date(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-25", [(-100.0, 450.0)])
        assert trade.exit_date == "2024-01-25"

    def test_full_close_removes_from_active(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-25", [(-100.0, 450.0)])
        assert len(trade.active_structures) == 0

    def test_full_close_keeps_in_history(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-25", [(-100.0, 450.0)])
        assert len(trade.structure_history) == 1

    def test_partial_reduction_does_not_set_exit_date(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-22", [(-50.0, 450.0)])
        assert trade.exit_date is None

    def test_partial_reduction_keeps_in_active(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-22", [(-50.0, 450.0)])
        assert len(trade.active_structures) == 1

    def test_partial_reduction_reduces_size(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-22", [(-30.0, 450.0)])
        assert structure.legs[0].current_size == pytest.approx(70.0)

    def test_a_retained_leg_keeps_the_structure_active(self, trade):
        structure = StrategyStructure(
            structure_id="struct_1",
            legs=[
                LegState(contract=Contract(
                    class_ticker=ClassTicker("A"),
                    ticker=Ticker("A"),
                    asset_class="equity",
                ),
                         leg_id="a", current_size=100.0, current_price=450.0,
                         entry_price=440.0),
                LegState(contract=Contract(
                    class_ticker=ClassTicker("B"),
                    ticker=Ticker("B"),
                    asset_class="equity",
                ),
                         leg_id="b", current_size=100.0, current_price=450.0,
                         entry_price=440.0),
            ],
        )
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(
            structure, "2024-01-22", [(-100.0, 450.0), (-30.0, 450.0)]
        )
        assert len(trade.active_structures) == 1
        assert trade.exit_date is None
        assert [leg.current_size for leg in structure.legs] == [0.0, 70.0]

    def test_exit_date_set_when_last_structure_closed(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        s2 = StrategyStructure(
            structure_id="struct_2",
            legs=[LegState(
                contract=Contract(
                    class_ticker=ClassTicker("AAPL"),
                    ticker=Ticker("AAPL"),
                    asset_class="equity",
                ),
                leg_id="leg_2", current_size=50.0,
            )],
        )
        trade.add_structure(s2, "2024-02-01")
        trade.apply_deltas(structure, "2024-02-10", [(-100.0, 450.0)])
        assert trade.exit_date is None
        trade.apply_deltas(s2, "2024-02-15", [(-50.0, 450.0)])
        assert trade.exit_date == "2024-02-15"

    def test_growth_increases_size(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-20", [(50.0, 450.0)])
        assert structure.legs[0].current_size == 150.0

    def test_growth_updates_entry_price(self, trade, structure):
        trade.add_structure(structure, "2024-01-15")
        trade.apply_deltas(structure, "2024-01-20", [(50.0, 450.0)])
        assert structure.legs[0].entry_price == pytest.approx(443.3333333333333)

    def test_trade_carries_no_execution_linkage(self, trade):
        assert not hasattr(trade, "order_id")
        assert not hasattr(trade, "fill_id")
        assert not hasattr(trade, "execution_marker")

    def test_exit_date_none_initially(self, trade):
        assert trade.exit_date is None

    def test_entry_date_none_initially(self, trade):
        assert trade.entry_date is None

    def test_tags_stored(self):
        trade = Trade(trade_id="t1", tags=["alpha", "momentum"])
        assert trade.tags == ["alpha", "momentum"]

    def test_tags_default_none(self):
        trade = Trade(trade_id="t1")
        assert trade.tags is None
