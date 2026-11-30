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
    report keys can be longer, and a silently renamed sheet is better than a
    write that fails at the end of a long run.
    """
    fmt = output_spec.get("format", "csv")
    path = output_spec.get("path", "summary_output")

    if fmt == "excel":
        with pd.ExcelWriter(path) as writer:
            for name, df in results.items():
                safe_name = name[:31]
                df.to_excel(writer, sheet_name=safe_name)
    elif fmt == "csv":
        os.makedirs(path, exist_ok=True)
        for name, df in results.items():
            df.to_csv(f"{path}/{name}.csv")
    elif fmt == "parquet":
        os.makedirs(path, exist_ok=True)
        for name, df in results.items():
            df.to_parquet(f"{path}/{name}.parquet")
