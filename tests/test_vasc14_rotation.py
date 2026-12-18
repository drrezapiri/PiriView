"""Shared physical-independent display mapping, saved identities and real Qt pixels."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPixmap
from piriview.core.view_transform import ViewTransform
from piriview.ui.image_canvas import ImageCanvas
from piriview.navigation.service import NavigationService
from piriview.rendering.annotations import edge_labels
from test_phase6_ui import app as app


@pytest.mark.parametrize('angle',[0,30,45,90,180,270,-90,359.999])
@pytest.mark.parametrize('shape,spacing,size', [((40,90),(2.,.7),(700,460)),((85,20),(.4,3.),(430,720))])
def test_forward_inverse_viewport_pivot_and_rotated_fit(app,angle,shape,spacing,size):
    c=ImageCanvas();c.resize(*size);c.image_shape=shape;c.pixel_spacing=spacing
    c.setPixmap(QPixmap.fromImage(QImage(shape[1],shape[0],QImage.Format.Format_Grayscale8)))
    baseline=ViewTransform(1.7,(.12,-.09));c.transform=baseline
    center=QRectF(c.contentsRect()).center();pivot=c.widget_to_image(center,unbounded=True)
    points=[(2.,3.),(shape[0]*.43,shape[1]*.63),pivot]
    old=[c.image_to_widget(*p) for p in points]
    c.transform=replace(baseline,rotation_deg=angle)
    a=np.deg2rad(angle);matrix=np.array(((np.cos(a),-np.sin(a)),(np.sin(a),np.cos(a))))
    for pixel,before in zip(points,old):
        after=c.image_to_widget(*pixel)
        expected=matrix@np.array((before.x()-center.x(),before.y()-center.y()))
        np.testing.assert_allclose((after.x()-center.x(),after.y()-center.y()),expected,atol=1e-10)
        assert c.widget_to_image(after,unbounded=True)==pytest.approx(pixel,abs=1e-10)
    assert c.widget_to_image(center,unbounded=True)==pytest.approx(pivot)
    assert c.transform.zoom==baseline.zoom and c.transform.pan==baseline.pan
    c.transform=ViewTransform(c.fit_zoom(),rotation_deg=angle)
    assert c.image_rect().width()<=c.width()+1e-7 and c.image_rect().height()<=c.height()+1e-7
    c.resize(size[0]+130,size[1]+80)
    pixel=(shape[0]/2,shape[1]/2)
    assert c.widget_to_image(c.image_to_widget(*pixel),unbounded=True)==pytest.approx(pixel)
    c.close()


def test_rotation_normalization_and_zoom_pan_preserve_angle():
    v=ViewTransform(2.,(.1,.2),-30.)
    for _ in range(1000):v=v.rotated(90).rotated(-90)
    assert v.rotation_deg==330.
    assert v.rotated(30).rotation_deg==0.
    assert v.zoomed(2).panned(.01,.02).rotation_deg==330.
    for bad in (True,float('nan'),float('inf'),'30'):
        with pytest.raises(ValueError):ViewTransform(rotation_deg=bad)


def test_rotation_identity_persistence_and_legacy_empty_cells():
    nav=NavigationService();nav.assign_series(0,0,{'series_index':0,'dataset_id':'ct','orientation':'axial','slice':0,'slice_count':10,'orientation_indices':{'axial':0}})
    nav.select_cell(0)
    nav.set_display_rotation(0,30)
    nav.set_orientation(0,'coronal');assert nav.display_rotation(0)==0
    nav.set_display_rotation(0,-90);nav.set_orientation(0,'axial');assert nav.display_rotation(0)==30
    nav.set_slice(0,7);assert nav.display_rotation(0)==30
    nav.set_display_rotation(3,45,'vascular/path/stretched')
    restored=NavigationService.from_workspace(nav.workspace_snapshot())
    assert restored.display_rotation(0)==30
    assert restored.display_rotation(3,'vascular/path/stretched')==45
    nav.assign_series(0,1,{'series_index':1,'dataset_id':'other','orientation':'axial','slice':0,'slice_count':10,'orientation_indices':{'axial':0}});assert nav.display_rotation(0)==0
    nav.clear_cell(3);assert nav.display_rotation(3,'vascular/path/stretched')==0
    legacy=nav.workspace_snapshot()
    for cell in legacy['cells']:cell.pop('display_rotations')
    assert NavigationService.from_workspace(legacy).display_rotation(0)==0


def test_rendered_pixels_and_overlay_share_affine_while_text_is_screen_upright(app):
    c=ImageCanvas();c.resize(600,500);image=QImage(100,60,QImage.Format.Format_RGB888);image.fill(QColor('black'))
    # Bright 5x5 source feature and an anatomical vector on that same location.
    for y in range(28,33):
        for x in range(58,63):image.setPixelColor(x,y,QColor('white'))
    c.setPixmap(QPixmap.fromImage(image));c.image_shape=(60,100);c.pixel_spacing=(1.6,.8)
    c.transform=ViewTransform(1.,(0,0),45.)
    def overlay(painter,canvas):
        from PySide6.QtGui import QPen
        painter.setPen(QPen(QColor('#00ff00'),2))
        painter.drawLine(canvas.image_to_widget(30,54),canvas.image_to_widget(30,66))
        painter.drawText(canvas.image_to_widget(30,60)+QPointF(6,-6),'Upright')
    c.set_annotation_layer('test',overlay);c.show();app.processEvents()
    rendered=c.grab().toImage();point=(c.image_to_widget(30,60)*rendered.devicePixelRatio()).toPoint()
    colors=[rendered.pixelColor(point.x()+dx,point.y()+dy) for dx in range(-3,4) for dy in range(-3,4)]
    assert any(col.green()>200 and col.red()<50 for col in colors)
    assert any(col.red()>180 and col.green()>180 and col.blue()>180 for col in colors)
    assert c.widget_to_image(QPointF(point)/rendered.devicePixelRatio())==pytest.approx((30,60),abs=.3)
    c.close()


def test_orientation_indicators_follow_physical_directions():
    from piriview.imaging.geometry import PlaneGeometry
    g=PlaneGeometry((0,0,0),(0,2,0),(.5,0,0))
    assert edge_labels(g)==('R','L','A','P')
    assert edge_labels(g,90)==('P','A','R','L')
    assert edge_labels(g,180)==('L','R','P','A')
    assert [set(s) for s in edge_labels(g,45)]==[set(s) for s in ('RP','LA','RA','LP')]
