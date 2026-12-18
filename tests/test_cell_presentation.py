"""Maximize keeps cell identity, and corner overlays reveal the image below."""
import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QSplitter
from piriview.core.view_transform import ViewTransform
from piriview.ui.collage import CollageLayout
from piriview.ui.viewport import ViewportWidget
from test_phase6_ui import app, viewer


def payload(state):
    result=state.snapshot()
    result.pop('last_reason')
    return result


@pytest.mark.parametrize('mode,cell', [(m,c) for m in list(CollageLayout)[1:] for c in m.cell_ids])
def test_double_click_restores_layout_and_preserves_every_cell(app, viewer, mode, cell):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
    viewer.controller.change_view(cell,'zoom',steps=2)
    viewer.controller.change_view(cell,'pan',.05,-.03)
    viewer.controller.set_scroll_sync_enabled(True)
    app.processEvents()
    states=[payload(viewer.navigation.state(i)) for i in range(4)]
    view=viewer.viewports[cell]
    QTest.mouseDClick(view,Qt.MouseButton.LeftButton,pos=view.rect().center())
    app.processEvents()
    assert viewer.workspace.mode == CollageLayout.SINGLE
    assert viewer.navigation.visible_cell_ids() == (cell,)
    assert viewer.navigation.active_cell_id() == cell
    assert all(v.isVisible() == (v.cell_id==cell) for v in viewer.viewports)
    assert [payload(viewer.navigation.state(i)) for i in range(4)] == states
    assert viewer.workspace.layout().itemAt(0).widget() is view
    # Hidden cells do not scroll when maximized, including maximized cells != 0.
    hidden=[viewer.navigation.state(i).slice_index for i in range(4)]
    viewer.controller.step_slice(cell,1)
    assert all(viewer.navigation.state(i).slice_index==hidden[i] for i in range(4) if i!=cell)
    QTest.mouseDClick(view,Qt.MouseButton.LeftButton,pos=view.rect().center())
    app.processEvents()
    assert viewer.workspace.mode == mode
    assert viewer.navigation.visible_cell_ids() == mode.cell_ids
    assert viewer.navigation.view_transform(cell).zoom == pytest.approx(1.44)


def test_maximize_restores_custom_dividers_and_explicit_layout_exits(app, viewer):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.ONE_PLUS_TWO))
    app.processEvents()
    root=viewer.workspace.layout().itemAt(0).widget()
    root.setSizes([300,500])
    root.widget(1).setSizes([220,420])
    app.processEvents()
    sizes=(root.sizes(),root.widget(1).sizes())
    viewer.viewports[2].maximize_requested.emit(2)
    viewer.viewports[2].maximize_requested.emit(2)
    app.processEvents()
    root=viewer.workspace.layout().itemAt(0).widget()
    assert root.sizes() == pytest.approx(sizes[0],abs=2)
    assert root.widget(1).sizes() == pytest.approx(sizes[1],abs=2)
    viewer.viewports[2].maximize_requested.emit(2)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.PAIR))
    assert viewer.workspace.maximized_cell_id is None
    assert viewer.navigation.visible_cell_ids() == (0,1)
    viewer.viewports[1].maximize_requested.emit(1)
    viewer.workspace.reset_layout()
    assert viewer.workspace.mode == CollageLayout.GRID
    assert viewer.workspace.maximized_cell_id is None


def test_plain_single_cell_double_click_does_not_reset_zoom(app, viewer):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.SINGLE))
    viewer.controller.change_view(0,'zoom',steps=2)
    QTest.mouseDClick(viewer.viewports[0],Qt.MouseButton.LeftButton)
    assert viewer.navigation.view_transform(0).zoom == pytest.approx(1.44)
    viewer.view_controls.fit.click()
    assert viewer.navigation.view_transform(0) == ViewTransform()


def test_corner_labels_are_transparent_over_bright_image_and_buttons_have_icons(app):
    view=ViewportWidget(0)
    view.resize(440,420)
    view.show()
    app.processEvents()
    view.set_grayscale_image(np.full((32,32),180,dtype=np.uint8))
    view.set_view_transform(ViewTransform(2))
    view.set_corner_details('CT\nSample','Axial\n1/32','WL 40 / WW 400')
    view.set_slab_text('MIP 10 mm','Slab details')
    app.processEvents()
    captured=view.image_label.grab().toImage()
    for label in (view.info_label,view.plane_label,view.display_label,view.slab_label,view.zoom_label):
        point=label.geometry().bottomRight()-QPoint(2,1)
        assert captured.pixelColor(point).red() == 180
    for button in (view.fit_button,view.pet_display_button,view.curtain_button):
        assert not button.icon().isNull()
        assert button.toolTip() and button.accessibleName()
    view.close()


@pytest.mark.parametrize('point_size', [12, 16])
def test_pet_icon_buttons_fit_narrow_panels_with_larger_font_metrics(app, point_size):
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QScrollArea
    from piriview.ui.pet_controls import PetControls
    from piriview.core.display import PetDisplay
    panel=QScrollArea()
    controls=PetControls()
    font=QFont(controls.font())
    font.setPointSize(point_size)
    controls.setFont(font)
    controls.set_state(0,PetDisplay(0,3),'Bq/mL')
    panel.setWidgetResizable(True)
    panel.setWidget(controls)
    panel.resize(260,600)
    panel.show()
    app.processEvents()
    assert panel.horizontalScrollBar().maximum()==0
    for widget in (controls.minimum_edit, controls.maximum_edit, controls.apply_button, controls.reset_button):
        assert panel.viewport().rect().contains(widget.mapTo(panel.viewport(),widget.rect().bottomRight()))
    panel.close()
