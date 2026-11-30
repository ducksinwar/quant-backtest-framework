"""Quant backtest framework: the package's public surface.

Everything listed in ``__all__`` is what a caller outside ``backtester``
needs to configure a run, author a signal, and read its results.  Deeper
module paths stay importable, but they are internal: they name plumbing the
package is free to rearrange, and only this list is a promise.

Layering (top depends on bottom): ``market`` -> ``book`` -> ``pipeline`` ->
``signals`` -> ``engine`` -> ``analysis``.
"""

from backtester.analysis.cost_model import (
    BaseCostCalculator,
    CostModel,
    EquityCostCalculator,
)
from backtester.analysis.metrics_registry import (
    METRIC_CALCULATORS,
    BaseMetricCalculator,
)
from backtester.analysis.structure_dataset import StructureDataset
from backtester.analysis.summary import Summary
from backtester.book.leg_state import LegState
from backtester.book.position_book import (
    Holding,
    LegSnapshot,
    PositionBook,
    StructureSnapshot,
    TradeSnapshot,
)
from backtester.book.strategy_structure import StrategyStructure
from backtester.book.trade import Trade
from backtester.engine.backtester import BacktestResult, Backtester
from backtester.engine.config import AssetClassConfig, BacktestConfig
from backtester.market.calendar_provider import ALL_CODE, CalendarProvider
from backtester.market.contract import Contract
from backtester.market.data.csv_backend import CsvBackend
from backtester.market.data.data_feed import DataFeed
from backtester.market.data.typed_providers.equity_price_provider import (
    EquityPriceProvider,
)
from backtester.market.data.typed_providers.fx_rate_provider import (
    FxRateProvider,
)
from backtester.market.data_view import DataView, DataViewCutoffError
from backtester.market.identifiers import ClassTicker, Ticker
from backtester.market.pricers.base_pricer import BasePricer
from backtester.market.pricers.equity_pricer import EquityPricer
from backtester.pipeline.action_group_log import (
    ActionGroupLog,
    ActionGroupRecord,
)
from backtester.pipeline.actions import (
    PROVENANCE_AUTO_UNWIND_RULE,
    PROVENANCE_CONSTANTS,
    PROVENANCE_HEDGE_REBALANCE_RULE,
    PROVENANCE_ROLL_RULE,
    PROVENANCE_SIGNAL,
    Action,
    ActionGroup,
    ActionType,
    AggregationContext,
    ContractSpec,
    LegSpec,
    Side,
    StructureSpec,
    TradeSpec,
)
from backtester.pipeline.execution import (
    ExecutionBackend,
    ExecutionContext,
    ExecutionGroupRecord,
    ExecutionOutcome,
    LegFill,
    SimulatedExecution,
)
from backtester.pipeline.execution_log import ExecutionGroupLog
from backtester.pipeline.order_mapping import OrderMapping, OrderMappingBuilder
from backtester.pipeline.orders import (
    Order,
    OrderGroup,
    OrderLeg,
    OrderOutcome,
    OrderSide,
)
from backtester.pipeline.synthesis import Synthesis
from backtester.signals.base_signal import BaseSignal

__all__ = [
    # market
    "ALL_CODE",
    "BasePricer",
    "CalendarProvider",
    "ClassTicker",
    "CsvBackend",
    "DataFeed",
    "DataView",
    "DataViewCutoffError",
    "EquityPriceProvider",
    "EquityPricer",
    "FxRateProvider",
    "Ticker",
    # book
    "Contract",
    "Holding",
    "LegSnapshot",
    "LegState",
    "PositionBook",
    "StrategyStructure",
    "StructureSnapshot",
    "Trade",
    "TradeSnapshot",
    # pipeline
    "Action",
    "ActionGroup",
    "ActionGroupLog",
    "ActionGroupRecord",
    "ActionType",
    "AggregationContext",
    "ContractSpec",
    "ExecutionBackend",
    "ExecutionContext",
    "ExecutionGroupLog",
    "ExecutionGroupRecord",
    "ExecutionOutcome",
    "LegFill",
    "LegSpec",
    "Order",
    "OrderGroup",
    "OrderLeg",
    "OrderMapping",
    "OrderMappingBuilder",
    "OrderOutcome",
    "OrderSide",
    "PROVENANCE_AUTO_UNWIND_RULE",
    "PROVENANCE_CONSTANTS",
    "PROVENANCE_HEDGE_REBALANCE_RULE",
    "PROVENANCE_ROLL_RULE",
    "PROVENANCE_SIGNAL",
    "Side",
    "SimulatedExecution",
    "StructureSpec",
    "Synthesis",
    "TradeSpec",
    # engine
    "AssetClassConfig",
    "BacktestConfig",
    "BacktestResult",
    "Backtester",
    # analysis
    "BaseCostCalculator",
    "BaseMetricCalculator",
    "CostModel",
    "EquityCostCalculator",
    "METRIC_CALCULATORS",
    "StructureDataset",
    "Summary",
    # signals
    "BaseSignal",
]
