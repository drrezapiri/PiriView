"""Actual Qt hierarchy, cancellation and display-only preview acceptance guards."""
from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QDialogButtonBox, QToolButton
from piriview.core.cancellation import check_cancelled
from piriview.ui.preferences_dialog import PreferencesDialog
from piriview.vascular.reconstruction import Reconstructor
from test_vascular_views_ui import app as app, viewer as viewer, cpr_scene as cpr_scene, show, wait, wheel
from test_viewer_workspaces import choose


def full(app,cpr,*cells):
    wait(app,lambda:all(c in cpr.results and cpr.results[c][0]==cpr.wanted[c] and not cpr.results[c][1].preview for c in cells))


def test_four_main_sections_nested_owners_reopen_and_no_project_edits(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    main=ui.accordion.sections
    assert [s.toggle.text() for s in main]==['Pathline Generation','Pathlines','Views','Measurements']
    assert [ui.manual_section.toggle.text(),ui.tracking.section.toggle.text()]==['Manual','Semi-Automatic']
    assert ui.generation_section.body.isAncestorOf(ui.new_button)
    assert ui.generation_section.body.isAncestorOf(ui.tracking.generate)
    assert ui.path_section.body.isAncestorOf(ui.paths) and ui.path_section.body.isAncestorOf(ui.edit_mode)
    assert ui.views_section.body.isAncestorOf(cpr.cpr_section) and ui.views_section.body.isAncestorOf(cpr.orthogonal_section)
    assert ui.views_section.content.itemAt(0).widget() is cpr.cpr_section
    assert not ui.tracking.advanced.toggle.isChecked()
    before=ui.service.annotations;dirty=ui.service.dirty;history=ui.service.can_undo
    for section in main:
        section.toggle.setChecked(True)
        assert sum(s.toggle.isChecked() for s in main)==1
    ui.views_section.toggle.setChecked(True)
    for nested in (cpr.cpr_section,cpr.orthogonal_section):nested.toggle.setChecked(True)
    assert ui.views_section.toggle.isChecked() and all(s.toggle.isChecked() for s in (cpr.cpr_section,cpr.orthogonal_section))
    assert len(ui.panel.findChildren(QToolButton,'vascularSectionHeader'))==len(set(ui.panel.findChildren(QToolButton,'vascularSectionHeader')))
    assert ui.service.annotations==before and ui.service.dirty==dirty and ui.service.can_undo==history
    choose(w,'standard');choose(w,'vascular');app.processEvents()
    assert not any(s.toggle.isChecked() for s in main)


@pytest.mark.parametrize('profile',('automatic','fast','performance','balanced','quality','maximum'))
def test_preferences_dialog_changes_policy_without_medical_or_view_changes(cpr_scene,app,profile):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');full(app,cpr,0)
    before=ui.service.annotations;pixels=cpr.results[0][1];nav=w.navigation.snapshot()
    dialog=PreferencesDialog(w.controller.user_preferences(),w.controller.set_user_preferences)
    dialog.performance_combo.setCurrentIndex(dialog.performance_combo.findData(profile))
    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
    assert w.controller.user_preferences().rendering_performance==profile and cpr.profile==profile
    assert ui.service.annotations==before and w.navigation.snapshot()==nav
    assert cpr.results[0][1] is pixels and not cpr.timer.isActive()
    dialog.reject()


def test_preview_actual_surface_measurements_blocked_and_final_automatic(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    w.controller.set_user_preferences(replace(w.controller.user_preferences(),rendering_performance='fast'))
    show(w,cpr,app,0,'straightened');full(app,cpr,0)
    source=w.imaging.loaded_dataset(path.source.image_id);original=source.volume.copy()
    records=w.controller.measurements.records();points=path.points
    # Capture an actually accepted/displayed preview at GUI delivery. Polling
    # can miss a brief frame or compare it against a later full-density request.
    timer=QTimer();timer.setInterval(80)
    timer.timeout.connect(lambda:wheel(w.viewports[0],1))
    loop=QEventLoop();deadline=QTimer();deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    delivered=[];original_deliver=cpr.worker.deliver

    def observe(outputs):
        original_deliver(outputs)
        for request,result,error in outputs:
            cached=cpr.results.get(0)
            if (request.view.cell_id==0 and not error and result is not None
                    and result.preview and cached is not None and cached[1] is result
                    and cached[0]==cpr.wanted.get(0)):
                delivered.append((request,result,cpr.adapters[0].measurement_target(),
                    ui.cpr_controls(0),w.viewports[0].plane_label.text()))
                timer.stop();loop.quit()
                break

    cpr.worker.deliver=observe
    try:
        wheel(w.viewports[0],9)
        timer.start();deadline.start(12000)
        loop.exec()
        assert delivered,'Timed out waiting for the actual CPR preview'
    finally:
        timer.stop();deadline.stop();cpr.worker.deliver=original_deliver
        assert not cpr.failed
    request,result,target,controls,label=delivered[0]
    assert target is None and controls==()
    assert 'Interactive preview' in label
    expected=Reconstructor().calculate(request)
    np.testing.assert_array_equal(result.reslice.values,expected.reslice.values)
    np.testing.assert_array_equal(result.reslice.points_lps,expected.reslice.points_lps)
    full(app,cpr,0)
    assert cpr.adapters[0].measurement_target() is not None
    assert not cpr.results[0][1].preview and cpr.results[0][1].reslice.values.size>result.reslice.values.size
    final=cpr.results[0]
    cpr.deliver([(replace(cpr.requests[0],display_stride=4),result,'')])
    assert cpr.results[0] is final  # A late preview cannot replace the stationary frame.
    assert ui.service.get().points==points and w.controller.measurements.records()==records
    np.testing.assert_array_equal(source.volume,original)


def test_latest_input_cancels_running_and_replaces_pending_with_multiple_cells(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal');full(app,cpr,0,1)
    w.controller.set_user_preferences(replace(w.controller.user_preferences(),rendering_performance='maximum'))
    entered,cancelled=Event(),Event();engine=Reconstructor();calls=[]
    def compute(requests):
        calls.append(requests)
        if len(calls)==1:
            entered.set()
            # Cooperative work continues until the owner supersedes this angle.
            try:
                while True:check_cancelled();cancelled.wait(.002)
            finally:cancelled.set()
        return engine(requests)
    cpr.worker.compute=compute
    w.controller.select_cell(0)
    cpr.set_angle(11.);wait(app,entered.is_set)
    for angle in range(20,30):cpr.set_angle(float(angle))
    assert cpr.worker.obsolete
    wait(app,cancelled.is_set);full(app,cpr,0,1)
    assert cpr.service.view(0).rotation_deg==29. and cpr.results[0][0]==cpr.wanted[0]
    assert len(calls)==2 and calls[-1][0].view.rotation_deg==29.
    assert cpr.worker.pending is None
    choose(w,'standard');assert not w.controller.derived_views and not cpr.timer.isActive()
    choose(w,'vascular');full(app,cpr,0,1)


@pytest.mark.parametrize('kind,slab',(('projected','thin'),('straightened','mip'),('stretched','average')))
def test_settle_does_not_cancel_latest_full_density_modes(cpr_scene,app,kind,slab):
    from piriview.vascular.slab import SlabSettings
    w,ui,cpr,path=cpr_scene
    w.controller.set_user_preferences(replace(w.controller.user_preferences(),rendering_performance='fast'))
    w.controller.select_cell(0);cpr.show(kind)
    if slab!='thin':cpr.change(0,slab=SlabSettings(slab,4.))
    full(app,cpr,0)
    entered,release=Event(),Event();engine=Reconstructor();calls=[]
    def compute(requests):
        calls.append(requests);entered.set();assert release.wait(5)
        return engine(requests)
    cpr.worker.compute=compute
    try:
        cpr.set_angle(13.);wait(app,entered.is_set)
        token=cpr.worker.cancel
        cpr.settle()  # The real GUI timer's stop-interaction slot.
        assert not token.is_set()
    finally:release.set()
    full(app,cpr,0)
    assert len(calls)==1 and not cpr.results[0][1].preview
