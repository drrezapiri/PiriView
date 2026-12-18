"""Actual Qt workflow, slice preview, worker lifecycle and existing save owners."""

from threading import Event
import numpy as np
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog
from test_import_ui import app as app, viewer as viewer  # noqa: F401
from test_file_import import write_nifti, open_images
from test_viewer_workspaces import choose
from test_vascular_ui import pixel, click
from test_vascular_views_ui import wait, ready
from piriview.ui.vascular.presenter import VascularPresenter
from piriview.app.vascular import path_plane
from piriview.vascular.tracking import track
from piriview.vascular.models import PathSource
from piriview.vascular.measurements import path_length, needs_review


@pytest.fixture
def tracking_scene(viewer, app, tmp_path):
    x, y, z = np.indices((32, 32, 32))
    values = np.where((x - 16) ** 2 + (y - 16) ** 2 <= 16, 260.0, 20.0).astype(
        np.float32
    )
    identity = (
        open_images(viewer.controller, [write_nifti(tmp_path / "tracking.nii", values)])
        .descriptors[0]
        .dataset_id
    )
    for cell, axis in enumerate(("axial", "coronal", "sagittal", "axial")):
        viewer.controller.assign_series_to_cell(identity, cell_id=cell)
        viewer.controller.set_orientation(cell, axis)
        viewer.controller.set_slice(cell, 16)
    choose(viewer, "vascular")
    app.processEvents()
    ui = viewer.workspace_manager.context_area.currentWidget().findChild(
        VascularPresenter
    )
    ui.path_section.toggle.setChecked(True)
    ui.tracking.section.toggle.setChecked(True)
    app.processEvents()
    yield viewer, ui, ui.tracking, identity
    ui.tracking.cancel_session()
    ui.tracking.worker.stop()
    ui.service.restore()


def place_world(w, tracker, role, physical, cell=0, index=None):
    w.controller.select_cell(cell)
    tracker.arm(role, index)
    data = w.imaging.loaded_dataset(tracker.session.source.image_id)
    # Navigation uses actual physical source geometry in all three original views.
    w.controller.navigate_to_patient_point(cell, data.dataset_id, physical)
    plane = path_plane(w.controller, cell)
    row, col = plane.pixel(physical)
    click(w, row, col, cell)
    assert tracker.placement is None, tracker.status.text()


def setup_points(w, ui, t, identity):
    data = w.imaging.loaded_dataset(identity)
    g = data.mpr_geometry
    start, end = g.patient_point(5, 16, 16), g.patient_point(26, 16, 16)
    place_world(w, t, "start", start)
    place_world(w, t, "end", end, 1)
    assert t.session.start is not None and t.session.end is not None
    return data, start, end


def generate(t, app):
    t.calculate()
    assert t.running, t.status.text()
    wait(app, lambda: not t.running)
    assert t.session and t.session.valid, t.status.text()
    return t.session.proposal


@pytest.mark.parametrize("cell", [0, 1, 2])
def test_real_ctrl_placement_esc_normal_navigation_and_manual_exclusivity(
    tracking_scene, app, cell
):
    w, ui, t, identity = tracking_scene
    data = w.imaging.loaded_dataset(identity)
    p = data.mpr_geometry.patient_point(16, 16, 16)
    t.arm("start")
    session = t.session
    w.crosshair_tool_button.setChecked(True)
    click(w, 16, 16, cell, Qt.KeyboardModifier.NoModifier)
    assert session.start is None and w.navigation.crosshair() is not None
    QTest.keyClick(w.viewports[cell], Qt.Key.Key_Escape)
    assert t.placement is None and session.start is None and not ui.service.dirty
    place_world(w, t, "start", p, cell)
    plane = path_plane(w.controller, cell)
    assert abs(plane.signed_distance(t.session.start)) < 1e-6
    assert ui.generation_section.toggle.isChecked() and t.section.toggle.isChecked()
    assert not ui.draw_button.isChecked() and not ui.edit_button.isChecked()
    ui.new_button.click()
    assert t.session is None and ui.service.draft
    t.arm("start")
    assert t.session is None and "drawing" in t.status.text()
    ui.cancel_button.click()


