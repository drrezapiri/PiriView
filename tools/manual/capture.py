"""Replay the synthetic reader exercises in live Qt widgets, in a disposable folder."""
from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog, QInputDialog

from dataset import tutorial
from piriview.app.importing import ImportRole
from piriview.core.provenance import UserIdentity
from piriview.ui.collage import CollageLayout
from piriview.ui.import_dialog import ImportReviewDialog, ImportPreviewDialog
from piriview.ui.main_window import MainWindow
from piriview.ui.project_actions import SourceRecoveryDialog
from piriview.ui.help import HelpDialog, GUIDE


def settle():
    for _ in range(4):
        QApplication.processEvents()


def shot(widget, stem):
    settle()
    assert widget.isVisible()
    pix = widget.grab()
    print(stem, pix.size())
    assert pix.save(str(output / (stem + '.png')))


def drag(view, start, end):
    def point(row, col):
        return (view.image_label.image_to_widget(row, col) + QPointF(view.image_label.pos())).toPoint()

    target = point(*end)
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(view, left, pos=point(*start))
    QApplication.sendEvent(view, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(target),
        QPointF(view.mapToGlobal(target)), Qt.MouseButton.NoButton, left, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(view, left, pos=target)
    settle()


def window():
    main = MainWindow(user=UserIdentity('local:device-tutorial', 'Practice'))
    main.controller.set_user_preferences(replace(main.controller.user_preferences(), theme='dark'))
    main.resize(1360, 900)
    main.show()
    settle()
    return main


def review(main, mask):
    c = main.controller
    scan = c.scan_import([Path('Thorax.nii.gz'), Path(mask + '.nii.gz')])
    dialog = ImportReviewDialog(c, scan, main)
    dialog.resize(1160, 550)
    dialog.show()
    settle()
    names = [dialog.table.item(i, 0).text() for i in range(2)]
    print(names)
    i = next(i for i, name in enumerate(names) if mask in name)
    role = dialog.roles[i]
    role.setCurrentIndex(role.findData(ImportRole.SEGMENTATION))
    box = dialog.targets[i]
    box.setCurrentIndex(box.findData(scan.candidates[1-i].key))
    dialog.table.setCurrentCell(i, 0)
    if mask == 'Offset':
        shot(dialog, 'mismatch')
        try:
            dialog.reviewed.setChecked(True)
            c.prepare_import(scan, dialog.choices(), replace_workspace=dialog.mode.currentData())
        except ValueError as exc:
            print("Rejected", exc)
        else:
            raise AssertionError("Offset mask accepted")
        dialog.reject()
        return
    dialog.reviewed.setChecked(True)
    shot(dialog, 'roles')
    prepared = c.prepare_import(scan, dialog.choices(), replace_workspace=dialog.mode.currentData())
    preview = ImportPreviewDialog(c, prepared, main)
    preview.resize(780, 740)
    preview.show()
    for axis in (1, 2, 0):
        preview.orientation_combo.setCurrentIndex(axis)
        settle()
    preview.slider.setValue(32)
    shot(preview, 'preview')
    preview.accept()
    dialog.accept()
    c.commit_import(prepared)


def replay():
    main = window()
    c = main.controller
    shot(main, 'startup')
    review(main, 'Offset')
    review(main, 'Regions')
    identity = c.series_catalog()[0].dataset_id
    main.layout_buttons.setCurrentIndex(main.layout_buttons.findData(CollageLayout.SINGLE))
    c.select_cell(0)
    c.assign_series_to_cell(identity, cell_id=0)
    c.set_orientation(0, 'axial')
    c.set_slice(0, 32)
    view = main.viewports[0]
    shot(main, 'interface')
    shot(view, 'axial')
    main.wl_tool_button.setChecked(True)
    drag(view, (100, 110), (111, 62))
    main.wl_tool_button.setChecked(False)
    shot(view, 'contrast')
    main.viewer_toolbar.display_button.click()
    shot(main.viewer_toolbar.panels['display'], 'display')
    main.viewer_toolbar.close_panels()
    c.change_view(0, 'zoom', steps=3)
    c.change_view(0, 'pan', x=.03, y=.12)
    shot(view, 'pan')
    main.view_controls.fit.click()
    c.reset_window_level(0)
    main.tool_palettes.select('measure')
    panel = main.measurement_presenter
    panel.ruler_button.click()
    settle()
    drag(view, (63, 90), (63, 150))
    saved = c.measurements.records()[0]
    print('ruler', saved.length_mm, panel.list.item(0).text())
    assert abs(saved.length_mm - 60) < .5
    shot(main, 'ruler')
    drag(view, (63, 150), (68, 160))
    assert c.measurements.records()[0].length_mm > 65
    panel.undo_button.click()
    assert c.measurements.records()[0] == saved
    main.tool_palettes.select('segment')
    p = main.segment_controls
    with patch.object(QInputDialog, 'getText', side_effect=[('Practice', True), ('Spine', True)]):
        p.new_button.click()
        settle()
        p.new_label_button.click()
        settle()
    with patch.object(QColorDialog, 'getColor', return_value=QColor('#20dfc4')):
        p.color_button.click()
    p.diameter.setValue(14)
    p.brush_button.click()
    settle()
    drag(view, (151, 114), (151, 126))
    shot(main, 'paint')
    before = [np.count_nonzero(m.values) for m in c.segmentation.maps()]
    p.diameter.setValue(6)
    p.eraser_button.click()
    drag(view, (151, 125), (151, 129))
    after = [np.count_nonzero(m.values) for m in c.segmentation.maps()]
    print(before, after)
    assert sum(after) < sum(before)
    p.undo_button.click()
    assert [np.count_nonzero(m.values) for m in c.segmentation.maps()] == before
    p.redo_button.click()
    assert [np.count_nonzero(m.values) for m in c.segmentation.maps()] == after
    shot(main, 'erase')
    path = Path('Practice.piriview').resolve()
    with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
        assert main.project_actions.save()
    main.close()
    main = window()
    c = main.controller
    doc, resolver = c.read_project(path)
    c.commit_project(c.prepare_project(doc, resolver), path, c.project_stamp())
    assert c.measurements.records()[0].length_mm == saved.length_mm
    assert sorted(np.count_nonzero(m.values) for m in c.segmentation.maps()) == sorted(after)
    main.resize(1360, 900)
    shot(main, 'restore')
    main.layout_buttons.setCurrentIndex(main.layout_buttons.findData(CollageLayout.PAIR))
    c.assign_series_to_cell(c.series_catalog()[0].dataset_id, cell_id=1)
    c.set_orientation(1, 'axial')
    for cell in (0, 1):
        c.set_scroll_sync_member(cell, True)
    c.set_scroll_sync_enabled(True)
    c.set_slice(0, 30)
    assert c.navigation.state(1).slice_index == 30
    main.viewer_toolbar.sync_settings_button.click()
    shot(main.viewer_toolbar.panels['sync'], 'sync')
    main.viewer_toolbar.close_panels()
    shot(main, 'linked')
    menu = next(a.menu() for a in main.menuBar().actions() if a.text().replace('&', '') == 'Help')
    menu.popup(main.pos())
    shot(menu, 'menu')
    menu.close()
    help_view = HelpDialog(main, GUIDE)
    help_view.resize(960, 620)
    help_view.show()
    help_view.global_search.setText('ruler')
    help_view.show_results()
    for index in range(help_view.tree.topLevelItemCount()):
        item = help_view.tree.topLevelItem(index)
        if item.data(0, Qt.ItemDataRole.UserRole)[0] == 'docs/manual/measure.md':
            help_view.tree.setCurrentItem(item)
            help_view.choose(item)
            break
    shot(help_view, 'search')
    help_view.close()
    main.close()
    main = window()
    c = main.controller
    Path('Thorax.nii.gz').rename('Moved.nii.gz')
    doc, resolver = c.read_project(path)
    dlg = SourceRecoveryDialog(resolver, main)
    dlg.resize(740, 240)
    dlg.show()
    assert not dlg.continue_button.isEnabled()
    shot(dlg, 'locate')
    with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(Path('Moved.nii.gz').resolve()), '')):
        dlg.locate()
    assert dlg.continue_button.isEnabled()
    dlg.accept()
    c.commit_project(c.prepare_project(doc, resolver), path, c.project_stamp())
    assert c.measurements.records()[0].length_mm == saved.length_mm
    print('recovery verified')
    main.close()


if __name__ == '__main__':
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='Practice-') as folder:
        os.chdir(folder)
        for key, data in tutorial().items():
            Path(key).parent.mkdir(exist_ok=True, parents=True)
            Path(key).write_bytes(data)
        app = QApplication([])
        replay()
