"""STAT-UI-C deterministic job races, captured identity and immutable histogram views."""
from dataclasses import replace
from threading import Event, get_ident
from time import monotonic, sleep
from io import StringIO
import csv
import json
from zipfile import ZipFile
import pytest
from PySide6.QtCore import Qt, QTimer
from test_import_ui import app, viewer
from test_statistics_setup_ui import opened, choose
from test_statistics_results_ui import fusion_ui, run, page_for
from test_statistics_palette import wait_for_statistics
from piriview.quantification import calculate
from piriview.quantification.histogram_view import HistogramViewSettings, present_histogram
from piriview.quantification.presentation import recorded_modalities
from piriview.imaging.calibration import QuantitativeCalibration
from piriview.project.statistics import encode_archive, decode_archive


def until(app, predicate, timeout=4):
    end = monotonic() + timeout
    while not predicate():
        app.processEvents(); sleep(.002)
        assert monotonic() < end
    app.processEvents()


def blocked_compute(service, *, late_success=False):
    entered, release = Event(), Event()
    threads = []
    def compute(*args, **kwargs):
        threads.append(get_ident())
        value = calculate(*args, **kwargs) if late_success else None
        entered.set()
        assert release.wait(4)
        return value if late_success else calculate(*args, **kwargs)
    service.compute = compute
    return entered, release, threads


@pytest.mark.parametrize('queued', [True, False])
def test_run_snapshot_survives_selection_and_calibration_edits(app, viewer, queued):
    c, p = fusion_ui(viewer)
    entered, release, threads = blocked_compute(c.statistics)
    originals = p._bindings()
    p.calculate(); identity = p.run_id
    try:
        if not queued:
            until(app, entered.is_set)
            assert threads == [threads[0]] and threads[0] != get_ident()
        p.source.setCurrentIndex(p.source.findData('image'))
        p.metric_checks['image']['mean'].setChecked(False)
        p.scope.setCurrentIndex(p.scope.findData('oblique_plane'))
        p.capture_plane_button.click()
        assert p._captured_plane is not None
        choose(p.segments, ())
        c.set_quantitative_calibration('target', QuantitativeCalibration('pet_suvbw', 'Changed', 'tester', 'BQML', 70, 70000000, 6600))
        assert p.run_id == identity and c.statistics.status(identity).state in ('queued', 'running')
        assert not p.progress.isHidden()
        # The running request remains independent even before debounce captures would normally occur.
        request = c.statistics._active.request if c.statistics._active else c.statistics._pending
        assert request.bindings == originals
        assert {b.dataset_id for b in request.bindings} == {'image', 'target'}
        release.set(); wait_for_statistics(app, viewer)
        result = p.last_result
        assert result.run_id == identity and len(c.statistics.archive.records) == 1
        assert len(result.spec.bindings) == 4
        assert set(recorded_modalities(result.spec).values()) == {'CT', 'PT'}
        assert c.statistics.freshness(identity) == 'stale'
        assert next(m.value for m in result.metrics if m.metric_id == 'suvbw_mean' and m.status == 'ok') == 106
        assert not p.calculate_button.isEnabled()  # next request has no regions
        p.show_history(); page = p._results_window.tabs.currentWidget()
        assert [r[1].split(' · ')[0] for r in page.model.table.rows] == ['CT', 'PET', 'CT', 'PET']
        assert [present_histogram(result, key).unit for key in page.model.table.keys] == ['HU', 'SUVbw', 'HU', 'SUVbw']
        assert decode_archive(json.loads(json.dumps(encode_archive(c.statistics.archive)))) == c.statistics.archive
    finally:
        release.set(); wait_for_statistics(app, viewer)