def test_generate_preview_all_views_stale_guidance_retry_and_cancel(
    tracking_scene, app
):
    w, ui, t, identity = tracking_scene
    data, start, end = setup_points(w, ui, t, identity)
    before = ui.service.annotations
    values = data.volume.copy()
    result = generate(t, app)
    assert ui.service.annotations == before and not ui.service.dirty
    for cell in (0, 1, 2):
        w.controller.navigate_to_patient_point(cell, identity, start)
        lines, handles, warnings = t.geometry(cell)
        assert lines and any(label == "S" for label, _, _ in handles)
        # Original geometry clipping, not a projection of the entire 3-D course.
        plane = path_plane(w.controller, cell)
        if cell == 0:
            assert len(lines) < len(result.reference) - 1
            w.controller.set_slice(cell, 0)
            assert not t.geometry(cell)[0] and not t.geometry(cell)[1]
    guide = data.mpr_geometry.patient_point(15, 16, 17)
    place_world(w, t, "guide", guide, 2)
    assert (
        not t.session.valid and not t.accept.isEnabled() and "Retry" in t.status.text()
    )
    t.commit()
    assert ui.service.annotations == before
    result = generate(t, app)
    assert t.session.guidance[0] in result.points
    t.points.setCurrentRow(1)
    t.move_point()
    assert t.placement == ("guide", 0)
    QTest.keyClick(w.viewports[2], Qt.Key.Key_Escape)
    t.delete_point()
    assert t.session.guidance == [] and not t.session.valid
    generate(t, app)
    t.cancel.click()
    assert (
        t.session is None
        and t.volume is None
        and ui.service.annotations == before
        and not ui.service.dirty
    )
    np.testing.assert_array_equal(data.volume, values)


def test_accept_history_precise_flexible_cpr_length_measurements_and_save(
    tracking_scene, app, tmp_path, monkeypatch
):
    from test_measurement_ui import drag
    from test_vascular_deformation_ui import begin, move, release

    w, ui, t, identity = tracking_scene
    data, start, end = setup_points(w, ui, t, identity)
    result = generate(t, app)
    before = ui.service.annotations
    t.accept.click()
    path = ui.service.get()
    assert path.source == PathSource.from_dataset(data) and path.points == result.points
    assert path.curve == result.curve and path.smooth_support == result.support
    assert t.session is None and ui.edit_button.isChecked()
    ui.undo_button.click()
    assert ui.service.annotations == before
    ui.redo_button.click()
    assert ui.service.get(path.path_id) == path
    ui.service.select(path.path_id)
    ui.changed()
    # Accepted path participates in actual CPR and shared manual measurement records.
    w.controller.select_cell(1)
    ui.cpr.show("straightened")
    ready(app, ui.cpr, 1)
    w.controller.select_cell(1)
    ui.measurements.buttons["distance"].click()
    surface = ui.cpr.results[1][1].reslice
    r, c = (np.asarray(surface.values.shape) - 1) / 2
    drag(
        w.viewports[1],
        pixel(w.viewports[1], r - 1, c - 1),
        pixel(w.viewports[1], r + 1, c + 1),
    )
    w.measurement_presenter.disarm()
    record = w.controller.measurements.records()[0]
    w.controller.select_cell(0)
    # Both editing modes and explicit smoothing use the existing owner.
    for mode in (0, 1):
        ui.edit_mode.setCurrentIndex(mode)
        ui.edit_button.setChecked(True)
        current = ui.service.get()
        w.controller.navigate_to_patient_point(0, identity, current.points[0])
        plane = path_plane(w.controller, 0)
        r, c = plane.pixel(current.points[0])
        view = w.viewports[0]
        begin(view, pixel(view, r, c))
        assert ui.drag
        move(view, pixel(view, r + 0.7, c))
        release(view, pixel(view, r + 0.7, c))
        app.processEvents()
    # Tracking already captures a smooth, reviewed representation. Explicit
    # smoothing off/on remains reversible through the existing control.
    assert ui.service.get().smooth
    ui.original_button.click()
    assert not ui.service.get().smooth
    ui.smooth_button.click()
    assert ui.service.get().smooth
    assert path_length(ui.service.get()) > 0 and needs_review(record, ui.service.get())
    assert w.controller.measurements.records() == (record,)
    assert "Path length" in ui.measurements.list.item(0).text()
    dest = tmp_path / "tracked.piriview"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(dest), ""))
    assert w.project_actions.save()
    saved = ui.service.annotations
    doc, resolver = w.controller.read_project(dest)
    prepared = w.controller.prepare_project(doc, resolver)
    w.controller.commit_project(
        prepared, dest, w.controller.project_stamp(), _reviewed=True
    )
    app.processEvents()
    assert ui.service.annotations == saved and not ui.service.dirty
    assert w.controller.measurements.records() == (record,)


