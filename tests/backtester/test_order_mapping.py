"""OrderMapping: write-once ownership edges, group pairs and reverse indexes."""

import dataclasses

import pytest

from backtester import OrderMapping
from backtester.pipeline.order_mapping import OrderMappingBuilder


def _frozen():
    return OrderMapping(
        ownership=(
            ("o1", "a1", "t1", "s1"),
            ("o2", "a1", "t1", "s2"),
            ("o3", "a2", "t2", None),
            ("o4", "a3", None, None),
        ),
        group_pairs=(("ag1", "og1"), ("ag2", "og2")),
    )


class TestOrderMapping:
    def test_ownership_lookups(self):
        m = _frozen()
        assert m.action_for_order("o1") == "a1"
        assert m.trade_for_order("o1") == "t1"
        assert m.structure_for_order("o1") == "s1"

    def test_target_less_edge_has_none_targets(self):
        m = _frozen()
        assert m.trade_for_order("o4") is None
        assert m.structure_for_order("o4") is None

    def test_reverse_indexes(self):
        m = _frozen()
        assert m.orders_for_action("a1") == ("o1", "o2")
        assert m.orders_for_action("missing") == ()
        assert m.orders_for_structure("s1") == ("o1",)
        assert m.orders_for_trade("t1") == ("o1", "o2")
        assert m.orders_for_trade("t2") == ("o3",)

    def test_group_pairs_are_bidirectional(self):
        m = _frozen()
        assert m.action_group_for_order_group("og1") == "ag1"
        assert m.order_group_for_action_group("ag2") == "og2"

    def test_is_frozen(self):
        m = _frozen()
        with pytest.raises(dataclasses.FrozenInstanceError):
            m.ownership = ()

    def test_duplicate_order_id_is_rejected(self):
        with pytest.raises(ValueError, match="duplicate order_id"):
            OrderMapping(ownership=(
                ("o1", "a1", None, None),
                ("o1", "a2", None, None),
            ))

    def test_duplicate_group_pair_is_rejected(self):
        with pytest.raises(ValueError, match="duplicate order_group_id"):
            OrderMapping(group_pairs=(("ag1", "og1"), ("ag2", "og1")))
        with pytest.raises(ValueError, match="duplicate action_group_id"):
            OrderMapping(group_pairs=(("ag1", "og1"), ("ag1", "og2")))

    def test_empty_mapping(self):
        m = OrderMapping()
        assert m.orders_for_action("a1") == ()
        assert m.action_for_order  # callables exist


class TestOrderMappingBuilder:
    def test_add_edges_then_freeze(self):
        b = OrderMappingBuilder()
        b.add_order("o1", "a1", "t1", "s1")
        b.add_group_pair("ag1", "og1")
        frozen = b.freeze()
        assert isinstance(frozen, OrderMapping)
        assert frozen.action_for_order("o1") == "a1"
        assert frozen.structure_for_order("o1") == "s1"
        assert frozen.action_group_for_order_group("og1") == "ag1"

    def test_builder_answers_before_freeze(self):
        b = OrderMappingBuilder()
        b.add_order("o1", "a1", "t1", "s1")
        b.add_group_pair("ag1", "og1")
        assert b.action_for_order("o1") == "a1"
        assert b.trade_for_order("o1") == "t1"
        assert b.structure_for_order("o1") == "s1"
        assert b.action_group_for_order_group("og1") == "ag1"
        assert b.order_group_for_action_group("ag1") == "og1"

    def test_duplicate_order_edge_is_rejected(self):
        b = OrderMappingBuilder()
        b.add_order("o1", "a1", None, None)
        with pytest.raises(ValueError, match="already has an ownership edge"):
            b.add_order("o1", "a2", None, None)

    def test_duplicate_group_pair_is_rejected(self):
        b = OrderMappingBuilder()
        b.add_group_pair("ag1", "og1")
        with pytest.raises(ValueError, match="already has a group pair"):
            b.add_group_pair("ag2", "og1")
        with pytest.raises(ValueError, match="already has a group pair"):
            b.add_group_pair("ag1", "og2")

    def test_freeze_snapshots_current_edges(self):
        b = OrderMappingBuilder()
        b.add_order("o1", "a1", None, None)
        first = b.freeze()
        b.add_order("o2", "a2", None, None)
        second = b.freeze()
        assert first.orders_for_action("a1") == ("o1",)
        assert second.orders_for_action("a2") == ("o2",)
