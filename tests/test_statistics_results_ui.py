"""STAT-UI-B immutable tabs, wide tables, recorded scales and shared exports."""
from dataclasses import replace
from io import StringIO
import csv
import json
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import pytest
from PySide6.QtCore import Qt, QItemSelectionModel
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_import_ui import app, viewer
from test_statistics_setup_ui import opened, choose, add_roi
from test_statistics_palette import wait_for_statistics
from test_statistics_refinements import fusion_pair
from piriview.imaging.calibration import QuantitativeCalibration
from piriview.quantification.presentation import result_table, row_histogram
from piriview.quantification.exporting import export_collection
from piriview.project.statistics import encode_archive, decode_archive


def run(app, viewer):
    palette = viewer.statistics_palette
    palette.calculate()
    wait_for_statistics(app, viewer)
    assert palette.last_result is not None, palette.status.text()
    return palette.last_result


def page_for(palette):
    palette.show_history()
    QApplication.processEvents()
    return palette._results_window, palette._results_window.tabs.currentWidget()


def test_modeless_tabs_repeat_run_closed_window_and_archive_removal(app, viewer, tmp_path):
    c, p, source, selected = opened(viewer, tmp_path)
    first = run(app, viewer)
    original = first.to_dict()
    assert p._results_window is None
    assert p.status.text().endswith('metrics · Done')
    window, page = page_for(p)
    assert not window.isModal() and window.windowModality() == Qt.WindowModality.NonModal
    assert QApplication.activeModalWidget() is None and window.tabs.count() == 1
    assert page.model.rowCount() == 1
    assert page.model.table.headers[:2] == ('Region', 'Component')
    second = run(app, viewer)
    assert second.run_id != first.run_id and second.metrics == first.metrics
    assert second.histograms == first.histograms
    assert window.tabs.count() == 2 and window.tabs.currentWidget().result is second
    assert c.statistics.status(second.run_id).cache_hit
    choose(p.segments, ())
    c.set_slice(0, 0)
    assert first.to_dict() == original
    choose(p.segments, (selected,))
    window.resize(980, 610)
    window.close()
    third = run(app, viewer)
    assert not window.isVisible() and len(c.statistics.archive.records) == 3
    p.show_history()
    assert window.width() == 980 and window.tabs.currentWidget().result is third
    window.close_tab(1)
    assert [e.result.run_id for e in c.statistics.archive.records] == [first.run_id, third.run_id]
    exported = []
    window.export_callback = lambda **kwargs: exported.append(kwargs)
    window.export_all()
    assert [r.run_id for r in exported[0]['results']] == [first.run_id, third.run_id]
    assert decode_archive(json.loads(json.dumps(encode_archive(c.statistics.archive)))) == c.statistics.archive
    window.close()


