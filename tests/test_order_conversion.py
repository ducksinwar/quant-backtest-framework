"""Order conversion: book-state equivalence and the direct Order contract.

The corpus pins the converter against **book state**: each case applies the
produced ``Order`` objects to a stub book exactly as the engine's commit phase
does (using ``OrderMapping`` for ownership; create a trade, extend a trade, or
apply signed leg deltas to a structure), then compares the resulting positions
with the pre-refactor expectations.

Every UNWIND scope is in the corpus: the whole book (``trade_id=None``), a whole
trade (``trade_id`` set), and one structure (``trade_id`` and ``structure_id``
set, optionally with a partial ``size``).  ``tests/test_backtester.py`` pins the
execution equivalence of the per-structure and whole-trade forms against the
live engine.
"""

import dataclasses

import pytest

from backtester import (
    Action,
    ActionGroup,
    ActionGroupLog,
    ActionType,
    AggregationContext,
    ClassTicker,
    Contract,
    ContractSpec,
    LegInput,
    LegSnapshot,
    LegSpec,
    LegState,
    OrderGroup,
    OrderSide,
    PositionBook,
    PROVENANCE_SIGNAL,
    Side,
    StrategyStructure,
    StructureSnapshot,
    StructureSpec,
    Ticker,
    TradeSnapshot,
    TradeSpec,
)
from backtester.pipeline.order_mapping import OrderMappingBuilder
from backtester.pipeline.order_conversion import (
    _leg_input,
    action_group_to_order_group,
    build_order_groups,
)

TRADE_ID = "T1"
STRUCTURE_ID = "S1"


# --- pricer / config stubs ---------------------------------------------


class _Pricer:
    def resolve_instrument(self, leg: LegInput, trade_date):
        return Contract(
            class_ticker=leg.class_ticker,
            ticker=leg.ticker,
            asset_class=leg.asset_class,
            underlying=leg.underlying,
            instrument=leg.instrument,
            multiplier=leg.multiplier,
            currency=leg.currency,
            params=leg.params,
        )


class _RecordingPricer(_Pricer):
    """A pricer that records the ``trade_date`` conversion passes in.

    ``EquityPricer`` ignores the argument, so a stub that ignores it too would
    let a future anchor regression pass silently.
    """

    def __init__(self):
        self.trade_dates = []

    def resolve_instrument(self, leg: LegInput, trade_date):
        self.trade_dates.append(trade_date)
        return super().resolve_instrument(leg, trade_date)


#: Authoritative reference rows for the converter's metadata lookup.
_REFERENCE = {
    "SPY": {"underlying": "SPY", "asset_class": "equity",
            "instrument": "spot", "currency": "USD",
            "multiplier": 1.0, "tradable_calendar": "US"},
    "QQQ": {"underlying": "QQQ", "asset_class": "equity",
            "instrument": "spot", "currency": "USD",
            "multiplier": 1.0, "tradable_calendar": "US"},
    "HSI": {"underlying": "HSI", "asset_class": "equity",
            "instrument": "future", "currency": "HKD",
            "multiplier": 50.0, "tradable_calendar": "HK"},
    "SPX": {"underlying": "SPX", "asset_class": "equity",
            "instrument": "option", "currency": "USD",
            "multiplier": 100.0, "tradable_calendar": "US"},
    # Two options on one underlying: the shape a legal multi-leg structure has.
    "SPX2401C": {"underlying": "SPX", "asset_class": "equity",
                 "instrument": "option", "currency": "USD",
                 "multiplier": 100.0, "tradable_calendar": "US"},
    "SPX2401P": {"underlying": "SPX", "asset_class": "equity",
                 "instrument": "option", "currency": "USD",
                 "multiplier": 100.0, "tradable_calendar": "US"},
    # Homogeneity fixtures: BASE differs from each ALT_* row in exactly one of
    # the four shared fields.  ALT_MULT differs only in multiplier.
    "BASE": {"underlying": "BASE", "asset_class": "equity",
             "instrument": "spot", "currency": "USD",
             "multiplier": 1.0, "tradable_calendar": "US"},
    "BASE2": {"underlying": "BASE", "asset_class": "equity",
              "instrument": "spot", "currency": "USD",
              "multiplier": 1.0, "tradable_calendar": "US"},
    "ALT_UND": {"underlying": "OTHER", "asset_class": "equity",
                "instrument": "spot", "currency": "USD",
                "multiplier": 1.0, "tradable_calendar": "US"},
    "ALT_CLASS": {"underlying": "BASE", "asset_class": "fx",
                  "instrument": "spot", "currency": "USD",
                  "multiplier": 1.0, "tradable_calendar": "US"},
    "ALT_INST": {"underlying": "BASE", "asset_class": "equity",
                 "instrument": "option", "currency": "USD",
                 "multiplier": 1.0, "tradable_calendar": "US"},
    "ALT_CCY": {"underlying": "BASE", "asset_class": "equity",
                "instrument": "spot", "currency": "EUR",
                "multiplier": 1.0, "tradable_calendar": "US"},
    "ALT_MULT": {"underlying": "BASE", "asset_class": "equity",
                 "instrument": "spot", "currency": "USD",
                 "multiplier": 7.0, "tradable_calendar": "US"},
}


class _StubFeed:
    def get_instrument_metadata(self, class_ticker):
        try:
            return dict(_REFERENCE[class_ticker.value])
        except KeyError:
            raise FileNotFoundError(
                f"No instrument reference row: {class_ticker.value!r}"
            ) from None

    def get_series_calendar(self, ticker):
        return self.get_instrument_metadata(ClassTicker(ticker))[
            "tradable_calendar"
        ]


_DEFAULT_FEED = object()


class _Config:
    def __init__(self, data_feed=_DEFAULT_FEED, pricer=None):
        self.data_feed = (
            _StubFeed() if data_feed is _DEFAULT_FEED else data_feed
        )
        pricer = _Pricer() if pricer is None else pricer
        self.asset_class_configs = {
            ("equity", "spot"): type("C", (), {"pricer": pricer})(),
            ("equity", "future"): type("C", (), {"pricer": pricer})(),
            ("equity", "option"): type("C", (), {"pricer": pricer})(),
            ("fx", "spot"): type("C", (), {"pricer": pricer})(),
        }


