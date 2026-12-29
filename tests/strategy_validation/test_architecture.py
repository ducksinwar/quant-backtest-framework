"""The boundary between ``strategy_validation`` and ``backtester``.

``strategy_validation`` may import from ``backtester`` only the facade:
``from backtester import name`` where ``name`` is listed in
``backtester.__all__``.  It imports nothing under ``backtester/``, and no
module under ``backtester/`` imports ``strategy_validation``.  Both directions
are scanned here.

The scan covers module bodies, class bodies and function/method bodies (``try``
and ``with`` blocks included), so a deferred import inside a method is an edge
like any other.  A ``TYPE_CHECKING`` block is skipped: it is erased at runtime.
What a static scan cannot see -- ``importlib.import_module``, ``__import__``,
string targets handed to ``monkeypatch.setattr`` -- is invisible here by
construction, not by omission, as for the layer test.
"""

import ast
import sys
from pathlib import Path

import backtester
import strategy_validation

FACADE = "backtester"
OWN = "strategy_validation"

#: Third-party roots ``strategy_validation`` may import: the distribution's
#: declared runtime dependencies.
THIRD_PARTY = frozenset({"numpy", "pandas", "openpyxl"})

_BODY_NODES = (
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Try,
    ast.With,
    ast.AsyncWith,
)


def _is_type_checking(test) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return (
        isinstance(test, ast.Attribute)
        and test.attr == "TYPE_CHECKING"
        and isinstance(test.value, ast.Name)
        and test.value.id == "typing"
    )


def _runtime_imports(source: str) -> list:
    """Every ``import`` node in ``source`` that runs, including deferred ones."""
    tree = ast.parse(source)
    found = []

    def walk(body):
        for node in body:
            if isinstance(node, ast.If) and _is_type_checking(node.test):
                walk(node.orelse)  # the body never runs; the else branch does
            elif isinstance(node, ast.If):
                walk(node.body)
                walk(node.orelse)
            elif isinstance(node, _BODY_NODES):
                walk(node.body)
                for field in ("handlers", "orelse", "finalbody"):
                    inner = getattr(node, field, None)
                    if inner:
                        walk(inner)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                found.append(node)

    walk(tree.body)
    return found


def _facade_violations(source: str) -> list[str]:
    """``strategy_validation`` imports in ``source`` that break the facade rule."""
    bad = []
    for node in _runtime_imports(source):
        if isinstance(node, ast.ImportFrom):
            if node.level > 0:
                continue
            module = node.module or ""
            root = module.split(".")[0]
            if module == FACADE:
                bad.extend(
                    f"from backtester import {alias.name}"
                    for alias in node.names
                    if alias.name not in backtester.__all__
                )
            elif module.startswith(FACADE + "."):
                bad.append(f"from {module} import ...")
            elif module == OWN or module.startswith(OWN + "."):
                continue
            elif root in sys.stdlib_module_names or root in THIRD_PARTY:
                continue
            else:
                bad.append(f"from {module} import ...")
        else:
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root == FACADE:
                    bad.append(f"import {alias.name}")
                elif root == OWN:
                    continue
                elif root in sys.stdlib_module_names or root in THIRD_PARTY:
                    continue
                else:
                    bad.append(f"import {alias.name}")
    return bad


def _reverse_violations(source: str) -> list[str]:
    """``backtester`` imports in ``source`` that reach into ``strategy_validation``."""
    bad = []
    for node in _runtime_imports(source):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 0 and module.split(".")[0] == OWN:
                bad.append(f"from {module} import ...")
        else:
            for alias in node.names:
                if alias.name.split(".")[0] == OWN:
                    bad.append(f"import {alias.name}")
    return bad


def _sources(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def _scan(root: Path, check) -> dict[str, list[str]]:
    paths = _sources(root)
    assert paths, f"no modules under {root}; the scan is not looking at the tree"
    violations = {
        str(p.relative_to(root)): check(p.read_text(encoding="utf-8"))
        for p in paths
    }
    return {name: bad for name, bad in violations.items() if bad}


def test_strategy_validation_imports_only_the_facade():
    root = Path(strategy_validation.__file__).resolve().parent
    assert _scan(root, _facade_violations) == {}


def test_backtester_does_not_import_strategy_validation():
    root = Path(backtester.__file__).resolve().parent
    assert _scan(root, _reverse_violations) == {}


def test_the_facade_scanner_rejects_forbidden_imports():
    forbidden = [
        "from backtester.engine.config import BacktestConfig",
        "from backtester import engine",
        "from backtester import *",
        "import backtester",
        "import backtester.engine",
        "from tests.support import Backtester",
        "import scipy",
        "def f():\n    from backtester.market.identifiers import Ticker",
        "if TYPE_CHECKING:\n    pass\nelse:\n    from backtester.engine.config import BacktestConfig",
        "from backtester import Backtester, engine",
        "from backtester import engine as e",
    ]
    for source in forbidden:
        assert _facade_violations(source), source


def test_the_facade_scanner_allows_permitted_imports():
    permitted = [
        "from backtester import Backtester, Summary",
        "from backtester import BacktestResult",
        "from backtester import Backtester as BT",
        "import numpy as np\nimport pandas as pd",
        "from strategy_validation.folds import Fold",
        "from .folds import Fold",
        "from . import folds",
        "import strategy_validation.walk_forward",
        "def f():\n    from backtester import DataFeed",
        "if TYPE_CHECKING:\n    from backtester.engine.config import BacktestConfig",
        "if typing.TYPE_CHECKING:\n    from backtester.engine.config import BacktestConfig",
    ]
    for source in permitted:
        assert _facade_violations(source) == [], source


def test_the_reverse_scanner_rejects_strategy_validation_imports():
    assert _reverse_violations("import strategy_validation")
    assert _reverse_violations("from strategy_validation.folds import Fold")
    assert _reverse_violations("def f():\n    from strategy_validation import Fold")
    assert _reverse_violations("if TYPE_CHECKING:\n    from strategy_validation import X") == []
    assert _reverse_violations("from backtester import Backtester") == []
