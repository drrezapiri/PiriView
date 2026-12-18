"""Exercise the planner gestures and real collage Apply/Cancel workflow."""
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog
from piriview.ui.oblique_window import ObliqueWindow
from test_import_ui import app, viewer
from test_file_import import open_images, write_nifti
from test_project_ui import populate
from test_scroll_sync_ui import wheel
from test_fusion_ui import move


def test_planner_controls_cancel_apply_slider_and_reopen(app,viewer,tmp_path):
    populate(viewer,tmp_path/'image.nii')
    viewer.controller.select_cell(2)
    viewer._toggle_cell_maximized(2)
    app.processEvents()
    before=viewer.navigation.workspace_snapshot()
    dialog=ObliqueWindow(viewer.controller,2,viewer)
    dialog.show()
    app.processEvents()
    assert dialog.target_combo.currentData()==2 and dialog.target_combo.count()==1
    assert all(not v.image_label.pixmap().isNull() for v in dialog.views)
    assert all(len(v.image_label.planning_lines)==2 for v in dialog.views)
    dialog.angles[0].setValue(20)
    dialog.angles[1].setValue(-15)
    dialog._refresh()
    assert dialog.workspace.angles()==pytest.approx((20,-15,0), abs=1e-7)
    dialog.center.setValue(75)
    dialog.width.setValue(300)
    dialog.step_box.setValue(.7)
    dialog._refresh()
    assert dialog.workspace.navigation.state(0).window_center==75
    assert dialog.workspace.navigation.state(0).oblique.step_mm==.7
    wheel(dialog.views[0],1)
    dialog._refresh()
    assert viewer.navigation.workspace_snapshot()==before
    dialog.reject()
    dialog.deleteLater()
    app.processEvents()
    assert viewer.navigation.workspace_snapshot()==before
    dialog=ObliqueWindow(viewer.controller,2,viewer)
    dialog.angles[0].setValue(20)
    dialog._select(1)
    dialog.apply_button.click()
    assert dialog.result()==QDialog.DialogCode.Accepted
    assert viewer.navigation.state(2).orientation=='oblique'
    assert viewer.navigation.state(0).snapshot()['orientation']=='axial'
    assert viewer.orientation_buttons.currentData() is None
    assert viewer.viewer_toolbar.oblique_button.isChecked()
    assert viewer.slice_slider.maximum()==viewer.navigation.state(2).oblique.count-1
    viewer.slice_slider.setValue(viewer.slice_slider.value()+1)
    assert viewer.navigation.state(2).slice_index==viewer.slice_slider.value()
    assert 'Edit' in viewer.viewer_toolbar.oblique_button.text()
    dialog.deleteLater()
    edit=ObliqueWindow(viewer.controller,2,viewer)
    assert edit.workspace.navigation.active_cell_id()==1
    edit.reject()
    edit.deleteLater()
    app.processEvents()


def test_reference_line_drag_rotates_other_planes_with_fixed_screen(app,viewer,tmp_path):
    # Isotropic volume with a generous field of view for a real mouse gesture.
    descriptor=open_images(viewer.controller,[write_nifti(tmp_path/'large.nii', np.zeros((32,32,32),dtype=np.float32))]).descriptors[0]
    viewer.controller.assign_series_to_cell(descriptor.dataset_id,cell_id=0)
    viewer.controller.set_slice(0,16)
    dialog=ObliqueWindow(viewer.controller,0,viewer)
    dialog.show()
    app.processEvents()
    dialog._refresh()
    view=dialog.views[0]
    canvas=view.image_label
    line=canvas.planning_lines[0]
    point=tuple(a*.25+b*.75 for a,b in zip(line.start,line.end))
    start=canvas.image_to_widget(*point)+QPointF(canvas.pos())
    pivot=canvas.image_to_widget(*canvas.planning_point)+QPointF(canvas.pos())
    d=start-pivot
    angle=.25
    end=pivot+QPointF(d.x()*np.cos(angle)-d.y()*np.sin(angle),d.x()*np.sin(angle)+d.y()*np.cos(angle))
    before=dialog.workspace.navigation.state(1).oblique.normal
    screen=dialog.workspace.frame(0).geometry
    QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=start.toPoint())
    assert view._rotation_pixel is not None
    move(view,end.toPoint())
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=end.toPoint())
    assert not np.allclose(dialog.workspace.navigation.state(1).oblique.normal,before)
    assert dialog.workspace.frame(0).geometry==screen
    assert view._rotation_pixel is None
    dialog._refresh()
    assert viewer.navigation.state(0).orientation=='axial'
    dialog.reject()
    dialog.deleteLater()
    app.processEvents()
