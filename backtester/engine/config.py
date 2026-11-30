"""The run's configuration: per-asset-class wiring and the calendar it runs on."""

from dataclasses import dataclass, field

from backtester.market.calendar_provider import CalendarProvider


@dataclass
class AssetClassConfig:
    pricer: object
    risk_measures: list[str] = field(default_factory=list)
    pnl_calculator: object | None = None
    record_pricing_inputs: bool = False


@dataclass
class BacktestConfig:
    signal: object
    start_date: str
    end_date: str
    asset_class_configs: dict[tuple[str, str], AssetClassConfig]
    #: Keyed by ``(asset_class, instrument)``.  The broad ``asset_class``
    #: (``equity``, ``fx``, ``rates``) and the specific ``instrument``
    #: (``spot``, ``future``, ``option``, ...) together select the config.  The
    #: key is built from the resolved ``Contract``, whose identity fields are
    #: stamped from reference data.
    #: Required: no default, so a missing provider fails loudly at construction
    #: instead of silently falling back to a no-holiday calendar.
    calendar_provider: CalendarProvider
    #: The union of markets to simulate.  Passed straight to
    #: ``CalendarProvider.trading_days``.  ``None`` means business days only.
    simulation_calendar_codes: list[str] | None = None
    #: Market-data feed the daily ``DataView`` is built from.  ``None`` leaves
    #: the view with no data to hand out, which fails loudly instead of
    #: exposing the loop day's own close.
    data_feed: object | None = None
    #: Execution backend: the backtest/live parity boundary.  ``None`` uses the
    #: default :class:`~backtester.pipeline.execution.SimulatedExecution`.  Unlike the
    #: required ``calendar_provider``, a ``None`` default is honest here: a
    #: backtest cannot meaningfully run without simulated execution, so the
    #: default is the only sensible backend rather than a silent fallback.
    execution_backend: object | None = None
