"""Constants, builders and stubs imported explicitly by the tests.

This is a module, not a plugin: pytest never looks at this file.  A test says
``from support import _new_trade`` and it resolves because pytest puts
``tests/`` on ``sys.path`` when it collects a test module from that directory
-- the same mechanism that made the old ``conftest`` imports resolve.
The explicitness is the point: a fixture is a value pytest hands you by name,
a builder is a function you call, so the call site is visible at the top of
the file that makes it.
"""

import importlib.util
from functools import lru_cache
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

from backtester import (
    Action,
    ActionGroup,
    ActionType,
    AssetClassConfig,
    BacktestConfig,
    Backtester,
    CalendarProvider,
    ClassTicker,
    Contract,
    ContractSpec,
    CsvBackend,
    DataFeed,
    EquityPriceProvider,
    EquityPricer,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    LegInput,
    LegSpec,
    LegState,
    Order,
    OrderGroup,
    OrderLeg,
    OrderMapping,
    OrderOutcome,
    OrderSide,
    Side,
    StrategyStructure,
    StructureSpec,
    Ticker,
    Trade,
    TradeSpec,
)
from backtester.pipeline.execution_log import ExecutionGroupLog


REPO_ROOT = Path(__file__).resolve().parents[1]
MARKET_DATA_DIR = REPO_ROOT / "market_data"
TEST_DATA_DIR = Path(__file__).resolve().parent / "test_data"