# --- books --------------------------------------------------------------


def _contract(ticker, asset_class="equity"):
    return Contract(
        class_ticker=ClassTicker(ticker),
        ticker=Ticker(ticker),
        asset_class=asset_class,
    )


def _books(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, ticker="SPY"):
    leg = LegSnapshot(
        contract=_contract(ticker),
        size=100.0,
        entry_price=100.0,
        current_price=105.0,
        leg_id="L1",
    )
    structure = StructureSnapshot(legs=(leg,), structure_id=structure_id)
    trade = TradeSnapshot(trade_id=trade_id, structures=(structure,))
    return PositionBook(date="2024-01-05", trades=(trade,))


def _multi_leg_books(trade_id=TRADE_ID, structure_id=STRUCTURE_ID):
    structure = StructureSnapshot(
        legs=(_snapshot_leg("SPX2401C", 100.0, "L1"),
              _snapshot_leg("SPX2401P", 50.0, "L2")),
        structure_id=structure_id,
    )
    trade = TradeSnapshot(trade_id=trade_id, structures=(structure,))
    return PositionBook(date="2024-01-05", trades=(trade,))


def _books_for(sizes, trade_id=TRADE_ID, structure_id=STRUCTURE_ID):
    """A one-structure book from ``[(ticker, signed_size), ...]``.

    Every leg carries a resolved contract: ``OrderLeg`` rejects a non-contract
    leg, so a snapshot without one cannot exercise a modification.
    """
    structure = StructureSnapshot(
        legs=tuple(
            _snapshot_leg(ticker, size, f"L{index + 1}")
            for index, (ticker, size) in enumerate(sizes)
        ),
        structure_id=structure_id,
    )
    trade = TradeSnapshot(trade_id=trade_id, structures=(structure,))
    return PositionBook(date="2024-01-05", trades=(trade,))


def _structure(sizes, structure_id="S1"):
    """A live ``StrategyStructure`` built from the same ``(ticker, size)`` list.

    Contract identity comes from ``_contract``, matching ``_snapshot_leg``, so
    the deltas a conversion produced can be applied back to the same shapes.
    """
    return StrategyStructure(
        structure_id=structure_id,
        legs=[
            LegState(
                contract=_contract(ticker),
                leg_id=f"L{index + 1}",
                current_size=size,
                entry_price=100.0,
                current_price=105.0,
            )
            for index, (ticker, size) in enumerate(sizes)
        ],
    )


def _snapshot_leg(ticker="SPY", size=100.0, leg_id="L1"):
    return LegSnapshot(
        contract=_contract(ticker),
        size=size,
        entry_price=100.0,
        current_price=105.0,
        leg_id=leg_id,
    )


def _ctx(books=None):
    return AggregationContext(
        date="2024-01-08",
        action_group_log=ActionGroupLog(),
        execution_log=None,
        position_book=_books() if books is None else books,
        calendar=None,
        config=_Config(),
    )


# --- stub book state ----------------------------------------------------


def _state_trade(trade_id, *structures):
    return {"trade_id": trade_id, "structures": list(structures)}


def _state_structure(structure_id, *legs):
    return {"structure_id": structure_id, "legs": list(legs)}


def _signed(order_leg):
    return (
        order_leg.quantity
        if order_leg.side is OrderSide.BUY
        else -order_leg.quantity
    )


def _leg_deltas(order, structure):
    return [
        (_signed(o), s.current_price)
        for o, s in zip(order.legs, structure.legs)
    ]


def _copy_state(book_state):
    return [
        {
            "trade_id": trade["trade_id"],
            "structures": [
                {
                    "structure_id": structure["structure_id"],
                    "legs": list(structure["legs"]),
                }
                for structure in trade["structures"]
            ],
        }
        for trade in book_state
    ]


def _apply_orders_to_stub_book(converted, book_state):
    """Apply ``Order`` objects to a stub book, mirroring the engine commit.

    Ownership comes from the conversion ``OrderMapping``: an ``order_id`` maps
    to ``(action_id, trade_id, structure_id)``.  A trade/structure id already
    in the book is *targeted*; an unknown id is *created* with that id.  Empty
    structures and empty trades are removed, matching the live book.
    """
    book = _copy_state(book_state)
    for order in converted.orders:
        trade_id = converted.trade_for(order)
        structure_id = converted.structure_for(order)
        trade = next(
            (t for t in book if t["trade_id"] == trade_id), None
        )
        if trade is None:
            trade = _state_trade(trade_id)
            book.append(trade)
        structure = next(
            (s for s in trade["structures"]
             if s["structure_id"] == structure_id),
            None,
        )
        if structure is None:
            structure = _state_structure(structure_id)
            trade["structures"].append(structure)
        for leg in order.legs:
            _apply_leg_delta(
                structure, leg.contract.ticker.value, _signed(leg)
            )
        structure["legs"] = [
            (ticker, size) for ticker, size in structure["legs"] if size
        ]
        if not structure["legs"]:
            trade["structures"].remove(structure)

    book[:] = [trade for trade in book if trade["structures"]]
    return book


def _apply_leg_delta(structure, ticker, delta):
    for index, (existing, size) in enumerate(structure["legs"]):
        if existing == ticker:
            structure["legs"][index] = (ticker, size + delta)
            return
    structure["legs"].append((ticker, delta))


def _canonical_book(book, known_trades, known_structures):
    """Replace minted ids with ``None`` so expectations are id-agnostic."""
    out = []
    for trade in book:
        structures = []
        for structure in trade["structures"]:
            structures.append({
                "structure_id": (
                    structure["structure_id"]
                    if structure["structure_id"] in known_structures
                    else None
                ),
                "legs": list(structure["legs"]),
            })
        out.append({
            "trade_id": (
                trade["trade_id"]
                if trade["trade_id"] in known_trades
                else None
            ),
            "structures": structures,
        })
    return out