def test_numeric_sort_copy_precision_and_reordered_columns(app, viewer, tmp_path):
    c, p, source, selected = opened(viewer, tmp_path)
    add_roi(c, source, 'Later', 2)
    add_roi(c, source, 'Earlier', 0)
    p.refresh(); p.region_kind.setCurrentIndex(1); choose(p.rois, ('Later', 'Earlier'))
    result = run(app, viewer)
    before = result.to_dict()
    window, page = page_for(p)
    assert page.model.rowCount() == 2
    mean = next(i for i, title in enumerate(page.model.table.headers) if title.startswith('Mean ['))
    page.table.sortByColumn(mean, Qt.SortOrder.AscendingOrder)
    app.processEvents()
    raw = [page.proxy.index(r, mean).data(Qt.ItemDataRole.UserRole) for r in range(2)]
    assert raw[0] < raw[1]
    assert page.proxy.index(0, mean).data() == f'{raw[0]:.2f}'
    header = page.table.horizontalHeader()
    header.moveSection(header.visualIndex(mean), 2)
    page.table.setColumnWidth(mean, 211)
    assert page.table.columnWidth(mean) == 211
    page.table.setColumnWidth(0, 190)
    assert page.table.frozen.columnWidth(0) == 190
    # A metric cannot displace frozen identity columns.
    header.moveSection(2, 0)
    assert page.table.column_order()[:2] == (0, 1)
    selection = page.table.selectionModel()
    selection.clearSelection()
    for row in (0, 1):
        selection.select(page.proxy.index(row, mean), QItemSelectionModel.SelectionFlag.Select)
    page.table.setFocus(); app.processEvents()
    QTest.keyClick(page.table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    text = QApplication.clipboard().text().splitlines()
    assert text == [page.model.table.headers[mean], *(f'{v:.2f}' for v in raw)]
    window.copy_all()
    assert QApplication.clipboard().text().splitlines()[0].split('\t')[:3] == ['Region', 'Component', page.model.table.headers[mean]]
    c.set_user_preferences(replace(c.user_preferences(), statistics_decimals=4))
    window.sync()
    assert page.proxy.index(0, mean).data() == f'{raw[0]:.4f}'
    page.table.setCurrentIndex(page.proxy.index(0, mean))
    page.distribution.header.setChecked(True)
    app.processEvents()
    key = page.active_key()
    assert page.histogram.result == row_histogram(result, key)[0]
    page.table.sortByColumn(mean, Qt.SortOrder.DescendingOrder)
    app.processEvents()
    assert page.active_key() == key
    assert page.histogram.result == row_histogram(result, key)[0]
    assert result.to_dict() == before
    window.grab().save(str(tmp_path / 'statistics-results.png'))
    window.close()


def fusion_ui(viewer):
    imaging, segmentation, _, fusion = fusion_pair()
    c = viewer.controller
    c.imaging.adopt_workspace(imaging)
    mask = segmentation.get('seg')
    c.segmentation.commit((mask, replace(mask, segmentation_id='second', name='Second',
        labels=(replace(mask.labels[0], name='Second region'),))), replace_workspace=True)
    c.segmentation.select(('seg', 1))
    c.assign_series_to_cell(fusion.dataset_id, cell_id=0); c.select_cell(0)
    p = viewer.statistics_palette
    p.refresh(reset_inputs=True)
    choose(p.segments, (('seg', 1), ('second', 1)))
    for identity, checks in p.metric_checks.items():
        wanted = ('volume_mm3', 'mean') if identity == 'image' else ('volume_mm3', 'suvbw_mean')
        for key, check in checks.items():
            check.setChecked(key in wanted)
    return c, p


def test_fusion_region_first_units_dashes_volume_and_histograms(app, viewer, tmp_path):
    c, p = fusion_ui(viewer)
    result = run(app, viewer)
    window, page = page_for(p)
    table = page.model.table
    assert len(table.rows) == 4
    assert [k[1] for k in table.keys] == [table.keys[0][1]]*2 + [table.keys[2][1]]*2
    assert [row[1].split(' · ')[0] for row in table.rows] == ['CT', 'PET', 'CT', 'PET']
    ct = table.headers.index('Mean [HU]')
    suv = next(i for i, title in enumerate(table.headers) if 'SUV' in title)
    volume = table.headers.index('Volume [mm³]')
    assert table.rows[0][ct] == 5.5 and table.rows[1][ct] is None
    assert table.rows[0][suv] is None and table.rows[1][suv] == 106
    assert page.model.index(0, suv).data() == '—'
    assert [row[volume] for row in table.rows] == [12]*4
    assert 'HU ✓' in p.calibration_status.text() and 'SUVbw ✓' in p.calibration_status.text()
    for row, unit in enumerate(('HU', 'SUVbw', 'HU', 'SUVbw')):
        page.table.setCurrentIndex(page.proxy.index(row, ct))
        assert page.histogram.x_label == unit
        assert page.histogram.result.source_key == table.keys[row][0]
    page.distribution.header.setChecked(True)
    window.resize(1100, 760); app.processEvents()
    window.grab().save(str(tmp_path / 'fusion-results.png'))
    window.close()


def test_suv_histogram_recorded_factor_density_and_calibration_staleness(app, viewer, tmp_path):
    c, p, source, selected = opened(viewer, tmp_path)
    cal = QuantitativeCalibration('pet_suvbw', 'Verified activity', 'tester', 'BQML', 70, 70000000, 6600)
    c.set_quantitative_calibration(source, cal)
    first = run(app, viewer)
    original = first.to_dict()
    window, page = page_for(p)
    h, unit = row_histogram(first, first.spec.bindings[0])
    assert unit == 'SUVbw' and h.edges == pytest.approx(tuple(v * .001 for v in first.histograms[0].edges))
    assert h.densities == pytest.approx(tuple(v / .001 for v in first.histograms[0].densities))
    c.set_quantitative_calibration(source, replace(cal, dose_bq=35000000))
    window.sync()
    assert 'Stale' in page.summary.text()
    assert first.to_dict() == original and page.histogram.result == h
    second = run(app, viewer)
    assert second.run_id != first.run_id
    assert row_histogram(second, second.spec.bindings[0])[0].edges == pytest.approx(tuple(v*2 for v in h.edges))
    window.tabs.setCurrentIndex(0)
    assert window.tabs.currentWidget().histogram.result == h
    window.close()


@pytest.mark.parametrize('unit', ['Bq/mL', 'kBq/mL', 'source_value'])
def test_uncalibrated_activity_and_generic_histogram_units(app, viewer, unit):
    from piriview.core.quantities import ValueSemantics
    imaging, segmentation, _, fusion = fusion_pair()
    imaging.set_quantitative_calibration('image', None)
    source = replace(imaging.loaded_dataset('image'), modality='PT', quantitative_calibration=None,
        value_semantics=ValueSemantics() if unit == 'source_value' else ValueSemantics('activity_concentration', unit, unit, ('Verified',)))
    from piriview.imaging.workspace import ImagingWorkspace
    from piriview.imaging.service import ImagingService
    imaging = ImagingService.from_workspace(ImagingWorkspace(tuple(s for s in imaging.series() if s.dataset_id != fusion.dataset_id),
        (source, imaging.loaded_dataset('target')), ()))
    c = viewer.controller
    c.imaging.adopt_workspace(imaging); c.segmentation.adopt_workspace(segmentation)
    c.segmentation.select(('seg', 1)); c.assign_series_to_cell('image', cell_id=0); c.select_cell(0)
    p = viewer.statistics_palette; p.refresh(reset_inputs=True)
    result = run(app, viewer)
    assert 'SUV' not in p.calibration_status.text() and 'HU' not in p.calibration_status.text()
    h, actual = row_histogram(result, result.spec.bindings[0])
    assert actual == source.value_semantics.unit_label
    assert h is result.histograms[0]
    assert not any('SUV' in header or '[HU]' in header for header in result_table(result).headers)


def test_wide_current_and_history_exports_precision_sheets_and_histograms(app, viewer, tmp_path):
    c, p, source, selected = opened(viewer, tmp_path)
    first = run(app, viewer)
    # Use an existing non-rounded SD scalar; display must not change the exporter.
    second = run(app, viewer)
    table = result_table(first)
    column = next(i for i, value in enumerate(table.rows[0]) if isinstance(value, float) and round(value, 2) != value)
    value = table.rows[0][column]
    order = (0, 1, column, *(i for i in range(2, len(table.headers)) if i != column))
    for results, stem in (((first,), 'current'), ((first, second), 'all')):
        for format_, suffix in (('csv_zip', '.zip'), ('xlsx', '.xlsx')):
            target = tmp_path / (stem + suffix)
            records = export_collection(results, target, c.current_user, format_, freshness=('current',)*len(results),
                wide=True, column_orders={first.run_id: order})
            assert len(records) == len(results)
            with ZipFile(target) as archive:
                assert archive.testzip() is None
                if format_ == 'csv_zip':
                    files = [n for n in archive.namelist() if n.startswith('R0') and n.endswith('.csv')]
                    assert len(files) == len(results)
                    rows = list(csv.DictReader(StringIO(archive.read(files[0]).decode())))
                    assert list(rows[0])[:3] == ['Region', 'Component', table.headers[column]]
                    assert float(rows[0][table.headers[column]]) == value
                    assert len(list(csv.DictReader(StringIO(archive.read('Summary.csv').decode())))) == len(results)
                    hist = list(csv.DictReader(StringIO(archive.read('Histograms.csv').decode())))
                    assert len(hist) == 64 * len(results) and 'Unit' in hist[0] and 'Run ID' in hist[0]
                    analyses = json.loads(archive.read('analyses.json'))
                    assert [r['result_digest'] for r in analyses] == [r.result_digest for r in results]
                else:
                    ns = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
                    tree = ET.fromstring(archive.read('xl/workbook.xml'))
                    sheets = [s.attrib['name'] for s in tree.findall('s:sheets/s:sheet', ns)]
                    assert sheets[0] == 'Summary' and sum(n.startswith('R0') for n in sheets) == len(results)
                    assert 'Histograms' in sheets and 'Provenance' in sheets
                    xml = archive.read('xl/worksheets/sheet2.xml')
                    assert b'xSplit="2"' in xml and b'<f>' not in xml
                    root = ET.fromstring(xml)
                    numeric = [float(v.text) for v in root.findall('.//s:c[@r="C2"]/s:v', ns)]
                    assert numeric == pytest.approx([value], rel=1e-14)


def test_basic_only_pet_records_calibration_and_exports_suv_histogram(app, viewer, tmp_path):
    c, p, source, selected = opened(viewer, tmp_path)
    cal = QuantitativeCalibration('pet_suvbw', 'Verified activity', 'tester', 'BQML', 70, 70000000, 6600)
    c.set_quantitative_calibration(source, cal)
    for key, check in p.metric_checks[source].items():
        check.setChecked(key == 'mean')
    result = run(app, viewer)
    from piriview.quantification.clinical import recorded_clinical
    assert recorded_clinical(result.spec)[result.spec.bindings[0]].calibration == cal
    assert result_table(result).headers[-1] == 'Mean [Bq/mL]'
    h, unit = row_histogram(result, result.spec.bindings[0])
    assert unit == 'SUVbw'
    target = tmp_path / 'suv.zip'
    export_collection((result,), target, c.current_user, 'csv_zip', freshness=('current',), wide=True)
    with ZipFile(target) as archive:
        hist = list(csv.DictReader(StringIO(archive.read('Histograms.csv').decode())))
        assert float(hist[0]['lower']) == h.edges[0] and float(hist[0]['density']) == h.densities[0]
        assert hist[0]['Unit'] == "'SUVbw"
    assert decode_archive(json.loads(json.dumps(encode_archive(c.statistics.archive)))) == c.statistics.archive


def test_fusion_export_safe_names_and_ui_export_records(app, viewer, tmp_path, monkeypatch):
    c, p = fusion_ui(viewer)
    first = run(app, viewer)
    second = run(app, viewer)
    window, page = page_for(p)
    import piriview.ui.statistics_palette as module
    destination = tmp_path / 'fusion.xlsx'
    monkeypatch.setattr(module.QFileDialog, 'getSaveFileName', lambda *args: (str(destination), 'Excel workbook (*.xlsx)'))
    monkeypatch.setattr(module, 'run_import_task', lambda parent, message, operation, **kw: operation())
    window.export_all()
    assert destination.exists()
    assert all(len(e.exports) == 1 and e.exports[0].profile_id == 'named_statistics_wide' for e in c.statistics.archive.records)
    assert decode_archive(json.loads(json.dumps(encode_archive(c.statistics.archive)))) == c.statistics.archive
    with ZipFile(destination) as archive:
        assert b'R001' in archive.read('xl/workbook.xml') and b'R002' in archive.read('xl/workbook.xml')
    # Names are bounded, path-safe and unique even after punctuation removal.
    from piriview.quantification.exporting import _wide_tables, _export_payload
    from piriview.quantification.presentation import tab_name
    hostile = replace(first, source_metadata=tuple((k, '=Bad/[]:*?\\Name') for k, v in first.source_metadata),
        spec=replace(first.spec, extensions=tuple(e for e in first.spec.extensions if e[0] != 'region_names_v1')),
        region_metadata=tuple((k, 'Bad/[]:*?\\Region') for k, v in first.region_metadata))
    tables = _wide_tables((hostile, second), tuple(_export_payload(r, c.current_user, 'current') for r in (hostile, second)), {}, None)
    assert len(tables) == len(set(n.casefold() for n in tables))
    assert all(len(n) <= 31 and not any(ch in n for ch in '[]:*?/\\') for n in tables)
    window.close()


def test_source_calibration_shortcut_and_precision_preference(app, viewer, tmp_path, monkeypatch):
    c, p, source, _ = opened(viewer, tmp_path)
    opened_sources = []
    monkeypatch.setattr('piriview.ui.statistics_clinical.review_series_calibration',
        lambda controller, identity, parent: opened_sources.append((controller, identity)))
    p.calibration_status.click()
    assert opened_sources == [(c, source)] and p.calibration_status.text() == 'Image value'
    from piriview.ui.preferences_dialog import PreferencesDialog
    dialog = PreferencesDialog(c.user_preferences(), c.set_user_preferences)
    dialog.statistics_settings.decimals.setValue(5)
    assert dialog._apply()
    assert c.user_preferences().statistics_decimals == 5
    from piriview.preferences.storage import JsonPreferencesStore
    store = JsonPreferencesStore(tmp_path / 'preferences.json')
    store.save(c.user_preferences())
    assert store.load().statistics_decimals == 5
    payload = json.loads(store.path.read_text()); payload['schema_version'] = 10
    store.path.write_text(json.dumps(payload))
    assert store.load().statistics_decimals == 2
    for invalid in (-1, 11, 2.5, True):
        with pytest.raises(ValueError):
            replace(c.user_preferences(), statistics_decimals=invalid)
    dialog.close()


def test_large_recorded_histogram_exports_complete_provenance(app, viewer, tmp_path):
    c, p, source, _ = opened(viewer, tmp_path)
    p._active_preset = c.statistics.save_preset('Detailed bins', 'volume', 'z', 0, 0, False,
        c.current_user, histogram_bins=1024, metric_ids=('mean',))
    result = run(app, viewer)
    assert len(result.histograms[0].counts) == 1024
    from piriview.quantification.exporting import _analysis_payload, _wide_tables, _export_payload
    rows = _wide_tables((result,), (_export_payload(result, c.current_user, 'current'),), {}, None)['Provenance']
    parts = [r for r in rows if r['record_kind'] == 'analysis']
    assert len(parts) > 1 and max(len(r['payload_json']) for r in parts) <= 15000
    assert json.loads(''.join(r['payload_json'] for r in parts)) == json.loads(json.dumps(_analysis_payload(result)))
    path = tmp_path / 'detailed.xlsx'
    export_collection((result,), path, c.current_user, 'xlsx', freshness=('current',), wide=True)
    with ZipFile(path) as archive:
        assert archive.testzip() is None