@pytest.mark.parametrize("first", [False, True])
def test_extension_via_actual_controls_preserves_geometry_and_identity(
    tracking_scene, app, first
):
    w, ui, t, identity = tracking_scene
    data, start, end = setup_points(w, ui, t, identity)
    generate(t, app)
    t.commit()
    old = ui.service.get()
    ui.service.smooth()
    old = ui.service.get()
    ui.changed()
    ui.service.mark_saved()
    t.mode.setCurrentIndex(1)
    t.endpoint.setCurrentIndex(int(first))
    target = data.mpr_geometry.patient_point(2 if first else 29, 16, 16)
    place_world(w, t, "end", target, 0)
    assert t.session.start == old.points[0 if first else -1] and not t.start.isEnabled()
    generate(t, app)
    assert ui.service.get() == old
    t.commit()
    new = ui.service.get()
    assert new.path_id == old.path_id
    assert (
        new.points[-len(old.points) :] if first else new.points[: len(old.points)]
    ) == old.points
    assert all(p in new.curve for p in old.curve)
    ui.undo_button.click()
    assert ui.service.get() == old and not ui.service.dirty
    ui.redo_button.click()
    assert ui.service.get() == new


def test_worker_responsiveness_cancel_retry_stale_result_and_departure(
    tracking_scene, app
):
    w, ui, t, identity = tracking_scene
    data, start, end = setup_points(w, ui, t, identity)
    entered = Event()
    cancelled = Event()
    release = Event()

    def compute(volume, request, cancel, progress):
        entered.set()
        while not release.is_set():
            if cancel.wait(0.005):
                cancelled.set()
                # Deliberately late result verifies stale completion is refused.
                return track(volume, request)
        return track(volume, request)

    t.worker.compute = compute
    ticks = []
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    t.calculate()
    wait(app, entered.is_set)
    # Qt may coalesce timer delivery on a loaded Windows runner. Require
    # multiple GUI event turns while work is still active, not a 70-ms SLA.
    wait(app, lambda: len(ticks) >= 3, timeout=2.0)
    assert t.running and t.progress.isVisible() and len(ticks) >= 3
    before = ui.service.annotations
    t.cancel_calculation()
    wait(app, cancelled.is_set)
    assert not t.running and t.session and not t.session.valid
    release.set()
    wait(app, lambda: t.worker.current is None)
    assert not t.session.valid and ui.service.annotations == before
    t.worker.compute = track
    generate(t, app)
    old = t.session.proposal
    t.settings[0].setValue(1.2)
    assert not t.session.valid
    t.deliver(t.worker.generation - 1, "result", old)
    assert not t.session.valid
    generate(t, app)
    choose(w, "standard")
    assert t.session is None
    timer.stop()


def test_context_source_and_readonly_guards(tracking_scene, app, tmp_path, monkeypatch):
    w, ui, t, identity = tracking_scene
    setup_points(w, ui, t, identity)
    generate(t, app)
    before = ui.service.annotations
    monkeypatch.setattr(w.controller, "annotations_editable", lambda: False)
    t.commit()
    assert ui.service.annotations == before and t.session is None
    monkeypatch.setattr(w.controller, "annotations_editable", lambda: True)
    setup_points(w, ui, t, identity)
    other = (
        open_images(
            w.controller,
            [write_nifti(tmp_path / "other.nii", np.zeros((10, 10, 10), np.int16))],
        )
        .descriptors[0]
        .dataset_id
    )
    w.controller.assign_series_to_cell(other, cell_id=0)
    app.processEvents()
    assert t.session is None and t.volume is None


