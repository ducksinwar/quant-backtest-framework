"""``write_results``: a truncated sheet name must not overwrite another."""

import pandas as pd
import pytest

from backtester.analysis.report_writer import write_results


def test_two_names_sharing_31_characters_are_refused(tmp_path):
    # The keys differ only after Excel's 31-character limit, so the second
    # sheet would replace the first and the workbook would still look complete.
    prefix = "a" * 31
    results = {
        f"{prefix}_gross": pd.DataFrame([{"x": 1}]),
        f"{prefix}_net": pd.DataFrame([{"x": 2}]),
    }
    path = tmp_path / "book.xlsx"

    with pytest.raises(ValueError, match="both truncate"):
        write_results(results, {"format": "excel", "path": str(path)})

    assert not path.exists()