# --- action-group builders ---------------------------------------------


def _leg(ticker, side, size, **spec_kwargs):
    spec_kwargs.setdefault("asset_class", "equity")
    spec = ContractSpec(
        class_ticker=ClassTicker(ticker), ticker=Ticker(ticker), **spec_kwargs
    )
    return LegSpec(spec, side, size)


def _ag(actions):
    return ActionGroup(
        action_group_id=None,
        actions=tuple(actions),
    )


def _create(structures, *, tags=()):
    return _ag(
        (
            Action(
                type=ActionType.NEW,
                spec=TradeSpec(structures=tuple(structures), tags=tuple(tags)),
            ),
        )
    )


def _extend(structure, *, trade_id=TRADE_ID):
    return _ag((Action(type=ActionType.NEW, spec=structure, trade_id=trade_id),))


def _partial_add(*, trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=25.0):
    return _ag(
        (
            Action(
                type=ActionType.NEW,
                trade_id=trade_id,
                structure_id=structure_id,
                size=size,
            ),
        )
    )


def _unwind(*, trade_id=None, structure_id=None, size=None):
    return _ag(
        (
            Action(
                type=ActionType.UNWIND,
                trade_id=trade_id,
                structure_id=structure_id,
                size=size,
            ),
        )
    )


class _Converted:
    """An OrderGroup plus the builder that owns its ownership edges."""

    def __init__(self, group, builder):
        self.order_group = group
        self.orders = group.orders
        self._builder = builder

    def trade_for(self, order):
        return self._builder.trade_for_order(order.order_id)

    def structure_for(self, order):
        return self._builder.structure_for_order(order.order_id)

    def action_for(self, order):
        return self._builder.action_for_order(order.order_id)


def _convert(group, ctx=None):
    """Convert one corpus group, stamping it first if the corpus left it bare.

    The corpus builders emit unstamped groups on purpose (a signal owns
    neither id), so the helper stamps through the log exactly as the engine
    does; it never stamps twice, because the log refuses a preset id.
    """
    if group.action_group_id is None:
        group = ActionGroupLog().append(
            group, "2024-01-08", provenance=PROVENANCE_SIGNAL
        ).action_group
    builder = OrderMappingBuilder()
    order_group = action_group_to_order_group(
        group, _ctx() if ctx is None else ctx, builder
    )
    return _Converted(order_group, builder)


_INPUT_BOOK = [
    _state_trade(TRADE_ID, _state_structure(STRUCTURE_ID, ("SPY", 100.0)))
]

#: (name, input book state, ActionGroup, expected book state)
BOOK_CORPUS = [
    (
        "new_single_leg",
        [],
        _create(
            (
                StructureSpec(
                    legs=(
                        _leg("SPY", Side.LONG, 379, asset_class="equity",
                             currency="USD"),
                    )
                ),
            ),
            tags=("short_ma:89.82", "long_ma:87.51"),
        ),
        [
            _state_trade(
                None,
                _state_structure(None, ("SPY", 379)),
            )
        ],
    ),
    (
        "new_multi_leg_including_a_short_leg",
        [],
        _create(
            (
                StructureSpec(
                    legs=(
                        _leg("SPX2401C", Side.LONG, 3, asset_class="equity",
                             currency="USD", multiplier=100),
                        _leg("SPX2401P", Side.SHORT, 4, asset_class="equity",
                             currency="USD", multiplier=100),
                    )
                ),
            ),
        ),
        [
            _state_trade(
                None,
                _state_structure(
                    None, ("SPX2401C", 3), ("SPX2401P", -4)
                ),
            )
        ],
    ),
    (
        "new_single_short_leg",
        [],
        _create(
            (
                StructureSpec(
                    legs=(
                        _leg("QQQ", Side.SHORT, 100, asset_class="equity",
                             currency="USD"),
                    )
                ),
            ),
        ),
        [_state_trade(None, _state_structure(None, ("QQQ", -100)))],
    ),
    (
        "new_leg_with_params_and_tags",
        [],
        _create(
            (
                StructureSpec(
                    legs=(
                        LegSpec(
                            ContractSpec(
                                class_ticker=ClassTicker("SPX"),
                                ticker=Ticker("SPX"),
                                asset_class="equity_option",
                                multiplier=100,
                                params=(("strike", 5000),
                                        ("expiry", "2025-12-19")),
                            ),
                            Side.LONG,
                            5,
                            ("hedge",),
                        ),
                    )
                ),
            ),
        ),
        [_state_trade(None, _state_structure(None, ("SPX", 5)))],
    ),
    (
        "new_multi_structure",
        [],
        _create(
            (
                StructureSpec(legs=(_leg("SPY", Side.LONG, 100),)),
                StructureSpec(
                    legs=(
                        _leg("SPX2401C", Side.LONG, 2, asset_class="equity",
                             currency="USD", multiplier=100),
                        _leg("SPX2401P", Side.LONG, 2, asset_class="equity",
                             currency="USD", multiplier=100),
                    )
                ),
            ),
        ),
        [
            _state_trade(
                None,
                _state_structure(None, ("SPY", 100)),
                _state_structure(None, ("SPX2401C", 2), ("SPX2401P", 2)),
            )
        ],
    ),
    (
        "new_add_structures_to_existing_trade",
        _INPUT_BOOK,
        _extend(StructureSpec(legs=(_leg("SPY", Side.LONG, 50),))),
        [
            _state_trade(
                TRADE_ID,
                _state_structure(STRUCTURE_ID, ("SPY", 100)),
                _state_structure(None, ("SPY", 50)),
            )
        ],
    ),
    (
        "new_partial_add_to_structure",
        _INPUT_BOOK,
        _partial_add(size=25),
        [_state_trade(TRADE_ID, _state_structure(STRUCTURE_ID, ("SPY", 125)))],
    ),
    (
        "unwind_whole_trade",
        _INPUT_BOOK,
        _unwind(trade_id=TRADE_ID),
        [],
    ),
]