def test_late_cancelled_success_cannot_overwrite_immediately_queued_run(app, viewer, tmp_path):
    c, p, _, _ = opened(viewer, tmp_path)
    entered, release, threads = blocked_compute(c.statistics, late_success=True)
    p.calculate(); old = p.run_id
    try:
        until(app, entered.is_set)
        p.cancel()
        assert p.calculate_button.isEnabled()
        p.calculate(); new = p.run_id
        assert new != old and c.statistics.status(new).state == 'queued'
        p.on_status(c.statistics.status(old))
        assert p.run_id == new and p.status.text() == 'Queued…'
        release.set(); wait_for_statistics(app, viewer)
        assert c.statistics.status(old).state == 'cancelled'
        assert [e.result.run_id for e in c.statistics.archive.records] == [new]
        assert p.last_result.run_id == new
        window, page = page_for(p)
        assert window.tabs.count() == 1
        assert p.progress.isHidden() and p.calculate_button.isEnabled()
    finally:
        release.set(); wait_for_statistics(app, viewer)


def test_failure_progress_recovery_and_repeated_cancel_cycles(app, viewer, tmp_path, caplog):
    c, p, _, _ = opened(viewer, tmp_path)
    for _ in range(3):
        p.calculate(); identity = p.run_id
        assert p.progress.maximum() == 0
        p.cancel(); wait_for_statistics(app, viewer)
        assert c.statistics.status(identity).state == 'cancelled'
        assert p.calculate_button.isEnabled() and not c.statistics.archive.records
        assert c.statistics._pending_capture is None
    def fail(*args, **kwargs):
        raise RuntimeError('controlled calculation defect')
    c.statistics.compute = fail
    p.calculate(); wait_for_statistics(app, viewer)
    assert c.statistics.status(p.run_id).state == 'failed'
    assert 'failed' in p.status.text().lower() and p.progress.isHidden()
    assert 'controlled calculation defect' in caplog.text
    assert not c.statistics.archive.records and p.calculate_button.isEnabled()
    c.statistics.compute = calculate
    result = run(app, viewer)
    assert len(c.statistics.archive.records) == 1
    assert result.run_id == p.run_id and not viewer.statistics_worker.timer.isActive()


def test_suvpeak_runs_off_ui_thread_and_cancel_shutdown_is_cooperative(app, viewer, tmp_path, monkeypatch):
    c, p, source, _ = opened(viewer, tmp_path)
    c.set_quantitative_calibration(source, QuantitativeCalibration('pet_suvbw', 'Verified', 'tester', 'SUVbw'))
    for key, check in p.metric_checks[source].items():
        check.setChecked(key == 'suvbw_peak')
    from piriview.quantification.models import CalculationCancelled
    entered, release = Event(), Event()
    threads = []
    def peak(binding, inputs, limits, cancel, factor, progress=None):
        threads.append(get_ident()); entered.set()
        while not release.wait(.003):
            if progress: progress(.25)
            if cancel(): raise CalculationCancelled()
        return 1.0
    monkeypatch.setattr('piriview.quantification.peak.suv_peak', peak)
    ticks = []
    timer = QTimer(); timer.setInterval(5); timer.timeout.connect(lambda: ticks.append(1)); timer.start()
    try:
        p.calculate(); identity = p.run_id
        until(app, lambda: entered.is_set() and len(ticks) >= 3)
        assert threads[0] != get_ident()
        c.set_slice(0, 0)
        until(app, lambda: 0 < p.progress.value() < 100 and p.progress.maximum() == 100)
        p.cancel(); wait_for_statistics(app, viewer)
        assert c.statistics.status(identity).state == 'cancelled' and not c.statistics.archive.records
        entered.clear(); p.calculate(); until(app, entered.is_set)
        # Closing the delivery owner detaches callbacks before the worker exits.
        viewer.statistics_worker.close(); release.set()
        until(app, lambda: not c.statistics.busy)
        assert not c.statistics.archive.records and viewer.statistics_worker._closed
    finally:
        release.set(); timer.stop()