@lru_cache(maxsize=None)
def load_sma_crossover_signal():
    """Load ``SMACrossoverSignal`` from ``examples/`` by file path.

    The example strategy lives outside the package, so tests load it directly
    rather than importing ``examples`` as a package; the cache keeps one class
    object shared across test modules.
    """
    path = REPO_ROOT / "examples" / "sma_crossover_signal.py"
    spec = importlib.util.spec_from_file_location(
        "sma_crossover_signal", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SMACrossoverSignal


def write_price_csv(base_dir, rows, ticker="TEST"):
    """Write ``{ticker}_eod.csv`` under *base_dir* and return ``str(base_dir)``.

    ``rows`` is ``[(date, close), ...]``.  The backend owns the filename
    convention, so every fixture that fabricates a price file goes through here
    and they cannot drift apart.
    """
    path = Path(base_dir) / f"{ticker}_eod.csv"
    path.write_text(
        "date,close\n" + "\n".join(f"{day},{close}" for day, close in rows)
    )
    return str(base_dir)


def _group(action):
    return ActionGroup(
        action_group_id=None,
        actions=(action,),
    )


def _new_trade(ticker, size, *, asset_class="equity", multiplier=None,
               tags=(), trade_id=None, structure_id="S1"):
    """A NEW action: open a trade, or extend one when ``trade_id`` is set."""
    spec_kwargs = {"asset_class": asset_class}
    if multiplier is not None:
        spec_kwargs["multiplier"] = multiplier
    if trade_id is not None and structure_id is not None:
        action = Action(
            type=ActionType.NEW,
            trade_id=trade_id,
            structure_id=structure_id,
            size=size,
        )
        return _group(action)
    structure = StructureSpec(
        legs=(
            LegSpec(
                ContractSpec(
                    class_ticker=ClassTicker(ticker),
                    ticker=Ticker(ticker),
                    **spec_kwargs,
                ),
                Side.LONG if size >= 0 else Side.SHORT,
                abs(size),
            ),
        ),
        tags=tuple(tags),
    )
    if trade_id is None:
        action = Action(
            type=ActionType.NEW,
            spec=TradeSpec(structures=(structure,), tags=tuple(tags)),
        )
    else:
        action = Action(
            type=ActionType.NEW, spec=structure, trade_id=trade_id
        )
    return _group(action)


def _unwind(trade_id=None, structure_id=None, size=None):
    return _group(
        Action(
            type=ActionType.UNWIND,
            trade_id=trade_id,
            structure_id=structure_id,
            size=size,
        )
    )


def _make_mock_signal(orders_lookup=None):
    """Create a mock signal that returns pre-programmed action groups per date.

    The lookup values are already ActionGroups built by ``_new_trade`` /
    ``_unwind``.  The interface is
    ``generate_action_groups(data_view, action_group_log, position_book)``:
    the lookup is keyed by ``data_view.date`` (the loop day) and the T-1
    position book carries the snapshot the loop builds.

    ``synthesis_rules`` is declared explicitly: the engine reads it directly,
    so a mock without it hands a child mock to ``Synthesis(...)``.
    """
    mock = MagicMock()

    def generate_action_groups(data_view, action_group_log=None, position_book=None):
        groups = (orders_lookup or {}).get(data_view.date, [])
        return list(groups)

    mock.generate_action_groups.side_effect = generate_action_groups
    mock.synthesis_rules = ()
    return mock


#: Holiday fixture content for the ``simple_csv`` temp base_dir.  The price CSV
#: and its ``holidays/`` subdir must now live in the *same* base_dir, because the
#: backend owns both path conventions.


_US_HOLIDAY_CSV = "date\n2024-01-04\n2024-02-02\n"


_UK_HOLIDAY_CSV = "date\n2024-01-05\n2024-01-06\n"


#: Reference data for the ``simple_csv`` temp base_dir.  ``TEST`` is the plain
#: instrument; ``TESTY`` is a second *ticker on TEST's underlying*, which is the
#: only legal way to build a multi-leg structure (the four identity fields must
#: match); ``TESTX`` carries a 50x multiplier so multiplier P&L is still
#: exercised under reference authority; ``TESTFX`` has an (equity, option) row
#: with no matching config entry; ``X`` backs the missing-price test.


_INSTRUMENTS_CSV = (
    "class_ticker,underlying,asset_class,instrument,currency,"
    "multiplier,tradable_calendar\n"
    "TEST,TEST,equity,spot,USD,1.0,US\n"
    "TESTY,TEST,equity,spot,USD,1.0,US\n"
    "TESTX,TESTX,equity,spot,USD,50.0,US\n"
    "TESTFX,TESTFX,equity,option,USD,1.0,US\n"
    "X,X,equity,spot,USD,1.0,US\n"
)


_SERIES_META_CSV = (
    "ticker,calendar\n"
    "TEST,US\n"
    "TESTY,US\n"
    "TESTX,US\n"
    "TESTFX,US\n"
    "X,US\n"
)


def _bare_engine() -> Backtester:
    """An engine with no run state; the snapshot builder reads no config."""
    return Backtester(
        BacktestConfig(
            signal=None,
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={},
            calendar_provider=None,
        )
    )


class _RiskPricer:
    """Pricer stub: one real measure, per unit, instead of ``{}``."""

    def __init__(self, measure="delta", value=0.5, gappy=False):
        self._measure = measure
        self._value = value
        self._gappy = gappy
        self._calls = 0

    def resolve_instrument(self, leg: LegInput, trade_date):
        return Contract(
            class_ticker=leg.class_ticker,
            ticker=leg.ticker,
            asset_class=leg.asset_class,
            multiplier=leg.multiplier,
        )

    def price(self, contract, date):
        return 100.0

    def risk_measures(self, contract, date, measures):
        self._calls += 1
        if self._gappy and self._calls > 1:
            # "Observed, but missing": the pricer answered and the value is
            # NaN.  (``None`` would mean the data itself is missing; an empty
            # dict would now be a pricer that cannot supply the measure, which
            # the engine refuses.)
            return {self._measure: float("nan")}
        return {self._measure: self._value}

    def pricing_inputs(self, contract, date):
        return {}

    def compute_cost_exposure(self, contract, date):
        return None

    def complete_contract(self, contract, date):
        return contract


def _engine_with_signal(
    simple_csv, side_effect, start="2024-01-02", end="2024-01-05"
):
    backend = CsvBackend(base_dir=simple_csv)
    data_feed = DataFeed(backend)
    pricer = EquityPricer(EquityPriceProvider(data_feed))
    config = AssetClassConfig(pricer=pricer, risk_measures=[])
    signal = _make_mock_signal()
    signal.generate_action_groups.side_effect = side_effect
    return Backtester(
        BacktestConfig(
            signal=signal,
            start_date=start,
            end_date=end,
            asset_class_configs={("equity", "spot"): config},
            calendar_provider=CalendarProvider(data_feed),
            simulation_calendar_codes=None,
            data_feed=data_feed,
        )
    )


def _bare_backtester(simple_csv):
    """An unrun ``Backtester`` and the config it was built from."""
    backend = CsvBackend(base_dir=simple_csv)
    data_feed = DataFeed(backend)
    pricer = EquityPricer(EquityPriceProvider(data_feed))
    bt_config = BacktestConfig(
            signal=_make_mock_signal(orders_lookup={}),
            start_date="2024-01-02",
            end_date="2024-01-05",
            asset_class_configs={
                ("equity", "spot"): AssetClassConfig(
                    pricer=pricer, risk_measures=[],
                )
            },
            calendar_provider=CalendarProvider(data_feed),
        simulation_calendar_codes=None,
        data_feed=data_feed,
    )
    return Backtester(bt_config), bt_config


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