_CORPUS_IDS = [case[0] for case in BOOK_CORPUS]


@pytest.mark.parametrize(
    "name,book,group,expected", BOOK_CORPUS, ids=_CORPUS_IDS
)
def test_converter_produces_expected_book_state(name, book, group, expected):
    converted = _convert(group)
    actual = _apply_orders_to_stub_book(converted, book)
    known_trades = {t["trade_id"] for t in book}
    known_structures = {
        s["structure_id"] for t in book for s in t["structures"]
    }
    assert _canonical_book(
        actual, known_trades, known_structures
    ) == _canonical_book(expected, known_trades, known_structures)


@pytest.mark.parametrize(
    "name,book,group,expected", BOOK_CORPUS, ids=_CORPUS_IDS
)
def test_every_order_carries_a_unique_id_and_resolved_contract(
    name, book, group, expected
):
    converted = _convert(group)
    assert converted.orders
    for order in converted.orders:
        assert len(order.order_id) == 32
        int(order.order_id, 16)
        assert order.legs
        for leg in order.legs:
            assert isinstance(leg.contract, Contract)
    assert len({o.order_id for o in converted.orders}) == len(converted.orders)


#: name -> [(target_kind, [(ticker, side, quantity), ...]), ...]
#: target_kind is "new" (minted ids) or "existing" (book T1/S1).
EXPECTED_ORDERS = {
    "new_single_leg": [
        ("new", [("SPY", OrderSide.BUY, 379)]),
    ],
    "new_multi_leg_including_a_short_leg": [
        ("new", [("SPX2401C", OrderSide.BUY, 3),
                 ("SPX2401P", OrderSide.SELL, 4)]),
    ],
    "new_single_short_leg": [
        ("new", [("QQQ", OrderSide.SELL, 100)]),
    ],
    "new_leg_with_params_and_tags": [
        ("new", [("SPX", OrderSide.BUY, 5)]),
    ],
    "new_multi_structure": [
        ("new", [("SPY", OrderSide.BUY, 100)]),
        ("new", [("SPX2401C", OrderSide.BUY, 2),
                 ("SPX2401P", OrderSide.BUY, 2)]),
    ],
    "new_add_structures_to_existing_trade": [
        ("new", [("SPY", OrderSide.BUY, 50)]),
    ],
    "new_partial_add_to_structure": [
        ("existing", [("SPY", OrderSide.BUY, 25)]),
    ],
    "unwind_whole_trade": [
        ("existing", [("SPY", OrderSide.SELL, 100)]),
    ],
}


@pytest.mark.parametrize(
    "name,book,group,expected", BOOK_CORPUS, ids=_CORPUS_IDS
)
def test_order_targets_via_mapping(name, book, group, expected):
    converted = _convert(group)
    actual = []
    for order in converted.orders:
        structure_id = converted.structure_for(order)
        trade_id = converted.trade_for(order)
        kind = "existing" if structure_id == STRUCTURE_ID else "new"
        actual.append(
            (
                kind,
                [(leg.contract.ticker.value, leg.side, leg.quantity)
                 for leg in order.legs],
            )
        )
    assert actual == EXPECTED_ORDERS[name]


def test_new_leg_carries_resolved_contract_params():
    group = _create(
        (
            StructureSpec(
                legs=(
                    LegSpec(
                        ContractSpec(
                            class_ticker=ClassTicker("SPX"),
                            ticker=Ticker("SPX"),
                            asset_class="equity_option",
                            multiplier=100,
                            params=(("strike", 5000),
                                    ("expiry", "2025-12-19")),
                        ),
                        Side.LONG,
                        5,
                        ("hedge",),
                    ),
                )
            ),
        )
    )
    leg = _convert(group).orders[0].legs[0]
    assert leg.contract.ticker == Ticker("SPX")
    # Identity comes from reference data, not the spec's hint.
    assert leg.contract.asset_class == "equity"
    assert leg.contract.instrument == "option"
    assert leg.contract.multiplier == 100
    assert leg.contract.params == {"strike": 5000, "expiry": "2025-12-19"}


def test_conversion_records_the_group_pair_and_ownership():
    log = ActionGroupLog()
    stamped = log.append(
        _create((StructureSpec(legs=(_leg("SPY", Side.LONG, 100),)),)),
        "2024-01-08",
        provenance=PROVENANCE_SIGNAL,
    )
    builder = OrderMappingBuilder()
    order_group = action_group_to_order_group(
        stamped.action_group, _ctx(), builder
    )
    assert builder.action_group_for_order_group(
        order_group.order_group_id
    ) == stamped.action_group.action_group_id
    (order,) = order_group.orders
    assert builder.action_for_order(order.order_id) == (
        stamped.action_group.actions[0].action_id
    )
    assert builder.structure_for_order(order.order_id) is not None


def test_unknown_ticker_reference_fails_loud():
    group = _create((StructureSpec(legs=(_leg("NOPE", Side.LONG, 5),)),))
    with pytest.raises(FileNotFoundError, match="reference row"):
        _convert(group)


def test_conversion_requires_a_data_feed():
    group = _create((StructureSpec(legs=(_leg("SPY", Side.LONG, 5),)),))
    ctx = dataclasses.replace(_ctx(), config=_Config(data_feed=None))
    with pytest.raises(ValueError, match="data_feed"):
        _convert(group, ctx)


def test_reference_metadata_beats_spec_hints():
    group = _create(
        (
            StructureSpec(
                legs=(
                    _leg(
                        "SPX",
                        Side.LONG,
                        5,
                        asset_class="equity",
                        instrument="spot",
                        multiplier=7,
                        currency="JPY",
                    ),
                )
            ),
        )
    )
    contract = _convert(group).orders[0].legs[0].contract
    assert (contract.asset_class, contract.instrument) == ("equity", "option")
    assert contract.multiplier == 100.0
    assert contract.currency == "USD"
    assert contract.underlying == "SPX"


