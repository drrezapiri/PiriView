"""Child-only 3D interaction and preview scheduling."""
import numpy as np

from PySide6.QtCore import QObject, QTimer


class LivePlaneUpdates(QObject):
    def __init__(self, apply, parent=None):
        super().__init__(parent)
        self.apply = apply
        self.active = False
        self.pending = None
        self.last = None
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(33)
        self.timer.timeout.connect(self.flush)

    def start(self):
        self.active = True

    def submit(self, state):
        self.pending = self.last = state
        if not self.active:
            self.finish()
        elif not self.timer.isActive():
            self.timer.start()

    def flush(self):
        self.timer.stop()
        state, self.pending = self.pending, None
        if state is not None:
            self.apply(state, True)

    def finish(self):
        self.timer.stop(); self.active = False
        state = self.pending if self.pending is not None else self.last
        self.pending = self.last = None
        if state is not None:
            self.apply(state, False)

    def cancel(self):
        self.timer.stop(); self.active = False; self.pending = self.last = None


def set_camera_rotation_center(camera, point):
    """Move the camera focal point without changing view direction or distance."""
    point = np.asarray(point, dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise ValueError('Invalid 3D rotation center')
    focus = np.asarray(camera.GetFocalPoint(), dtype=float)
    position = np.asarray(camera.GetPosition(), dtype=float)
    camera.SetFocalPoint(*point)
    camera.SetPosition(*(position + point - focus))
    return tuple(float(value) for value in point)


def left_drag_mode(space_down, pick_armed):
    """Resolve gesture precedence without depending on a GUI or VTK context."""
    return 'pan' if space_down else 'pick' if pick_armed else 'rotate'


class RotationCenterController:
    """Transient camera pivot and visible marker owned by the renderer child."""
    def __init__(self, scene, changed=None):
        import vtk
        self.scene = scene
        self.changed = changed
        camera = scene.renderer.GetActiveCamera()
        self.scene_center = tuple(float(value) for value in camera.GetFocalPoint())
        self.center = self.scene_center
        bounds = np.asarray(scene.renderer.ComputeVisiblePropBounds(), dtype=float)
        span = np.linalg.norm(bounds[1::2] - bounds[::2]) if bounds.shape == (6,) else 0.
        source = vtk.vtkSphereSource(); source.SetRadius(max(float(span) * .012, 1e-3))
        source.SetThetaResolution(20); source.SetPhiResolution(20)
        mapper = vtk.vtkPolyDataMapper(); mapper.SetInputConnection(source.GetOutputPort())
        self.marker = vtk.vtkActor(); self.marker.SetMapper(mapper)
        self.marker.GetProperty().SetColor(1., .78, .12); self.marker.GetProperty().LightingOff()
        self.marker.PickableOff(); self.marker.VisibilityOff()
        scene.renderer.AddActor(self.marker)

    def set_center(self, point, description='Picked center', *, marker=True):
        self.center = set_camera_rotation_center(
            self.scene.renderer.GetActiveCamera(), point)
        self.marker.SetPosition(*self.center); self.marker.SetVisibility(bool(marker))
        self.scene.renderer.ResetCameraClippingRange(); self.scene.window.Render()
        if self.changed is not None:
            self.changed(self.center, description)
        return self.center

    def adopt_camera_focus(self, description='Camera center'):
        """Keep a displayed picked marker attached when panning moves the focus."""
        self.center = tuple(float(value) for value in
                            self.scene.renderer.GetActiveCamera().GetFocalPoint())
        if self.marker.GetVisibility():
            self.marker.SetPosition(*self.center)
        if self.changed is not None:
            self.changed(self.center, description)
        return self.center

    def reset(self):
        return self.set_center(self.scene_center, 'Scene center', marker=False)

    def close(self):
        self.scene.renderer.RemoveActor(self.marker)


class SpacePanInteractorStyle:
    """Trackball camera controls with Space+left-drag as an additional pan gesture."""
    def __new__(cls, widget=None, picked=None):
        import vtk

        class _Style(vtk.vtkInteractorStyleTrackballCamera):
            def __init__(self):
                super().__init__()
                self.widget = widget
                self.picked = picked
                self.space_down = False
                self.space_pan = False
                self.pick_armed = False
                self.pick_click = False
                self.AddObserver(vtk.vtkCommand.KeyPressEvent, self._key_press)
                self.AddObserver(vtk.vtkCommand.KeyReleaseEvent, self._key_release)
                self.AddObserver(vtk.vtkCommand.LeftButtonPressEvent, self._left_press)
                self.AddObserver(vtk.vtkCommand.LeftButtonReleaseEvent, self._left_release)

            def _cursor(self, shape):
                if self.widget is not None:
                    from PySide6.QtCore import Qt
                    self.widget.setCursor(getattr(Qt.CursorShape, shape))

            def _idle_cursor(self):
                self._cursor('OpenHandCursor' if self.space_down else
                             'CrossCursor' if self.pick_armed else 'ArrowCursor')

            def arm_pick(self, active=True):
                self.pick_armed = bool(active)
                self._idle_cursor()

            def _key(self):
                interactor = self.GetInteractor()
                return '' if interactor is None else str(interactor.GetKeySym() or '').lower()

            def _key_press(self, *_):
                if self._key() in ('space', ' '):
                    self.space_down = True
                    if not self.space_pan:
                        self._idle_cursor()
                else:
                    self.OnKeyPress()

            def _key_release(self, *_):
                if self._key() in ('space', ' '):
                    self.space_down = False
                    if not self.space_pan:
                        self._idle_cursor()
                else:
                    self.OnKeyRelease()

            def _left_press(self, *_):
                interactor = self.GetInteractor()
                mode = left_drag_mode(self.space_down, self.pick_armed)
                if mode == 'pick' and interactor is not None:
                    self.pick_click = True
                    picker = vtk.vtkPropPicker()
                    x, y = interactor.GetEventPosition()
                    point = (tuple(float(value) for value in picker.GetPickPosition())
                             if picker.Pick(x, y, 0., self.GetDefaultRenderer()) else None)
                    if self.picked is not None:
                        self.picked(point)
                    if point is not None:
                        self.arm_pick(False)
                    return
                if mode == 'pan':
                    self.space_pan = True; self._cursor('ClosedHandCursor')
                    self.OnMiddleButtonDown()
                else:
                    self.OnLeftButtonDown()

            def _left_release(self, *_):
                if self.pick_click:
                    self.pick_click = False
                    return
                if self.space_pan:
                    self.OnMiddleButtonUp(); self.space_pan = False
                    self._idle_cursor()
                else:
                    self.OnLeftButtonUp()

        return _Style()