def test_histogram_views_are_exact_immediate_and_row_bound(app, viewer):
    c, p = fusion_ui(viewer)
    result = run(app, viewer); original = result.to_dict()
    window, page = page_for(p)
    controls = page.histogram_controls
    page.distribution.header.setChecked(True)
    ct_key = page.active_key()
    recorded = page.histogram.result
    controls.bins.setValue(17)
    custom = controls.presentation.histogram
    assert len(custom.counts) == 17 and sum(custom.counts) == sum(recorded.counts)
    assert all(edge in recorded.edges for edge in custom.edges)
    assert all(d == pytest.approx(count/(custom.finite_count*(b-a))) for d, count, a, b in zip(custom.densities, custom.counts, custom.edges, custom.edges[1:]))
    controls.mode.setCurrentIndex(controls.mode.findData('percent'))
    assert sum(controls.presentation.values) == pytest.approx(100)
    controls.cumulative.setChecked(True)
    assert controls.presentation.values[-1] == pytest.approx(100)
    controls.markers.setChecked(True)
    assert controls.presentation.markers == (('Mean', 5.5),)
    controls.custom.setChecked(True); controls.low.setText('8'); controls.high.setText('2'); controls.changed()
    assert 'minimum < maximum' in controls.message.text()
    controls.low.setText('2'); controls.high.setText('8'); controls.changed()
    assert page.histogram.view_range == (2, 8)
    saved = controls.presentation
    for row in (1, 0, 3, 0, 1, 0):
        page.table.setCurrentIndex(page.proxy.index(row, 2))
        assert page.histogram.result.source_key == page.active_key()[0]
        assert page.histogram.x_label == ('HU' if row%2 == 0 else 'SUVbw')
    assert page.active_key() == ct_key and controls.presentation == saved
    for bins in (32, 64, 16, 40):
        controls.bins.setValue(bins)
    assert len(page.histogram.result.counts) == 40
    controls.bins.setValue(128)
    assert '1–64' in controls.message.text() and len(page.histogram.result.counts) == 40
    assert not c.statistics.busy  # bounded retained-bin work needs no refresh worker
    c.set_quantitative_calibration('target', QuantitativeCalibration('pet_suvbw', 'Changed', 'tester', 'BQML', 70, 70000000, 6600))
    page.table.setCurrentIndex(page.proxy.index(1, 2)); controls.bins.setValue(16)
    assert page.histogram.x_label == 'SUVbw' and page.histogram.result.edges[0] == 100
    assert result.to_dict() == original
    controls.reset.click()
    assert len(page.histogram.result.counts) == 64 and page.histogram.view_range is None
    assert not controls.cumulative.isChecked() and not controls.markers.isChecked()
    assert controls.mode.currentData() == 'count'


def test_custom_histogram_exports_both_views_without_changing_scalars(app, viewer, tmp_path):
    c, p = fusion_ui(viewer); result = run(app, viewer)
    window, page = page_for(p); controls = page.histogram_controls
    controls.bins.setValue(8); controls.mode.setCurrentIndex(controls.mode.findData('percent')); controls.cumulative.setChecked(True)
    controls.custom.setChecked(True); controls.low.setText('2'); controls.high.setText('8'); controls.changed()
    views = {(result.run_id, *key): value for key, value in controls.states.items()}
    from piriview.quantification.exporting import export_collection
    before = result.result_digest
    for format_, suffix in (('csv_zip', '.zip'), ('xlsx', '.xlsx')):
        target = tmp_path / ('custom' + suffix)
        export_collection((result,), target, c.current_user, format_, freshness=('current',), wide=True, histogram_views=views)
        with ZipFile(target) as archive:
            if format_ == 'xlsx':
                assert b'Displayed Histograms' in archive.read('xl/workbook.xml')
            else:
                rows = list(csv.DictReader(StringIO(archive.read('Displayed Histograms.csv').decode())))
                selected = [r for r in rows if r['Source key'] == "'"+page.active_key()[0] and r['Region key'] == "'"+page.active_key()[1]]
                assert len(selected) == 8 and selected[0]['Bin count'] == '8'
                assert selected[0]['Normalization'] == "'percent" and selected[0]['Cumulative'] == '1'
                assert selected[0]['View minimum'] == '2.0' and selected[0]['View maximum'] == '8.0'
                assert float(selected[-1]['Displayed value']) == pytest.approx(100)
                assert len(list(csv.DictReader(StringIO(archive.read('Histograms.csv').decode())))) == 256
    assert result.result_digest == before


