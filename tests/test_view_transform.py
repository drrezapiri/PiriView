"""Screen transforms stay independent of patient-space navigation and pixels."""
from dataclasses import replace
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from piriview.core.view_transform import ViewTransform
from piriview.navigation.service import NavigationService
from piriview.rendering.annotations import edge_labels
from piriview.imaging.geometry import PlaneGeometry
from piriview.ui.collage import CollageLayout
from test_phase6_ui import app, viewer, pixel_position
from test_fusion_ui import viewer as fusion_viewer, create_fusion, curtain_point, move


def zoom(view, point, amount=120):
    event = QWheelEvent(QPointF(point), QPointF(view.mapToGlobal(point)), QPoint(), QPoint(0, amount),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(view, event)
    assert event.isAccepted()


def drag(view, start, end, button):
    QTest.mousePress(view, button, pos=start)
    QApplication.sendEvent(view, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(end),
        QPointF(view.mapToGlobal(end)), Qt.MouseButton.NoButton, button, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(view, button, pos=end)


@pytest.mark.parametrize('bad', [ViewTransform.__name__, None, (float('nan'), 0), (0, float('inf'))])
def test_invalid_pan_context_rejected_before_mutation(bad):
    nav = NavigationService()
    nav.assign_series(0, 0, {'series_index': 0, 'slice': 2})
    before = nav.snapshot()
    with pytest.raises((ValueError, TypeError)):
        nav.set_view_transform(0, ViewTransform(1, bad))
    assert nav.snapshot() == before


def test_zoom_limits_anchor_and_reset_lifecycle():
    transform = ViewTransform(2, (.1, -.2))
    point = (.23, -.13)
    zoomed = transform.zoomed(3, point)
    assert tuple((a-p)/zoomed.zoom for a,p in zip(point, zoomed.pan)) == pytest.approx(
        tuple((a-p)/transform.zoom for a,p in zip(point, transform.pan)))
    assert transform.zoomed(10000).zoom == 10
    assert transform.zoomed(-10000).zoom == .1
    nav = NavigationService()
    nav.assign_series(0, 0, {'series_index': 0})
    nav.set_view_transform(0, zoomed)
    nav.assign_series(0, 1, {'series_index': 1})
    assert nav.view_transform(0) == ViewTransform()
    nav.set_view_transform(0, transform)
    nav.clear_cell(0)
    assert nav.view_transform(0) == ViewTransform()


@pytest.mark.parametrize('mode', list(CollageLayout))
def test_zoom_at_cursor_pan_and_crosshair_in_all_layouts(app, viewer, mode):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
    app.processEvents()
    view = viewer.viewports[0]
    canvas = view.image_label
    viewer.controller.set_scroll_sync_enabled(True)
    viewer.controller.select_cell(mode.cell_ids[-1])
    active = viewer.navigation.active_cell_id()
    states = [viewer.navigation.state(i).snapshot() for i in range(4)]
    source = view.image_label.pixmap().cacheKey()
    p = pixel_position(view, 1, 2)
    sample = canvas.widget_to_image(QPointF(p) - QPointF(canvas.pos()))
    zoom(view, p)
    assert viewer.navigation.active_cell_id() == active
    assert viewer.navigation.view_transform(0).zoom == pytest.approx(1.2)
    assert canvas.widget_to_image(QPointF(p) - QPointF(canvas.pos())) == pytest.approx(sample)
    assert view.image_label.pixmap().cacheKey() == source  # no image extraction or rescaling
    assert [viewer.navigation.state(i).slice_index for i in range(4)] == [s['slice_index'] for s in states]
    assert all(viewer.navigation.state(i).snapshot() == states[i] for i in range(1,4))
    viewer.crosshair_tool_button.setChecked(True)
    before_point = canvas.image_to_widget(1, 2)
    drag(view, p, p + QPoint(18, 12), Qt.MouseButton.MiddleButton)
    delta = canvas.image_to_widget(1,2) - before_point
    assert (delta.x(),delta.y()) == pytest.approx((18,12))
    assert viewer.navigation.crosshair() is None
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view,1,2))
    assert viewer.navigation.crosshair().patient_point == pytest.approx((11,22,34), abs=.05)
    viewer.controller.change_view(0,'fit')
    assert viewer.navigation.view_transform(0) == ViewTransform()


