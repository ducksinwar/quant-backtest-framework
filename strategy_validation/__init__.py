"""Strategy validation: workflows that validate a strategy.

The package sits outside the ``backtester`` layer order.  Its only import from
``backtester`` is the facade -- names listed in ``backtester.__all__`` -- and
no ``backtester`` module imports it.  The test
``tests/strategy_validation/test_architecture.py`` enforces both directions.
"""