def test_unknown_instrument_fails_loud():
    group = _create((StructureSpec(legs=(_leg("QQQ", Side.LONG, 5),)),))
    ctx = dataclasses.replace(_ctx(), config=_Config())
    ctx.config.asset_class_configs.pop(("equity", "spot"))
    with pytest.raises(ValueError, match="Unknown instrument"):
        _convert(group, ctx)


class TestLegInput:
    def test_leg_input_splits_identity_from_terms(self):
        """Conversion, not the pricer, decides what is identity and what is a
        term: the seven fields come from the reference row, and `params` is
        exactly the spec's terms, in order, with no plumbing key added."""
        spec = ContractSpec(
            class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY"),
            asset_class="option",
            params=(("strike", 5000), ("expiry", "2025-12-19")),
        )
        metadata = _StubFeed().get_instrument_metadata(spec.class_ticker)
        leg = _leg_input(spec, metadata)
        assert spec.asset_class != metadata["asset_class"]  # hint ignored
        assert leg.class_ticker == spec.class_ticker
        assert leg.ticker == spec.ticker
        assert leg.asset_class == metadata["asset_class"]
        assert leg.underlying == metadata["underlying"]
        assert leg.instrument == metadata["instrument"]
        assert leg.multiplier == metadata["multiplier"]
        assert leg.currency == metadata["currency"]
        assert dict(leg.params) == {"strike": 5000, "expiry": "2025-12-19"}
        assert list(leg.params) == ["strike", "expiry"]

    def test_leg_input_requires_every_stamped_field(self):
        spec = ContractSpec(
            class_ticker=ClassTicker("SPY"), ticker=Ticker("SPY")
        )
        metadata = _StubFeed().get_instrument_metadata(spec.class_ticker)
        del metadata["currency"]
        with pytest.raises(KeyError, match="currency"):
            _leg_input(spec, metadata)


class TestResolveInstrumentAnchor:
    """Conversion anchors ``resolve_instrument`` to the trade date (T).

    A relative tenor (``1M``) must mature from T, not from the T-1 book mark.
    The legacy helper passed the T-1 snapshot's date whenever the book was
    populated, so day 1 and day N disagreed; both must now pass ``ctx.date``.
    ``EquityPricer`` ignores the argument, so this recording pricer is the only
    thing pinning the anchor against a future regression.
    """

    @staticmethod
    def _run(pricer, book):
        group = _create((StructureSpec(legs=(_leg("SPY", Side.LONG, 5),)),))
        ctx = dataclasses.replace(
            _ctx(books=book), config=_Config(pricer=pricer)
        )
        _convert(group, ctx)

    def test_day_one_empty_book_passes_ctx_date(self):
        pricer = _RecordingPricer()
        self._run(pricer, PositionBook())
        assert pricer.trade_dates == ["2024-01-08"]

    def test_populated_book_passes_ctx_date_not_the_snapshot_date(self):
        book = _books()
        assert book.date == "2024-01-05"
        pricer = _RecordingPricer()
        self._run(pricer, book)
        assert pricer.trade_dates == ["2024-01-08"]


class TestBuildOrderGroups:
    def test_one_order_group_per_action_group_positionally_aligned(self):
        log = ActionGroupLog()
        create = log.append(
            _create((StructureSpec(legs=(
                _leg("SPY", Side.LONG, 100, asset_class="equity"),)),)),
            "2024-01-08",
            provenance=PROVENANCE_SIGNAL,
        )
        unwind = log.append(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID),
            "2024-01-08",
            provenance=PROVENANCE_SIGNAL,
        )
        builder = OrderMappingBuilder()
        groups = build_order_groups(
            (create, unwind),
            _ctx(),
            builder,
        )

        assert isinstance(groups, tuple) and len(groups) == 2
        assert all(isinstance(g, OrderGroup) for g in groups)
        assert builder.action_for_order(
            groups[0].orders[0].order_id
        ) == create.action_ids[0]
        assert builder.action_for_order(
            groups[1].orders[0].order_id
        ) == unwind.action_ids[0]
        assert builder.structure_for_order(
            groups[1].orders[0].order_id
        ) == STRUCTURE_ID
        assert builder.trade_for_order(
            groups[1].orders[0].order_id
        ) == TRADE_ID

    def test_order_group_id_is_minted_and_never_enters_the_order(self):
        log = ActionGroupLog()
        stamped = log.append(
            _create((StructureSpec(legs=(
                _leg("SPY", Side.LONG, 100),)),)), "2024-01-08",
            provenance=PROVENANCE_SIGNAL,
        )
        group = build_order_groups((stamped,), _ctx())[0]
        assert len(group.order_group_id) == 32
        int(group.order_group_id, 16)
        assert group.order_group_id not in group.orders[0].order_id

    def test_order_ids_are_minted_on_the_orders(self):
        log = ActionGroupLog()
        stamped = log.append(
            _create((StructureSpec(legs=(
                _leg("SPY", Side.LONG, 100),)),)), "2024-01-08",
            provenance=PROVENANCE_SIGNAL,
        )
        group = build_order_groups((stamped,), _ctx())[0]
        assert len(group.orders[0].order_id) == 32
        int(group.orders[0].order_id, 16)

    def test_converter_refuses_an_unstamped_action(self):
        """A group that never went through the log carries no action ids.

        Calls the converter directly: ``_convert`` would stamp the group and
        remove the exception this test exists to provoke.
        """
        group = _create(
            (StructureSpec(legs=(_leg("SPY", Side.LONG, 100),)),)
        )
        with pytest.raises(ValueError, match="unstamped action"):
            action_group_to_order_group(group, _ctx())

    def test_n_records_yield_n_order_groups_positionally_aligned(self):
        log = ActionGroupLog()
        records = tuple(
            log.append(
                _create((StructureSpec(legs=(
                    _leg(ticker, Side.LONG, size),)),)), "2024-01-08",
                provenance=PROVENANCE_SIGNAL,
            )
            for ticker, size in (("SPY", 10), ("QQQ", 20), ("SPY", 30))
        )
        builder = OrderMappingBuilder()
        groups = build_order_groups(records, _ctx(), builder)

        assert len(groups) == len(records) == 3
        assert [
            builder.action_for_order(group.orders[0].order_id)
            for group in groups
        ] == [record.action_ids[0] for record in records]

    def test_empty_patch(self):
        assert build_order_groups((), _ctx()) == ()


