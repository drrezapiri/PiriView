"""Actual Palette/Qt worker workflow for dual numerical Fusion constraints."""
import numpy as np
import pytest
from PySide6.QtWidgets import QScrollArea
from PySide6.QtGui import QFont
from piriview.segmentation.intensity import FusionRanges
from piriview.segmentation.effects import calculate_effect
from piriview.ui.segmentation_controls import SegmentationControls
from test_import_ui import app,viewer
from test_fusion_segmentation import scene,oracle


def setup(viewer,app,tmp_path):
    c,f,identity,base,overlay,derived,copy=scene(tmp_path,owner=viewer.controller)
    viewer._refresh_series_list();viewer.tool_palettes.select('segment')
    c.segment_tools.select(0,identity)
    p=viewer.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData('semi_auto'))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('threshold'))
    viewer.segment_presenter.refresh();app.processEvents()
    return c,f,identity,base,overlay,derived,copy


def test_two_ranges_actual_apply_undo_cell_isolation_and_invalidation(viewer,app,tmp_path):
    c,f,identity,base,overlay,*_=setup(viewer,app,tmp_path)
    p=viewer.segment_controls
    assert p.background_enabled.isVisible() and p.background_enabled.isChecked()
    assert p.overlay_range_widget.isVisible() and not p.overlay_enabled.isChecked()
    assert 'Background' in p.threshold_range_label.text() and 'CT' in p.threshold_range_label.text()
    assert 'Overlay' in p.overlay_range_label.text() and overlay.description in p.overlay_range_label.text()
    assert 'source values' in p.overlay_range_label.text() # no inferred mg/mL
    p.effect_scope.setCurrentIndex(p.effect_scope.findData('volume'))
    p.threshold_minimum.setValue(-900);p.threshold_maximum.setValue(-700)
    p.overlay_minimum.setValue(.01);p.overlay_maximum.setValue(.03);p.overlay_enabled.setChecked(True)
    expected=oracle(base,overlay,FusionRanges(f.dataset_id,(-900,-700),(.01,.03)))
    p.effect_apply_button.click();app.processEvents()
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values==identity[1],expected)
    p.undo_button.click();app.processEvents();assert not c.segmentation.get(identity[0]).values.any()
    p.background_enabled.setChecked(False)
    assert p.effect_apply_button.isEnabled()
    p.effect_apply_button.click();app.processEvents()
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values==identity[1],
        oracle(base,overlay,FusionRanges(f.dataset_id,None,(.01,.03))))
    p.undo_button.click();app.processEvents()
    job=c.segment_tools.prepare_effect(0,viewer.segment_presenter.threshold,scope='volume')
    result=calculate_effect(job.request)
    p.overlay_maximum.setValue(.04)
    with pytest.raises(ValueError):c.segment_tools.accept_effect(job,result)
    p.overlay_enabled.setChecked(False)
    assert not p.effect_apply_button.isEnabled() and 'at least one' in p.status.text()
    p.background_enabled.setChecked(True)
    # A different cell gets background-only defaults; returning preserves choices.
    c.assign_series_to_cell(f.dataset_id,cell_id=1);c.select_cell(1);app.processEvents()
    assert not p.overlay_enabled.isChecked() and p.background_enabled.isChecked()
    p.overlay_enabled.setChecked(True);p.overlay_minimum.setValue(.02)
    c.select_cell(0);app.processEvents()
    assert not p.overlay_enabled.isChecked() and p.overlay_minimum.value()==.01
    # Ordinary image retains its single range; Magnetic Contour keeps its own UI.
    c.assign_series_to_cell(base.dataset_id,cell_id=2);c.select_cell(2);app.processEvents()
    assert not p.background_enabled.isVisible() and not p.overlay_range_widget.isVisible()
    c.select_cell(0);p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('magnetic'));app.processEvents()
    assert p.contours.isVisible() and not p.threshold_widget.isVisible()
    assert isinstance(viewer.segment_presenter.threshold,tuple)


@pytest.mark.parametrize('point_size',[9,14])
def test_dual_range_text_inside_narrow_scroll_panel(app,point_size,tmp_path):
    controls=SegmentationControls();scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(controls)
    font=QFont(controls.font());font.setPointSize(point_size);controls.setFont(font)
    controls.mode_combo.setCurrentIndex(controls.mode_combo.findData('semi_auto'))
    controls.effect_tool_combo.setCurrentIndex(controls.effect_tool_combo.findData('threshold'))
    controls.set_threshold_mode(True)
    sources=(('Background','CT · Contrast enhanced chest arterial series','HU','ct'),
             ('Overlay','DECT · Original iodine concentration calibrated map','mg/mL','iodine'))
    controls.set_fusion_intensity_sources(sources)
    try:
        width=max(280,controls.minimumSizeHint().width()+scroll.verticalScrollBar().sizeHint().width()+2*scroll.frameWidth())
        scroll.resize(width,640);scroll.show();app.processEvents()
        assert scroll.horizontalScrollBar().maximum()==0
        for label in (controls.threshold_range_label,controls.overlay_range_label,controls.fusion_range_hint):
            assert label.wordWrap() and label.height()>=label.heightForWidth(label.width())
            assert label.mapTo(controls,label.rect().bottomRight()).x()<controls.width()
        for spin in (controls.threshold_minimum,controls.threshold_maximum,controls.overlay_minimum,controls.overlay_maximum):
            assert spin.mapTo(controls,spin.rect().topRight()).x()<controls.width()
        scroll.grab().save(str(tmp_path/f'fusion-ranges-{point_size}.png'))
    finally:scroll.close();scroll.deleteLater();app.processEvents()