def test_tracking_accept_uses_batch_checkpoint_and_keeps_preview_unsaved(
    tracking_scene, app, tmp_path, monkeypatch
):
    from test_batch import setup_batch
    from PySide6.QtWidgets import QMessageBox

    w, ui, t, identity = tracking_scene
    initial = setup_batch(tmp_path, labels=())
    w.controller.batch.attach(initial.batch.store)
    capture, target = w.controller.batch.registration_capture(
        w.project_presentation(), identity
    )
    from test_batch import register

    first = w.controller.batch.add_case(
        capture, name="Tracking 0", channels={identity: "image"}, target_map_id=target
    )
    second = register(w.controller, tmp_path, 9, presentation=w.project_presentation())
    cases = (first, second)
    actions = w.batch_actions
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard
    )
    assert actions.start(cases[0].case_id)
    choose(w, "vascular")
    app.processEvents()
    ui = w.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    t = ui.tracking
    setup_points(w, ui, t, identity)
    generate(t, app)
    assert not ui.service.dirty and not actions.batch.content_dirty()
    t.commit()
    final = ui.service.annotations
    assert actions.batch.content_dirty()
    assert w.project_actions.save()
    assert not ui.service.dirty and not actions.batch.content_dirty()
    assert actions.move(1) and not ui.service.annotations.paths
    assert actions.move(-1) and ui.service.annotations == final
    assert actions.end()


def test_rapid_retry_runs_only_latest_pending_request(tracking_scene, app):
    w, ui, t, identity = tracking_scene
    setup_points(w, ui, t, identity)
    entered, release = Event(), Event()
    calls = []

    def compute(volume, request, cancel, progress):
        calls.append(request)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)
        return track(
            volume, request
        )  # Deliberately ignores cancellation to test delivery guard.

    t.worker.compute = compute
    t.calculate()
    wait(app, entered.is_set)
    t.settings[1].setValue(1.2)
    t.calculate()
    t.settings[1].setValue(1.4)
    t.calculate()
    latest = t.session.request()
    release.set()
    wait(app, lambda: t.session.valid and t.worker.current is None)
    assert len(calls) == 2 and calls[-1] == latest
    assert t.session.proposal.request == latest and not ui.service.dirty


def test_failure_keeps_points_and_heuristic_warning_does_not_block_accept(
    tracking_scene, app
):
    w, ui, t, identity = tracking_scene
    data, start, end = setup_points(w, ui, t, identity)

    def fail(*args):
        raise ValueError("No supported path; revise guidance")

    t.worker.compute = fail
    t.calculate()
    wait(app, lambda: not t.running)
    assert t.session.start is not None and t.session.end is not None
    assert "No supported path" in t.status.text() and not t.accept.isEnabled()
    assert not ui.service.dirty
    t.worker.compute = track
    # An intentional out-and-back constraint creates an explainable abrupt-turn warning.
    place_world(w, t, "guide", data.mpr_geometry.patient_point(29, 16, 16), 1)
    proposal = generate(t, app)
    assert proposal.warnings and proposal.warning_edges
    assert t.geometry(1)[2] and t.accept.isEnabled()
    t.commit()
    assert len(ui.service.annotations.paths) == 1


def test_armed_shared_measurement_keeps_priority_over_tracking_placement(
    tracking_scene, app
):
    w, ui, t, identity = tracking_scene
    t.arm("start")
    w.measurement_presenter.tool_buttons["distance"].setChecked(True)
    app.processEvents()
    view = w.viewports[0]
    assert view._measurement_mode != "none"
    click(w, 16, 16)
    assert t.session.start is None
    w.measurement_presenter.disarm()
    click(w, 16, 16)
    assert t.session.start is not None