class TestConverterFailLoud:
    def test_unwind_of_an_unknown_structure(self):
        with pytest.raises(ValueError, match="not present in the T-1 book"):
            _convert(_unwind(trade_id=TRADE_ID, structure_id="NOPE"))

    def test_unwind_of_an_unknown_trade(self):
        with pytest.raises(ValueError, match="no active trade"):
            _convert(_unwind(trade_id="T_NOPE"))

    def test_extend_of_an_unknown_trade(self):
        with pytest.raises(ValueError, match="no active trade"):
            _convert(
                _extend(
                    StructureSpec(legs=(
                        _leg("SPY", Side.LONG, 50, asset_class="equity"),)),
                    trade_id="T_NOPE",
                )
            )

    def test_extend_of_a_known_trade_succeeds(self):
        converted = _convert(
            _extend(
                StructureSpec(legs=(
                    _leg("SPY", Side.LONG, 50, asset_class="equity"),))
            )
        )
        (order,) = converted.orders
        assert converted.trade_for(order) == TRADE_ID
        assert order.legs[0].side is OrderSide.BUY
        assert order.legs[0].quantity == 50

    def test_unwind_of_an_empty_book(self):
        books = PositionBook()
        with pytest.raises(ValueError, match="book is empty"):
            _convert(_unwind(), _ctx(books))

    def test_new_create_without_structures_fails_at_construction(self):
        with pytest.raises(ValueError, match="at least one structure"):
            _create(())

    def test_new_structure_without_legs_fails_at_construction(self):
        with pytest.raises(ValueError, match="at least one leg"):
            _create((StructureSpec(legs=()),))

    def test_new_leg_without_a_size(self):
        with pytest.raises(ValueError, match="requires a size"):
            _convert(
                _create((StructureSpec(legs=(
                    _leg("SPY", Side.LONG, None),)),))
            )

    def test_partial_unwind_size_requires_a_structure(self):
        with pytest.raises(ValueError, match="requires a structure_id"):
            _unwind(trade_id=TRADE_ID, size=40)

    def test_size_must_be_positive(self):
        with pytest.raises(ValueError, match="positive"):
            _partial_add(size=0)
        with pytest.raises(ValueError, match="positive"):
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=0)

    def test_partial_unwind_is_bounded_by_the_anchor(self):
        with pytest.raises(ValueError, match="less than the anchor"):
            _convert(
                _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID,
                        size=100)
            )

    def test_structure_trade_mismatch_fails_loud(self):
        books = PositionBook(
            date="2024-01-05",
            trades=(
                TradeSnapshot(
                    trade_id="T_OTHER",
                    structures=(
                        StructureSnapshot(
                            legs=(_snapshot_leg(),),
                            structure_id=STRUCTURE_ID,
                        ),
                    ),
                ),
            ),
        )
        with pytest.raises(ValueError, match="belongs to trade"):
            _convert(
                _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID),
                _ctx(books),
            )

    def test_structure_missing_from_book_fails_loud(self):
        with pytest.raises(ValueError, match="not present in the T-1 book"):
            _convert(_unwind(trade_id=TRADE_ID, structure_id="S_MISSING"))

    def test_zero_anchor_partial_add_fails_loud(self):
        structure = StructureSnapshot(
            legs=(_snapshot_leg("SPY", 0.0),), structure_id=STRUCTURE_ID
        )
        trade = TradeSnapshot(trade_id=TRADE_ID, structures=(structure,))
        books = PositionBook(date="2024-01-05", trades=(trade,))
        with pytest.raises(ValueError, match="non-zero anchor"):
            _convert(_partial_add(), _ctx(books))

    def test_a_zero_size_leg_cannot_be_modified(self):
        books = _books_for([("SPY", 100.0), ("QQQ", 0.0)])
        with pytest.raises(ValueError, match="zero-size leg"):
            _convert(_partial_add(), _ctx(books))

    def test_a_flat_leg_cannot_be_closed(self):
        books = _books_for([("SPY", 0.0)])
        with pytest.raises(ValueError, match="is flat"):
            _convert(
                _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID),
                _ctx(books),
            )

    def test_partial_add_on_an_unknown_structure_fails_loud(self):
        with pytest.raises(ValueError, match="not present in the T-1 book"):
            _convert(_partial_add(structure_id="S_MISSING"))

    def test_partial_add_on_another_trades_structure_fails_loud(self):
        with pytest.raises(ValueError, match="belongs to trade"):
            _convert(_partial_add(), _ctx(_books(trade_id="T_OTHER")))


class TestHomogeneity:
    """The structure rule: four shared fields, enforced at creation."""

    @pytest.mark.parametrize(
        "bad", ["ALT_UND", "ALT_CLASS", "ALT_INST", "ALT_CCY"]
    )
    def test_each_shared_field_is_enforced(self, bad):
        group = _create((StructureSpec(legs=(
            _leg("BASE", Side.LONG, 1),
            _leg(bad, Side.LONG, 1),
        )),))
        with pytest.raises(ValueError, match="mixes contracts"):
            _convert(group)

    def test_multiplier_is_deliberately_not_compared(self):
        group = _create((StructureSpec(legs=(
            _leg("BASE", Side.LONG, 1),
            _leg("ALT_MULT", Side.LONG, 1),
        )),))
        (order,) = _convert(group).orders
        assert [leg.contract.multiplier for leg in order.legs] == [1.0, 7.0]

    def test_two_tickers_sharing_one_underlying_are_accepted(self):
        group = _create((StructureSpec(legs=(
            _leg("BASE", Side.LONG, 1),
            _leg("BASE2", Side.LONG, 1),
        )),))
        (order,) = _convert(group).orders
        assert [leg.contract.ticker.value for leg in order.legs] == [
            "BASE", "BASE2",
        ]
        assert {leg.contract.underlying for leg in order.legs} == {"BASE"}

    def test_the_retired_hsi_future_plus_spy_stock_shape_is_refused(self):
        # Deliberately reproduces the pre-fix corpus shape.  The
        # asset_class="equity_future" is a *spec hint*; reference data is
        # authoritative, so the refusal comes from the resolved contracts
        # (future/HKD vs spot/USD) and not from the hint.  Do not "correct" it
        # to match the reference rows.
        group = _create((StructureSpec(legs=(
            _leg("HSI", Side.LONG, 10, asset_class="equity_future",
                 multiplier=50),
            _leg("SPY", Side.SHORT, 200, asset_class="equity",
                 currency="USD"),
        )),))
        with pytest.raises(ValueError, match="mixes contracts"):
            _convert(group)


