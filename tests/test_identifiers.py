"""Typed identifiers: one name, one scope, no silent interchange."""

from backtester.identifiers import ClassTicker, Ticker


class TestConstruction:
    def test_value_is_kept(self):
        assert ClassTicker("ES").value == "ES"
        assert Ticker("ESZ26").value == "ESZ26"


class TestStringForm:
    def test_str_returns_the_value(self):
        assert str(ClassTicker("SPY")) == "SPY"
        assert str(Ticker("SPY")) == "SPY"


class TestStringInequality:
    def test_equality_with_a_plain_string_is_false(self):
        assert Ticker("SPY") != "SPY"
        assert ClassTicker("SPY") != "SPY"
        assert not isinstance(Ticker("SPY"), str)
        assert not isinstance(ClassTicker("SPY"), str)


class TestCrossTypeInequality:
    def test_class_and_instrument_never_compare_equal(self):
        assert Ticker("SPY") != ClassTicker("SPY")
        assert ClassTicker("SPY") != Ticker("SPY")


class TestHashable:
    def test_usable_as_a_dict_key(self):
        book = {Ticker("SPY"): 1, ClassTicker("SPY"): 2}
        assert book[Ticker("SPY")] == 1
        assert book[ClassTicker("SPY")] == 2
        assert len(book) == 2


class TestOrderable:
    def test_sorts_by_value(self):
        assert sorted(
            [Ticker("QQQ"), Ticker("SPY"), Ticker("2800.HK")]
        ) == [Ticker("2800.HK"), Ticker("QQQ"), Ticker("SPY")]


class TestValueEquality:
    def test_equal_values_compare_and_hash_equal(self):
        assert Ticker("SPY") == Ticker("SPY")
        assert ClassTicker("ES") == ClassTicker("ES")
        assert hash(Ticker("SPY")) == hash(Ticker("SPY"))
        assert hash(ClassTicker("ES")) == hash(ClassTicker("ES"))
