"""Exercise viewer chapters against the application in an isolated profile."""
import os
import sys
import tempfile
from pathlib import Path
from dataclasses import replace
from PySide6.QtCore import QTimer, QPointF, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import capture
from capture import window, settle, shot, drag, tutorial, CollageLayout, ImportReviewDialog
from piriview.ui.preferences_dialog import PreferencesDialog
from piriview.ui.fusion_window import FusionWindow
from piriview.ui.oblique_window import ObliqueWindow
from piriview.measurements.statistics import StatisticsService


def popup(name, action):
    def take():
        widget = QApplication.activePopupWidget() or QApplication.activeModalWidget()
        shot(widget, name)
        widget.close()
    QTimer.singleShot(130, take)
    action()
    settle()


def load(w, *files):
    c = w.controller
    scan = c.scan_import(list(map(Path, files)))
    d = ImportReviewDialog(c, scan, w)
    d.resize(1250, 570)
    d.show()
    settle()
    names = [d.table.item(i, 0).text() for i in range(len(scan.candidates))]
    print(names)
    if files[0] == 'Thorax.nii.gz':
        d.ct_checks[scan.candidates[next(i for i, n in enumerate(names) if 'Thorax' in n)].key].click()
        shot(d, 'confirmct')
    else:
        shot(d, 'singlemap' if files[0] == 'Study/Second' else 'study')
    d.reviewed.setChecked(True)
    prepared = c.prepare_import(scan, d.choices(), replace_workspace=True)
    c.commit_import(prepared)
    d.reject()
    settle()
    return {n:a.descriptor.dataset_id for n, a in zip(names, scan.candidates)}


def layout(w, kind, *items):
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(kind))
    c = w.controller
    for i, (ds, orientation, index) in enumerate(items):
        c.select_cell(i)
        c.assign_series_to_cell(ds, cell_id=i)
        c.set_orientation(i, orientation)
        c.set_slice(i, index)
    c.select_cell(0)
    settle()


def fused(w, ct, other, name):
    f = FusionWindow(w.controller, w, background_id=ct, overlay_id=other)
    f.show()
    settle()
    f.center.setValue(-250)
    f.width.setValue(1500)
    if name in ('pairing', 'ctct'):
        f.fusion_controls.mode.setCurrentIndex(f.fusion_controls.mode.findData('scalar'))
    f.pet_controls.minimum_edit.setText('0')
    f.pet_controls.maximum_edit.setText('800' if name == 'ctct' else '8')
    f.pet_controls.apply_button.click()
    f._refresh()
    shot(f, name)
    if name == 'pairing':
        f.manual_box.click()
        f.translations[0].setValue(10)
        f._refresh()
        shot(f, 'shifted')
        f.reset_alignment_button.click()
        f._refresh()
    f.confirm.setChecked(True)
    assert f.commit_button.isEnabled()
    f.commit_button.click()
    settle()
    return f.result_descriptor.dataset_id


def study():
    one = window()
    load(one, 'Study/Second')
    one.hide()
    w = window()
    ids = load(w, 'Study')
    assert list(ids) == ['Practice base', 'Practice second', 'Practice tracer']
    base, second, tracer = list(ids.values())
    layout(w, CollageLayout.PAIR, (base, 'axial', 12), (second, 'axial', 12))
    shot(w, 'compare')
    browser = w.series_list
    popup('context', lambda: browser._show_context_menu(browser.visualItemRect(browser.item(0)).center()))
    popup('details', lambda: w._show_series_details(base))
    popup('links', w._show_coordinate_links)
    view = w.viewports[0]
    w.activateWindow()
    settle()
    slider = view.slice_scrollbar
    slider.setFocus()
    for key, index in ((Qt.Key.Key_Home, 0), (Qt.Key.Key_Down, 1), (Qt.Key.Key_PageDown, 11),
                       (Qt.Key.Key_End, 24), (Qt.Key.Key_Up, 23), (Qt.Key.Key_PageUp, 13),
                       (Qt.Key.Key_Up, 12)):
        QTest.keyClick(slider, key)
        settle()
        assert w.controller.navigation.state(0).slice_index == index
    view.setFocus()
    settle()
    QTest.keyClick(view, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    settle()
    assert view.image_label.transform.rotation_deg == 90
    shot(view, 'turn')
    QTest.keyClick(view, Qt.Key.Key_0, Qt.KeyboardModifier.ShiftModifier)
    settle()
    assert view.image_label.transform.rotation_deg == 0
    w._window_level_preset_changed('Lung')
    shot(view, 'lung')
    w._window_level_preset_changed('Default')
    popup('calibrate', lambda: w._review_series_calibration(base))
    layout(w, CollageLayout.PAIR, (base, 'axial', 12), (tracer, 'axial', 6))
    c = w.controller
    for i in (0, 1):
        c.set_scroll_sync_member(i, True)
    c.set_scroll_sync_enabled(True)
    c.set_slice(0, 14)
    assert c.navigation.state(1).slice_index == 7
    shot(w, 'linked')
    c.select_cell(1)
    w.viewer_toolbar.display_button.click()
    shot(w.viewer_toolbar.panels['display'], 'range')
    w.viewer_toolbar.close_panels()
    c.select_cell(0)
    w.viewer_toolbar.sync_settings_button.click()
    shot(w.viewer_toolbar.panels['sync'], 'members')
    w.viewer_toolbar.close_panels()
    fused(w, base, second, 'ctct')
    fused(w, base, tracer, 'petct')
    popup('remove', lambda: w._remove_series(base))
    w.hide()


def click(view, r, col):
    p = (view.image_label.image_to_widget(r, col) + QPointF(view.image_label.pos())).toPoint()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=p)
    settle()