#: (name, [(ticker, signed size), ...], q, unwind, expected legs,
#:  expected book sizes)
_DELTA_MATRIX = [
    (
        "long_pair_add_half",
        [("A", 10.0), ("B", 20.0)], 0.5, False,
        [("A", OrderSide.BUY, 0.5), ("B", OrderSide.BUY, 1.0)],
        [10.5, 21.0],
    ),
    (
        "long_pair_add_two",
        [("A", 10.0), ("B", 20.0)], 2.0, False,
        [("A", OrderSide.BUY, 2.0), ("B", OrderSide.BUY, 4.0)],
        [12.0, 24.0],
    ),
    (
        "long_pair_add_near_full",
        [("A", 10.0), ("B", 20.0)], 9.9, False,
        [("A", OrderSide.BUY, 9.9), ("B", OrderSide.BUY, 19.8)],
        [19.9, 39.8],
    ),
    (
        "long_pair_unwind_two",
        [("A", 10.0), ("B", 20.0)], 2.0, True,
        [("A", OrderSide.SELL, 2.0), ("B", OrderSide.SELL, 4.0)],
        [8.0, 16.0],
    ),
    (
        "long_anchor_mixed_legs_add",
        [("A", 10.0), ("B", -20.0)], 2.0, False,
        [("A", OrderSide.BUY, 2.0), ("B", OrderSide.SELL, 4.0)],
        [12.0, -24.0],
    ),
    (
        "long_anchor_mixed_legs_unwind",
        [("A", 10.0), ("B", -20.0)], 2.0, True,
        [("A", OrderSide.SELL, 2.0), ("B", OrderSide.BUY, 4.0)],
        [8.0, -16.0],
    ),
    (
        "short_pair_add_two",
        [("A", -10.0), ("B", -20.0)], 2.0, False,
        [("A", OrderSide.SELL, 2.0), ("B", OrderSide.SELL, 4.0)],
        [-12.0, -24.0],
    ),
    (
        "short_pair_unwind_two",
        [("A", -10.0), ("B", -20.0)], 2.0, True,
        [("A", OrderSide.BUY, 2.0), ("B", OrderSide.BUY, 4.0)],
        [-8.0, -16.0],
    ),
    (
        "short_anchor_mixed_legs_add",
        [("A", -10.0), ("B", 20.0)], 2.0, False,
        [("A", OrderSide.SELL, 2.0), ("B", OrderSide.BUY, 4.0)],
        [-12.0, 24.0],
    ),
    (
        "short_anchor_mixed_legs_unwind",
        [("A", -10.0), ("B", 20.0)], 2.0, True,
        [("A", OrderSide.BUY, 2.0), ("B", OrderSide.SELL, 4.0)],
        [-8.0, 16.0],
    ),
]
_DELTA_MATRIX_IDS = [row[0] for row in _DELTA_MATRIX]


class TestDeltaConversion:
    """Conversion and the book, kept distinguishable.

    The leg assertions pin what conversion produced; the book assertion then
    applies exactly those deltas, so a conversion error (wrong side or
    magnitude) and a commit error (wrong apply) cannot mask each other.
    """

    @pytest.mark.parametrize(
        "name,sizes,q,unwind,expected_legs,expected_book",
        _DELTA_MATRIX, ids=_DELTA_MATRIX_IDS,
    )
    def test_matrix(self, name, sizes, q, unwind, expected_legs,
                    expected_book):
        group = (
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=q)
            if unwind
            else _partial_add(size=q)
        )
        converted = _convert(group, _ctx(_books_for(sizes)))
        (order,) = converted.orders

        assert [
            (leg.contract.ticker.value, leg.side, leg.quantity)
            for leg in order.legs
        ] == [
            (ticker, side, pytest.approx(quantity))
            for ticker, side, quantity in expected_legs
        ]

        structure = _structure(sizes)
        structure.apply_deltas(_leg_deltas(order, structure))
        assert [leg.current_size for leg in structure.legs] == [
            pytest.approx(size) for size in expected_book
        ]

    def test_the_mixed_short_anchor_pair_matches_the_documented_example(self):
        sizes = [("A", -10.0), ("B", 20.0)]

        converted = _convert(_partial_add(size=2), _ctx(_books_for(sizes)))
        (order,) = converted.orders
        structure = _structure(sizes)
        structure.apply_deltas(_leg_deltas(order, structure))
        assert [leg.current_size for leg in structure.legs] == [-12.0, 24.0]

        converted = _convert(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=2),
            _ctx(_books_for(sizes)),
        )
        (order,) = converted.orders
        structure = _structure(sizes)
        structure.apply_deltas(_leg_deltas(order, structure))
        assert [leg.current_size for leg in structure.legs] == [-8.0, 16.0]


