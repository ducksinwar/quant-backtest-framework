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


def test_csv_writes_one_file_per_report_and_its_values_round_trip(tmp_path):
    results = {
        "a": pd.DataFrame([{"x": 1, "y": 2}]),
        "b": pd.DataFrame([{"x": 3, "y": 4}]),
    }
    write_results(results, {"format": "csv", "path": str(tmp_path / "out")})

    for name, df in results.items():
        path = tmp_path / "out" / f"{name}.csv"
        assert path.exists()
        pd.testing.assert_frame_equal(pd.read_csv(path, index_col=0), df)


def test_excel_writes_one_sheet_per_report(tmp_path):
    results = {
        "a": pd.DataFrame([{"x": 1}]),
        "b": pd.DataFrame([{"x": 2}]),
    }
    path = tmp_path / "book.xlsx"
    write_results(results, {"format": "excel", "path": str(path)})

    assert pd.ExcelFile(path).sheet_names == list(results)


def test_excel_creates_the_output_directory(tmp_path, monkeypatch):
    df = pd.DataFrame([{"x": 1}])
    path = tmp_path / "new" / "out.xlsx"
    write_results({"equity_curve": df}, {"format": "excel", "path": str(path)})

    assert path.exists()
    assert pd.ExcelFile(path).sheet_names == ["equity_curve"]

    monkeypatch.chdir(tmp_path)
    write_results({"equity_curve": df}, {"format": "excel", "path": "bare.xlsx"})
    assert (tmp_path / "bare.xlsx").exists()


def test_the_format_defaults_to_csv(tmp_path):
    results = {"a": pd.DataFrame([{"x": 1}])}
    write_results(results, {"path": str(tmp_path / "out")})

    assert (tmp_path / "out" / "a.csv").exists()


def test_the_path_defaults_to_summary_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    results = {"a": pd.DataFrame([{"x": 1}])}
    write_results(results, {"format": "csv"})

    assert (tmp_path / "summary_output" / "a.csv").exists()


def test_an_unknown_format_raises_and_writes_nothing(tmp_path):
    results = {"a": pd.DataFrame([{"x": 1}])}
    out = tmp_path / "out"

    with pytest.raises(ValueError, match="unknown output format"):
        write_results(results, {"format": "json", "path": str(out)})

    assert not out.exists()


def test_a_non_string_output_path_is_refused(tmp_path):
    results = {"a": pd.DataFrame([{"x": 1}])}

    with pytest.raises(ValueError, match="non-empty string"):
        write_results(results, {"format": "csv", "path": ""})
