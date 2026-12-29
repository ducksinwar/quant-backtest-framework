# Agent Guide

## Project orientation

`backtester` is an event-driven backtesting package. [ARCHITECTURE.md](ARCHITECTURE.md) is the specification, [DECISIONS.md](DECISIONS.md) records settled decisions and the rejected alternatives, and [README.md](README.md) is the user-facing overview. Read the relevant part of `ARCHITECTURE.md` and check `DECISIONS.md` before changing behavior.

Repository map:

- `backtester/` — package source. The six layers are directories under it; `backtester/__init__.py` is the package facade.
- `strategy_validation/` — the validation package. It sits outside the six layers, imports only the `backtester` facade, and is imported by no `backtester` module; see [D-027](DECISIONS.md#d-027-strategy-validation-is-a-separate-top-level-package-behind-the-facade).
- `tests/` — test suite, one directory per package (`tests/backtester/`, `tests/strategy_validation/`) mirroring the source tree; shared builders in `tests/support.py`, fixtures in `tests/conftest.py`, tracked test data under `tests/test_data/`.
- `examples/sma_crossover_signal.py` — the example strategy; `examples/sma_crossover_example.py` is its runnable runner.
- `market_data/` — tracked market-data fixtures: price CSVs, `instruments.csv`, `series_meta.csv` and `holidays/`.
- `results/` — generated output. Gitignored and untracked.

## Environment and setup

This project uses a conda environment named `backtest` with Python 3.12. Do not use system Python, and do not install project dependencies globally or into another environment. `pyproject.toml` declares the runtime dependencies (`numpy`, `pandas`, `openpyxl`) and a `test` extra (`pytest`), while development still uses the `backtest` conda environment and does not introduce another package manager.

Create the environment if it does not exist:

```bash
conda create -n backtest python=3.12 pandas numpy pytest openpyxl -y
```

`openpyxl` is needed for `.xlsx` output through `pd.ExcelWriter`.

Always run Python commands through `conda run`:

```bash
# Run the test suite
conda run -n backtest python -m pytest

# Run the example
conda run -n backtest python examples/sma_crossover_example.py
```

If `conda run` is unavailable, invoke the conda executable for the `backtest` environment by its full path, or ask the user for it. Do not fall back to system Python.

Install dependencies only into the `backtest` environment:

```bash
conda run -n backtest pip install <package>
```

## Testing

Tests live under `tests/` in one directory per package, and a test module mirrors the module under test. `pyproject.toml` sets `addopts = ["--import-mode=importlib"]` and `pythonpath = ["tests"]`, so test basenames may repeat across the two trees and `support` resolves without an `__init__.py` anywhere under `tests/`. Shared constants, builders and stubs live in `tests/support.py` and are imported explicitly by each test module. `tests/conftest.py` is a tracked fixture module: it holds the autouse registry restoration fixture and `simple_csv`. Do not delete or weaken those fixtures.

`pyproject.toml` declares the `unit` and `integration` markers. Unmarked tests are unit tests; no test carries `@pytest.mark.unit`. The integration marker is on the relevant classes in `tests/backtester/test_backtester.py`, `tests/backtester/test_data_view.py`, and `tests/backtester/test_data_feed.py`; integration tests read tracked files under `market_data/`.

pytest's built-in `tmp_path` works as-is; do not override it. If a temporary-directory or permission error appears, stop and report it rather than overriding `tmp_path`, passing `--basetemp`, or adding ad hoc test infrastructure.

The suite must pass before and after any change. No linter, formatter or type checker is configured in this repository; do not introduce one unless asked.

## Architecture rules

The six layers are ordered, bottom to top: `market`, `book`, `pipeline`, `signals`, `engine`, `analysis`. A module may import at runtime only from its own layer or a lower layer. The package facade `backtester/__init__.py` sits outside the ranking, and internal modules may not import it. `tests/backtester/test_architecture.py::test_layers_are_a_permission_order` enforces this order and the ban on importing the facade. See [Layers](ARCHITECTURE.md#layers) for the layer table.

`strategy_validation` sits outside this order. Its only import from `backtester` is the facade (`from backtester import name` with `name` in `__all__`); a plain `import backtester` is not allowed. No `backtester` module imports it at runtime; `tests/strategy_validation/test_architecture.py` enforces both directions. A facade name that validation needs is added to `__all__`, never imported deep. See [D-027](DECISIONS.md#d-027-strategy-validation-is-a-separate-top-level-package-behind-the-facade).

The vintage boundary is T-1: the decision side reads only data at or before T-1, plus facts known in advance; execution owns T. In the data view, `DataView.get_price` raises `DataViewCutoffError` when asked for an `as_of` after the cutoff, while `DataView.get_series` clamps its `end` to the cutoff instead of raising. These two behaviors are pinned by `tests/backtester/test_data_view.py::TestCutoffEnforcement::test_get_price_raises_beyond_the_cutoff` and `tests/backtester/test_data_view.py::TestCutoffEnforcement::test_get_series_clamps_end_to_the_cutoff`. See [D-014](DECISIONS.md#d-014-vintage-boundary) for the full boundary rule.

[DECISIONS.md](DECISIONS.md) is append-only: existing entries are never edited. A new decision takes the next id at the end of the file, and any entry it supersedes is marked superseded. Do not restate the architecture in this file; link to [ARCHITECTURE.md](ARCHITECTURE.md) and the relevant decision entries instead.

## Documentation

`ARCHITECTURE.md` is read by people who did not build the system. When editing documentation in this repository:

- One statement per rule. If a rule already has a home, link to it; do not restate it in a second section.
- A line that is only a bold lead ends `:`, and exactly one blank line separates it from the block below. A bold lead that starts a paragraph is prose, and ends `.`.
- Use a standalone bold lead only to introduce a distinct subtopic with its own block: multiple paragraphs, a list plus explanation, or a table. Do not use one to label a single field, method or error list. A bold lead creates no heading anchor and is scannable, not navigable.
- These layout rules apply only to `###` sections of `ARCHITECTURE.md`: each section opens with short prose; fields, methods, rules and errors use flat, single-level bullet lists, where a bullet is one item and not a container for nested bullets; each paragraph or bullet stays on one source line, with manual line breaks only in fenced code blocks and tables. `README.md`, `DECISIONS.md` and `AGENT.md` keep their existing conventions.
- Do not describe what the design used to be. Words such as "no longer", "used to" and "was removed" date the document; state what is true now.
- Do not name a type or a capability that does not exist, except as a forward note in the same breath as the fact that does.
- Do not link to the section you are writing in.
- Renaming a heading means updating its slug everywhere it is linked, including the contents list.
- Keep `ARCHITECTURE.md` and `DECISIONS.md` as CRLF and `AGENT.md` as LF.
- `DECISIONS.md` is governed by its own header: entries are append-only, and the `**Field:** text` shape does not change.

### Writing style

These rules apply to `AGENT.md`, `README.md`, `ARCHITECTURE.md` and `DECISIONS.md`:

- Write for a reader who did not build the system. Use plain, concrete English and complete, direct sentences.
- Introduce a term before using it, or replace it with ordinary words. Do not use internal shorthand or undefined vocabulary as if the reader already knows it.
- Explain cause and consequence clearly. Prefer concrete statements over abstract labels.
- Do not pad with generic claims, hype, repeated conclusions, formulaic transitions, or lists that merely restate a heading. Use a list when it helps lookup, not to inflate the text.
- Keep technical precision: use the exact term when it is needed, define it once and use it consistently. Plain language is not the same as making the text vague.

Before reporting a documentation change:

- Run the test suite and confirm the result is unchanged.
- Verify every `#` link resolves.
- In `ARCHITECTURE.md`, every line that is only a bold lead ends `:` and is followed by a blank line.
- A formatting-only pass changes markup and line layout only: it may add, move or remove standalone bold leads that group existing blocks and may promote an existing sentence to opening prose; it must not add, remove or reword substantive prose or invent opening text.
- For a formatting-only pass on a CRLF file, keep the multiset of inline code spans, link targets and anchor IDs unchanged and confirm there are no bare LF line endings; formatting must not add, drop or rename any of them.
- Confirm U+200B and U+FEFF do not appear in any file you touched.
