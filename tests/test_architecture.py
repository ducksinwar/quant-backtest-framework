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

Type-only imports are invisible here on purpose: they are erased at runtime
and a ``TYPE_CHECKING`` block cannot create a cycle.  ``pipeline/actions.py``
annotates a ``BacktestConfig`` that way, which would otherwise read as a
``pipeline -> engine`` edge.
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
    """Module-level intra-package imports, ``TYPE_CHECKING`` blocks excluded."""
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