def test_unknown_units_and_actual_source_names_not_inferred(viewer,app,tmp_path):
    c,f,identity,base,overlay,*_=setup(viewer,app,tmp_path)
    from piriview.core.quantities import ValueSemantics
    base.value_semantics=ValueSemantics('attenuation','HU','HU',('calibrated CT rescale',))
    overlay.description='Perfusion measurement'
    overlay.value_semantics=ValueSemantics('blood_flow','mL/min/100g','mL/min/100g',('source calibration',))
    viewer.segment_presenter.refresh();app.processEvents()
    p=viewer.segment_controls
    assert 'HU' in p.threshold_range_label.text()
    assert 'Perfusion measurement' in p.overlay_range_label.text() and 'mL/min/100g' in p.overlay_range_label.text()
    assert 'iodine' not in p.overlay_range_label.text().lower()


@pytest.mark.parametrize('kind',['seeded','seeded3d'])
def test_real_qt_seed_click_uses_both_layers(viewer,app,tmp_path,kind):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from test_measurement_ui import pixel_position
    from scipy.ndimage import label
    c,f,identity,base,overlay,*_=setup(viewer,app,tmp_path)
    p=viewer.segment_controls;v=viewer.viewports[0]
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData(kind))
    p.threshold_minimum.setValue(-900);p.threshold_maximum.setValue(-700)
    p.overlay_minimum.setValue(.01);p.overlay_maximum.setValue(.03);p.overlay_enabled.setChecked(True)
    expected=oracle(base,overlay,FusionRanges(f.dataset_id,(-900,-700),(.01,.03)))
    point=tuple(int(x) for x in np.argwhere(expected[2])[3])
    selected=expected[2] if kind=='seeded' else expected
    ids,_=label(selected);seed=point if kind=='seeded' else (2,*point)
    component=ids==ids[seed];expected[:]=False
    if kind=='seeded':expected[2]=component
    else:expected[:]=component
    p.seed_button.click();app.processEvents()
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*point));app.processEvents()
    if kind=='seeded3d':
        assert not c.segmentation.get(identity[0]).values.any()
        np.testing.assert_array_equal(c.segmentation.stroke.values==identity[1],expected)
        assert 'Preview:' in p.effect_summary.text()
        p.smart_accept.click()
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values==identity[1],expected)
    assert c.segmentation.stroke is None
    assert ('Applied:' if kind=='seeded3d' else 'Undo') in p.effect_summary.text()
    p.undo_button.click();assert not c.segmentation.get(identity[0]).values.any()


def test_masked_fusion_qt_remove_true_zero_without_new_owner(viewer,app,tmp_path):
    c,f,identity,base,overlay,derived,copied=setup(viewer,app,tmp_path)
    c.assign_series_to_cell(derived.dataset_id,cell_id=0);c.select_cell(0)
    c.segment_tools.select(0,(copied.segmentation_id,1));app.processEvents()
    owners=tuple(item.segmentation_id for item in c.segmentation.maps())
    before=c.segmentation.get(copied.segmentation_id).values.copy()
    p=viewer.segment_controls
    p.effect_scope.setCurrentIndex(p.effect_scope.findData('volume'))
    p.overlay_enabled.setChecked(True);p.background_enabled.setChecked(False)
    p.overlay_minimum.setValue(0);p.overlay_maximum.setValue(0)
    p.effect_operation.setCurrentIndex(p.effect_operation.findData(True))
    p.effect_apply_button.click();app.processEvents()
    after=c.segmentation.get(copied.segmentation_id).values
    assert np.count_nonzero(before!=after)==1,p.status.text()
    assert tuple(item.segmentation_id for item in c.segmentation.maps())==owners
    p.undo_button.click();np.testing.assert_array_equal(c.segmentation.get(copied.segmentation_id).values,before)


def test_fusion_seed_preview_invalidates_when_changing_to_same_base_source(viewer,app,tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from test_measurement_ui import pixel_position
    c,f,identity,base,overlay,*_=setup(viewer,app,tmp_path)
    p=viewer.segment_controls;v=viewer.viewports[0]
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('seeded3d'))
    p.threshold_minimum.setValue(-900);p.threshold_maximum.setValue(-700)
    p.overlay_minimum.setValue(.01);p.overlay_maximum.setValue(.03);p.overlay_enabled.setChecked(True)
    expected=oracle(base,overlay,FusionRanges(f.dataset_id,(-900,-700),(.01,.03)))
    point=tuple(int(x) for x in np.argwhere(expected[2])[3])
    p.seed_button.click()
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*point))
    assert c.segmentation.stroke is not None
    c.assign_series_to_cell(f.base_dataset_id,cell_id=0);app.processEvents()
    assert c.segmentation.stroke is None and not c.segmentation.get(identity[0]).values.any()