def wait(p):
    for _ in range(500):
        QTest.qWait(20)
        if p.worker.current is None and p.worker.pending is None:
            settle()
            return
    raise TimeoutError('ROI preview')


def practice():
    w = window()
    c = w.controller
    ids = load(w, 'Thorax.nii.gz', 'Signal.nii.gz')
    ct, signal = [next(v for k, v in ids.items() if stem in k) for stem in ('Thorax', 'Signal')]
    layout(w, CollageLayout.ONE_PLUS_TWO, (ct, 'axial', 32), (ct, 'coronal', 121), (ct, 'sagittal', 59))
    w.crosshair_tool_button.setChecked(True)
    w.locator_checkbox.setChecked(True)
    c.select_crosshair(0, 121, 59)
    shot(w, 'mpr')
    w.viewer_toolbar.crosshair_settings_button.click()
    shot(w.viewer_toolbar.panels['crosshair'], 'cross')
    w.viewer_toolbar.close_panels()
    w.crosshair_tool_button.setChecked(False)
    w.slab_controls.mode_combo.setCurrentIndex(1)
    w.viewer_toolbar.slab_button.click()
    shot(w.viewer_toolbar.panels['slab'], 'slab')
    w.viewer_toolbar.close_panels()
    shot(w.viewports[0], 'mip')
    w.slab_controls.mode_combo.setCurrentIndex(0)
    d = ObliqueWindow(c, 0, w)
    d.resize(1250, 720)
    d.show()
    d.angles[0].setValue(20)
    d.angles[1].setValue(-15)
    d.step_box.setValue(1)
    d._refresh()
    d._select(0)
    shot(d, 'oblique')
    d.apply_button.click()
    settle()
    assert c.navigation.state(0).orientation == 'oblique'
    shot(w.viewports[0], 'tilted')
    w.locator_checkbox.setChecked(False)
    layout(w, CollageLayout.SINGLE, (signal, 'axial', 32))
    prefs = c.user_preferences()
    c.set_user_preferences(replace(prefs, measurements=replace(prefs.measurements,
        show_count=True, show_max=True, show_min=True)))
    pref = PreferencesDialog(c.user_preferences(), c.set_user_preferences)
    pref.show()
    pref.tabs.setCurrentIndex(1)
    shot(pref, 'appearance')
    pref.close()
    w.tool_palettes.select('measure')
    v, p = w.viewports[0], w.measurement_presenter
    p.roi_buttons['polygon'].click()
    settle()
    for r, col in [(118.5, 56.5), (118.5, 61.5), (123.5, 61.5), (123.5, 56.5)]:
        click(v, r, col)
    p.finish_polygon()
    settle()
    stats = StatisticsService(c.imaging)

    def last():
        out = stats.get(c.measurements.records()[-1])
        print(out)
        return out

    sq = last()
    assert sq.count == 25 and sq.mean == 7.875
    shot(w, 'square')
    popup('note', p.text_button.click)
    layout(w, CollageLayout.SINGLE, (ct, 'axial', 32))
    p.roi_buttons['smart'].click()
    p.options.controls['minimum_tolerance'].setValue(25)
    p.options.controls['seed_radius_mm'].setValue(0)
    p.options_button.click()
    shot(p.options_panel, 'options')
    p.options_panel.hide()
    click(v, 121, 59)
    wait(p)
    assert c.measurements.draft.ready
    shot(w, 'grow')
    p.apply_roi_button.click()
    wait(p)
    result = last()
    assert result.count == 305 and result.minimum == 82 and result.maximum == 106
    shot(w, 'smart')
    p.roi_buttons['magnetic'].click()
    p.options_button.click()
    shot(p.options_panel, 'guidance')
    p.options_panel.hide()
    for r, col in [(84, 187), (90, 193), (96, 187), (90, 181)]:
        click(v, r, col)
        wait(p)
    p.close_roi_button.click()
    wait(p)
    shot(w, 'magnet')
    p.apply_roi_button.click()
    wait(p)
    p.edit_contour_button.click()
    shot(w, 'handles')
    c.set_slice(0, 30)
    settle()
    p.roi_buttons['circle'].click()
    drag(v, (100, 120), (111, 130))
    p.roi_buttons['ellipse'].click()
    drag(v, (151, 120), (162, 136))
    shot(w, 'shapes')
    p.select_button.click()
    layout(w, CollageLayout.SINGLE, (ct, 'axial', 34))
    pair = fused(w, ct, signal, 'pairing')
    layout(w, CollageLayout.SINGLE, (pair, 'axial', 34))
    w.viewer_toolbar.fusion_button.click()
    shot(w.viewer_toolbar.panels['fusion'], 'mapping')
    w.viewer_toolbar.close_panels()
    settle()
    w.fusion_controls.curtain.click()
    shot(w, 'curtain')
    w.fusion_controls.curtain.click()
    w.tool_palettes.select('measure')
    p.roi_buttons['circle'].click()
    drag(v, (121, 59), (121, 68))
    layers = last().layers
    assert [name for name, result in layers] == ['CT', 'Overlay']
    assert layers[1][1].maximum == 7.5
    shot(w, 'two')
    path = Path('Viewer.piriview').resolve()
    c.save_project(c.capture_project(w.project_presentation()), path)
    fresh = window()
    k = fresh.controller
    doc, res = k.read_project(path)
    k.commit_project(k.prepare_project(doc, res), path, k.project_stamp())
    assert len(k.measurements.records()) == len(c.measurements.records()) == 6
    stored = StatisticsService(k.imaging)
    assert stored.get(k.measurements.records()[0]).mean == sq.mean
    assert stored.get(k.measurements.records()[-1]).layers == layers
    fresh.tool_palettes.select('measure')
    shot(fresh, 'reopened')
    fresh.hide()
    layout(w, CollageLayout.SINGLE, (ct, 'axial', 29))
    p.ruler_button.click()
    drag(v, (70, 100), (70, 160))
    p.annotation_buttons['arrow'].click()
    drag(v, (150, 25), (121, 59))
    shot(w, 'arrow')
    w.hide()


def rejected():
    w = window()
    c = w.controller
    scan = c.scan_import([Path('Thorax.nii.gz'), Path('Offset.nii.gz')])
    d = ImportReviewDialog(c, scan, w)
    d.show()
    settle()
    row = next(i for i in range(2) if 'Offset' in d.table.item(i, 0).text())
    d.roles[row].setCurrentIndex(d.roles[row].findData(capture.ImportRole.SEGMENTATION))
    box = d.targets[row]
    box.setCurrentIndex(box.findData(scan.candidates[1-row].key))
    d.reviewed.setChecked(True)
    popup('reject', d._prepare)
    assert not c.series_catalog()
    d.reject()
    w.hide()


if __name__ == '__main__':
    capture.output = Path(sys.argv[1]).resolve()
    capture.output.mkdir(exist_ok=True, parents=True)
    app = QApplication([])
    with tempfile.TemporaryDirectory(prefix='Practice-') as folder:
        os.chdir(folder)
        for key, data in tutorial().items():
            Path(key).parent.mkdir(exist_ok=True, parents=True)
            Path(key).write_bytes(data)
        practice()
        study()
        rejected()
