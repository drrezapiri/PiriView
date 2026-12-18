"""First visible Statistics palette: native source, grouped table and histogram."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from time import monotonic, sleep
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from piriview.app.importing import ImportChoice, ImportRole
from piriview.core.events import ViewerEvent
from test_file_import import write_nifti
from test_import_ui import app, viewer


def wait_for_statistics(app, viewer, timeout=4):
    end = monotonic() + timeout
    while viewer.controller.statistics.busy:
        app.processEvents()
        assert monotonic() < end
        sleep(.005)
    app.processEvents()


def open_pair(viewer, tmp_path):
    source_values = np.arange(60, dtype=np.float32).reshape(3, 4, 5)
    labels = np.zeros_like(source_values, dtype=np.uint8)
    labels[1:, 1:, 1:] = 7
    image_path = write_nifti(tmp_path / "source.nii", source_values)
    mask_path = write_nifti(tmp_path / "mask.nii", labels)
    scan = viewer.controller.scan_import((image_path, mask_path))
    image = next(item for item in scan.candidates if item.name == "source.nii")
    mask = next(item for item in scan.candidates if item.name == "mask.nii")
    prepared = viewer.controller.prepare_import(scan, (
        ImportChoice(image.key, ImportRole.IMAGE, reviewed=True),
        ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True),
    ), replace_workspace=True)
    viewer.controller.commit_import(prepared)
    viewer.controller.assign_series_to_cell(image.key, cell_id=0)
    viewer.controller.select_cell(0)
    item = viewer.controller.segmentation.maps()[0]
    viewer.controller.segmentation.select((item.segmentation_id, 7))
    viewer.statistics_palette.refresh(reset_inputs=True)
    return image.key


def metric_row(palette, metric_id):
    for index in range(palette.table.topLevelItemCount()):
        item = palette.table.topLevelItem(index)
        if item.data(0, Qt.ItemDataRole.UserRole) == metric_id:
            return item
    raise AssertionError(metric_id)


def test_palette_calculates_original_values_groups_metrics_histogram_and_copy(app, viewer, tmp_path):
    source_id = open_pair(viewer, tmp_path)
    viewer.tool_palettes.select("stats")
    palette = viewer.statistics_palette
    assert viewer.tool_palettes.pages["stats"].widget() is palette
    assert palette.segments.items.count() == 1
    assert palette.source.count() == 2
    assert palette.source.currentData() == source_id
    assert palette.calculate_button.icon().isNull() is False
    source = viewer.imaging.loaded_dataset(source_id)
    mask = viewer.controller.segmentation.maps()[0]
    expected = source.volume[mask.values == 7]
    before = source.volume.copy(), mask.values.copy(), viewer.navigation.state(0).orientation
    palette.calculate_button.click()
    wait_for_statistics(app, viewer)
    assert palette.last_result is not None
    assert palette.export_button.isEnabled()
    assert palette.last_result.histograms[0].finite_count == expected.size
    assert sum(palette.last_result.histograms[0].counts) == expected.size
    assert float(metric_row(palette, "mean").text(1)) == pytest.approx(float(expected.mean()))
    assert metric_row(palette, "volume_mm3").text(2) == "mm³"
    assert palette.table.topLevelItemCount() == 8
    assert "64 equal-width bins" in palette.histogram_label.text()
    palette.copy_button.click()
    copied = QApplication.clipboard().text()
    assert "Metric ID\tMeasure\tValue\tUnit\tStatus\tReason" in copied
    assert "mean\tMean" in copied and "volume_mm3\tVolume" in copied
    viewer.controller.set_window_level(0, 10, 20)
    app.processEvents()
    assert palette.last_result is not None
    np.testing.assert_array_equal(source.volume, before[0])
    np.testing.assert_array_equal(mask.values, before[1])
    assert viewer.navigation.state(0).orientation == before[2]


def test_geometry_only_retains_volume_and_explains_missing_values(app, viewer, tmp_path):
    labels = np.zeros((3, 4, 5), dtype=np.uint8)
    labels[1:, 1:, 1:] = 4
    path = write_nifti(tmp_path / "standalone-mask.nii", labels)
    scan = viewer.controller.scan_import((path,))
    prepared = viewer.controller.prepare_import(scan, (
        ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION),
    ), replace_workspace=True)
    viewer.controller.commit_import(prepared)
    viewer.tool_palettes.select("stats")
    palette = viewer.statistics_palette
    assert palette.source.count() == 1 and palette.source.currentData() is None
    assert not palette.calculate_button.isEnabled()
    assert palette.last_result is None


def test_metadata_and_active_cell_change_reuse_whole_volume_without_relabeling(app, viewer, tmp_path):
    open_pair(viewer, tmp_path)
    palette = viewer.statistics_palette
    palette.calculate_button.click()
    wait_for_statistics(app, viewer)
    first = palette.last_result.run_id
    item = viewer.controller.segmentation.maps()[0]
    label = item.labels[0]
    viewer.controller.segmentation.update_label((item.segmentation_id, label.value), name="Renamed")
    viewer.controller._emit(ViewerEvent(topic="segments_changed", cell_id=0))
    app.processEvents()
    assert palette.last_result.run_id == first and palette.run_id is None
    assert palette.status.text().endswith("metrics · Done")
    assert viewer.controller.statistics.freshness(first) == "current"
    viewer.controller.select_cell(1)
    app.processEvents()
    assert palette.last_result.run_id == first


def test_palette_selection_is_explicit_and_does_not_move_view(app, viewer, tmp_path):
    open_pair(viewer, tmp_path)
    palette = viewer.statistics_palette
    before = viewer.navigation.snapshot()
    palette.source.setCurrentIndex(0)
    app.processEvents()
    assert viewer.navigation.snapshot() == before
    assert palette.last_result is None
    assert not palette.calculate_button.isEnabled()


def test_comparison_has_one_row_per_segment_and_shared_histogram(app, viewer, tmp_path):
    from dataclasses import replace
    from piriview.segmentation.models import SegmentLabel
    source_id = open_pair(viewer, tmp_path)
    c, palette = viewer.controller, viewer.statistics_palette
    item = c.segmentation.maps()[0]
    labels = item.values.copy()
    labels[labels == 0] = 3
    c.segmentation.commit((replace(item, values=labels, labels=(*item.labels, SegmentLabel(3, "Other", (0, 255, 0)))),), replace_workspace=True)
    c._emit(ViewerEvent(topic="segments_changed"))
    for i in range(palette.segments.items.count()):
        palette.segments.items.item(i).setCheckState(Qt.CheckState.Checked)
    before = c.navigation.workspace_snapshot()
    palette.calculate_button.click()
    wait_for_statistics(app, viewer)
    result = palette.last_result
    assert result is not None, palette.status.text()
    assert len(result.spec.bindings) == 2
    assert palette.table.topLevelItemCount() == 2
    assert len(result.histograms) == 2 and result.histograms[0].edges == result.histograms[1].edges
    source = c.imaging.loaded_dataset(source_id).volume
    for region in result.spec.regions:
        expected = source[labels == region.label_value].mean()
        actual = next(m.value for m in result.metrics if m.region_key == region.region_key and m.metric_id == "mean")
        assert actual == pytest.approx(expected)
    assert c.navigation.workspace_snapshot() == before
    assert palette.expand_button.isEnabled()
    palette.copy_button.click()
    text = QApplication.clipboard().text()
    assert all(r.region_key in text for r in result.spec.regions)


def test_saved_measurement_ui_works_without_a_segmentation(app, viewer, tmp_path):
    from piriview.measurements.models import RoiAnnotation, MeasurementView, MeasurementDisplay
    from piriview.measurements.recall import geometry_for_view
    from test_file_import import open_images
    c, palette = viewer.controller, viewer.statistics_palette
    image = open_images(c, [write_nifti(tmp_path / "roi-source.nii", np.arange(64, dtype=np.float32).reshape(4, 4, 4))]).descriptors[0]
    c.assign_series_to_cell(image.dataset_id, cell_id=0)
    view = MeasurementView("axial", 1, display=MeasurementDisplay())
    plane = geometry_for_view(c.imaging.loaded_dataset(image.dataset_id), view)
    points = tuple(plane.geometry.patient_point(y, x) for y, x in ((1, 1), (1, 2), (2, 2), (2, 1)))
    item = RoiAnnotation("roi", image.dataset_id, "Saved polygon", plane, points, view=view)
    c.measurements.put(item)
    c._emit(ViewerEvent(topic="measurements_changed"))
    palette.region_kind.setCurrentIndex(1)
    palette.rois.items.item(0).setCheckState(Qt.CheckState.Checked)
    assert palette.calculate_button.isEnabled()
    palette.calculate_button.click()
    wait_for_statistics(app, viewer)
    assert palette.last_result is not None, palette.status.text()
    assert metric_row(palette, "area_mm2").text(1) == "4"
    assert "Saved ROI" in palette.result_context.text()
    from test_file_import import controller as make_controller
    result = palette.last_result
    c.statistics.retain(result, c.current_user)
    path = tmp_path / "roi-history.piriview"
    c.save_project(c.capture_project(viewer.project_presentation()), path)
    restored = make_controller()
    try:
        document, resolver = restored.read_project(path)
        prepared = restored.prepare_project(document, resolver)
        assert prepared.analysis_freshness == ((result.run_id, "current"),)
        restored.commit_project(prepared, path, restored.project_stamp())
        assert restored.statistics.result(result.run_id) == result
    finally:
        restored.statistics.close()
    c.measurements.delete("roi")
    c._emit(ViewerEvent(topic="measurements_changed"))
    assert palette.last_result is None
    assert not palette.calculate_button.isEnabled()


def test_plane_capture_refuses_slab_and_large_range_before_starting_worker(app, viewer, tmp_path):
    from piriview.core.slab import SlabSettings
    open_pair(viewer, tmp_path)
    c, palette = viewer.controller, viewer.statistics_palette
    c.set_slab(0, SlabSettings("MIP", 10.))
    palette.scope.setCurrentIndex(palette.scope.findData("oblique_plane"))
    palette.capture_plane_button.click()
    assert "Slab off" in palette.status.text()
    assert not c.statistics.busy


def test_panel_expands_beyond_old_cap_and_restores_project_width(app, viewer, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    # This test promises enough desktop space to restore all 550 logical pixels.
    # Monitor clamping is covered separately by test_project_window_geometry.
    monkeypatch.setattr(viewer, 'screen', lambda: SimpleNamespace(
        availableGeometry=lambda: QRect(0, 0, 1920, 1080)))
    viewer.resize(1500, 900)
    viewer.show()
    app.processEvents()
    viewer.main_splitter.setSizes([170, 700, 550])
    app.processEvents()
    assert viewer.tool_palettes.width() > 400
    assert viewer.main_splitter.handleWidth() >= 6
    assert not viewer.main_splitter.childrenCollapsible()
    presentation = viewer.project_presentation()
    assert presentation.palette_width == viewer.tool_palettes.width()
    viewer.main_splitter.setSizes([170, 1000, 240])
    viewer._restore_project_presentation(presentation)
    app.processEvents()
    assert abs(viewer.tool_palettes.width() - presentation.palette_width) <= 2
    for width in (0, 239, -1, True):
        with pytest.raises(ValueError):
            replace(presentation, palette_width=width)


@pytest.mark.parametrize('desktop_width', [800, 1000, 1100, 1200])
def test_saved_panel_width_reserves_actual_collage_minimum(app, viewer, monkeypatch, desktop_width):
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    viewer.resize(1500, 900)
    app.processEvents()
    viewer.main_splitter.setSizes([170, 700, 550])
    app.processEvents()
    state = viewer.project_presentation()
    assert state.palette_width == 550
    monkeypatch.setattr(viewer, 'screen', lambda: SimpleNamespace(
        availableGeometry=lambda: QRect(0, 0, desktop_width, 900)))
    viewer._restore_project_presentation(state)
    app.processEvents()
    splitter = viewer.main_splitter
    series, canvas, panel = splitter.sizes()
    series_min = max(splitter.widget(0).minimumWidth(), splitter.widget(0).minimumSizeHint().width())
    canvas_min = max(240, splitter.widget(1).minimumWidth(), splitter.widget(1).minimumSizeHint().width())
    expected = min(550, max(240, sum(splitter.sizes())-series_min-canvas_min))
    assert abs(panel-expected) <= 2
    assert canvas >= canvas_min and series >= series_min
    assert viewer.frameGeometry().width() <= desktop_width


@pytest.mark.parametrize("kind", ["volume", "oblique_plane"])
def test_project_retains_exact_analysis_and_reopens_verified_without_calculating(app, viewer, tmp_path, monkeypatch, kind):
    from dataclasses import replace
    from test_file_import import controller as make_controller
    c, palette = viewer.controller, viewer.statistics_palette
    open_pair(viewer, tmp_path)
    item = c.segmentation.maps()[0]
    c.segmentation.commit((replace(item, values=item.values.astype(np.int64)),), replace_workspace=True)
    c._emit(ViewerEvent(topic="segments_changed"))
    palette.scope.setCurrentIndex(palette.scope.findData(kind))
    if kind == "oblique_plane": palette.capture_plane_button.click()
    palette.calculate()
    wait_for_statistics(app, viewer)
    result = palette.last_result
    assert result is not None, palette.status.text()
    c.statistics.retain(result, c.current_user, "Baseline")
    c.statistics.save_preset("Fast", kind, "z", 0, 0, False, c.current_user)
    path = tmp_path / (kind + ".piriview")
    import piriview.project.serializer as serializer
    monkeypatch.setattr(serializer, "MAX_MASK", item.values.size * 2)
    c.save_project(c.capture_project(viewer.project_presentation()), path)
    restored = make_controller()
    try:
        from piriview.quantification import service as service_module
        monkeypatch.setattr(service_module, "_execute", lambda *args: pytest.fail("Opening must not calculate"))
        document, resolver = restored.read_project(path)
        prepared = restored.prepare_project(document, resolver)
        assert document.project_format_version == 46
        assert document.masks[0].values.dtype.itemsize <= 2  # retained history must not force int64 storage
        assert prepared.analysis_freshness == ((result.run_id, "current"),)
        restored.commit_project(prepared, path, restored.project_stamp())
        assert restored.statistics.result(result.run_id) == result
        assert restored.statistics.freshness(result.run_id) == "current"
        assert not restored.statistics.busy
        assert restored.statistics.archive.presets[0].name == "Fast"
        assert restored.user_preferences().statistics_export_format == "xlsx"
        restored.segmentation.update_label((item.segmentation_id, 7), name="Later edit")
        assert restored.statistics.freshness(result.run_id) == "current"  # metadata-only rename
    finally:
        restored.statistics.close()


def test_preset_applies_settings_without_changing_patient_selection_or_navigation(app, viewer, tmp_path):
    open_pair(viewer, tmp_path)
    c, palette = viewer.controller, viewer.statistics_palette
    preset = c.statistics.save_preset("Basic volume", "volume", "y", 0, 0, False, c.current_user)
    palette._refresh_presets()
    before = c.navigation.workspace_snapshot(), c.segmentation.selected
    palette.presets.setCurrentIndex(palette.presets.findData(preset.preset_id))
    palette._apply_preset()
    assert palette.scope.currentData() == "volume" and not any(m.metric_id.startswith("obb_") for m in palette._bindings()[0].volume.metrics)
    assert (c.navigation.workspace_snapshot(), c.segmentation.selected) == before
    palette.calculate()
    wait_for_statistics(app, viewer)
    assert palette.last_result.spec.preset_id == preset.preset_id
    palette.scope.setCurrentIndex(1)
    assert palette._active_preset is None


def test_export_single_chooser_remembers_format_and_records_success(app, viewer, tmp_path, monkeypatch):
    import piriview.ui.statistics_palette as module
    open_pair(viewer, tmp_path)
    palette = viewer.statistics_palette
    palette.calculate()
    wait_for_statistics(app, viewer)
    result = palette.last_result
    def choose(*args):
        assert "*.xlsx" in args[3] and "*.zip" in args[3]
        return str(tmp_path / "chosen.xlsx"), "CSV package (*.zip)"
    monkeypatch.setattr(module.QFileDialog, "getSaveFileName", choose)
    monkeypatch.setattr(module, "run_import_task", lambda parent, message, operation, **kw: operation())
    palette.export_result()
    assert (tmp_path / "chosen.zip").exists()
    assert viewer.controller.user_preferences().statistics_export_format == "csv_zip"
    entry = viewer.controller.statistics.archive.records[0]
    assert entry.result == result and len(entry.exports) == 1
    assert entry.exports[0].format == "csv_zip"


def test_history_changes_block_stale_prepared_project_adoption(app, viewer, tmp_path):
    open_pair(viewer, tmp_path)
    c = viewer.controller
    path = tmp_path / "guard.piriview"
    c.save_project(c.capture_project(viewer.project_presentation()), path)
    document, resolver = c.read_project(path)
    prepared, stamp = c.prepare_project(document, resolver), c.project_stamp()
    c.statistics.save_preset("New work", "volume", "z", 0, 0, True, c.current_user)
    before = c.project_stamp()
    with pytest.raises(ValueError, match="history changed"):
        c.commit_project(prepared, path, stamp)
    assert c.project_stamp() == before


def test_stat08_manual_label_switch_reuses_collection_and_results_exports_selection(app, viewer, tmp_path):
    from dataclasses import replace
    from piriview.segmentation.models import SegmentLabel
    from piriview.ui.statistics_history import StatisticsHistoryDialog
    open_pair(viewer, tmp_path)
    c, palette = viewer.controller, viewer.statistics_palette
    owner=c.segmentation.maps()[0]
    values=owner.values.copy(); values[0]=8
    c.segmentation.commit((replace(owner, values=values, labels=(*owner.labels, SegmentLabel(8,'Other',(0,255,0)))),), replace_workspace=True)
    c.segmentation.select((owner.segmentation_id,7))
    c._emit(ViewerEvent(topic='segments_changed'))
    c.statistics.set_keep_previous_versions(True)
    palette.calculate(); wait_for_statistics(app,viewer)
    first=palette.last_result
    assert first is not None
    assert len(c.statistics.archive.records)==1
    edit_selection=c.segmentation.selected
    for i in range(palette.segments.items.count()):
        row=palette.segments.items.item(i)
        row.setCheckState(Qt.CheckState.Checked if row.data(Qt.ItemDataRole.UserRole)==(owner.segmentation_id,8) else Qt.CheckState.Unchecked)
    assert c.segmentation.selected==edit_selection
    palette.calculate(); wait_for_statistics(app,viewer)
    second=palette.last_result
    assert second is not None and first.run_id!=second.run_id, palette.status.text()
    assert len(c.statistics.archive.records)==2
    for i in range(palette.segments.items.count()):
        row=palette.segments.items.item(i)
        row.setCheckState(Qt.CheckState.Checked if row.data(Qt.ItemDataRole.UserRole)==(owner.segmentation_id,7) else Qt.CheckState.Unchecked)
    assert palette.last_result is first  # switching alone restores the saved result
    palette.calculate(); wait_for_statistics(app,viewer)
    third = palette.last_result
    assert third is not first and third.metrics == first.metrics and len(c.statistics.archive.records)==3
    exported=[]
    dialog=StatisticsHistoryDialog(c,first,palette,export_callback=exported.append)
    try:
        assert dialog.entries.topLevelItemCount()==2
        dialog.entries.selectAll()
        assert dialog.comparison.topLevelItemCount()==3
        assert dialog.histogram_choice.count()==3
        dialog.export()
        assert {r.run_id for r in exported[0]}=={first.run_id,second.run_id,third.run_id}
        assert 'different bins' in dialog.overlay.message
        dialog.show(); app.processEvents()
        dialog.grab().save(str(tmp_path / 'results.png'))
    finally:
        dialog.close()
    # A real voxel edit makes old versions stale; the next run becomes their parent.
    values[1,1,1]=0
    c.segmentation.commit((replace(owner, values=values, labels=(*owner.labels,SegmentLabel(8,'Other',(0,255,0)))),), replace_workspace=True)
    c._emit(ViewerEvent(topic='segments_changed'))
    assert c.statistics.freshness(first.run_id)=='stale'
    palette.calculate(); wait_for_statistics(app,viewer)
    latest=palette.last_result
    dialog=StatisticsHistoryDialog(c,latest,palette)
    try:
        parent=next(dialog.entries.topLevelItem(i) for i in range(dialog.entries.topLevelItemCount())
                    if dialog.entries.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole)==latest.run_id)
        assert parent.childCount()==2
        assert {parent.child(i).data(0,Qt.ItemDataRole.UserRole) for i in range(2)}=={first.run_id,third.run_id}
        assert all(parent.child(i).text(5)=='stale' for i in range(2))
    finally: dialog.close()


def test_stat08_shared_comparison_cumulative_histogram_and_preset(app,viewer,tmp_path):
    from dataclasses import replace
    from piriview.segmentation.models import SegmentLabel
    open_pair(viewer,tmp_path)
    c,palette=viewer.controller,viewer.statistics_palette
    owner=c.segmentation.maps()[0]; values=owner.values.copy();values[0]=8
    c.segmentation.commit((replace(owner,values=values,labels=(*owner.labels,SegmentLabel(8,'Other',(0,255,0)))),),replace_workspace=True)
    c._emit(ViewerEvent(topic='segments_changed'))
    preset=c.statistics.save_preset('Distribution comparison','volume','z',0,0,False,c.current_user,
            include_distribution=True,histogram_bins=8,histogram_normalization='cumulative')
    palette.refresh();palette.presets.setCurrentIndex(palette.presets.findData(preset.preset_id));palette._apply_preset()
    assert any(m.metric_id=="skewness" for m in palette._bindings()[0].volume.metrics) and palette._bindings()[0].histogram.bin_count==8
    for i in range(palette.segments.items.count()):palette.segments.items.item(i).setCheckState(Qt.CheckState.Checked)
    palette.calculate();wait_for_statistics(app,viewer)
    result=palette.last_result
    assert result is not None,palette.status.text()
    assert len(result.histograms)==2 and result.histograms[0].edges==result.histograms[1].edges
    assert palette.histogram.normalization=='cumulative'
    assert result.spec.histogram.bin_count==8


def test_stat09_preferences_apply_selection_and_live_histogram_commit(app,viewer,tmp_path):
    from piriview.ui.preferences_dialog import PreferencesDialog
    from piriview.ui.statistics_history import StatisticsHistoryDialog
    from piriview.quantification.registry import DEFAULT_METRICS
    open_pair(viewer,tmp_path)
    c,palette=viewer.controller,viewer.statistics_palette
    assert set(m.metric_id for m in palette._bindings()[0].volume.metrics)=={'mean','median','minimum','maximum','sd_population','volume_mm3'}
    assert palette.cancel_button.isHidden()
    dialog=PreferencesDialog(c.user_preferences(),c.set_user_preferences,viewer)
    try:
        settings=dialog.statistics_settings
        settings.set_group(settings.fields,False)
        assert not dialog._apply()
        assert 'at least one' in dialog.message.text()
        settings.set_group(('mean','median','histogram_entropy','surface_area_mm2'),True)
        assert dialog._apply()
    finally:dialog.close()
    palette.calculate();wait_for_statistics(app,viewer)
    original=palette.last_result
    assert {m.metric_id for m in original.metrics}=={'mean','median','histogram_entropy','surface_area_mm2'}
    results=StatisticsHistoryDialog(c,original,palette)
    try:
        results.keep_versions.setChecked(True)
        editor=results.editor
        editor.bins.setValue(3)
        end=monotonic()+5
        while not editor.apply.isEnabled():
            app.processEvents();sleep(.005)
            assert monotonic()<end,editor.message.text()
        assert len(c.statistics.archive.records)==1
        assert editor.preview.histograms[0].finite_count==original.histograms[0].finite_count
        editor.low.setValue(editor.low.value()+.2)
        assert editor.view.view_range[0]==editor.low.value()
        editor.apply.click();app.processEvents()
        assert len(c.statistics.archive.records)==2
        current=c.statistics.archive.records[-1].result
        assert len(current.histograms[0].counts)==3
        assert results.applied_result is current
        palette._selection_changed()
        assert palette.last_result is current
        assert palette._bindings()[0].histogram.bin_count==3
        assert results.entries.topLevelItemCount()==1
        assert results.entries.topLevelItem(0).childCount()==1
        assert next(m for m in current.metrics if m.metric_id=='mean')==next(m for m in original.metrics if m.metric_id=='mean')
        results.show();app.processEvents()
        from PySide6.QtWidgets import QTabWidget
        tabs=results.findChild(QTabWidget);tabs.setCurrentIndex(1);app.processEvents()
        results.grab().save(str(tmp_path/'stat09-results.png'))
    finally:results.close()


def test_current_image_plane_ui_preserves_navigation_and_project(app,viewer,tmp_path):
    from test_project import save,reload_into
    open_pair(viewer,tmp_path)
    viewer.tool_palettes.select('stats')
    palette=viewer.statistics_palette
    palette.scope.setCurrentIndex(next(i for i in range(palette.scope.count()) if palette.scope.itemData(i)=='oblique_plane'))
    before=viewer.navigation.context(0).copy()
    palette.capture_plane_button.click()
    palette.calculate_button.click();wait_for_statistics(app,viewer)
    result=palette.last_result
    assert result is not None
    assert result.spec.scopes[0].kind=='oblique_plane'
    assert 'linear image values' in palette.result_context.text()
    assert viewer.navigation.context(0)==before
    path=tmp_path/'mapped.piriview'
    save(viewer.controller,path)
    restored=viewer.controller
    reload_into(restored,path)
    retained=restored.statistics.archive.records[0].result
    assert retained.result_digest==result.result_digest
    assert restored.statistics.freshness(retained.run_id)=='current'


@pytest.mark.parametrize('palette_id', ['stats', 'segment'])
def test_oblique_navigation_with_current_plane_statistics(app,viewer,tmp_path,palette_id):
    from piriview.ui.oblique_window import ObliqueWindow
    open_pair(viewer,tmp_path)
    dialog=ObliqueWindow(viewer.controller,0,viewer)
    dialog.angles[0].setValue(20)
    dialog.apply_button.click()
    dialog.deleteLater()
    palette=viewer.statistics_palette
    palette.scope.setCurrentIndex(palette.scope.findData('oblique_plane'))
    viewer.tool_palettes.select(palette_id)
    state=viewer.navigation.state(0)
    assert state.orientation=='oblique' and state.oblique.count>1
    assert isinstance(viewer.navigation.context(0)['oblique'],dict)
    viewer.controller.set_slice(0,0)
    viewer.controller.step_slice(0,1)
    app.processEvents()
    assert viewer.navigation.state(0).slice_index==1
    assert viewer.slice_slider.value()==1
    before=viewer.navigation.workspace_snapshot()
    palette.capture_plane_button.click()
    palette.calculate();wait_for_statistics(app,viewer)
    assert palette.last_result is not None
    assert palette.last_result.spec.scopes[0].kind=='oblique_plane'
    assert viewer.navigation.workspace_snapshot()==before
    viewer.controller.step_slice(0,-1)
    app.processEvents()
    assert viewer.navigation.state(0).slice_index==0
    assert viewer.slice_slider.value()==0