class TestMultiLegPartialModification:
    """A homogeneous multi-leg structure modifies per leg, past conversion.

    These two cases are what holds the path after both gates are gone.  Both
    shapes are homogeneous, so a homogeneity refusal cannot mask a regression.
    """

    SIZES = [("SPX2401C", 100.0), ("SPX2401P", 50.0)]

    def test_multi_leg_partial_add_converts_and_reaches_the_book(self):
        converted = _convert(_partial_add(size=25), _ctx(_multi_leg_books()))
        (order,) = converted.orders
        assert [
            (leg.contract.ticker.value, leg.side, leg.quantity)
            for leg in order.legs
        ] == [
            ("SPX2401C", OrderSide.BUY, 25.0),
            ("SPX2401P", OrderSide.BUY, 12.5),
        ]
        structure = _structure(self.SIZES)
        structure.apply_deltas(_leg_deltas(order, structure))
        assert [leg.current_size for leg in structure.legs] == [125.0, 62.5]

    def test_multi_leg_partial_unwind_converts_and_reaches_the_book(self):
        converted = _convert(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=40),
            _ctx(_multi_leg_books()),
        )
        (order,) = converted.orders
        assert [
            (leg.contract.ticker.value, leg.side, leg.quantity)
            for leg in order.legs
        ] == [
            ("SPX2401C", OrderSide.SELL, 40.0),
            ("SPX2401P", OrderSide.SELL, 20.0),
        ]
        structure = _structure(self.SIZES)
        structure.apply_deltas(_leg_deltas(order, structure))
        assert [leg.current_size for leg in structure.legs] == [60.0, 30.0]


class TestSingleLegPartialEquivalence:
    """A single-leg structure moves by exactly ``q`` — the old share result."""

    def test_add_moves_by_q(self):
        converted = _convert(
            _partial_add(size=25), _ctx(_books_for([("SPY", 100.0)]))
        )
        (order,) = converted.orders
        assert [(leg.side, leg.quantity) for leg in order.legs] == [
            (OrderSide.BUY, 25.0)
        ]

    def test_unwind_moves_by_q(self):
        converted = _convert(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=25),
            _ctx(_books_for([("SPY", 100.0)])),
        )
        (order,) = converted.orders
        assert [(leg.side, leg.quantity) for leg in order.legs] == [
            (OrderSide.SELL, 25.0)
        ]

    def test_short_add_sells_and_short_unwind_buys(self):
        converted = _convert(
            _partial_add(size=25), _ctx(_books_for([("SPY", -100.0)]))
        )
        (order,) = converted.orders
        assert [(leg.side, leg.quantity) for leg in order.legs] == [
            (OrderSide.SELL, 25.0)
        ]

        converted = _convert(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID, size=25),
            _ctx(_books_for([("SPY", -100.0)])),
        )
        (order,) = converted.orders
        assert [(leg.side, leg.quantity) for leg in order.legs] == [
            (OrderSide.BUY, 25.0)
        ]

    def test_full_close_is_the_opposite_side_of_each_leg(self):
        converted = _convert(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID),
            _ctx(_books_for([("SPY", 100.0)])),
        )
        (order,) = converted.orders
        assert [(leg.side, leg.quantity) for leg in order.legs] == [
            (OrderSide.SELL, 100.0)
        ]

        converted = _convert(
            _unwind(trade_id=TRADE_ID, structure_id=STRUCTURE_ID),
            _ctx(_books_for([("SPY", -100.0)])),
        )
        (order,) = converted.orders
        assert [(leg.side, leg.quantity) for leg in order.legs] == [
            (OrderSide.BUY, 100.0)
        ]


class TestUnwindScopes:
    """All UNWIND scopes are representable, and may be enumerated."""

    def _two_structure_books(self):
        trade = TradeSnapshot(
            trade_id=TRADE_ID,
            structures=(
                StructureSnapshot(legs=(_snapshot_leg(),), structure_id="S1"),
                StructureSnapshot(
                    legs=(
                        LegSnapshot(
                            contract=_contract("QQQ"),
                            size=50.0,
                            entry_price=200.0,
                            current_price=210.0,
                            leg_id="L2",
                        ),
                    ),
                    structure_id="S2",
                ),
            ),
        )
        return PositionBook(date="2024-01-05", trades=(trade,))

    def test_two_structures_may_be_enumerated_as_two_action_groups(self):
        log = ActionGroupLog()
        records = [
            log.append(
                _unwind(trade_id=TRADE_ID, structure_id=structure_id),
                "2024-01-08",
                provenance=PROVENANCE_SIGNAL,
            )
            for structure_id in ("S1", "S2")
        ]

        out = build_order_groups(
            tuple(records),
            _ctx(self._two_structure_books()),
        )

        orders = [g.orders[0] for g in out]
        assert orders[0].legs[0].contract.ticker == Ticker("SPY")
        assert orders[1].legs[0].contract.ticker == Ticker("QQQ")

    def test_unwind_all_and_whole_trade_forms(self):
        converted = _convert(_unwind())
        (order,) = converted.orders
        assert converted.structure_for(order) == STRUCTURE_ID
        assert converted.trade_for(order) == TRADE_ID
        assert order.legs[0].side is OrderSide.SELL
        assert order.legs[0].quantity == 100

        whole = _convert(_unwind(trade_id=TRADE_ID))
        (whole_order,) = whole.orders
        assert whole.structure_for(whole_order) == STRUCTURE_ID
        assert whole.trade_for(whole_order) == TRADE_ID

    def test_whole_book_unwind_fans_out_one_order_per_structure(self):
        books = self._two_structure_books()
        converted = _convert(_unwind(), _ctx(books))
        assert len(converted.orders) == 2
        assert [
            converted.structure_for(o) for o in converted.orders
        ] == ["S1", "S2"]
        assert [_signed(o.legs[0]) for o in converted.orders] == [-100.0, -50.0]


class TestContentMapping:
    def test_one_structure_maps_to_one_order(self):
        """Conversion never decomposes: one created structure is one order."""
        log = ActionGroupLog()
        records = [
            log.append(
                _create((StructureSpec(legs=(
                    _leg("SPY", Side.LONG, 1),)),)), "2024-01-08",
                provenance=PROVENANCE_SIGNAL,
            )
            for _ in range(3)
        ]
        out = build_order_groups(
            tuple(records),
            _ctx(),
        )
        assert len(out) == 3
        assert [len(g.orders) for g in out] == [1, 1, 1]
