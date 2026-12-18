"""Isolated, reproducible 3D-0 backend check and interactive synthetic scene.

python -m piriview.three_d.diagnostic --check --output DIR
python -m piriview.three_d.diagnostic --interactive --output DIR
python -m piriview.three_d.diagnostic --profile --output DIR
Exit 0: success, 1: failed checks/error, 2: unavailable backend/context.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

from piriview.three_d.communication import StatePublisher, publish, publish_optional


def write_report(output, report):
    output.mkdir(parents=True, exist_ok=True)
    publish(output / "report.json", report)


def camera(scene, sign):
    c = scene.renderer.GetActiveCamera()
    c.SetPosition(0., 0., sign * 100.)
    c.SetFocalPoint(0., 0., 0.); c.SetViewUp(0., 1., 0.)
    c.ParallelProjectionOn(); c.SetParallelScale(25.)
    scene.renderer.ResetCameraClippingRange()


def center_rgb(pixels):
    h, w = pixels.shape[:2]
    return pixels[h//2-2:h//2+3, w//2-2:w//2+3].mean(axis=(0, 1))


def check_rendering(output):
    import vtk
    from PIL import Image
    from piriview.three_d.backend_vtk import VtkScene, volume_property, image_plane, surface_actor, phantom_scene
    from piriview.three_d.phantom import make_phantom
    start = time.monotonic()
    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1); window.SetSize(160, 160)
    scene = VtkScene(window)
    report = {"vtk": vtk.vtkVersion.GetVTKVersion(), "checks": {}, "pixels": {},
              "runtime": {"python": sys.version.split()[0], "platform": sys.platform,
                          "frozen": bool(getattr(sys, "frozen", False))}}
    errors = []
    logger = vtk.vtkOutputWindow.GetInstance()
    observer = logger.AddObserver('ErrorEvent', lambda *_: errors.append('VTK render error'))
    try:
        if not window.SupportsOpenGL():
            return {**report, "status": "unavailable", "reason": "OpenGL context unavailable"}
        report["render_window"] = window.GetClassName()
        block = np.zeros((16, 16, 16), dtype=np.float32)
        block[2:14, 2:14, 2:14] = 1.
        for z, color in [(-4., (1., 0., 0.)), (-12., (0., 0., 1.))]:
            affine = np.eye(4); affine[:3, 3] = (-8., -8., z)
            scene.add_volume(block, affine, volume_property(color, 0., 1., 1.))
        if not scene.mapper.IsRenderSupported(window, scene.layers[0].GetProperty()):
            return {**report, "status": "unavailable", "reason": "GPU volume mapper unavailable"}
        for sign, channel in [(1, 0), (-1, 2)]:
            camera(scene, sign)
            image = scene.capture(); rgb = center_rgb(image)
            name = "front" if sign == 1 else "back"
            report["pixels"][name] = rgb.tolist()
            report["checks"][f"volume_depth_{name}"] = bool(rgb[channel] > 180 and rgb[channel] - rgb[2-channel] > 100)
            Image.fromarray(image).save(output / f"depth_{name}.png")
            affine = np.eye(4); affine[:3, 3] = (-24., -24., sign * 24.)
            plane = scene.add_actor(image_plane(np.full((49, 49), 250.), affine, 0))
            rgb = center_rgb(scene.capture())
            report["pixels"][f"plane_{name}"] = rgb.tolist()
            report["checks"][f"opaque_plane_{name}"] = bool(np.min(rgb) > 240)
            # A physical mesh in front remains visible; behind it is occluded.
            mesh_affine = np.eye(4); mesh_affine[:3, 3] = (-2., -2., sign * 30. - 2.)
            mesh = scene.add_actor(surface_actor(np.ones((5, 5, 5), dtype=np.uint8), mesh_affine))
            scene.renderer.ResetCameraClippingRange()
            rgb = center_rgb(scene.capture())
            report["checks"][f"foreground_mesh_{name}"] = bool(rgb[1] > 180 and rgb[1] > rgb[0] + 100)
            scene.renderer.RemoveActor(mesh)
            mesh_affine[2, 3] = sign * 20. - 2.
            mesh = scene.add_actor(surface_actor(np.ones((5, 5, 5), dtype=np.uint8), mesh_affine))
            rgb = center_rgb(scene.capture())
            report["checks"][f"background_mesh_{name}"] = bool(np.min(rgb) > 240)
            scene.renderer.RemoveActor(mesh); scene.renderer.RemoveActor(plane)
        report["capabilities"] = window.ReportCapabilities()[:6000]
    finally:
        scene.close()
    phantom = make_phantom()
    window = vtk.vtkRenderWindow(); window.SetOffScreenRendering(1); window.SetSize(400, 400)
    scene = phantom_scene(window, phantom)
    try:
        for name, direction in [("anterior", (0., -1., .65)), ("posterior", (0., 1., .65)), ("superior", (0., 0., 1.))]:
            scene.fit(direction)
            image = scene.capture()
            Image.fromarray(image).save(output / f"phantom_{name}.png")
            report["checks"][f"phantom_{name}_nonempty"] = bool(np.std(image) > 10)
        # Independently verify where the registered PET landmark actually lands
        # in the rendered pixels, rather than merely checking a nonempty image.
        for actor in scene.actors:
            actor.SetVisibility(False)
        invisible = vtk.vtkPiecewiseFunction(); invisible.AddPoint(-1000., 0.); invisible.AddPoint(1000., 0.)
        scene.layers[0].GetProperty().SetScalarOpacity(invisible)
        scene.fit((0., 0., 1.))
        image = scene.capture()
        from piriview.three_d.geometry import transform_points
        point = transform_points([[31., 20., 16.]], phantom.ct_affine)[0]
        scene.renderer.SetWorldPoint(*point, 1.); scene.renderer.WorldToDisplay()
        expected = scene.renderer.GetDisplayPoint()
        yy, xx = np.nonzero((image[..., 0] > 150) & (image[..., 0] > image[..., 1] * 2.))
        error = (float(np.hypot(xx.mean()-expected[0], yy.mean()-(image.shape[0]-1-expected[1])))
                 if len(xx) else None)
        report['landmark_error_pixels'] = error
        report['checks']['registered_pet_landmark'] = error is not None and error < 2.
        report['checks']['no_vtk_errors'] = not errors
    finally:
        scene.close()
        logger.RemoveObserver(observer)
    report["elapsed_seconds"] = round(time.monotonic() - start, 3)
    from piriview.three_d.cutaway_probe import check_cutaway
    report['checks'].update(check_cutaway(output))
    from piriview.three_d.projection_probe import check_projection_crop
    report['checks'].update(check_projection_crop(output))
    from piriview.three_d.oblique_probe import check_oblique
    report['checks'].update(check_oblique(output))
    from piriview.three_d.fusion_probe import check_fusion
    report['checks'].update(check_fusion(output))
    from piriview.three_d.heatmap_probe import check_heatmap
    report['checks'].update(check_heatmap(output))
    from piriview.three_d.heatmap_volume_probe import check_heatmap_volume
    report['checks'].update(check_heatmap_volume(output))
    from piriview.three_d.masked_scalar_probe import check_masked_scalars
    report["checks"].update(check_masked_scalars(output))
    report["status"] = "passed" if all(report["checks"].values()) else "failed"
    return report


def interactive(output, *, smoke=False, scene_path=None):
    # Bind Qt before importing the VTK Qt adapter. The main viewer never imports it.
    os.environ["QT_API"] = "pyside6"
    import PySide6
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel,
        QMainWindow, QMessageBox, QProgressDialog, QPushButton, QSplitter, QVBoxLayout, QWidget)
    import vtkmodules.qt
    vtkmodules.qt.PyQtImpl = "PySide6"
    from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
    from piriview.three_d.backend_vtk import PatientScene, phantom_scene
    from piriview.three_d.phantom import make_phantom
    from piriview.ui.icons import set_button_icon

    app = QApplication.instance() or QApplication([])
    if app.platformName() in ('offscreen', 'minimal'):
        write_report(output, {'status': 'unavailable', 'reason': 'Interactive 3D requires a desktop display. Use --check for headless rendering checks.'})
        return 2
    import vtk
    errors = []
    logger = vtk.vtkOutputWindow.GetInstance()
    observer = logger.AddObserver('ErrorEvent', lambda *_: errors.append('VTK render error'))
    class Window(QMainWindow):
        def closeEvent(self, event):
            if hasattr(self, 'live'):
                self.live.finish()
                self.publisher.close()
            if hasattr(self, 'plane_widget'):
                self.plane_widget.close()
            if hasattr(self, 'orientation_marker'):
                self.orientation_marker.close()
            if hasattr(self, 'rotation_center'):
                self.rotation_center.close()
            self.scene.close()
            super().closeEvent(event)
    patient = None
    if scene_path is not None:
        from piriview.three_d.package import read_scene
        patient = read_scene(scene_path)
    window = Window(); window.setWindowTitle(
        f"PiriView — 3D — {patient.name}" if patient is not None else "PiriView — 3D test scene (synthetic)")
    body = QWidget(); layout = QVBoxLayout(body); window.setCentralWidget(body)
    label = QLabel(("Read-only 3D view of the loaded segmentation. Drag to rotate; Space+drag or middle-drag to pan; wheel to zoom."
                    if patient is not None else
                    "Synthetic CT/PET and segment surface with an opaque CT plane.\nDrag to rotate; Space+drag or middle-drag to pan; wheel to zoom. No patient data."))
    label.setWordWrap(True); layout.addWidget(label)
    splitter = QSplitter(Qt.Orientation.Horizontal); layout.addWidget(splitter, 1)
    view = QVTKRenderWindowInteractor(body); splitter.addWidget(view)
    view.setMinimumSize(320, 300)
    def warn(message):
        print(message, file=sys.stderr, flush=True)
        label.setText(message)

    last_update = [0.]
    def progress(phase, completed, total):
        now = time.monotonic()
        if now - last_update[0] >= .4 or completed == total:
            message = f'{phase} · {completed}/{total}'
            label.setText(message)
            label.repaint()
            publish_optional(output / "progress.json", message, warn)
            last_update[0] = now
    window.scene = (PatientScene(view.GetRenderWindow(), patient, progress=progress) if patient is not None
                    else phantom_scene(view.GetRenderWindow(), make_phantom()))
    from piriview.three_d.interaction import SpacePanInteractorStyle
    window.interactor_style = SpacePanInteractorStyle(view)
    window.interactor_style.SetDefaultRenderer(window.scene.renderer)
    view.SetInteractorStyle(window.interactor_style)
    view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    camera_row = QHBoxLayout(); layout.addLayout(camera_row)
    camera_row.addWidget(QLabel("Camera"))
    camera = QComboBox(); camera.setAccessibleName("3D camera view")
    camera.addItem("Choose view…", None)
    for name, direction in (("Anterior", (0., -1., 0.)), ("Posterior", (0., 1., 0.)),
                            ("Left", (-1., 0., 0.)), ("Right", (1., 0., 0.)),
                            ("Superior", (0., 0., 1.)), ("Inferior", (0., 0., -1.))):
        camera.addItem(name, direction)
    def fit_camera(direction=None):
        window.scene.fit(direction) if direction is not None else window.scene.fit()
        if hasattr(window, 'rotation_center'):
            window.rotation_center.marker.VisibilityOff()
            window.rotation_center.adopt_camera_focus('Scene center')
        window.scene.window.Render()
    camera.activated.connect(lambda: fit_camera(camera.currentData()) if camera.currentData() else None)
    camera_row.addWidget(camera)
    button = QPushButton("Fit"); set_button_icon(button, "fit")
    button.setAccessibleName("Fit 3D scene"); button.setToolTip("Fit the complete scene in the 3D view")
    button.clicked.connect(lambda: fit_camera()); camera_row.addWidget(button)
    screenshot = QPushButton('Save PNG'); set_button_icon(screenshot, 'screenshot')
    screenshot.setAccessibleName('Save 3D screenshot')
    screenshot.setToolTip('Save the current 3D view with its legend and orientation marker')
    screenshot.setEnabled(patient is not None)
    def save_current_view():
        path, _ = QFileDialog.getSaveFileName(window, 'Save 3D screenshot', '', 'PNG image (*.png)')
        if not path:
            return
        path = Path(path)
        if not path.suffix:
            path = path.with_suffix('.png')
        try:
            pixels = window.scene.capture()
            from piriview.three_d.presentation import save_screenshot, screenshot_metadata
            metadata = screenshot_metadata(patient, window.scene.state,
                vtk_version=vtk.vtkVersion.GetVTKVersion(), size=(pixels.shape[1], pixels.shape[0]))
            save_screenshot(path, pixels, metadata)
            label.setText(f'Saved 3D screenshot: {path.name}')
        except Exception as error:
            QMessageBox.critical(window, '3D screenshot', str(error))
    screenshot.clicked.connect(save_current_view); camera_row.addWidget(screenshot)
    camera_row.addStretch(1)

    if patient is not None:
        from piriview.ui.three_d_scene import ThreeDSceneControls
        controls = ThreeDSceneControls(patient)
        controls.show_grid(window.scene._heatmap_grid)
        controls.setMinimumWidth(300)
        splitter.addWidget(controls); splitter.setStretchFactor(0, 1); splitter.setStretchFactor(1, 0)
        splitter.setSizes([720, 340])
        def attach_crop_widget():
            from piriview.three_d.crop_widget import CropBoxWidget
            if window.scene.data.image_values is None or window.scene.crop_widget is not None:
                return
            window.scene.crop_widget = CropBoxWidget(window.scene, view.GetRenderWindow().GetInteractor(), apply_state)
            controls.crop_notice.setVisible(not window.scene.crop_widget.supported)
            controls.crop_notice.setText('Sheared source: use numeric CT crop bounds; drag handles are unavailable.')
        def apply_state(new_state, preview=False):
            try:
                window.scene.set_state(new_state, interactive=preview)
            except (ValueError, MemoryError, RuntimeError) as error:
                controls.bind_scene(window.scene.state)
                label.setText('3D change was not applied: ' + str(error))
                return
            attach_crop_widget()
            controls.bind_scene(new_state)
            controls.show_grid(window.scene._heatmap_grid)
            if hasattr(window, 'plane_widget'):
                window.plane_widget.sync(new_state)
            fusion = patient.fusion_for_state(new_state)
            label.setText((f'Fused image ({fusion.overlay.name}): ' + f'{new_state.pet_minimum:g}–{new_state.pet_maximum:g} {fusion.units}. '
                + ('MIP projection; no feature depth. ' if new_state.pet_mode == 'mip' else '') if fusion else '')
                + ('Preview quality while dragging.' if preview else
                   'Drag to rotate; Space+drag or middle-drag to pan; wheel to zoom.'))
            if not preview:
                window.publisher.update(new_state)
        from piriview.three_d.interaction import LivePlaneUpdates
        window.publisher = StatePublisher(output, QTimer(window), warn)
        window.live = LivePlaneUpdates(apply_state, window)
        controls.changed.connect(window.live.submit)
        controls.interaction_started.connect(window.live.start)
        controls.interaction_finished.connect(window.live.finish)
        from piriview.three_d.interaction import RotationCenterController
        window.rotation_center = RotationCenterController(window.scene, controls.bind_rotation_center)
        def picked_rotation_center(point):
            if point is None:
                controls.rotation_center_pick_failed()
            else:
                window.rotation_center.set_center(point)
        window.interactor_style.picked = picked_rotation_center
        controls.rotation_center_pick_requested.connect(window.interactor_style.arm_pick)
        controls.rotation_center_plane_requested.connect(lambda:
            window.rotation_center.set_center(window.scene.cut_plane_center(), 'Cut-plane center'))
        controls.rotation_center_reset_requested.connect(window.rotation_center.reset)
        window.interactor_style.AddObserver(
            vtk.vtkCommand.EndInteractionEvent,
            lambda *_: window.rotation_center.adopt_camera_focus())
        rotation_timer = QTimer(window); rotation_timer.setInterval(33)
        rotation_clock = [time.monotonic()]
        rotation_settings = [controls.rotation_speed.value(), controls.rotation_direction.currentData()]
        def rotate_frame():
            now = time.monotonic(); elapsed = min(.1, now - rotation_clock[0]); rotation_clock[0] = now
            camera = window.scene.renderer.GetActiveCamera()
            camera.Azimuth(rotation_settings[1] * rotation_settings[0] * elapsed)
            window.scene.renderer.ResetCameraClippingRange(); window.scene.window.Render()
        rotation_timer.timeout.connect(rotate_frame)
        def toggle_rotation(active):
            controls.rotation.setText('Pause rotation' if active else 'Start rotation')
            if active:
                rotation_clock[0] = time.monotonic(); rotation_timer.start()
            else:
                rotation_timer.stop()
        def rotation_changed(speed, direction):
            rotation_settings[:] = [speed, direction]
        controls.rotation_toggled.connect(toggle_rotation)
        controls.rotation_settings_changed.connect(rotation_changed)
        def save_rotation_video(settings):
            path, _ = QFileDialog.getSaveFileName(window, 'Save 3D rotation video', '', 'MP4 video (*.mp4)')
            if not path:
                return
            was_rotating = controls.rotation.isChecked()
            if was_rotating:
                controls.rotation.setChecked(False)
            total = max(2, round(settings['duration'] * settings['fps']))
            progress = QProgressDialog('Rendering 3D rotation video…', 'Cancel', 0, total, window)
            progress.setWindowTitle('Save 3D video'); progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setMinimumDuration(0)
            marker_visible = bool(window.rotation_center.marker.GetVisibility())
            window.rotation_center.marker.VisibilityOff()
            try:
                from piriview.three_d.video import VideoExportCancelled, export_rotation_video
                def update(done, _total):
                    progress.setValue(done); app.processEvents()
                saved = export_rotation_video(window.scene, path, duration=settings['duration'],
                    fps=settings['fps'], direction=settings['direction'], size=settings['size'],
                    center=window.rotation_center.center,
                    progress=update, cancelled=progress.wasCanceled)
                label.setText(f'Saved 3D rotation video: {saved.name}')
            except VideoExportCancelled:
                label.setText('3D video export cancelled.')
            except Exception as error:
                QMessageBox.critical(window, '3D video export', str(error))
            finally:
                progress.close()
                window.rotation_center.marker.SetVisibility(marker_visible)
                window.scene.window.Render()
                if was_rotating:
                    controls.rotation.setChecked(True)
        controls.video_requested.connect(save_rotation_video)
    window.resize(1100, 780); window.show(); view.Initialize()
    from piriview.three_d.presentation import AnatomicalOrientationMarker
    window.orientation_marker = AnatomicalOrientationMarker(view.GetRenderWindow().GetInteractor())
    if patient is not None and patient.image_values is not None:
        attach_crop_widget()
    if patient is not None:
        from piriview.three_d.plane_widget import ObliquePlaneWidget
        window.plane_widget = ObliquePlaneWidget(window.scene, view.GetRenderWindow().GetInteractor(),
            window.live.start, window.live.submit, window.live.finish)
        apply_state(patient.state)
    initialized = False

    def ready():
        nonlocal initialized
        try:
            pixels = window.scene.capture()
            if errors or patient is None and np.std(pixels) < 10:
                raise RuntimeError("3D graphics failed or rendered an empty image. Check OpenGL/graphics-driver support.")
            from PIL import Image
            Image.fromarray(pixels).save(output / "qt_scene.png")
            write_report(output, {"status": "ready", "qt": PySide6.__version__, "vtk": vtk.vtkVersion.GetVTKVersion(),
                                  "synthetic": patient is None})
            initialized = True
        except Exception as error:
            try:
                write_report(output, {"status": "failed", "reason": str(error)})
            except OSError as report_error:
                warn(f"3D startup failure report unavailable (OS error {report_error.errno}).")
            finally:
                window.close()
            return
        if smoke:
            window.close()
    QTimer.singleShot(100, ready)
    app.exec()
    logger.RemoveObserver(observer)
    return 0 if initialized else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--interactive", action="store_true")
    mode.add_argument("--qt-smoke", action="store_true")
    mode.add_argument("--profile", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scene", type=Path)
    args = parser.parse_args(argv); args.output.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform == "win32":
            from piriview.three_d.graphics_probe import desktop_context
            graphics_app, reason = desktop_context()
            if reason:
                report = {"status": "unavailable", "reason": reason, "stage": "desktop_opengl_preflight"}
                write_report(args.output, report)
                print(json.dumps(report), flush=True)
                return 2
        if args.profile:
            from piriview.three_d.performance import performance_profile
            report = performance_profile(args.output)
        elif not args.check:
            return interactive(args.output, smoke=args.qt_smoke, scene_path=args.scene)
        else:
            report = check_rendering(args.output)
    except ImportError as error:
        report = {"status": "unavailable", "reason": f"Missing 3D dependency: {error}. Install piriview[three_d]."}
    except Exception as error:
        report = {"status": "failed", "reason": str(error)}
    write_report(args.output, report)
    print(json.dumps(report), flush=True)
    return {"passed": 0, "unavailable": 2}.get(report["status"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
