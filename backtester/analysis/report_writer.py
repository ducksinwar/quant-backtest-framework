"""Writing a summary's report frames to disk.

Only this module knows about file formats.  ``Summary.generate`` calls
:func:`write_results` when its spec carries an ``output`` block.
"""

from __future__ import annotations

import os

import pandas as pd


def _write_excel(results: dict, path: str) -> None:
    """Excel's own limit is 31 characters, and the report keys can be
    longer.  Two keys that share their first 31 characters would land on
    one sheet and the second would replace the first with no exception, so
    the truncation is computed once, checked for collisions, and only then
    written: a collision raises ``ValueError`` naming both keys.  Nothing
    renames a sheet behind the caller's back.
    """
    safe = {name: name[:31] for name in results}
    taken: dict[str, str] = {}
    for name, sheet_name in safe.items():
        owner = taken.get(sheet_name)
        if owner is not None:
            raise ValueError(
                f"report names {owner!r} and {name!r} both truncate to "
                f"the Excel sheet name {sheet_name!r}; rename one of them"
            )
        taken[sheet_name] = name
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with pd.ExcelWriter(path) as writer:
        for name, df in results.items():
            df.to_excel(writer, sheet_name=safe[name])


def _write_csv(results: dict, path: str) -> None:
    os.makedirs(path, exist_ok=True)
    for name, df in results.items():
        df.to_csv(f"{path}/{name}.csv")


def _write_parquet(results: dict, path: str) -> None:
    os.makedirs(path, exist_ok=True)
    for name, df in results.items():
        df.to_parquet(f"{path}/{name}.parquet")


#: The one expression of which formats exist: the writer *is* the mapping,
#: so a format cannot be named here and missing from the dispatch, or
#: dispatched and missing from the refusal's list.
_WRITER_BY_FORMAT = {
    "excel": _write_excel,
    "csv": _write_csv,
    "parquet": _write_parquet,
}

_OUTPUT_SPEC_KEYS = frozenset({"format", "path"})


def validate_output_spec(output_spec) -> tuple[str, str]:
    """``(format, path)`` for a spec, with every default filled in.

    Raises on anything the writer could not act on.  Called twice on
    purpose: once from ``Summary.__init__``, so a mistyped format fails at
    construction instead of at the last step of a run, and once from
    ``write_results``, which is public and can be called directly.

    An empty spec is refused.  ``Summary.generate`` writes only when the
    output block is truthy, so ``{}`` would be approved here and then
    produce nothing -- the same "reads as one thing, does another" this
    validator exists to stop.  ``None``, or no key at all, is how output
    is disabled.

    ``path`` means what ``format`` makes it mean: the workbook file for
    ``excel``, a directory the per-report files are created in for ``csv``
    and ``parquet``.  One key, because a spec names one output; two shapes,
    because a workbook is one file and a columnar format is a set of them.
    """
    if not isinstance(output_spec, dict):
        raise TypeError(
            f"the output spec must be a dict, got "
            f"{type(output_spec).__name__}"
        )
    if not output_spec:
        raise ValueError(
            "the output spec is empty; an empty spec writes nothing.  "
            "Omit 'output' or set it to None to disable output, or give "
            "it a format and a path."
        )
    unknown = set(output_spec) - _OUTPUT_SPEC_KEYS
    if unknown:
        raise ValueError(
            f"unknown output spec key(s) {sorted(unknown)}; valid keys "
            f"are {sorted(_OUTPUT_SPEC_KEYS)}"
        )
    fmt = output_spec.get("format", "csv")
    if fmt not in _WRITER_BY_FORMAT:
        raise ValueError(
            f"unknown output format {fmt!r}; expected one of "
            f"{sorted(_WRITER_BY_FORMAT)}"
        )
    path = output_spec.get("path", "summary_output")
    if not isinstance(path, str) or not path:
        raise ValueError(
            f"the output path must be a non-empty string, got {path!r}"
        )
    return fmt, path


def write_results(results: dict, output_spec: dict) -> None:
    """Write every frame in *results* to ``output_spec``'s path and format.

    ``path`` is a workbook file for ``excel`` and a directory for ``csv``
    and ``parquet``; :func:`validate_output_spec` states the rule.
    """
    fmt, path = validate_output_spec(output_spec)
    _WRITER_BY_FORMAT[fmt](results, path)
