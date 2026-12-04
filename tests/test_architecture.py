"""The layer order is a permission order, enforced on the import graph.

``market`` -> ``book`` -> ``pipeline`` -> ``signals`` -> ``engine`` ->
``analysis``, top depending on bottom: a module may import downward or
sideways within its own layer, never upward.  There is exactly one exception,
and it is structural rather than accidental:
``market/pricers/base_pricer.py`` reads the leg-key vocabulary
(``CONTRACT_SPEC_KEYS`` / ``LEG_DICT_INFRA_KEYS``) from ``pipeline/actions.py``.
That vocabulary has three owners (``Contract``, ``LegState``, engine plumbing)
and no single ``market`` module owns it, so it stays where the action schema
lives.  Nothing else inside the package imports ``pricers/``, so the edge
exists only because of where the directory sits.

The scan covers **module bodies, class bodies and function/method bodies**
(``try`` and ``with`` blocks included), so a deferred import inside a method --
the idiom used to break an import cycle -- is an edge like any other.  The one
deferred intra-package import in the tree,
``analysis.reports.by_underlying -> backtester.analysis.reports``, is
same-layer and therefore not upward.

Type-only imports are invisible here on purpose: they are erased at runtime
and a ``TYPE_CHECKING`` block cannot create a cycle.  ``pipeline/actions.py``
annotates a ``BacktestConfig`` that way, which would otherwise read as a
``pipeline -> engine`` edge.

What a static import scan **cannot** see, and therefore does not police:
``importlib.import_module("backtester.…")``, a string target handed to
``monkeypatch.setattr``, and ``__import__``.  A layer violation hidden behind
one of those is invisible here by construction, not by omission.
"""

import ast
from pathlib import Path

import backtester

#: Bottom to top: a module may import a layer at or below its own rank.
LAYERS = ("market", "book", "pipeline", "signals", "engine", "analysis")

#: The single permitted upward edge, as ``(importer, imported)``.
PRICER_EXCEPTION = (
    "backtester.market.pricers.base_pricer",
    "backtester.pipeline.actions",
)

#: Node types whose bodies are walked: a nested body is still the same module.
_BODY_NODES = (
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Try,
    ast.With,
    ast.AsyncWith,
)

ROOT = Path(backtester.__file__).resolve().parent


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _rank(module: str) -> str | None:
    parts = module.split(".")
    if len(parts) < 2 or parts[1] not in LAYERS:
        return None
    return parts[1]


def _imports(path: Path) -> list[str]:
    """Intra-package imports, ``TYPE_CHECKING`` blocks excluded.

    Every body is walked: module, class, function/async function, ``try`` and
    ``with``.  Only ``TYPE_CHECKING`` subtrees are skipped, since nothing in
    them runs.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []

    def walk(body, type_only=False):
        for node in body:
            if isinstance(node, ast.If) and (
                isinstance(node.test, ast.Name)
                and node.test.id == "TYPE_CHECKING"
            ):
                walk(node.body, True)
                walk(node.orelse, True)
            elif isinstance(node, ast.If):
                walk(node.body, type_only)
                walk(node.orelse, type_only)
            elif isinstance(node, _BODY_NODES):
                walk(node.body, type_only)
                # ``except``/``else``/``finally`` and ``with`` items can hold
                # statements of their own.
                for field in ("handlers", "orelse", "finalbody"):
                    inner = getattr(node, field, None)
                    if inner:
                        walk(inner, type_only)
            elif type_only:
                continue
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module and (
                    node.module == "backtester"
                    or node.module.startswith("backtester.")
                ):
                    found.append(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "backtester" or (
                        alias.name.startswith("backtester.")
                    ):
                        found.append(alias.name)

    walk(tree.body)
    return found


def test_layers_are_a_permission_order():
    modules = {
        _module_name(path): path
        for path in sorted(ROOT.rglob("*.py"))
        if "__pycache__" not in path.parts
    }
    ranks = {module: _rank(module) for module in modules}

    # No module left at the root: only the façade has no rank.
    unranked = sorted(m for m, r in ranks.items() if r is None)
    assert unranked == ["backtester"], unranked

    upward = set()
    root_importers = []
    edges = 0
    for module, path in modules.items():
        source_rank = ranks[module]
        if source_rank is None:  # the façade has no rank, by design
            continue
        for imported in set(_imports(path)):
            if imported == "backtester":
                root_importers.append(module)
                continue
            target_rank = _rank(imported)
            if target_rank is None:  # pragma: no cover - unranked module
                continue
            edges += 1
            if LAYERS.index(target_rank) > LAYERS.index(source_rank):
                upward.add((module, imported))

    assert edges > 0, "the scan found no edges; it is not looking at the tree"
    assert root_importers == [], (
        f"internal modules must not import the package root: {root_importers}"
    )
    assert upward == {PRICER_EXCEPTION}, (
        "the layer order is only as real as its edges; unexpected upward "
        f"imports: {sorted(upward - {PRICER_EXCEPTION})}, missing: "
        f"{sorted({PRICER_EXCEPTION} - upward)}"
    )
