"""Replay synthetic segmentation labs in a disposable local application session."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import nibabel as nib
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog, QInputDialog, QMessageBox

import capture
from capture import shot, settle, window, drag, CollageLayout, ImportReviewDialog, ImportRole
from viewer import click, layout, wait, popup
from segmentation_case import laboratory
from piriview.ui.segment_editing import ElementsDialog, CombineSegmentationsDialog
from piriview.ui.mask_volume import MaskVolumeDialog


def choose(box, value):
    i = box.findData(value)
    assert i >= 0, (box, value)
    box.setCurrentIndex(i)
    settle()


def start(source='Field', masks=('Truth',), index=16):
    w = window()
    w.resize(1360, 1100)
    c = w.controller
    scan = c.scan_import([Path(n+'.nii.gz') for n in (source, *masks)])
    d = ImportReviewDialog(c, scan, w)
    d.resize(1220, 550)
    d.show()
    settle()
    identity = next(x.key for x in scan.candidates if x.name == source+'.nii.gz')
    for i, a in enumerate(scan.candidates):
        if a.key != identity:
            choose(d.roles[i], ImportRole.SEGMENTATION)
            choose(d.targets[i], identity)
    d.reviewed.setChecked(True)
    if masks == ('Truth',):
        shot(d, 'field-import')
    if 'Again' in masks:
        shot(d, 'reimport')
    c.commit_import(c.prepare_import(scan, d.choices(), replace_workspace=True))
    d.reject()
    layout(w, CollageLayout.SINGLE, (identity, 'axial', index))
    if source == 'Field':
        c.set_window_level(0, 80, 320)
    w.tool_palettes.select('segment')
    settle()
    return w, c, w.segment_controls, w.viewports[0]


def create(p, title, label):
    with patch.object(QInputDialog, 'getText', side_effect=[(title, True), (label, True)]):
        p.new_button.click()
        settle()
        p.new_label_button.click()
        settle()
    color(p)


def color(p):
    with patch.object(QColorDialog, 'getColor', return_value=QColor('#12d9b8')):
        p.color_button.click()
        settle()


def select(c, value, index=0):
    item = c.segmentation.maps()[index]
    c.segmentation.select((item.segmentation_id, value))
    c.segment_tools.changed()
    settle()


def count(c):
    item, label = c.segmentation.label()
    return int(np.count_nonzero(item.values == label.value))


def manual():
    w, c, p, v = start('Thorax', (), 32)
    create(p, 'Practice', 'Spine')
    p.diameter.setValue(14)
    p.brush_button.click()
    drag(v, (151, 116), (151, 125))
    shot(w, 'initial')
    p.eraser_button.click()
    p.diameter.setValue(4)
    drag(v, (144, 116), (144, 125))
    n = count(c)
    shot(v, 'correct')
    p.undo_button.click()
    assert count(c) > n
    p.redo_button.click()
    assert count(c) == n
    p.brush_button.click()
    p.diameter.setValue(12)
    for i in [31, 33]:
        c.set_slice(0, i)
        settle()
        drag(v, (151, 116), (151, 125))
    c.set_slice(0, 32)
    p.brush_button.click()
    with patch.object(QInputDialog, 'getText', return_value=('Focus', True)):
        p.new_label_button.click()
    with patch.object(QColorDialog, 'getColor', return_value=QColor('#ff9b35')):
        p.color_button.click()
    p.brush_button.click()
    drag(v, (121, 55), (121, 63))
    p.brush_button.click()
    shot(p, 'labels')
    ds = c.series_catalog()[0].dataset_id
    layout(w, CollageLayout.ONE_PLUS_TWO, (ds, 'axial', 32), (ds, 'coronal', 151), (ds, 'sagittal', 120))
    shot(w, 'three-views')
    restore(w, 'manual-return')


def restore(w, name):
    c = w.controller
    path = Path(name+'.piriview').resolve()
    c.save_project(c.capture_project(w.project_presentation()), path)
    fresh = window()
    k = fresh.controller
    doc, res = k.read_project(path)
    k.commit_project(k.prepare_project(doc, res), path, k.project_stamp())
    for a, b in zip(c.segmentation.maps(), k.segmentation.maps(), strict=True):
        np.testing.assert_array_equal(a.values, b.values)
    fresh.tool_palettes.select('segment')
    shot(fresh, name)
    fresh.hide()


def threshold():
    w, c, p, v = start(masks=())
    create(p, 'Growth', 'Isolate')
    choose(p.mode_combo, 'semi_auto')
    choose(p.effect_tool_combo, 'brush')
    p.threshold_minimum.setValue(98)
    p.threshold_maximum.setValue(102)
    p.brush_button.click()
    drag(v, (22, 38), (22, 44))
    shot(w, 'threshold-brush')
    p.undo_button.click()
    choose(p.effect_tool_combo, 'threshold')
    for tag, scope, low, high in [('broad', 'slice', 0, 220), ('narrow', 'slice', 101, 102),
                                  ('pair', 'slice', 98, 102), ('whole', 'volume', 98, 102)]:
        choose(p.effect_scope, scope)
        p.threshold_minimum.setValue(low)
        p.threshold_maximum.setValue(high)
        p.effect_apply_button.click()
        settle()
        print(tag, count(c), p.effect_summary.text())
        assert count(c) == {'broad': 1748, 'narrow': 0, 'pair': 430, 'whole': 2502}[tag]
        shot(w, 'th-'+tag)
        if count(c):
            p.undo_button.click()
    choose(p.effect_tool_combo, 'seeded')
    p.seed_button.click()
    click(v, 22, 42)
    print('seeded', count(c))
    shot(w, 'seed-slice')
    assert count(c) == 317
    p.undo_button.click()
    choose(p.effect_tool_combo, 'seeded3d')
    choose(p.effect_scope, 'volume')
    p.seed_threshold_mode.setCurrentIndex(0)
    p.seed_growth_mode.setCurrentIndex(0)
    p.seed_preview.setChecked(True)
    p.threshold_minimum.setValue(98)
    p.threshold_maximum.setValue(102)
    p.seed_button.setChecked(True)
    click(v, 22, 42)
    shot(w, 'seed-ball')
    p.smart_accept.click()
    print('sphere', count(c))
    assert count(c) == 2047
    shot(w, 'seed-accepted')
    p.undo_button.click()
    smart(w, c, p, v)


def smart(w, c, p, v):
    for adaptive, compact, name in [(0, 0, 'mf'), (0, 1, 'mc'), (1, 0, 'af'), (1, 1, 'ac')]:
        p.seed_threshold_mode.setCurrentIndex(adaptive)
        p.seed_growth_mode.setCurrentIndex(compact)
        p.diameter.setValue(6)
        p.grow_volume.setValue(100)
        p.grow_contacts.setValue(1)
        p.grow_connectivity.setCurrentIndex(0)
        if not adaptive:
            p.threshold_minimum.setValue(195)
            p.threshold_maximum.setValue(214)
        settle()
        p.seed_button.setChecked(True)
        click(v, 68, 77)
        shot(w, 'smart-'+name)
        if name == 'ac':
            sizes = w.main_splitter.sizes()
            w.main_splitter.setSizes([sizes[0], sizes[1]-124, sizes[2]+124])
            settle()
            shot(p, 'smart-panel')
            w.main_splitter.setSizes(sizes)
            settle()
        print(name, p.seed_estimate.text(), p.effect_summary.text())
        assert p.smart_accept.isEnabled()
        p.smart_accept.click()
        print('count', count(c))
        assert count(c) == {'mf': 3100, 'mc': 1845, 'af': 2931, 'ac': 1680}[name]
        p.undo_button.click()
        assert count(c) == 0
    p.seed_button.setChecked(True)
    click(v, 68, 77)
    click(v, 68, 71)
    shot(w, 'two-seeds')
    assert p.seed_list.count() == 2
    p.seed_undo.click()
    assert p.seed_list.count() == 1
    p.smart_cancel.click()
    assert count(c) == 0
    p.seed_threshold_mode.setCurrentIndex(0)
    p.seed_growth_mode.setCurrentIndex(0)
    p.threshold_minimum.setValue(195)
    p.threshold_maximum.setValue(214)
    p.seed_button.setChecked(True)
    click(v, 68, 77)
    p.smart_accept.click()
    assert count(c) == 3100
    p.undo_button.click()
    p.grow_contacts.setValue(5)
    p.seed_button.setChecked(True)
    click(v, 68, 77)
    print('contacts', p.effect_summary.text())
    shot(w, 'restrict')
    p.smart_cancel.click()
    p.threshold_minimum.setValue(98)
    p.threshold_maximum.setValue(102)
    p.seed_button.setChecked(True)
    click(v, 68, 77)
    shot(w, 'outside')
    p.smart_cancel.click()


def post():
    w, c, p, v = start()
    select(c, 3)
    color(p)
    choose(p.mode_combo, 'postprocess')
    q = p.postprocessing
    choose(q.scope, 'volume')
    before = c.segmentation.label()[0].values.copy()
    shot(w, 'untreated')
    for op in ('erode', 'dilate', 'open', 'close', 'smooth', 'fill_holes', 'remove_small', 'keep_largest'):
        choose(q.operation, op)
        q.radius.setValue(2)
        q.limit.setValue(60 if op == 'remove_small' else 0)
        q.apply.click()
        settle()
        print(op, count(c), q.summary.text())
        assert count(c) == dict(erode=4035, dilate=12043, open=7045, close=7987,
                                smooth=7388, fill_holes=7818, remove_small=7682, keep_largest=7682)[op]
        shot(w, 'pp-'+op.replace('_', '-'))
        p.undo_button.click()
        np.testing.assert_array_equal(before, c.segmentation.label()[0].values)
    for op in ('remove_small', 'fill_holes'):
        choose(q.operation, op)
        q.limit.setValue(60 if op == 'remove_small' else 0)
        q.apply.click()
        print('series', op, count(c))
    assert count(c) == 7790
    shot(w, 'cleaned')
    restore(w, 'processed-return')
    from piriview.ui.package_editor import PackageEditor
    from piriview.segmentation.packages import PackageLibrary
    d = PackageEditor(PackageLibrary(Path('lab.json')))
    d.show()
    d.name.setText('Clean islands and fill')
    for op in ('remove_small', 'fill_holes'):
        choose(d.new_operation, op)
        d.add.click()
        d.controls.limit.setValue(60 if op == 'remove_small' else 0)
    d.list.setCurrentRow(0)
    shot(d, 'recipe')
    d.save()
    assert d.saved and len(d.saved.steps) == 2


def elements():
    w, c, p, v = start()
    select(c, 3)
    for action in ('existing', 'move', 'delete'):
        d = ElementsDialog(w.segment_presenter, w)
        d.refresh_elements()
        d.show()
        settle()
        assert d.list.count() == 3
        d.list.item(1).setSelected(True)
        d.list.item(2).setSelected(True)
        if action == 'existing':
            d.destination.setCurrentIndex(0)
            d.highlight()
            shot(d, 'element-list')
            shot(v, 'highlight')
            d.existing_button.click()
        elif action == 'move':
            with patch.object(QInputDialog, 'getText', return_value=('Noise', True)):
                d.move_button.click()
        else:
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                d.delete_button.click()
        settle()
        print(action, d.status.text(), d.summary.text())
        d.reject()
        shot(p, 'el-'+action)
        assert np.count_nonzero(c.segmentation.maps()[0].values == 3) == 7682
        p.undo_button.click()
        select(c, 3)
        assert count(c) == 7710


def contours():
    w, c, p, v = start(masks=())
    create(p, 'Edges', 'Ball')
    choose(p.mode_combo, 'semi_auto')
    choose(p.effect_tool_combo, 'magnetic')
    q = p.contours
    for z in [14, 18]:
        c.set_slice(0, z)
        q.draw.click()
        for r, col in [(13, 42), (22, 51), (31, 42), (22, 33)]:
            click(v, r, col)
            wait(w.segment_presenter.contours)
        q.close.click()
        wait(w.segment_presenter.contours)
    q.settings_button.click()
    shot(w, 'keyed')
    assert q.keys.count() == 2 and count(c) == 0
    q.settings_button.click()
    q.apply.click()
    c.set_slice(0, 16)
    print('interpolation', count(c))
    assert count(c) > 0
    shot(w, 'interpolated')


def stats():
    from piriview.ui.preferences_dialog import PreferencesDialog
    w, c, p, v = start()
    select(c, 1)
    w.tool_palettes.select('stats')
    q = w.statistics_palette
    q.refresh(reset_inputs=True)
    settle()
    for tag in ('ramp', 'area'):
        if tag == 'area':
            q.scope.setCurrentIndex(1)
            q.capture_plane_button.click()
        for checks in q.metric_checks.values():
            for key, check in checks.items():
                if check.isEnabled() and not key.startswith(('filter','ct_', 'pet_', 'fdg_', 'suv')):
                    check.setChecked(True)
        settle()
        print(q.segments.selected(), q.status.text())
        shot(q, 'setup-'+tag)
        q.calculate_button.click()
        for _ in range(500):
            QTest.qWait(20)
            if not c.statistics.busy:
                break
        settle()
        print(q.status.text())
        print([(m.metric_id, m.value) for m in q.last_result.metrics])
        q.show_history()
        r = q._results_window
        r.resize(1080, 660)
        settle()
        shot(r, 'table-'+tag)
        values = {m.metric_id: m.value for m in q.last_result.metrics}
        np.testing.assert_allclose([values['mean'], values['variance_population']], [45, 825])
        if tag == 'ramp':
            assert values['volume_mm3'] == 800 and values['surface_area_mm2'] == 520
        else:
            assert values['area_mm2'] == 80
        tab = r.tabs.currentWidget()
        tab.distribution.header.setChecked(True)
        shot(r, 'bins-'+tag)
        r.hide()
    q.scope.setCurrentIndex(0)
    box = q.clinical.primary
    box.enabled.setChecked(True)
    box.high.setValue(50)
    box.low.setValue(20)
    for checks in q.metric_checks.values():
        for key, check in checks.items():
            if key.startswith('filter'):
                check.setChecked(True)
    popup('stat-details', q.show_details)
    q.calculate_button.click()
    for _ in range(500):
        QTest.qWait(20)
        if not c.statistics.busy:
            break
    print(q.status.text())
    assert q.last_result
    filtered = {m.metric_id: m.value for m in q.last_result.metrics}
    assert filtered['filtered_count'] == 160 and filtered['filtered_mean'] == 35
    print([(m.metric_id, m.value) for m in q.last_result.metrics if m.metric_id.startswith('filter')])
    pref = PreferencesDialog(c.user_preferences(), c.set_user_preferences)
    pref.tabs.setCurrentIndex(2)
    pref.show()
    shot(pref, 'settings')


def masking():
    w, c, p, v = start()
    select(c, 2)
    ds = c.series_catalog()[0].dataset_id
    d = MaskVolumeDialog(c, ds, w)
    d.show()
    d.select_all(False)
    d.labels.item(1).setCheckState(Qt.CheckState.Checked)
    settle()
    shot(v, 'unmasked')
    shot(d, 'mask-dialog')
    d.create_volume()
    print(d.message.text())
    assert d.result_id
    shot(d, 'mask-export')
    from piriview.ui.masked_export import capture_masked_package, MaskedExportDialog
    dlg = MaskedExportDialog(capture_masked_package(c.imaging, c.segmentation, d.result_id))
    dlg.advanced.setChecked(True)
    dlg.resize(480, 355)
    dlg.show()
    shot(dlg, 'bundle')
    dlg.reject()
    d.reject()
    a = c.imaging.loaded_dataset(d.result_id).volume
    print(a.shape, np.unique(a, return_counts=True))
    assert a.shape == (11, 21, 21) and (a == 100).sum() == 2047 and np.isnan(a).sum() == 2804
    layout(w, CollageLayout.SINGLE, (d.result_id, 'axial', 5))
    shot(w, 'masked')
    restore(w, 'masked-return')


def exchange():
    w, c, p, v = start(masks=('Truth', 'Shift'))
    i = next(i for i, a in enumerate(c.segmentation.maps()) if len(a.labels) == 6)
    select(c, 1, i)
    shot(w, 'hierarchy')
    from piriview.ui.project_export import ProjectExportDialog
    dlg = ProjectExportDialog(w, capture=c.capture_project(w.project_presentation()))
    dlg.show()
    shot(dlg, 'batch-export')
    dlg.reject()
    d = CombineSegmentationsDialog(c.segmentation.maps(), c.segmentation.maps()[i].segmentation_id, w)
    d.show()
    for j in range(2):
        d.list.item(j).setCheckState(Qt.CheckState.Checked)
    shot(d, 'combining')
    d.reject()
    menu = p.export_button.menu()
    if menu:
        menu.popup(w.pos())
        shot(menu, 'write-options')
        menu.hide()
    with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(Path('Again.nii.gz').resolve()), '')):
        w.segment_presenter.export(False)
    shot(p, 'wrote')
    print(p.status.text(), list(Path().glob('Again*')))
    src, dst = [nib.load(k+'.nii.gz') for k in ('Truth', 'Again')]
    np.testing.assert_array_equal(src.affine, dst.affine)
    np.testing.assert_array_equal(src.get_fdata(), dst.get_fdata())
    print(dst.affine, np.unique(dst.get_fdata(), return_counts=True))
    fresh, k, panel, _ = start(masks=('Again',))
    shot(panel, 'returned')
    m = k.segmentation.maps()[0]
    np.testing.assert_array_equal(m.values, c.segmentation.maps()[i].values)
    assert [a.name for a in m.labels] == ['Ramp', 'Sphere', 'Repair', 'Target', 'Satellite', 'Neighbour']
    restore(fresh, 'exchange-return')


def compare_volumes():
    w, c, p, v = start()
    select(c, 3)
    for tag in ('before', 'after'):
        if tag == 'after':
            w.tool_palettes.select('segment')
            choose(p.mode_combo, 'postprocess')
            q = p.postprocessing
            choose(q.scope, 'volume')
            for op in ('remove_small', 'fill_holes'):
                choose(q.operation, op)
                q.limit.setValue(60 if op == 'remove_small' else 0)
                q.apply.click()
            settle()
        w.tool_palettes.select('stats')
        q = w.statistics_palette
        q.refresh(reset_inputs=True)
        for checks in q.metric_checks.values():
            for key, check in checks.items():
                check.setChecked(key in ('region_count', 'volume_mm3', 'mean', 'sd_population'))
        q.calculate_button.click()
        for _ in range(500):
            QTest.qWait(20)
            if not c.statistics.busy:
                break
        settle()
        values = {m.metric_id: m.value for m in q.last_result.metrics}
        print(values)
        assert values['volume_mm3'] == (15420 if tag == 'before' else 15580)
        np.testing.assert_allclose(values['mean'], 150 if tag == 'before' else (7682*150 - 108*500)/7790)
        q.show_history()
        r = q._results_window
        r.resize(1140, 460)
        settle()
        for i in range(6):
            r.tabs.currentWidget().table.setColumnWidth(i, 159)
        settle()
        shot(r, 'volume-'+tag)
        r.hide()
    restore(w, 'final-return')


if __name__ == '__main__':
    capture.output = Path(sys.argv[1]).resolve()
    capture.output.mkdir(exist_ok=True, parents=True)
    app = QApplication([])
    with tempfile.TemporaryDirectory(prefix='Practice-') as folder:
        os.chdir(folder)
        for key, data in laboratory().items():
            Path(key).parent.mkdir(exist_ok=True)
            Path(key).write_bytes(data)
        Path('Lab/Thorax.nii.gz').write_bytes(capture.tutorial()['Thorax.nii.gz'])
        os.chdir('Lab')
        globals()[sys.argv[2]]()
