"""Actual FOV controls and shared assistance settings on physical saved planes."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_vascular_measurements_ui import measured_scene as measured_scene, center, draw_line
from test_vascular_views_ui import cpr_scene as cpr_scene, app as app, viewer as viewer, ready, wait
from test_measurement_ui import pixel_position
from test_assisted_roi_ui import wait_guidance
from test_assisted_rois import OPTIONS
from test_vascular_measurement_feedback_ui import ink, ink_at, pixels
from piriview.measurements.roi import analytic_area, perimeter_mm
from piriview.vascular.reconstruction import effective_fov


def measurement(w,ui,kind):
    if kind=='distance':return draw_line(w,ui)
    ui.measurements.buttons['polygon'].click();r,c=center(w)
    for point in ((r-2,c-2),(r-2,c+2),(r+2,c+2),(r+2,c-2)):
        QTest.mouseClick(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[0],*point))
    QTest.keyClick(w.viewports[0],Qt.Key.Key_Return)
    return w.controller.measurements.records()[0]


@pytest.mark.parametrize('kind',['distance','polygon'])
@pytest.mark.parametrize('recalled,hidden',[(False,False),(True,False),(True,True)])
def test_fov_button_updates_current_image_with_selected_measurement(measured_scene,app,kind,recalled,hidden):
    w,ui,cpr,path=measured_scene;item=measurement(w,ui,kind);panel=ui.measurements
    if recalled:panel.recall(item);ready(app,cpr,0)
    if hidden:
        panel.list.item(1).setCheckState(Qt.CheckState.Unchecked)
        item=w.controller.measurements.get(item.annotation_id)
    before=cpr.results[0];source_navigation=w.navigation.workspace_snapshot()
    position=ui.service.orthogonal().position_mm;other=cpr.results[2]
    image=pixels(w.viewports[0].image_label)
    metric=item.length_mm if kind=='distance' else (analytic_area(item),perimeter_mm(item))
    expected=effective_fov(ui.service.orthogonal(),path.source)*.8
    cpr.orthogonal_fov_buttons['less'].click()
    assert cpr.wanted[0]!=before[0], 'FOV control must invalidate even a recalled measurement plane'
    ready(app,cpr,0);app.processEvents()
    result=cpr.results[0][1];target=w.controller.measurement_tools.target(0)
    assert result.fov_mm==pytest.approx(expected)
    assert cpr.results[2] is other and ui.service.orthogonal().position_mm==position
    assert w.navigation.workspace_snapshot()==source_navigation
    assert w.controller.measurements.records()==(item,)
    assert (item.length_mm if kind=='distance' else (analytic_area(item),perimeter_mm(item)))==metric
    assert target.plane.coplanar(item.plane)
    assert not np.array_equal(image,pixels(w.viewports[0].image_label))
    overlays=w.viewports[0].image_label.measurement_overlays
    if hidden:assert not overlays
    else:
        assert overlays[0].annotation_id==item.annotation_id
        point=target.plane.geometry.pixel_coordinates(item.points[0])[:2]
        ink_at(w.viewports[0].image_label,ink(w.viewports[0].image_label),point)
    panel.undo.click();ready(app,cpr,0)
    assert cpr.results[0][1].fov_mm==pytest.approx(before[1].fov_mm)
    panel.redo.click();ready(app,cpr,0)
    assert cpr.results[0][1].fov_mm==pytest.approx(expected)
    cpr.orthogonal_fov_buttons['automatic'].click();ready(app,cpr,0)
    assert cpr.results[0][1].fov_mm==pytest.approx(effective_fov(replace(ui.service.orthogonal(),fov_mm=None),path.source))
    assert w.controller.measurements.records()==(item,)
    if recalled:
        # Explicit recall restores the saved sampling field, without replacing
        # its original physical support or silently changing the stored record.
        panel.recall(item);ready(app,cpr,0)
        assert w.controller.measurement_tools.target(0).plane==item.plane


def test_smart_settings_are_named_nested_and_share_current_options(measured_scene,app):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;shared=w.measurement_presenter
    preferences=w.controller.user_preferences()
    new=replace(preferences.roi_assistance,seed_radius_mm=1.75,minimum_tolerance=13.)
    w.controller.set_user_preferences(replace(preferences,roi_assistance=new))
    panel.buttons['smart'].click();app.processEvents()
    assert panel.guidance.toggle.text()=='Smart ROI Settings'
    assert not panel.guidance.toggle.isChecked()
    assert panel.guidance.y()<panel.list.y()
    assert panel.options.value()==shared.options.value()==new
    panel.guidance.toggle.setChecked(True);app.processEvents()
    assert panel.section.toggle.isChecked() and sum(s.toggle.isChecked() for s in ui.accordion.sections)==1
    for key in ('seed_radius_mm','sensitivity_sd','minimum_tolerance','maximum_area_mm2'):
        a,b=panel.options.controls[key],shared.options.controls[key]
        assert not a.isHidden() and (a.minimum(),a.maximum(),a.toolTip())==(b.minimum(),b.maximum(),b.toolTip())
    panel.options.controls['minimum_tolerance'].setValue(7.)
    assert shared.options.value().minimum_tolerance==7.
    assert shared.options.value().seed_radius_mm==1.75
    assert w.controller.user_preferences().roi_assistance==shared.options.value()
    before=dict(cpr.results);ui.refresh();app.processEvents()
    assert panel.guidance.toggle.isChecked() and all(cpr.results[k] is v for k,v in before.items())


def test_smart_settings_retune_the_real_preview_and_persist_defaults(measured_scene,app,tmp_path):
    from piriview.preferences import PreferencesService, JsonPreferencesStore
    from piriview.core.roi import RoiAssistance
    w,ui,cpr,path=measured_scene;panel=ui.measurements;shared=w.measurement_presenter
    dest=tmp_path/'preferences.json';w.controller.preferences=PreferencesService(JsonPreferencesStore(dest))
    w.controller.set_user_preferences(replace(w.controller.user_preferences(),roi_assistance=OPTIONS))
    ui.service.mark_saved();panel.buttons['smart'].click();panel.guidance.toggle.setChecked(True)
    before=dict(cpr.results);panel.options.controls['seed_radius_mm'].setValue(.2)
    assert not ui.service.dirty and all(cpr.results[k] is v for k,v in before.items())
    r,c=center(w)
    QTest.mouseClick(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[0],r,c))
    wait_guidance(shared);ink(w.viewports[0].image_label)
    for tolerance in (10.,20.,40.):panel.options.controls['minimum_tolerance'].setValue(tolerance)
    panel.options.controls['maximum_area_mm2'].setValue(.5)  # Existing UI displays cm².
    wait_guidance(shared)
    draft=w.controller.measurements.draft
    assert draft.ready and draft.analysis.options==shared.options.value()==panel.options.value()
    assert draft.analysis.options.minimum_tolerance==40. and draft.analysis.options.maximum_area_mm2==50.
    ink(w.viewports[0].image_label)
    panel.apply.click();item=w.controller.measurements.records()[0]
    assert item.analysis.options==panel.options.value() and item.kind=='smart'
    assert PreferencesService(JsonPreferencesStore(dest)).current.roi_assistance==item.analysis.options
    panel.undo.click();assert not w.controller.measurements.records()
    panel.redo.click();assert w.controller.measurements.records()==(item,)
    shared.options.controls['sensitivity_sd'].setValue(3.25)
    assert panel.options.value().sensitivity_sd==3.25
    panel.options_reset.click()
    assert panel.options.value()==shared.options.value()==RoiAssistance()
    assert PreferencesService(JsonPreferencesStore(dest)).current.roi_assistance==RoiAssistance()


def test_magnetic_settings_share_locking_and_no_project_history(measured_scene,app):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;shared=w.measurement_presenter
    ui.service.mark_saved();panel.buttons['magnetic'].click();app.processEvents()
    assert panel.guidance.toggle.text()=='Magnetic ROI Settings' and not panel.guidance.toggle.isChecked()
    panel.guidance.toggle.setChecked(True)
    panel.options.controls['edge_attraction'].setValue(0)
    panel.options.controls['smoothing_mm'].setValue(0)
    panel.options.controls['search_margin_mm'].setValue(4)
    assert shared.options.value()==panel.options.value()==w.controller.user_preferences().roi_assistance
    assert not ui.service.dirty
    r,c=center(w)
    QTest.mouseClick(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[0],r,c))
    wait_guidance(shared);ui.refresh()
    assert not panel.options.isEnabled() and not shared.options.isEnabled()
    assert panel.guidance.toggle.isChecked() and panel.section.toggle.isChecked()
    QTest.keyClick(w.viewports[0],Qt.Key.Key_Escape)
    assert panel.options.isEnabled() and not ui.service.dirty


def test_failed_roi_preference_save_restores_controls_and_reports_error(measured_scene,app,monkeypatch):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;panel.buttons['smart'].click()
    before=w.controller.user_preferences().roi_assistance
    def failed(value):raise OSError('Preferences unavailable')
    monkeypatch.setattr(w.controller.preferences,'set',failed)
    panel.options.controls['minimum_tolerance'].setValue(before.minimum_tolerance+10)
    assert panel.options.value()==w.measurement_presenter.options.value()==before
    assert 'Preferences unavailable' in panel.details.text()


def test_rapid_recalled_fov_requests_reject_obsolete_images(measured_scene,app,monkeypatch):
    from threading import Event
    w,ui,cpr,path=measured_scene;item=measurement(w,ui,'polygon')
    ui.measurements.recall(item);ready(app,cpr,0)
    before=cpr.results[0];compute=cpr.worker.compute;deliver=cpr.worker.deliver
    entered,release=Event(),Event();observed=[]
    def blocked(requests):
        if not entered.is_set():
            entered.set();assert release.wait(10)
        return compute(requests)
    def delivered(outputs):
        obsolete=any(request.key!=cpr.wanted.get(0) for request,result,error in outputs if request.view.cell_id==0)
        deliver(outputs)
        if obsolete:observed.append(cpr.results[0])
    monkeypatch.setattr(cpr.worker,'compute',blocked);monkeypatch.setattr(cpr.worker,'deliver',delivered)
    try:
        cpr.orthogonal_fov_buttons['less'].click();wait(app,entered.is_set)
        assert w.controller.measurement_tools.target(0) is None
        for _ in range(3):cpr.orthogonal_fov_buttons['less'].click()
        assert cpr.results[0] is before
    finally:release.set()
    ready(app,cpr,0)
    assert not observed  # Obsolete jobs are now cancelled before GUI delivery.
    assert cpr.results[0][1].fov_mm==pytest.approx(12*.8**4)
    assert w.controller.measurements.records()==(item,)
    ink(w.viewports[0].image_label)


def test_orthogonal_fov_without_records_and_during_polygon_gesture(measured_scene,app):
    w,ui,cpr,path=measured_scene
    cpr.orthogonal_fov_buttons['less'].click();ready(app,cpr,0)
    assert cpr.results[0][1].fov_mm==pytest.approx(9.6) and not w.controller.measurements.records()
    ui.measurements.buttons['polygon'].click();r,c=center(w)
    QTest.mouseClick(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[0],r,c))
    ink(w.viewports[0].image_label)
    cpr.orthogonal_fov_buttons['more'].click()
    assert w.controller.measurements.draft is None
    ready(app,cpr,0)
    assert w.viewports[0].image_label.measurement_overlays==() and not w.controller.measurements.records()


def test_automatic_length_row_cannot_delete_the_previous_manual_selection(measured_scene,app):
    from PySide6.QtWidgets import QAbstractItemView
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);panel=ui.measurements
    ui.service.mark_saved();before=ui.service.annotations;mode=w.measurement_presenter.mode
    assert panel.list.selectionMode()==QAbstractItemView.SelectionMode.SingleSelection
    panel.list.setCurrentRow(0)
    QTest.keyClick(panel.list,Qt.Key.Key_Delete);QTest.keyClick(panel.list,Qt.Key.Key_F2)
    assert not panel.edit.isEnabled() and not panel.rename.isEnabled() and not panel.delete.isEnabled()
    assert panel.list.item(0).data(Qt.ItemDataRole.CheckStateRole) is None
    assert w.controller.measurements.records()==(item,) and ui.service.annotations==before
    assert not ui.service.dirty and w.controller.measurements.draft is None and w.measurement_presenter.mode==mode
