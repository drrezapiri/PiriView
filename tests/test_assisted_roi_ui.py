"""Real session list and asynchronous assisted ROI UI workflows."""
from dataclasses import replace
from time import monotonic
from threading import Event
import numpy as np
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialogButtonBox
from piriview.core.roi import RoiAssistance
from piriview.ui.preferences_dialog import PreferencesDialog
from test_roi_ui import app, viewer, roi_viewer
from test_measurement_ui import pixel_position
from test_file_import import open_images, write_nifti
from test_rois import roi
from test_assisted_rois import OPTIONS


def wait_guidance(panel, timeout=10):
    deadline = monotonic()+timeout
    while panel.worker.current is not None or panel.worker.pending is not None:
        assert monotonic() < deadline, 'ROI guidance did not finish'
        QTest.qWait(10)


def test_global_list_recall_and_bottom_controls_across_sources(app, roi_viewer, tmp_path):
    w = roi_viewer
    c, panel = w.controller, w.measurement_presenter
    first = roi(c, cell=2)
    descriptor = open_images(c, [write_nifti(tmp_path/'second-source.nii', np.zeros((32, 32, 16), np.float32))]).descriptors[0]
    c.assign_series_to_cell(descriptor.dataset_id, cell_id=2)
    second = roi(c, cell=2)
    app.processEvents()
    assert panel.list.count() == 2
    assert panel.list.item(0).text() != panel.list.item(1).text()
    before = [c.navigation.context(i) for i in range(4)]
    QTest.mouseClick(panel.list.viewport(), Qt.MouseButton.LeftButton, pos=panel.list.visualItemRect(panel.list.item(0)).center())
    assert c.navigation.context(2)['dataset_id'] == first.source_id
    assert panel.list.count() == 2
    assert all(c.navigation.context(i) == before[i] for i in (0, 1, 3))
    panel.down_button.click()
    assert c.measurements.records() == (second, first)
    panel.undo_button.click()
    assert c.measurements.records() == (first, second)
    for button in (panel.up_button, panel.down_button, panel.text_button, panel.undo_button, panel.redo_button, panel.delete_button):
        assert button.mapTo(panel.panel, button.rect().topLeft()).y() >= panel.list.geometry().bottom()
    # Keyboard selection can rename/delete a foreign record without assigning it.
    panel.list.setCurrentRow(1)
    panel.delete_button.click()
    assert c.measurements.records() == (first,)


def test_smart_mouse_preview_parameter_update_apply_and_undo(app, roi_viewer):
    w = roi_viewer
    c, panel, view = w.controller, w.measurement_presenter, w.viewports[2]
    panel.roi_buttons['smart'].click()
    panel.options.set_value(OPTIONS)
    before = c.navigation.workspace_snapshot()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 12, 12))
    wait_guidance(panel)
    assert c.measurements.draft.ready and not c.measurements.records()
    assert panel.apply_roi_button.isEnabled()
    old_points = c.measurements.draft.points
    panel.options.controls['minimum_tolerance'].setValue(100)
    wait_guidance(panel)
    assert c.measurements.draft.points != old_points
    assert c.measurements.draft.analysis.options.minimum_tolerance == 100
    panel.apply_roi_button.click()
    assert len(c.measurements.records()) == 1
    item = c.measurements.records()[0]
    assert item.kind == 'smart' and 'Area' in view.image_label.measurement_overlays[0].text
    assert c.navigation.workspace_snapshot() == before
    panel.undo_button.click()
    assert not c.measurements.records()
    panel.redo_button.click()
    assert c.measurements.records() == (item,)


def test_magnetic_click_anchors_close_review_and_project_tool(app, roi_viewer):
    w = roi_viewer
    c, panel, view = w.controller, w.measurement_presenter, w.viewports[2]
    panel.roi_buttons['magnetic'].click()
    panel.options.set_value(replace(OPTIONS, edge_attraction=0))
    for point in ((8, 8), (8, 20), (20, 20), (20, 8)):
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, *point))
        wait_guidance(panel)
    assert len(c.measurements.draft.analysis.control_points) == 4
    assert not c.measurements.records()
    QTest.keyClick(view, Qt.Key.Key_Return)
    wait_guidance(panel)
    assert c.measurements.draft.ready and w.workspace.maximized_cell_id == 2
    assert not c.measurements.records()
    QTest.keyClick(view, Qt.Key.Key_Return)
    assert c.measurements.records()[0].kind == 'magnetic'
    assert w.project_presentation().tool == 'magnetic'


def test_guidance_settings_live_in_palette_and_persist(app, roi_viewer):
    panel, c = roi_viewer.measurement_presenter, roi_viewer.controller
    panel.roi_buttons['smart'].click()
    panel.options.controls['minimum_tolerance'].setValue(.125)
    assert c.user_preferences().roi_assistance.minimum_tolerance == .125
    panel.roi_buttons['circle'].click()
    panel.roi_buttons['smart'].click()
    assert panel.options.value().minimum_tolerance == .125
    dialog = PreferencesDialog(c.user_preferences(), c.set_user_preferences)
    assert 'ROI guidance' not in [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
    dialog.reject()
    panel.options_reset.click()
    assert c.user_preferences().roi_assistance == RoiAssistance()


def test_worker_close_during_guidance_never_calls_deleted_window(app, roi_viewer, monkeypatch):
    import piriview.ui.roi_worker as module
    started, release = Event(), Event()
    original = module.compute_guidance
    def blocked(request):
        started.set()
        assert release.wait(5)
        return original(request)
    monkeypatch.setattr(module, 'compute_guidance', blocked)
    w, panel = roi_viewer, roi_viewer.measurement_presenter
    panel.roi_buttons['smart'].click()
    panel.options.set_value(OPTIONS)
    panel.request_guidance(2, (12, 12), 'seed')
    assert started.wait(2)
    try:
        w.close()
        w.deleteLater()
        app.processEvents()
    finally:
        release.set()
    assert QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