def test_transform_preserved_on_resize_orientation_slab_and_hide(app, viewer):
    from piriview.core.slab import SlabSettings, SlabMode
    viewer.controller.change_view(0, 'zoom', steps=2)
    viewer.controller.change_view(0, 'pan', .08, -.05)
    expected = viewer.navigation.view_transform(0)
    viewer.controller.set_orientation(0, 'coronal')
    viewer.controller.set_slab(0, SlabSettings(SlabMode.MIP, 8))
    viewer.controller.step_slice(0, 1)
    viewer.resize(1500,950)
    app.processEvents()
    assert viewer.navigation.view_transform(0) == expected
    canvas=viewer.viewports[0].image_label
    assert canvas.widget_to_image(canvas.image_to_widget(1,2)) == pytest.approx((1,2))
    viewer.controller.change_view(3, 'zoom', steps=1)
    saved=viewer.navigation.view_transform(3)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.SINGLE))
    assert not viewer.controller.change_view(3, 'pan', .1, .2)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.GRID))
    assert viewer.navigation.view_transform(3) == saved
    assert viewer.viewports[3].image_label.transform == saved


def test_pan_tool_exclusion_and_fit_buttons(app, viewer):
    viewer.wl_tool_button.setChecked(True)
    viewer.view_controls.pan_button.click()
    assert not viewer.wl_tool_button.isChecked()
    view=viewer.viewports[0]
    point=pixel_position(view,1,2)
    drag(view,point,point+QPoint(12,9),Qt.MouseButton.LeftButton)
    assert viewer.navigation.view_transform(0).pan != (0,0)
    viewer.view_controls.plus.click()
    assert viewer.navigation.view_transform(0).zoom == 1.2
    viewer.view_controls.fit.click()
    assert viewer.navigation.view_transform(0) == ViewTransform()
    viewer.controller.change_view(0, 'zoom', steps=2)
    viewer.view_controls.fit.click()
    assert viewer.navigation.view_transform(0) == ViewTransform()
    viewer.crosshair_tool_button.click()
    assert not viewer.view_controls.pan_button.isChecked()


def test_corner_details_black_canvas_and_orientation_markers(app, viewer):
    view=viewer.viewports[0]
    canvas=view.image_label
    assert 'CT' in view.info_label.text()
    assert '2/3' in view.plane_label.text()
    assert 'WL' in view.display_label.text()
    assert canvas.edge_labels == ('R','L','A','P')
    assert edge_labels(None) == ('','','','')
    assert edge_labels(PlaneGeometry((0,0,0),(0,0,-2),(1,1,0))) == ('RA','LP','S','I')
    canvas_image=canvas.grab().toImage()
    # Black letterbox, away from edge labels and corners.
    assert canvas_image.pixelColor(2,canvas.height()//3).name() == '#000000'
    assert view.info_label.parentWidget() is canvas


def test_fusion_curtain_and_preview_keep_transformed_image_mapping(app, fusion_viewer):
    window, _ = fusion_viewer
    create_fusion(app,window)
    view=window.viewports[2]
    window.controller.change_view(2,'zoom', steps=2)
    window.controller.change_view(2,'pan', .03, -.02)
    display=window.navigation.fusion_display(2)
    window.controller.set_fusion_display(2,replace(display,curtain_enabled=True))
    start,end=curtain_point(view,.5),curtain_point(view,.65)
    QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=start)
    move(view,end)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=end)
    assert window.navigation.fusion_display(2).curtain_position == pytest.approx(.65,abs=.01)
    assert window.navigation.fusion_display(3).curtain_position == .5
    from piriview.ui.fusion_window import FusionWindow
    before=window.navigation.snapshot()
    dialog=FusionWindow(window.controller,window)
    dialog.show()
    app.processEvents()
    p=dialog.views[0].rect().center()
    zoom(dialog.views[0],p)
    assert dialog.workspace.navigation.view_transform(0).zoom == 1.2
    assert window.navigation.snapshot() == before
    dialog.close()
