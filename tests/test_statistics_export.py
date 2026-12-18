"""STAT-06 normalized export, privacy, text safety and atomic publication."""
from dataclasses import replace
import csv
from io import StringIO
from importlib.metadata import version
import json
from pathlib import Path
import zipfile
import pytest

from piriview.app.statistics import binding
from piriview.core.provenance import UserIdentity
from piriview.quantification.adapters import OwnerInputs
from piriview.quantification.exporting import ExportCancelled, _sync_file, export_csv_package, export_xlsx
from piriview.quantification.service import StatisticsService
from test_statistics_service import USER, drain, owners


def test_xlsxwriter_dependency_is_pinned_to_qualified_version():
    assert version("XlsxWriter") == "3.2.9"


@pytest.fixture
def result():
    imaging, segmentation, _, _ = owners()
    service = StatisticsService(OwnerInputs(imaging, segmentation))
    service.DEBOUNCE_SECONDS = 0
    try:
        run = service.submit(binding(imaging, segmentation, "seg", 1, "image"), USER)
        drain(service)
        assert service.status(run).state == "succeeded", service.status(run)
        yield service.result(run)
    finally:
        service.close()
        drain(service)


def decoded_csv(archive, name):
    text = archive.read(name).decode("utf-8")
    return list(csv.DictReader(StringIO(text)))


def test_csv_package_is_normalized_self_describing_private_and_full_precision(result, tmp_path):
    target = tmp_path / "statistics.zip"
    record = export_csv_package(result, target, UserIdentity("export-user", "Export Name"))
    assert record.path == str(target) and record.byte_count == target.stat().st_size
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        names = set(archive.namelist())
        assert {"manifest.json", "analysis.json", "summary.csv", "results_long.csv",
                "sources.csv", "provenance.csv", "dictionary.csv", "histograms.csv"} <= names
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["text_encoding"] == "apostrophe_prefix_v1"
        assert manifest["result_digests"] == [result.result_digest]
        assert all(item["sha256"] and item["bytes"] > 0 for item in manifest["files"])
        sources = decoded_csv(archive, "sources.csv")
        assert "Series name" in sources[0] and "source_key" not in sources[0]
        rows = decoded_csv(archive, "results_long.csv")
        mean = next(row for row in rows if row["Measurement"] == "'Mean")
        assert float(mean["Value"]) == pytest.approx(5.5)
        assert mean["Series name"] == "'"+dict(result.source_metadata)[result.spec.sources[0].source_key]
        assert mean["Label name"] == "'Region"
        assert "run_id" not in mean and "source_key" not in mean
        analysis = archive.read("analysis.json")
        assert b'"username"' not in analysis and b"First" not in analysis
        assert b"Original" in analysis


def test_xlsx_has_expected_sheets_numeric_cells_and_no_formulas(result, tmp_path):
    hostile = replace(result, run_id="run:=1+1")
    target = tmp_path / "statistics.xlsx"
    record = export_xlsx(hostile, target, USER)
    assert record.format == "xlsx" and record.sha256
    with zipfile.ZipFile(target) as archive:
        workbook = archive.read("xl/workbook.xml").decode("utf-8")
        assert all(f'name="{name}"' in workbook for name in
                   ("Summary", "Results", "Sources", "Provenance", "Data Dictionary", "Histograms"))
        worksheets = b"".join(archive.read(name) for name in archive.namelist()
                              if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"))
        assert b"<f>" not in worksheets
        assert b"5.5" in worksheets


def test_cancel_and_overwrite_failures_preserve_existing_output(result, tmp_path):
    target = tmp_path / "statistics.zip"
    target.write_bytes(b"existing-valid-output")
    with pytest.raises(FileExistsError):
        export_csv_package(result, target, USER)
    assert target.read_bytes() == b"existing-valid-output"
    with pytest.raises(ExportCancelled):
        export_csv_package(result, target, USER, overwrite=True, cancel=lambda: True)
    assert target.read_bytes() == b"existing-valid-output"
    record = export_csv_package(result, target, USER, overwrite=True)
    assert target.read_bytes() != b"existing-valid-output" and record.byte_count == target.stat().st_size
    assert not tuple(Path(tmp_path).glob("statistics.zip.*.tmp"))


def test_durability_flush_uses_write_capable_descriptor_for_windows(monkeypatch, tmp_path):
    target = tmp_path / "staged.tmp"
    target.write_bytes(b"complete")
    modes = []
    original = Path.open
    def observed(path, mode="r", *args, **kwargs):
        modes.append(mode)
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", observed)
    _sync_file(target)
    assert modes == ["rb+"]