def test_canonical_component_identity_and_modality_calibration_guard(app, viewer):
    c, p = fusion_ui(viewer)
    with pytest.raises(ValueError, match='modality'):
        c.set_quantitative_calibration('image', c.imaging.loaded_dataset('target').quantitative_calibration)
    with pytest.raises(ValueError, match='modality'):
        c.set_quantitative_calibration('target', c.imaging.loaded_dataset('image').quantitative_calibration)
    from piriview.ui.statistics_clinical import CalibrationDialog
    for source, missing in (('image', 'SUVbw'), ('target', 'ct_hu')):
        dialog = CalibrationDialog(c.imaging.loaded_dataset(source), 'tester')
        assert dialog.kind.findData(missing) == -1
        dialog.close()
    result = run(app, viewer)
    from piriview.quantification.presentation import component_name
    # Same calibration/labels cannot decide modality: it is the captured source field.
    clinical = tuple(e for e in result.spec.extensions if e[0] != 'clinical_sampling_v1')
    without_calibration = replace(result, spec=replace(result.spec, extensions=clinical))
    assert component_name(without_calibration, result.spec.sources[0].source_key).startswith('CT · ')
    assert component_name(without_calibration, result.spec.sources[1].source_key).startswith('PET · ')
    legacy = replace(result, spec=replace(result.spec, extensions=tuple(e for e in result.spec.extensions if e[0] != 'source_modalities_v1')))
    assert component_name(legacy, result.spec.sources[0].source_key) == 'Original'


def test_recorded_bins_allow_latest_128_and_marker_export_without_refresh_jobs(app, viewer, tmp_path):
    c, p, source, _ = opened(viewer, tmp_path)
    p._active_preset = c.statistics.save_preset('Fine bins', 'volume', 'z', 0, 0, False,
        c.current_user, histogram_bins=256, metric_ids=('mean', 'median', 'p05', 'p95'))
    result = run(app, viewer); window, page = page_for(p)
    controls = page.histogram_controls
    for bins in (32, 64, 128):
        controls.bins.setValue(bins)
    assert len(page.histogram.result.counts) == 128 and not c.statistics.busy
    assert page.histogram.result.finite_count == result.histograms[0].finite_count
    controls.markers.setChecked(True)
    assert {'Mean', 'Median'} <= {name for name, _ in controls.presentation.markers}
    controls.custom.setChecked(True)
    last = controls.presentation
    for low, high in (('nan', '3'), ('1', 'inf'), ('4', '4'), ('hello', '6')):
        controls.low.setText(low); controls.high.setText(high); controls.changed()
        assert controls.presentation == last and controls.message.text()
    controls.reset.click(); page.distribution.header.setChecked(True)
    window.resize(1150, 820); app.processEvents()
    window.grab().save(str(tmp_path / 'histogram-controls.png'))
    window.close(); p.show_history()
    assert page.histogram.result == present_histogram(result, page.active_key()).histogram


def test_format32_legacy_digest_and_new_modality_validation(app, viewer, tmp_path):
    c, p, _, _ = opened(viewer, tmp_path); result = run(app, viewer)
    spec = replace(result.spec, extensions=tuple(e for e in result.spec.extensions if e[0] != 'source_modalities_v1'))
    legacy = replace(result, spec=spec, input_token=replace(result.input_token, spec_digest=spec.spec_digest))
    archive = replace(c.statistics.archive, records=(replace(c.statistics.archive.records[0], result=legacy),))
    from piriview.project import ProjectDocument
    from piriview.project.codec import to_manifest
    from piriview.project.migrations import migrate_project_dict
    from piriview.project.statistics import decode_result
    payload = json.loads(json.dumps(to_manifest(replace(ProjectDocument(), analyses=archive))))
    payload['project_format_version'] = 32; payload['analyses']['schema_version'] = '7.0'
    migrated = migrate_project_dict(payload)
    assert migrated['project_format_version'] == 46 and payload['project_format_version'] == 32
    recovered = decode_archive(migrated['analyses']).records[0].result
    assert recovered.result_digest == legacy.result_digest and recorded_modalities(recovered.spec) == {}
    bad = result.to_dict()
    bad['spec']['extensions'] = tuple((name, ((rows[0][0], 'CT'), (rows[0][0], 'PT'))) if name == 'source_modalities_v1' else (name, rows)
                                      for name, rows in bad['spec']['extensions'])
    with pytest.raises(ValueError, match='modalities'):
        decode_result(bad)
