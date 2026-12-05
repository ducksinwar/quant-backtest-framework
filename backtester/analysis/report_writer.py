"""Writing a summary's report frames to disk.

Split out of :class:`~backtester.analysis.summary.Summary`: computing results and
publishing them are different jobs, and only this one knows about file
formats.  ``Summary.generate`` calls :func:`write_results` when its spec
carries an ``output`` block.
"""

from __future__ import annotations

import os

import pandas as pd


def write_results(results: dict, output_spec: dict) -> None:
    """Write every frame in *results* to ``output_spec``'s path and format.

    ``format`` is ``csv`` (default), ``excel`` or ``parquet``; ``path`` is a
    directory for the columnar formats and the workbook path for ``excel``.

    A sheet name is truncated to Excel's 31-character limit -- the summary's
    report keys can be longer.  Two keys that share their first 31 characters
    would land on one sheet and the second would replace the first with no
    exception, so the truncation is computed once, checked for collisions, and
    only then written: a collision raises ``ValueError`` naming both keys.
    Nothing renames a sheet behind the caller's back.
    """
    fmt = output_spec.get("format", "csv")
    path = output_spec.get("path", "summary_output")

    if fmt == "excel":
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
        with pd.ExcelWriter(path) as writer:
            for name, df in results.items():
                df.to_excel(writer, sheet_name=safe[name])
    elif fmt == "csv":
        os.makedirs(path, exist_ok=True)
        for name, df in results.items():
            df.to_csv(f"{path}/{name}.csv")
    elif fmt == "parquet":
        os.makedirs(path, exist_ok=True)
        for name, df in results.items():
            df.to_parquet(f"{path}/{name}.parquet")
